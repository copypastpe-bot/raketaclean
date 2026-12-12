"""Звонок автоинформатором и итог звонка (ТЗ 2026-12-12, задача 2).

`LeadcallEngine.tick` — шаг цикла автообзвона (раз в 30 секунд, `days.LeadcallLoop`).
За проход: разобрать новые заказы дня, погасить номера, до которых день не дошёл,
довести идущий звонок — а если идущего нет, начать следующий. Звонок один
за раз: автоинформатор на один номер, не чаще одного в `leadcall_gap_sec`,
с 10:00 до 18:00 МСК и только когда автозвонок никому не звонит.

Намерение звонить пишется в базу до команды АТС, а id автоинформатора — сразу
после: служба, упавшая посреди звонка, после перезапуска находит его по имени
и второго звонка на тот же номер не создаёт.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable, Optional

import aiohttp

from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.days import process_new_days
from adminbot.leadcall.informer import (
    OUTCOME_NO_ANSWER, OUTCOME_UNKNOWN, STATUS_FINISH, digit_from_history, outcome_for)
from adminbot.leadcall.store import LeadcallCall
from adminbot.phone import mask

log = logging.getLogger("adminbot.leadcall")

CALL_FROM = time(10, 0)               # МСК: звонки робота — с 10:00
CALL_UNTIL = time(18, 0)              # МСК: до 18:00; дальше planned → not_reached
DIALING_TIMEOUT = timedelta(minutes=15)   # от started_at: нет FINISH — итог unknown
HISTORY_TIMEOUT = timedelta(minutes=10)   # от finished_at: нет записи — итог unknown
HISTORY_SLACK = timedelta(seconds=60)     # история — с started_at минус минута

ERROR_NOT_CREATED = "звонок не создан"

# АТС не ответила на создание (таймаут, обрыв, 5xx — `call_api` бросает
# ClientResponseError): автоинформатор мог появиться. Ответила ошибкой
# (PbxError) или сбой у нас (нет файла записи) — звонка нет, строка `failed`.
NO_ANSWER_ERRORS = (asyncio.TimeoutError, TimeoutError, aiohttp.ClientError)


def informer_name(call_id: int) -> str:
    """Имя автоинформатора — по нему звонок находится после перезапуска."""
    return f"Автообзвон {call_id}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LeadcallEngine:
    """Цикл звонков автообзвона: один звонок за раз, итог — в `leadcall_calls`."""

    def __init__(self, store: Any, informer: Any, own_pool: Any, mail: Any, settings: Any, *,
                 bot_pool: Any, rng: Optional[random.Random] = None,
                 now: Callable[[], datetime] = _utc_now) -> None:
        self.store = store
        self.informer = informer
        self.own_pool = own_pool
        self.mail = mail
        self.settings = settings
        self.bot_pool = bot_pool
        self.rng = rng if rng is not None else random.Random()
        self.now = now

    async def tick(self) -> None:
        await process_new_days(self.store, self.bot_pool, self.mail, self.settings, self.rng)
        now = self.now()
        msk = now.astimezone(MOSCOW_TZ)
        await self._expire_planned(msk)

        active = await self.store.active_call()
        if active is not None:
            if active.status == "dialing":
                await self._advance_dialing(active, now)
            else:
                await self._advance_waiting(active, now)
            return
        await self._maybe_start(now, msk)

    # --- конец дня ---

    async def _expire_planned(self, msk: datetime) -> None:
        """С 18:00 — все planned; раньше — planned заказов прошлых дней (заказ живёт день)."""
        if msk.time() >= CALL_UNTIL:
            created_before = None
        else:
            created_before = msk.replace(hour=0, minute=0, second=0, microsecond=0)
        expired = await self.store.expire_planned(created_before)
        if expired:
            log.info("Автообзвон: %s номеров не успели обзвонить — not_reached", expired)

    # --- идущий звонок ---

    async def _advance_dialing(self, call: LeadcallCall, now: datetime) -> None:
        overdue = now - call.started_at >= DIALING_TIMEOUT
        informer_id = call.informer_id
        if informer_id is None:
            # Упали между намерением и ответом АТС: звонок мог уйти — ищем по имени.
            try:
                informer_id = await self.informer.find_by_name(informer_name(call.id))
            except Exception:                          # noqa: BLE001 — АТС недоступна
                if not overdue:
                    raise
                log.exception("Автообзвон: звонок №%s — автоинформатор не найти", call.id)
                informer_id = None
            if informer_id is None:
                await self.store.fail_call(call.id, ERROR_NOT_CREATED)
                log.warning("Автообзвон: звонок №%s на %s — %s", call.id,
                            mask(call.phone10), ERROR_NOT_CREATED)
                return
            await self.store.set_informer(call.id, informer_id)
            log.info("Автообзвон: звонок №%s — автоинформатор найден по имени", call.id)

        try:
            state = await self.informer.get(informer_id)
        except Exception:                              # noqa: BLE001 — решает таймаут
            log.exception("Автообзвон: звонок №%s — состояние автоинформатора не прочитать",
                          call.id)
            state = None
        if state is not None and state.finished and (
                state.status == STATUS_FINISH or state.awaiting == 0):
            if state.finished[0].success:
                await self.store.wait_history(call.id, now)
                log.info("Автообзвон: звонок №%s на %s — линия ответила, ждём историю",
                         call.id, mask(call.phone10))
            else:
                await self._finish(call, informer_id, OUTCOME_NO_ANSWER,
                                   answered=False, finished_at=now)
            return
        if overdue:
            await self._finish(call, informer_id, OUTCOME_UNKNOWN)

    async def _advance_waiting(self, call: LeadcallCall, now: datetime) -> None:
        try:
            records = await self.informer.history(since=call.started_at - HISTORY_SLACK,
                                                  until=now)
        except Exception:                              # noqa: BLE001 — решает таймаут
            log.exception("Автообзвон: звонок №%s — история АТС не прочитана", call.id)
            records = None
        if records is not None:
            found, digit = digit_from_history(records, phone10=call.phone10,
                                              since=call.started_at,
                                              trunk=self.settings.leadcall_trunk_number)
            outcome = outcome_for(True, found, digit)
            if outcome is not None:
                await self._finish(call, call.informer_id, outcome, digit=digit)
                return
        if now - (call.finished_at or call.started_at) >= HISTORY_TIMEOUT:
            await self._finish(call, call.informer_id, OUTCOME_UNKNOWN)

    async def _finish(self, call: LeadcallCall, informer_id: Optional[str], outcome: str, *,
                      digit: Optional[str] = None, answered: Optional[bool] = None,
                      finished_at: Optional[datetime] = None) -> None:
        await self.store.finish_call(call.id, outcome=outcome, digit=digit,
                                     answered=answered, finished_at=finished_at)
        log.info("Автообзвон: звонок №%s на %s — итог %s", call.id, mask(call.phone10), outcome)
        if not informer_id:
            return
        try:
            await self.informer.delete(informer_id)
        except Exception:                              # noqa: BLE001 — итог не трогаем
            log.exception("Автообзвон: звонок №%s — автоинформатор не удалён", call.id)

    # --- новый звонок ---

    async def _maybe_start(self, now: datetime, msk: datetime) -> None:
        settings = self.settings
        if not settings.leadcall_enabled or settings.leadcall_dry_run:
            return
        if not (CALL_FROM <= msk.time() < CALL_UNTIL):
            return
        last = await self.store.last_started_at()
        if last is not None and (now - last).total_seconds() < settings.leadcall_gap_sec:
            return
        if await self.store.autocall_busy():
            return
        call = await self.store.next_planned()
        if call is None:
            return

        # Шлюз — до намерения: его сбой не сжигает номер, проход просто повторится.
        gateway = await self.informer.gateway_for(settings.leadcall_trunk_number)
        if not await self.store.start_dialing(call.id, now):
            return
        try:
            informer_id = await self.informer.create(
                name=informer_name(call.id), phone11="7" + call.phone10,
                audio_path=settings.leadcall_audio_path, gateway=gateway)
        except NO_ANSWER_ERRORS:
            # Ответа АТС нет — звонок мог уйти. Строка остаётся `dialing` без id:
            # следующий проход ищет автоинформатор по имени (правило 3).
            log.warning("Автообзвон: звонок №%s на %s — АТС не ответила на создание, "
                        "ищем по имени следующим проходом", call.id, mask(call.phone10),
                        exc_info=True)
            return
        except Exception as exc:                       # noqa: BLE001 — на номер больше не звоним
            log.exception("Автообзвон: звонок №%s на %s не создан", call.id, mask(call.phone10))
            await self.store.fail_call(call.id, f"{type(exc).__name__}: {exc}")
            return
        await self.store.set_informer(call.id, informer_id)
        log.info("Автообзвон: звонок №%s на %s — автоинформатор создан", call.id,
                 mask(call.phone10))

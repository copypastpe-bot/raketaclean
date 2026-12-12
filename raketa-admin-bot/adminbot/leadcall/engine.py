"""Звонок автоинформатором и итог звонка (ТЗ 2026-12-12, задача 2).

`LeadcallEngine.tick` — шаг цикла автообзвона (раз в 30 секунд, `days.LeadcallLoop`).
За проход: разобрать новые заказы дня, погасить номера, до которых день не дошёл,
довести идущий звонок — а если идущего нет, начать следующий. Звонок один
за раз: автоинформатор на один номер, не чаще одного в `leadcall_gap_sec`,
с 10:00 до 17:58 МСК (Р-22 (2)) и только когда автозвонок никому не звонит.
АТС три раза подряд не создала звонок по заказу — заказ останавливается,
владельцу сообщение (Р-22 (1)); так же — три сбоя подряд при получении шлюза
(сломан ключ, нет номера обзвона; попытки — через паузу между звонками), номер
при этом не тратится. Звонок создан, а FINISH нет 15 минут — перед «неизвестно»
робот один раз смотрит историю АТС (Р-24 (1)); три «неизвестно» подряд в заказе —
стоп заказа, как при сбоях создания (Р-24 (2)).

Намерение звонить пишется в базу до команды АТС, а id автоинформатора — сразу
после: служба, упавшая посреди звонка, после перезапуска находит его по имени
и второго звонка на тот же номер не создаёт.
"""

from __future__ import annotations

import asyncio
import logging
import random
import traceback
from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable, Optional

import aiohttp

from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.days import process_new_days
from adminbot.leadcall.informer import (
    OUTCOME_NO_ANSWER, OUTCOME_UNKNOWN, STATUS_FINISH, digit_from_history, outcome_for)
from adminbot.leadcall.store import LeadcallCall
from adminbot.phone import mask, mask_in_text

log = logging.getLogger("adminbot.leadcall")

CALL_FROM = time(10, 0)               # МСК: звонки робота — с 10:00
CALL_LAST_START = time(17, 58)        # МСК: новый звонок — раньше 17:58 (Р-22 (2))
CALL_UNTIL = time(18, 0)              # МСК: до 18:00; дальше planned → not_reached
DIALING_TIMEOUT = timedelta(minutes=15)   # от started_at: нет FINISH — история, иначе unknown
HISTORY_TIMEOUT = timedelta(minutes=10)   # от finished_at: нет записи — итог unknown
HISTORY_SLACK = timedelta(seconds=60)     # история — с started_at минус минута

ERROR_NOT_CREATED = "звонок не создан"
STOP_AFTER_FAILURES = 3               # столько сбоев создания (или шлюза) подряд — стоп заказа
STOP_AFTER_UNKNOWN = 3                # столько «итог неизвестен» подряд — стоп заказа

# Виды сообщений владельцу (см. tg/outbox.py): заказ дня остановлен сбоями
# создания (Р-22), звонками, которые АТС не довела до итога (Р-24), и сбоями
# получения шлюза — сломан ключ или нет номера обзвона (Р-22).
MAIL_LEADCALL_DAY_STOPPED = "leadcall_day_stopped"
MAIL_LEADCALL_DAY_STOPPED_UNKNOWN = "leadcall_day_stopped_unknown"
MAIL_LEADCALL_DAY_STOPPED_GATEWAY = "leadcall_day_stopped_gateway"

# АТС не ответила на создание (таймаут, обрыв, 5xx — `call_api` бросает
# ClientResponseError): автоинформатор мог появиться. Ответила ошибкой
# (PbxError) или сбой у нас (нет файла записи) — звонка нет, строка `failed`.
NO_ANSWER_ERRORS = (asyncio.TimeoutError, TimeoutError, aiohttp.ClientError)


def informer_name(call_id: int) -> str:
    """Имя автоинформатора — по нему звонок находится после перезапуска."""
    return f"Автообзвон {call_id}"


def day_stopped_text(label: str, error: str, left: int) -> str:
    """Сообщение владельцу о стопе заказа: метка, последняя ошибка, сколько номеров вернулось."""
    return (f"⛔ Автообзвон «{label}» остановлен: АТС три раза подряд не создала звонок. "
            f"Ошибка: {mask_in_text(error)}. "
            f"Оставшиеся номера ({left}) вернутся в следующие заказы.")


def day_stopped_unknown_text(label: str, left: int) -> str:
    """Сообщение владельцу о стопе заказа после трёх «итог неизвестен» подряд (Р-24 (2))."""
    return (f"⛔ Автообзвон «{label}» остановлен: АТС три звонка подряд не довела до итога. "
            f"Оставшиеся номера ({left}) вернутся в следующие заказы.")


def day_stopped_gateway_text(label: str, error: str, left: int) -> str:
    """Сообщение владельцу о стопе заказа: АТС три раза подряд не дала шлюз (Р-22)."""
    return (f"⛔ Автообзвон «{label}» остановлен: АТС не даёт создать звонок "
            f"(ключ или номер обзвона). Ошибка: {mask_in_text(error)}. "
            f"Оставшиеся номера ({left}) вернутся в следующие заказы.")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _trace(exc: BaseException) -> str:
    return mask_in_text("".join(traceback.format_exception(exc)))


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
        # Сбои шлюза подряд по заказу дня и момент последнего сбоя: строк звонка
        # они не пишут, поэтому — в памяти (перезапуск обнуляет). Сбой — попытка
        # звонка: следующая не раньше `leadcall_gap_sec` от него. Успех шлюза
        # обнуляет счёт заказа и момент.
        self._gateway_failures: dict[int, int] = {}
        self._gateway_failed_at: Optional[datetime] = None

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
            except Exception as exc:                   # noqa: BLE001 — АТС недоступна
                if not overdue:
                    raise
                log.error("Автообзвон: звонок №%s — автоинформатор не найти\n%s", call.id,
                          _trace(exc))
                informer_id = None
            if informer_id is None:
                log.warning("Автообзвон: звонок №%s на %s — %s", call.id,
                            mask(call.phone10), ERROR_NOT_CREATED)
                await self._fail_create(call, ERROR_NOT_CREATED)
                return
            await self.store.set_informer(call.id, informer_id)
            log.info("Автообзвон: звонок №%s — автоинформатор найден по имени", call.id)

        try:
            state = await self.informer.get(informer_id)
        except Exception as exc:                       # noqa: BLE001 — решает таймаут
            log.error("Автообзвон: звонок №%s — состояние автоинформатора не прочитать\n%s",
                      call.id, _trace(exc))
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
            # Р-24 (1): FINISH нет 15 минут — один взгляд в историю, нажатие не теряем.
            # Запись без цифры не доказывает, что трубку взяли: итог — только по нажатию.
            outcome, digit = await self._history_outcome(call, now)
            if outcome is None or digit is None:
                await self._finish(call, informer_id, OUTCOME_UNKNOWN, finished_at=now)
            else:
                await self._finish(call, informer_id, outcome, digit=digit, answered=True,
                                   finished_at=now)

    async def _advance_waiting(self, call: LeadcallCall, now: datetime) -> None:
        outcome, digit = await self._history_outcome(call, now)
        if outcome is not None:
            await self._finish(call, call.informer_id, outcome, digit=digit)
            return
        if now - (call.finished_at or call.started_at) >= HISTORY_TIMEOUT:
            await self._finish(call, call.informer_id, OUTCOME_UNKNOWN)

    async def _history_outcome(self, call: LeadcallCall,
                               now: datetime) -> tuple[Optional[str], Optional[str]]:
        """Итог и цифра по истории АТС за [started_at − минута; сейчас].

        Итог None — записи робота нет или история не прочитана.
        """
        try:
            records = await self.informer.history(since=call.started_at - HISTORY_SLACK,
                                                  until=now)
        except Exception as exc:                       # noqa: BLE001 — решает таймаут
            log.error("Автообзвон: звонок №%s — история АТС не прочитана\n%s", call.id,
                      _trace(exc))
            return None, None
        found, digit = digit_from_history(records, phone10=call.phone10,
                                          since=call.started_at,
                                          trunk=self.settings.leadcall_trunk_number)
        return outcome_for(True, found, digit), digit

    async def _finish(self, call: LeadcallCall, informer_id: Optional[str], outcome: str, *,
                      digit: Optional[str] = None, answered: Optional[bool] = None,
                      finished_at: Optional[datetime] = None) -> None:
        await self.store.finish_call(call.id, outcome=outcome, digit=digit,
                                     answered=answered, finished_at=finished_at)
        log.info("Автообзвон: звонок №%s на %s — итог %s", call.id, mask(call.phone10), outcome)
        if informer_id:
            try:
                await self.informer.delete(informer_id)
            except Exception as exc:                   # noqa: BLE001 — итог не трогаем
                log.error("Автообзвон: звонок №%s — автоинформатор не удалён\n%s", call.id,
                          _trace(exc))
        if outcome == OUTCOME_UNKNOWN:
            await self._stop_after_unknown(call)

    async def _stop_after_unknown(self, call: LeadcallCall) -> None:
        """Р-24 (2): третий «итог неизвестен» подряд в заказе — стоп заказа, как Р-22.

        Счёт — из базы; сбои создания считаются отдельно (`_fail_create`).
        """
        if not await self.store.unknown_in_a_row(call.day_id, STOP_AFTER_UNKNOWN):
            return
        left = await self.store.stop_day(call.day_id)
        label = await self.store.day_label(call.day_id)
        log.error("Автообзвон: заказ дня №%s остановлен — АТС %s звонка подряд не довела "
                  "до итога, номеров вернулось %s", call.day_id, STOP_AFTER_UNKNOWN, left)
        await self.mail.send(day_stopped_unknown_text(label, left),
                             kind=MAIL_LEADCALL_DAY_STOPPED_UNKNOWN, ref=call.day_id)

    async def _fail_create(self, call: LeadcallCall, error: str) -> None:
        """Звонок не создан: строка `failed`; третий такой подряд в заказе — стоп заказа.

        Счёт — из базы (переживает перезапуск): последние начатые строки заказа.
        Оставшиеся `planned` заказа → `not_reached`, номера доступны будущим заказам.
        """
        await self.store.fail_call(call.id, error)
        if not await self.store.failed_in_a_row(call.day_id, STOP_AFTER_FAILURES):
            return
        left = await self.store.stop_day(call.day_id)
        label = await self.store.day_label(call.day_id)
        log.error("Автообзвон: заказ дня №%s остановлен — АТС %s раза подряд не создала "
                  "звонок, номеров вернулось %s", call.day_id, STOP_AFTER_FAILURES, left)
        await self.mail.send(day_stopped_text(label, error, left),
                             kind=MAIL_LEADCALL_DAY_STOPPED, ref=call.day_id)

    async def _gateway_failed(self, call: LeadcallCall, exc: Exception) -> None:
        """Шлюз не получен (сломан ключ, нет номера обзвона, сеть): номер остаётся `planned`.

        Третий сбой подряд по заказу — стоп заказа тем же путём, что Р-22.
        """
        failures = self._gateway_failures.get(call.day_id, 0) + 1
        self._gateway_failures[call.day_id] = failures
        log.error("Автообзвон: заказ дня №%s — шлюз АТС не получен, сбой %s подряд\n%s",
                  call.day_id, failures, _trace(exc))
        if failures < STOP_AFTER_FAILURES:
            return
        self._gateway_failures.pop(call.day_id, None)
        left = await self.store.stop_day(call.day_id)
        label = await self.store.day_label(call.day_id)
        log.error("Автообзвон: заказ дня №%s остановлен — АТС %s раза подряд не дала шлюз, "
                  "номеров вернулось %s", call.day_id, STOP_AFTER_FAILURES, left)
        await self.mail.send(day_stopped_gateway_text(label, f"{type(exc).__name__}: {exc}", left),
                             kind=MAIL_LEADCALL_DAY_STOPPED_GATEWAY, ref=call.day_id)

    # --- новый звонок ---

    async def _maybe_start(self, now: datetime, msk: datetime) -> None:
        settings = self.settings
        if not settings.leadcall_enabled or settings.leadcall_dry_run:
            return
        if not (CALL_FROM <= msk.time() < CALL_LAST_START):
            return
        last = await self.store.last_started_at()
        if last is not None and (now - last).total_seconds() < settings.leadcall_gap_sec:
            return
        failed_at = self._gateway_failed_at
        if failed_at is not None and (now - failed_at).total_seconds() < settings.leadcall_gap_sec:
            return
        if await self.store.autocall_busy():
            return
        call = await self.store.next_planned()
        if call is None:
            return

        # Шлюз — до намерения: его сбой не сжигает номер, попытка повторится через
        # паузу между звонками; третий сбой подряд — стоп заказа (`_gateway_failed`).
        try:
            gateway = await self.informer.gateway_for(settings.leadcall_trunk_number)
        except Exception as exc:                       # noqa: BLE001 — ключ, шлюз, сеть
            self._gateway_failed_at = now
            await self._gateway_failed(call, exc)
            return
        self._gateway_failures.pop(call.day_id, None)
        self._gateway_failed_at = None
        if not await self.store.start_dialing(call.id, now):
            return
        try:
            informer_id = await self.informer.create(
                name=informer_name(call.id), phone11="7" + call.phone10,
                audio_path=settings.leadcall_audio_path, gateway=gateway)
        except NO_ANSWER_ERRORS as exc:
            # Ответа АТС нет — звонок мог уйти. Строка остаётся `dialing` без id:
            # следующий проход ищет автоинформатор по имени (правило 3).
            log.warning("Автообзвон: звонок №%s на %s — АТС не ответила на создание, "
                        "ищем по имени следующим проходом\n%s", call.id, mask(call.phone10),
                        _trace(exc))
            return
        except Exception as exc:                       # noqa: BLE001 — на номер больше не звоним
            log.error("Автообзвон: звонок №%s на %s не создан\n%s", call.id,
                      mask(call.phone10), _trace(exc))
            await self._fail_create(call, mask_in_text(f"{type(exc).__name__}: {exc}"))
            return
        await self.store.set_informer(call.id, informer_id)
        log.info("Автообзвон: звонок №%s на %s — автоинформатор создан", call.id,
                 mask(call.phone10))

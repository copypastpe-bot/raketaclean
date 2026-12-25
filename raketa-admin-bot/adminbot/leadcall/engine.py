"""Звонок автоинформатором, итог звонка, очередь и пауза робота.

ТЗ 2026-12-12, задача 2; ТЗ 2026-12-14 «таблица обзвона», задачи 3–4.

`LeadcallEngine.tick` — шаг цикла автообзвона (раз в 30 секунд, `days.LeadcallLoop`).
За проход: убрать из очереди строки кампаний, у которых прошла дата «звоним до»
(`expired`), и снятых кампаний (`removed`), затем разобрать новые порции, довести идущий
звонок — а если идущего нет, начать следующий. День «не звоним» читается один раз за
проход. В день «не звоним» очередь не убирается: такие
строки отмечаются в первый рабочий день и попадают в его итог. Очередь не сгорает:
`planned`, до которых не дошли к 17:58, ждут следующего утра. Звонок один за раз:
автоинформатор на один номер, не чаще одного в `leadcall_gap_sec`, с 10:00 до 17:58 МСК
(Р-22 (2)), кроме дней «не звоним», и только когда автозвонок никому не звонит и робот
не на паузе.

Перед звонком (кроме пробных строк) — проверка по базе бота: сотрудник, отказ от
рассылок, «стоп», заказ после постановки в очередь, — и по памяти о календаре: запись
на сегодня или позже (Р-45). Есть причина — строка `skipped`, и в том же проходе
берётся следующая: пауза между звонками на пропуск не тратится.

Стоп-краны — пауза всего робота до слова владельца и одно сообщение (Р-29,
уточняет Р-22 (1) и Р-24 (2)): АТС три раза подряд не создала звонок; три раза подряд
не дала шлюз (сломан ключ, нет номера обзвона; попытки — через паузу между звонками,
номер не тратится); три звонка подряд «итог неизвестен» (звонок создан, а FINISH нет
15 минут — перед «неизвестно» робот один раз смотрит историю АТС, Р-24 (1)). Счёт —
по всем кампаниям, только звонки после снятия последней паузы. Четвёртый (слово
владельца 14.12): проверка перед звонком три прохода подряд не прочитала базу бота —
номер остаётся `planned`. Идущий звонок доводится и на паузе.

Запись звонка — файл кампании строки (`audio`) в папке записей `leadcall_audio_dir`.
Он проверяется перед каждым звонком, до шлюза (ответ владельца 15.12): нет или не
читается — пауза робота сразу, номер остаётся `planned`.

Намерение звонить пишется в базу до команды АТС, а id автоинформатора — сразу
после: служба, упавшая посреди звонка, после перезапуска находит его по имени
и второго звонка на тот же номер не создаёт.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import traceback
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import aiohttp

from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.days import process_new_days
from adminbot.leadcall.informer import (
    OUTCOME_NO_ANSWER, OUTCOME_UNKNOWN, STATUS_FINISH, digit_from_history, outcome_for)
from adminbot.leadcall.store import LeadcallCall, precall_reason
from adminbot.phone import mask, mask_in_text

log = logging.getLogger("adminbot.leadcall")

CALL_FROM = time(10, 0)               # МСК: звонки робота — с 10:00
CALL_LAST_START = time(17, 58)        # МСК: новый звонок — раньше 17:58 (Р-22 (2))
DIALING_TIMEOUT = timedelta(minutes=15)   # от started_at: нет FINISH — история, иначе unknown
HISTORY_TIMEOUT = timedelta(minutes=10)   # от finished_at: нет записи — итог unknown
HISTORY_SLACK = timedelta(seconds=60)     # история — с started_at минус минута

ERROR_NOT_CREATED = "звонок не создан"
STOP_AFTER_FAILURES = 3               # сбоев создания (шлюза, проверки) подряд — пауза робота
STOP_AFTER_UNKNOWN = 3                # столько «итог неизвестен» подряд — пауза робота
PRECALL_SKIPS_PER_TICK = 10           # пропусков проверкой за проход; дальше — следующим

# Вид сообщения владельцу (см. tg/outbox.py): робот встал на паузу по стоп-крану (Р-29).
MAIL_LEADCALL_PAUSED = "leadcall_paused"

# АТС не ответила на создание (таймаут, обрыв, 5xx — `call_api` бросает
# ClientResponseError): автоинформатор мог появиться. Ответила ошибкой
# (PbxError) или сбой у нас (нет файла записи) — звонка нет, строка `failed`.
NO_ANSWER_ERRORS = (asyncio.TimeoutError, TimeoutError, aiohttp.ClientError)


def informer_name(call_id: int) -> str:
    """Имя автоинформатора — по нему звонок находится после перезапуска."""
    return f"Автообзвон {call_id}"


def not_created_reason(error: str) -> str:
    """Причина паузы: АТС три раза подряд не создала звонок (Р-22 (1))."""
    return f"АТС три раза подряд не создала звонок. Ошибка: {mask_in_text(error)}"


UNKNOWN_REASON = "АТС три звонка подряд не довела до итога"   # Р-24 (2)


def gateway_reason(error: str) -> str:
    """Причина паузы: АТС три раза подряд не дала шлюз — ключ или номер обзвона (Р-22)."""
    return (f"АТС не даёт создать звонок (ключ или номер обзвона). "
            f"Ошибка: {mask_in_text(error)}")


def audio_missing_reason(audio: str) -> str:
    """Причина паузы: файла записи кампании нет в папке записей или он не читается."""
    return f"нет файла записи {audio}"


def precall_error_reason(error: str) -> str:
    """Причина паузы: проверка перед звонком три прохода подряд не прочитала базу бота."""
    return f"не читается база бота для проверки перед звонком. Ошибка: {mask_in_text(error)}"


def paused_text(reason: str, waiting: Optional[int]) -> str:
    """Сообщение владельцу о паузе робота: причина и сколько номеров ждёт в очереди.

    `waiting` — None, если очередь не посчиталась: тогда без слов про очередь
    (ответ владельца 15.12).
    """
    if waiting is None:
        return f"⛔ Автообзвон на паузе: {reason}. Снять паузу — скажите агенту."
    return (f"⛔ Автообзвон на паузе: {reason}. В очереди ждут: {waiting}. "
            "Снять паузу — скажите агенту.")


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
        # Сбои шлюза подряд (один общий счёт) и момент последнего сбоя: строк звонка
        # они не пишут, поэтому — в памяти (перезапуск обнуляет). Сбой — попытка
        # звонка: следующая не раньше `leadcall_gap_sec` от него. Успех шлюза обнуляет
        # счёт и момент, пауза робота — счёт.
        self._gateway_failures = 0
        self._gateway_failed_at: Optional[datetime] = None
        # Проходы подряд, в которых проверка перед звонком не прочитала базу бота: тоже
        # в памяти; обнуляют успешная проверка и пауза робота.
        self._precall_failures = 0

    async def tick(self) -> None:
        now = self.now()
        msk = now.astimezone(MOSCOW_TZ)
        skip_day = await self.store.is_skip_day(msk.date())   # один раз за проход
        # Очередь — до разбора новых порций: номера снятой (закончившейся) кампании,
        # переложенные агентом в новую в том же проходе, уже не `planned` и «звонили»
        # не считаются (I1 итогового ревью).
        await self._tidy_queue(msk.date(), skip_day)
        await process_new_days(self.store, self.bot_pool, self.mail, self.settings, self.rng,
                               now=now)

        active = await self.store.active_call()
        if active is not None:
            if active.status == "dialing":
                await self._advance_dialing(active, now)
            else:
                await self._advance_waiting(active, now)
            return
        await self._maybe_start(now, msk, skip_day)

    # --- очередь ---

    async def _tidy_queue(self, today_msk: date, skip_day: bool) -> None:
        """Убрать из очереди строки, которым звонить уже не надо: «звоним до» прошла, снята.

        В день «не звоним» (`skip_day`) не убирает: строки отмечаются в первый рабочий
        день и попадают в его итог (уточнение владельца 14.12).
        """
        if skip_day:
            return
        expired = await self.store.expire_campaigns(today_msk)
        if expired:
            log.info("Автообзвон: %s номеров — кампания закончилась (expired)", expired)
        removed = await self.store.remove_stopped()
        if removed:
            log.info("Автообзвон: %s номеров снятых кампаний — removed", removed)

    async def _pause(self, reason: str, ref: int) -> None:
        """Стоп-кран: пауза всего робота и одно сообщение владельцу; пауза уже есть — молча.

        Пауза пишется первой: тормоз срабатывает, что бы ни случилось дальше. Счётчики
        сбоев обнуляются при любом ответе `pause()`. Очередь считается после записи
        паузы; сбой подсчёта — в лог, а письмо — без слов про очередь.
        """
        paused = await self.store.pause(reason)
        self._gateway_failures = 0
        self._precall_failures = 0
        if not paused:
            return
        waiting: Optional[int]
        try:
            waiting = await self.store.waiting_count()
        except Exception as exc:                       # noqa: BLE001 — пауза уже стоит
            log.error("Автообзвон: очередь для письма о паузе не посчитана\n%s", _trace(exc))
            waiting = None
        log.error("Автообзвон на паузе: %s. В очереди ждут: %s", reason,
                  "не посчитано" if waiting is None else waiting)
        await self.mail.send(paused_text(reason, waiting), kind=MAIL_LEADCALL_PAUSED, ref=ref)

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
            await self._pause_after_unknown(call)

    async def _pause_after_unknown(self, call: LeadcallCall) -> None:
        """Р-24 (2): третий «итог неизвестен» подряд — пауза робота (Р-29).

        Счёт — из базы; сбои создания считаются отдельно (`_fail_create`).
        """
        if await self.store.unknown_in_a_row(STOP_AFTER_UNKNOWN):
            await self._pause(UNKNOWN_REASON, call.id)

    async def _fail_create(self, call: LeadcallCall, error: str) -> None:
        """Звонок не создан: строка `failed` (номер — «звонили»); третий такой подряд — пауза.

        Счёт — из базы (переживает перезапуск): последние начатые строки всех кампаний
        после снятия последней паузы.
        """
        await self.store.fail_call(call.id, error)
        if await self.store.failed_in_a_row(STOP_AFTER_FAILURES):
            await self._pause(not_created_reason(error), call.id)

    async def _gateway_failed(self, call: LeadcallCall, exc: Exception) -> None:
        """Шлюз не получен (сломан ключ, нет номера обзвона, сеть): номер остаётся `planned`.

        Третий сбой подряд — пауза робота тем же путём, что Р-22.
        """
        self._gateway_failures += 1
        log.error("Автообзвон: шлюз АТС не получен, сбой %s подряд\n%s",
                  self._gateway_failures, _trace(exc))
        if self._gateway_failures >= STOP_AFTER_FAILURES:
            await self._pause(gateway_reason(f"{type(exc).__name__}: {exc}"), call.id)

    # --- новый звонок ---

    async def _maybe_start(self, now: datetime, msk: datetime, skip_day: bool) -> None:
        settings = self.settings
        if not settings.leadcall_enabled or settings.leadcall_dry_run:
            return
        if not (CALL_FROM <= msk.time() < CALL_LAST_START):
            return
        if skip_day:
            return
        if await self.store.active_pause() is not None:
            return
        last = await self.store.last_started_at()
        if last is not None and (now - last).total_seconds() < settings.leadcall_gap_sec:
            return
        failed_at = self._gateway_failed_at
        if failed_at is not None and (now - failed_at).total_seconds() < settings.leadcall_gap_sec:
            return
        if await self.store.autocall_busy():
            return
        call = await self._next_to_call()
        if call is None:
            return
        campaign = await self.store.campaign(call.campaign_id)
        audio_path = str(Path(settings.leadcall_audio_dir) / campaign.audio)
        # Файл записи — перед каждым звонком, и пробным тоже (ответ владельца 15.12): нет
        # или не читается — пауза сразу, номер остаётся `planned`, счёт сбоев АТС не растёт.
        if not (os.path.isfile(audio_path) and os.access(audio_path, os.R_OK)):
            await self._pause(audio_missing_reason(campaign.audio), call.id)
            return

        # Шлюз — до намерения: его сбой не сжигает номер, попытка повторится через
        # паузу между звонками; третий сбой подряд — пауза робота (`_gateway_failed`).
        try:
            gateway = await self.informer.gateway_for(settings.leadcall_trunk_number)
        except Exception as exc:                       # noqa: BLE001 — ключ, шлюз, сеть
            self._gateway_failed_at = now
            await self._gateway_failed(call, exc)
            return
        self._gateway_failures = 0
        self._gateway_failed_at = None
        if not await self.store.start_dialing(call.id, now):
            log.warning("Автообзвон: звонок №%s на %s не начат — кампания снята или строка "
                        "уже не в очереди", call.id, mask(call.phone10))
            return
        try:
            informer_id = await self.informer.create(
                name=informer_name(call.id), phone11="7" + call.phone10,
                audio_path=audio_path, gateway=gateway)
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

    async def _next_to_call(self) -> Optional[LeadcallCall]:
        """Следующая строка очереди, которую пропускает проверка перед звонком.

        Причина не звонить — строка `skipped` с причиной, и сразу берётся следующая.
        Пробные строки идут мимо проверки (Р-29). После `PRECALL_SKIPS_PER_TICK` пропусков
        за проход — None: окно 17:58 и автозвонок проверены до цикла, а каждая проверка —
        запрос к базе бота; остальное — следующим проходом (промежуток между звонками
        пропуск не тратит). База бота не прочиталась — None, номер остаётся `planned`;
        третий такой проход подряд — пауза робота.
        """
        skipped = 0
        while True:
            call = await self.store.next_planned()
            if call is None or call.probe:
                return call
            try:
                reason = await precall_reason(self.bot_pool, call.phone10, call.queued_at)
            except Exception as exc:                   # noqa: BLE001 — база бота, сеть
                self._precall_failures += 1
                log.error("Автообзвон: проверка перед звонком не прочитала базу бота, "
                          "сбой %s подряд\n%s", self._precall_failures, _trace(exc))
                if self._precall_failures >= STOP_AFTER_FAILURES:
                    await self._pause(precall_error_reason(f"{type(exc).__name__}: {exc}"),
                                      call.id)
                return None
            self._precall_failures = 0
            if reason is None and await self.store.has_booking(
                    call.phone10, self.now().astimezone(MOSCOW_TZ).date()):
                reason = "booked"
            if reason is None:
                return call
            await self.store.skip_call(call.id, reason)
            log.info("Автообзвон: номер %s пропущен перед звонком — %s", mask(call.phone10),
                     reason)
            skipped += 1
            if skipped >= PRECALL_SKIPS_PER_TICK:
                return None

"""Заказ дня автообзвона и цикл автообзвона (ТЗ 2026-12-12, задача 1).

Заказ дня — строка `new` в `adminbot.leadcall_days`; её вставляет агент на
сервере по слову владельца: сколько и каких лидов и метку кампании. Разбор
превращает её в строки звонков (`planned`), а в репетиции — в одно сообщение
владельцу без строк (`rehearsed`). Заказ разбирается одной транзакцией: любой
сбой — `failed` с текстом в `last_error`, без строк звонков и с одним сообщением
владельцу (Р-26 (2)); сбой одного заказа не мешает разбирать следующие.

Порция кампании (ТЗ 2026-12-14, задача 2): сначала предохранитель кампании
(`validate_campaign`) — причина отказа уходит в `last_error` и владельцу. В порции
`phones` дубль ставится один раз, а номер, которому уже звонили, пропускается
(у пробной кампании — не пропускается); сколько пропущено — `skipped_count`.

`LeadcallLoop` — единственный цикл автообзвона: раз в 30 секунд по очереди
зовёт свои шаги. Шаги вешаются в `main._build_leadcall` по строке на шаг.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import traceback
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Optional, Sequence

from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.select import (
    KIND_PHONES, SOURCE_MANUAL, Candidate, pick)
from adminbot.leadcall.store import LeadcallCampaign, LeadcallDay, load_candidates
from adminbot.phone import for_owner, mask, mask_in_text

log = logging.getLogger("adminbot.leadcall")

# Виды сообщений владельцу (см. tg/outbox.py): отчёт репетиции заказа дня и
# заказ дня, который не разобрался (Р-26 (2)).
MAIL_LEADCALL_REHEARSAL = "leadcall_rehearsal"
MAIL_LEADCALL_DAY_FAILED = "leadcall_day_failed"

POLL_INTERVAL_SEC = 30
_REHEARSAL_SHOWN = 5
_PHONE10 = re.compile(r"[0-9]{10}")

# Предохранитель кампании (Р-29). Предел бонусов меняется только словом владельца.
MAX_BONUS = 1000
MAX_EXPIRY_DAYS = 92                  # «3 месяца» от сегодняшней даты МСК
# Конец окна звонков (МСК) — `engine.CALL_LAST_START`: отсюда не импортируется, движок сам
# импортирует этот модуль. Срок бонусов — позже этого часа в последний день «звоним до».
CALL_WINDOW_END = time(17, 58)


def _ddmmyyyy(day: date) -> str:
    return day.strftime("%d.%m.%Y")


def _plain_file_name(name: str) -> bool:
    """Простое имя файла в папке записей: без каталогов, не `..`, не скрытое."""
    return (bool(name) and "/" not in name and "\\" not in name
            and not name.startswith(".") and Path(name).name == name)


def validate_campaign(campaign: LeadcallCampaign, *, kind: str,
                      phones: Optional[Sequence[str]], now: datetime, audio_dir: Path,
                      probe_phone: str) -> Optional[str]:
    """Можно ли ставить порцию этой кампании в очередь: None или причина отказа.

    Проверки по порядку: снята; бонусы; срок бонусов; «звоним до»; файл записи;
    проба — только заказ `phones` на номер владельца. Даты — по МСК.
    """
    today = now.astimezone(MOSCOW_TZ).date()
    expires = campaign.bonus_expires_at.astimezone(MOSCOW_TZ).date()
    if campaign.status != "active":
        return "кампания снята"
    if campaign.bonus > MAX_BONUS:
        return f"бонусов {campaign.bonus} — больше предела {MAX_BONUS}"
    if campaign.bonus < 1:
        return f"бонусов {campaign.bonus} — меньше 1"
    if campaign.bonus_expires_at <= now:
        return f"срок бонусов {_ddmmyyyy(expires)} уже прошёл"
    if expires > today + timedelta(days=MAX_EXPIRY_DAYS):
        return f"срок бонусов {_ddmmyyyy(expires)} дальше чем через 3 месяца"
    if campaign.call_until < today:
        return f"дата «звоним до» {_ddmmyyyy(campaign.call_until)} уже прошла"
    last_call = datetime.combine(campaign.call_until, CALL_WINDOW_END, tzinfo=MOSCOW_TZ)
    if campaign.bonus_expires_at <= last_call:
        return (f"«звоним до» {_ddmmyyyy(campaign.call_until)} позже срока бонусов "
                f"{_ddmmyyyy(expires)}")
    if not _plain_file_name(campaign.audio) or not (audio_dir / campaign.audio).is_file():
        return f"нет файла записи {campaign.audio}"
    if campaign.probe:
        if not probe_phone:
            return "не задан номер владельца для пробы (LEADCALL_PROBE_PHONE)"
        if kind != KIND_PHONES or set(phones or ()) != {probe_phone}:
            return "в пробной кампании номер не владельца"
    return None


def rehearsal_text(day: LeadcallDay, plan: list[Candidate], fresh_phones: set[str]) -> str:
    """Что робот обзвонил бы по заказу. Телефоны — целиком: письмо только владельцу."""
    fresh = sum(1 for c in plan if c.phone10 in fresh_phones)
    first = ", ".join(for_owner(c.phone10) for c in plan[:_REHEARSAL_SHOWN])
    return (f"🧪 Репетиция автообзвона «{day.campaign.name}»: в списке {len(plan)} номеров "
            f"({fresh} свежих, {len(plan) - fresh} старых). Первые 5: {first}.")


def day_failed_text(day: LeadcallDay, error: str) -> str:
    """Порция не запущена (Р-26 (2)): причина — тот же текст, что в `last_error`."""
    return (f"⚠️ Автообзвон «{day.campaign.name}»: заказ №{day.id} не запущен. "
            f"Причина: {error}.")


def _manual_plan(day: LeadcallDay, excluded: set[str]) -> tuple[list[Candidate], int]:
    """Заказ `phones`: номера из списка в его порядке, без отбора.

    Дубль внутри порции ставится один раз, номер из `excluded` — пропуск.
    Возвращает план и сколько номеров порции пропущено.
    """
    phones = day.phones or ()
    if not phones:
        raise ValueError("в заказе phones нет номеров")
    bad = [phone for phone in phones if not _PHONE10.fullmatch(phone or "")]
    if bad:
        raise ValueError("в заказе phones номера не из 10 цифр: "
                         + ", ".join(mask(phone) for phone in bad))
    plan: list[Candidate] = []
    seen: set[str] = set()
    for phone in phones:
        if phone in seen or phone in excluded:
            continue
        seen.add(phone)
        plan.append(Candidate(phone10=phone, source=SOURCE_MANUAL, lead_id=None,
                              client_id=None, name=None, created_at=day.created_at,
                              fresh=False))
    return plan, len(phones) - len(plan)


async def process_new_days(store: Any, bot_pool: Any, mail: Any, settings: Any,
                           rng: random.Random, *, now: Optional[datetime] = None) -> int:
    """Разобрать новые порции. Возвращает, сколько разобрано (с неудачными).

    Сначала предохранитель кампании, и в репетиции тоже: причина — порция `failed`
    и одно сообщение владельцу. `now` — момент для проверки сроков, по умолчанию сейчас.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    days = await store.new_days()
    candidates: Optional[list[Candidate]] = None
    handled = 0
    for day in days:
        error: Optional[str] = None
        try:
            error = validate_campaign(day.campaign, kind=day.kind, phones=day.phones, now=now,
                                      audio_dir=Path(settings.leadcall_audio_dir),
                                      probe_phone=settings.leadcall_probe_phone)
            if error is not None:
                log.warning("Автообзвон: заказ дня №%s не запущен: %s", day.id, error)
            else:
                if candidates is None and (settings.leadcall_dry_run
                                           or day.kind != KIND_PHONES):
                    candidates = await load_candidates(bot_pool)
                skipped = 0
                if day.kind == KIND_PHONES:
                    excluded = set() if day.campaign.probe else await store.called_phones()
                    plan, skipped = _manual_plan(day, excluded)
                else:
                    plan = pick(candidates, excluded=await store.called_phones(),
                                kind=day.kind, count=day.count, rng=rng)
                if settings.leadcall_dry_run:
                    fresh_phones = {c.phone10 for c in candidates if c.fresh}
                    await store.mark_rehearsed(day.id, len(plan))
                    await mail.send(rehearsal_text(day, plan, fresh_phones),
                                    kind=MAIL_LEADCALL_REHEARSAL, ref=day.id)
                    log.info("Автообзвон: репетиция заказа дня №%s — %s номеров",
                             day.id, len(plan))
                else:
                    await store.plan_day(day.id, plan, skipped_count=skipped,
                                         probe=day.campaign.probe)
                    log.info("Автообзвон: заказ дня №%s разобран — %s номеров, пропущено %s",
                             day.id, len(plan), skipped)
        except Exception as exc:                       # noqa: BLE001 — любой сбой разбора
            log.error("Автообзвон: заказ дня №%s не разобран\n%s", day.id,
                      mask_in_text("".join(traceback.format_exception(exc))))
            error = mask_in_text(f"{type(exc).__name__}: {exc}")
        if error is not None:
            await store.fail_day(day.id, error)
            await mail.send(day_failed_text(day, error), kind=MAIL_LEADCALL_DAY_FAILED,
                            ref=day.id)
        handled += 1
    return handled


class LeadcallLoop:
    """Цикл автообзвона: раз в `poll_interval_sec` по очереди зовёт свои шаги.

    Сбой шага — в лог; остальные шаги этого прохода и следующие проходы идут
    дальше.
    """

    def __init__(self, ticks: Iterable[Callable[[], Awaitable[Any]]], *,
                 poll_interval_sec: int = POLL_INTERVAL_SEC,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.ticks = list(ticks)
        self.poll_interval_sec = poll_interval_sec
        self.sleep = sleep

    async def run_once(self) -> None:
        for tick in self.ticks:
            try:
                await tick()
            except Exception as exc:                   # noqa: BLE001
                log.error("Автообзвон: шаг %s не удался\n%s",
                          getattr(tick, "__qualname__", tick),
                          mask_in_text("".join(traceback.format_exception(exc))))

    async def run_forever(self, stop: Optional[asyncio.Event] = None) -> None:
        while stop is None or not stop.is_set():
            await self.run_once()
            await self.sleep(self.poll_interval_sec)

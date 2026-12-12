"""Итог дня автообзвона владельцу в 20:05 МСК (ТЗ 2026-12-12, задача 6).

`LeadcallReport.tick` — шаг того же 30-секундного цикла автообзвона
(`days.LeadcallLoop`), после шагов звонков и amoCRM. С 20:05 МСК, если за этот
день по МСК был хоть один заказ дня, — одно сообщение владельцу. Отметка
в `adminbot.leadcall_reports` держит «один раз» и после перезапуска. Служба
поднялась позже 20:05 — итог уходит сразу; за прошлые дни итог не досылается.

День — заказы дня (`leadcall_days`), созданные в эту дату по МСК, и их строки
звонков. Бонусы — строки `public.leadcall_applied` рабочего бота с
`action='bonus'` по звонкам дня; чтение через `bot_pool`, как всё в схеме `public`.

Отметка ставится после `mail.send`, даже если Telegram сейчас не принял: такое
сообщение почта досылает сама (`tg/outbox.py`), а второй итог стал бы вторым
долгом. Упали между отправкой и отметкой — итог придёт дважды: «два раза об
одном» лучше, чем «ни разу» (правило почты).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

from adminbot.amo.fields import MOSCOW_TZ

log = logging.getLogger("adminbot.leadcall")

REPORT_AT = time(20, 5)               # МСК: итог дня
MAIL_LEADCALL_DAY_REPORT = "leadcall_day_report"


@dataclass(frozen=True)
class DayStats:
    """Числа итога дня — по полю на строку текста."""

    dialed: int          # Набрали: робот начал звонок, и АТС его создала (без `failed`)
    answered: int        # Ответила линия: pressed_1 + pressed_2 + answered
    pressed_1: int       # Нажали 1
    bonuses: int         # бонусы начислены: public.leadcall_applied, action='bonus'
    pressed_2: int       # Нажали 2
    no_answer: int       # Линия не ответила
    unknown: int         # Итог неизвестен
    not_created: int     # АТС не создала звонок: строки `failed` (Р-24 (3))
    not_reached: int     # Не успели до 18:00: `not_reached` неостановленных заказов
    stopped: int         # Обзвон остановлен: `not_reached` заказов `stopped` (Р-26 (1))
    deals_queued: int    # Сделок ждут утра: deal_status='queued'


_STATS_SQL = """
SELECT count(*) FILTER (WHERE c.started_at IS NOT NULL AND c.status <> 'failed') AS dialed,
       count(*) FILTER (WHERE c.outcome IN ('pressed_1', 'pressed_2', 'answered')) AS answered,
       count(*) FILTER (WHERE c.outcome = 'pressed_1') AS pressed_1,
       count(*) FILTER (WHERE c.outcome = 'pressed_2') AS pressed_2,
       count(*) FILTER (WHERE c.outcome = 'no_answer') AS no_answer,
       count(*) FILTER (WHERE c.outcome = 'unknown') AS unknown,
       count(*) FILTER (WHERE c.status = 'failed') AS not_created,
       count(*) FILTER (WHERE c.status = 'not_reached' AND d.status <> 'stopped') AS not_reached,
       count(*) FILTER (WHERE c.status = 'not_reached' AND d.status = 'stopped') AS stopped,
       count(*) FILTER (WHERE c.deal_status = 'queued') AS deals_queued,
       coalesce(array_agg(c.id), '{}'::bigint[]) AS call_ids
FROM adminbot.leadcall_calls c
JOIN adminbot.leadcall_days d ON d.id = c.day_id
WHERE d.created_at >= $1 AND d.created_at < $2
"""


def _bounds(day: date) -> tuple[datetime, datetime]:
    """Начало дня по МСК и начало следующего."""
    return (datetime.combine(day, time(0), tzinfo=MOSCOW_TZ),
            datetime.combine(day + timedelta(days=1), time(0), tzinfo=MOSCOW_TZ))


async def day_labels(own_pool: Any, day: date) -> list[str]:
    """Разные метки заказов дня, в порядке заказов. Пусто — заказов в этот день не было."""
    start, end = _bounds(day)
    async with own_pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT label FROM adminbot.leadcall_days "
            "WHERE created_at >= $1 AND created_at < $2 ORDER BY id", start, end)
    return list(dict.fromkeys(row["label"] for row in rows))


async def day_stats(own_pool: Any, bot_pool: Any, day: date) -> DayStats:
    """Числа итога за день по МСК: свои строки звонков и бонусы рабочего бота."""
    start, end = _bounds(day)
    async with own_pool.acquire() as conn:
        row = await conn.fetchrow(_STATS_SQL, start, end)
    bonuses = 0
    if row["call_ids"]:
        async with bot_pool.acquire() as conn:
            bonuses = await conn.fetchval(
                "SELECT count(*) FROM public.leadcall_applied "
                "WHERE action = 'bonus' AND call_id = ANY($1::bigint[])", list(row["call_ids"]))
    return DayStats(dialed=row["dialed"], answered=row["answered"],
                    pressed_1=row["pressed_1"], bonuses=bonuses, pressed_2=row["pressed_2"],
                    no_answer=row["no_answer"], unknown=row["unknown"],
                    not_created=row["not_created"], not_reached=row["not_reached"],
                    stopped=row["stopped"], deals_queued=row["deals_queued"])


def day_text(day: date, labels: list[str], s: DayStats) -> str:
    """Итог дня владельцу. Строки с нулём остаются."""
    return "\n".join((
        f"📞 Автообзвон за {day:%d.%m} — «{', '.join(labels)}»",
        f"Набрали: {s.dialed}",
        f"Ответила линия: {s.answered}",
        f"Нажали 1: {s.pressed_1} (бонусы начислены: {s.bonuses})",
        f"Нажали 2: {s.pressed_2}",
        f"Линия не ответила: {s.no_answer}",
        f"Итог неизвестен: {s.unknown}",
        f"АТС не создала звонок: {s.not_created}",
        f"Не успели до 18:00: {s.not_reached}",
        f"Обзвон остановлен, номера вернулись в список: {s.stopped}",
        f"Сделок ждут утра: {s.deals_queued}",
    ))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LeadcallReport:
    """Итог дня: с 20:05 МСК, один раз за день, только если в этот день был заказ."""

    def __init__(self, own_pool: Any, bot_pool: Any, mail: Any, *,
                 now: Callable[[], datetime] = _utc_now) -> None:
        self.own_pool = own_pool
        self.bot_pool = bot_pool
        self.mail = mail
        self.now = now

    async def tick(self) -> None:
        now = self.now()
        msk = now.astimezone(MOSCOW_TZ)
        if msk.time() < REPORT_AT:
            return
        day = msk.date()
        async with self.own_pool.acquire() as conn:
            if await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM adminbot.leadcall_reports WHERE day = $1)",
                    day):
                return
        labels = await day_labels(self.own_pool, day)
        if not labels:
            return
        stats = await day_stats(self.own_pool, self.bot_pool, day)
        await self.mail.send(day_text(day, labels, stats), kind=MAIL_LEADCALL_DAY_REPORT,
                             ref=day.isoformat())
        async with self.own_pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO adminbot.leadcall_reports (day, sent_at) VALUES ($1, $2) "
                "ON CONFLICT (day) DO NOTHING", day, now)
        log.info("Автообзвон: итог дня %s отправлен владельцу", day.isoformat())

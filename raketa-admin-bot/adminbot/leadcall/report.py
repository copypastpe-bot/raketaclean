"""Итог дня автообзвона владельцу в 20:05 МСК — блоком на каждую кампанию.

ТЗ 2026-12-12, задача 6; ТЗ 2026-12-14 «таблица обзвона», задача 5 (Р-29).

`LeadcallReport.tick` — шаг того же 30-секундного цикла автообзвона
(`days.LeadcallLoop`), после шагов звонков и amoCRM. С 20:05 МСК, если в этот день
по МСК робот работал — начал хоть один звонок (`started_at`) или строка стала
`skipped`/`removed`/`expired` (`updated_at`), — одно сообщение владельцу. Праздник
или пауза весь день — итога нет. Отметка в `adminbot.leadcall_reports` держит
«один раз» и после перезапуска. Служба поднялась позже 20:05 — итог уходит сразу;
за прошлые дни итог не досылается.

Блок — кампания, у которой за день есть такая строка, по порядку `id` кампании.
Звонки — по `started_at` за день; пропущенные, снятые и закончившиеся — по
`updated_at` за день; «Сделок ждут утра» — строки кампании с `deal_status='queued'`
за всё время. Бонусы — строки `public.leadcall_applied` рабочего бота с
`action='bonus'` по звонкам блока за день; чтение через `bot_pool`, как всё в схеме
`public`. «В очереди» — `planned` не снятых кампаний (как
`PgLeadcallStore.waiting_count`) с разбивкой по кампаниям: в скобках только кампании
с ненулём, при нуле — `В очереди: 0` (ответ владельца 14.12);
активная пауза робота — последней строкой.

Отметка ставится после `mail.send`, даже если Telegram сейчас не принял: такое
сообщение почта досылает сама (`tg/outbox.py`), а второй итог стал бы вторым
долгом. Упали между отправкой и отметкой — итог придёт дважды: «два раза об
одном» лучше, чем «ни разу» (правило почты).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Optional

from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.store import PgLeadcallStore

log = logging.getLogger("adminbot.leadcall")

REPORT_AT = time(20, 5)               # МСК: итог дня
MAIL_LEADCALL_DAY_REPORT = "leadcall_day_report"

@dataclass(frozen=True)
class CampaignStats:
    """Блок итога: кампания и её числа за день — по полю на строку текста."""

    name: str            # название кампании
    dialed: int          # Набрали: робот начал звонок, и АТС его создала (без `failed`)
    answered: int        # Ответила линия: pressed_1 + pressed_2 + answered
    pressed_1: int       # Нажали 1
    bonuses: int         # бонусы начислены: public.leadcall_applied, action='bonus'
    pressed_2: int       # Нажали 2
    no_answer: int       # Линия не ответила
    unknown: int         # Итог неизвестен
    not_created: int     # АТС не создала звонок: строки `failed` (Р-24 (3))
    skipped: int         # Пропущено перед звонком: `skipped`
    removed: int         # Снято по слову владельца: `removed`
    expired: int         # Кампания закончилась, не дождались: `expired`
    deals_queued: int    # Сделок ждут утра: deal_status='queued', за всё время

# $1, $2 — начало дня по МСК и начало следующего.
_STARTED = "c.started_at >= $1 AND c.started_at < $2"
_CHANGED = "c.updated_at >= $1 AND c.updated_at < $2"

_STATS_SQL = f"""
SELECT k.name,
       count(*) FILTER (WHERE {_STARTED} AND c.status <> 'failed') AS dialed,
       count(*) FILTER (WHERE {_STARTED}
                          AND c.outcome IN ('pressed_1', 'pressed_2', 'answered')) AS answered,
       count(*) FILTER (WHERE {_STARTED} AND c.outcome = 'pressed_1') AS pressed_1,
       count(*) FILTER (WHERE {_STARTED} AND c.outcome = 'pressed_2') AS pressed_2,
       count(*) FILTER (WHERE {_STARTED} AND c.outcome = 'no_answer') AS no_answer,
       count(*) FILTER (WHERE {_STARTED} AND c.outcome = 'unknown') AS unknown,
       count(*) FILTER (WHERE {_STARTED} AND c.status = 'failed') AS not_created,
       count(*) FILTER (WHERE {_CHANGED} AND c.status = 'skipped') AS skipped,
       count(*) FILTER (WHERE {_CHANGED} AND c.status = 'removed') AS removed,
       count(*) FILTER (WHERE {_CHANGED} AND c.status = 'expired') AS expired,
       count(*) FILTER (WHERE c.deal_status = 'queued') AS deals_queued,
       coalesce(array_agg(c.id) FILTER (WHERE {_STARTED}), '{{}}'::bigint[]) AS call_ids
FROM adminbot.leadcall_campaigns k
JOIN adminbot.leadcall_days d ON d.campaign_id = k.id
JOIN adminbot.leadcall_calls c ON c.day_id = d.id
GROUP BY k.id, k.name
HAVING count(*) FILTER (WHERE {_STARTED} OR ({_CHANGED}
                        AND c.status IN ('skipped', 'removed', 'expired'))) > 0
ORDER BY k.id
"""

_WAITING_SQL = """
SELECT k.name, count(*) AS waiting
FROM adminbot.leadcall_calls c
JOIN adminbot.leadcall_days d ON d.id = c.day_id
JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id
WHERE c.status = 'planned' AND k.status = 'active'
GROUP BY k.id, k.name
ORDER BY k.id
"""

def _bounds(day: date) -> tuple[datetime, datetime]:
    """Начало дня по МСК и начало следующего."""
    return (datetime.combine(day, time(0), tzinfo=MOSCOW_TZ),
            datetime.combine(day + timedelta(days=1), time(0), tzinfo=MOSCOW_TZ))

async def day_blocks(own_pool: Any, bot_pool: Any, day: date) -> list[CampaignStats]:
    """Блоки итога за день по МСК, по порядку `id` кампании. Пусто — робот в этот день не работал."""
    start, end = _bounds(day)
    async with own_pool.acquire() as conn:
        rows = await conn.fetch(_STATS_SQL, start, end)
    call_ids = [call_id for row in rows for call_id in row["call_ids"]]
    with_bonus: set[int] = set()
    if call_ids:
        async with bot_pool.acquire() as conn:
            with_bonus = {row["call_id"] for row in await conn.fetch(
                "SELECT call_id FROM public.leadcall_applied "
                "WHERE action = 'bonus' AND call_id = ANY($1::bigint[])", call_ids)}
    return [CampaignStats(name=row["name"], dialed=row["dialed"], answered=row["answered"],
                          pressed_1=row["pressed_1"],
                          bonuses=sum(1 for call_id in row["call_ids"] if call_id in with_bonus),
                          pressed_2=row["pressed_2"], no_answer=row["no_answer"],
                          unknown=row["unknown"], not_created=row["not_created"],
                          skipped=row["skipped"], removed=row["removed"],
                          expired=row["expired"], deals_queued=row["deals_queued"])
            for row in rows]

async def waiting_by_campaign(own_pool: Any) -> list[tuple[str, int]]:
    """Кто ждёт звонка: (кампания, сколько `planned`) не снятых кампаний, только ненулевые."""
    async with own_pool.acquire() as conn:
        rows = await conn.fetch(_WAITING_SQL)
    return [(row["name"], row["waiting"]) for row in rows]

def day_text(day: date, blocks: list[CampaignStats], waiting: list[tuple[str, int]],
             paused_at: Optional[datetime]) -> str:
    """Итог дня владельцу. Строки с нулём остаются; пауза — последней строкой."""
    lines = [f"📞 Автообзвон за {day:%d.%m}"]
    for s in blocks:
        lines += [
            f"«{s.name}»",
            f"Набрали: {s.dialed}",
            f"Ответила линия: {s.answered}",
            f"Нажали 1: {s.pressed_1} (бонусы начислены: {s.bonuses})",
            f"Нажали 2: {s.pressed_2}",
            f"Линия не ответила: {s.no_answer}",
            f"Итог неизвестен: {s.unknown}",
            f"АТС не создала звонок: {s.not_created}",
            f"Пропущено перед звонком: {s.skipped}",
            f"Снято по слову владельца: {s.removed}",
            f"Кампания закончилась, не дождались: {s.expired}",
            f"Сделок ждут утра: {s.deals_queued}",
        ]
    total = sum(n for _, n in waiting)
    tail = f"В очереди: {total}"
    if waiting:
        tail += " (" + ", ".join(f"{name} — {n}" for name, n in waiting) + ")"
    lines.append(tail)
    if paused_at is not None:
        lines.append(f"Автообзвон на паузе с {paused_at.astimezone(MOSCOW_TZ):%d.%m %H:%M}, "
                     f"ждут: {total}")
    return "\n".join(lines)

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)

class LeadcallReport:
    """Итог дня: с 20:05 МСК, один раз за день, только если робот в этот день работал."""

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
        blocks = await day_blocks(self.own_pool, self.bot_pool, day)
        if not blocks:
            return
        waiting = await waiting_by_campaign(self.own_pool)
        paused_at = await PgLeadcallStore(self.own_pool).active_pause()
        await self.mail.send(day_text(day, blocks, waiting, paused_at),
                             kind=MAIL_LEADCALL_DAY_REPORT, ref=day.isoformat())
        async with self.own_pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO adminbot.leadcall_reports (day, sent_at) VALUES ($1, $2) "
                "ON CONFLICT (day) DO NOTHING", day, now)
        log.info("Автообзвон: итог дня %s отправлен владельцу", day.isoformat())

"""Итог дня автообзвона владельцу в 20:05 МСК — блоком на каждую кампанию.

ТЗ 2026-12-12, задача 6; ТЗ 2026-12-14 «таблица обзвона», задача 5. Нужен Postgres:
DSN в переменной TEST_DB_DSN, без него тесты пропускаются (как test_leadcall_store.py).
`public.leadcall_applied` рабочего бота — свой урезанный набросок (только нужные
колонки), как test_leadcall_store.py заводит свои `public.leads` и прочие. Часы
управляемые: «сейчас» задаёт тест; моменты строк (`started_at`, `updated_at`) тест
пишет сам, `now()` базы в счёт не идёт. Телефоны выдуманные (`999NNNNNNN`).
"""

import itertools
import os
from datetime import date, datetime
from pathlib import Path

import pytest

from adminbot import db
from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.report import MAIL_LEADCALL_DAY_REPORT, LeadcallReport

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

L1 = "Автообзвон — 1 — лиды"
L2 = "Автообзвон — 2 — клиенты"
L3 = "Автообзвон — 3 — старые"
DAY = date(2026, 12, 14)

def msk(hour, minute=0, second=0, *, day=14):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=MOSCOW_TZ)

AT = msk(11)                      # звонок начат сегодня
LONG_AGO = msk(9, day=1)          # момент, который ни в какой проверяемый день не попадает

@pytest.fixture
async def pool():
    pool = await db.create_pool(TEST_DB_DSN, min_size=1, max_size=2)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA IF EXISTS adminbot CASCADE")
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
        await conn.execute("DROP TABLE IF EXISTS public.leadcall_applied")
        await conn.execute(
            """
            CREATE TABLE public.leadcall_applied (
                call_id  bigint PRIMARY KEY,
                action   text NOT NULL
            )
            """
        )
    try:
        yield pool
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DROP TABLE IF EXISTS public.leadcall_applied")
        await pool.close()

_numbers = itertools.count(1)

def _phone():
    return f"999{next(_numbers):07d}"

async def _campaign(pool, name, *, status="active"):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_campaigns "
            "(name, audio, bonus, bonus_expires_at, call_until, status) "
            "VALUES ($1, 'raketa-1000_v3.wav', 1000, '2027-01-15 23:59:59+03', '2026-12-31', $2) "
            "RETURNING id", name, status)

async def _day(pool, campaign_id, created_at=None):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days "
            "(campaign_id, created_at, kind, count, status) "
            "VALUES ($1, $2, 'fresh', 100, 'planned') RETURNING id",
            campaign_id, created_at or msk(9))

async def _calls(pool, day_id, n, *, status="done", outcome=None, started_at=AT,
                 updated_at=None, deal_status=None):
    """`n` строк звонков. `updated_at` не задан — момент начала звонка или давнее прошлое."""
    ids = []
    async with pool.acquire() as conn:
        for _ in range(n):
            ids.append(await conn.fetchval(
                "INSERT INTO adminbot.leadcall_calls "
                "(day_id, phone10, status, outcome, started_at, deal_status, updated_at) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id",
                day_id, _phone(), status, outcome, started_at, deal_status,
                updated_at or started_at or LONG_AGO))
    return ids

async def _waiting(pool, day_id, n):
    """`n` строк `planned` — ждут звонка."""
    return await _calls(pool, day_id, n, status="planned", started_at=None)

async def _applied(pool, call_id, action):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.leadcall_applied (call_id, action) VALUES ($1, $2)",
            call_id, action)

async def _pause(pool, paused_at, resumed_at=None):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO adminbot.leadcall_pauses (paused_at, reason, resumed_at) "
            "VALUES ($1, 'проба', $2)", paused_at, resumed_at)

async def _reports(pool):
    async with pool.acquire() as conn:
        return [row["day"] for row in await conn.fetch(
            "SELECT day FROM adminbot.leadcall_reports ORDER BY day")]

class Clock:
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at

class FakeMail:
    def __init__(self):
        self.sent = []

    async def send(self, text, *, kind, ref=None, reply_markup=None):
        self.sent.append((text, kind, ref))
        return 1

async def _report_at(pool, at):
    mail = FakeMail()
    await LeadcallReport(pool, pool, mail, now=Clock(at)).tick()
    return mail

async def test_report_two_campaigns(pool):
    k1 = await _campaign(pool, L1)
    k2 = await _campaign(pool, L2)
    k3 = await _campaign(pool, L3)
    d2 = await _day(pool, k2, msk(8))                  # порция второй кампании — раньше
    d1 = await _day(pool, k1, msk(9))
    d3 = await _day(pool, k3, msk(9))

    # Вторая кампания: звонки по `started_at` — с полуночи МСК, вчерашний не в счёт.
    await _calls(pool, d2, 1, outcome="answered")
    await _calls(pool, d2, 1, outcome="no_answer")
    await _calls(pool, d2, 1, outcome="no_answer", started_at=msk(0, 30))
    await _calls(pool, d2, 1, outcome="no_answer", started_at=msk(23, 59, day=13))
    await _waiting(pool, d2, 4)

    # Первая кампания. Вчерашний «1»: сделка ещё ждёт (в счёт), бонус — не за сегодня.
    [old] = await _calls(pool, d1, 1, outcome="pressed_1", deal_status="queued",
                         started_at=msk(23, 30, day=13))
    await _applied(pool, old, "bonus")
    p1 = await _calls(pool, d1, 2, outcome="pressed_1", deal_status="queued")
    p1 += await _calls(pool, d1, 1, outcome="pressed_1", deal_status="created")
    await _applied(pool, p1[0], "bonus")
    await _applied(pool, p1[2], "bonus")
    [p2] = await _calls(pool, d1, 1, outcome="pressed_2")
    await _applied(pool, p2, "stop")
    await _calls(pool, d1, 1, outcome="answered")
    await _calls(pool, d1, 2, outcome="no_answer")
    await _calls(pool, d1, 1, outcome="unknown")
    await _calls(pool, d1, 1, status="failed")                  # АТС не создала звонок
    await _calls(pool, d1, 2, status="skipped", started_at=None, updated_at=msk(12))
    await _calls(pool, d1, 1, status="skipped", started_at=None, updated_at=msk(12, day=13))
    await _calls(pool, d1, 1, status="expired", started_at=None, updated_at=msk(0, 1))
    # Старая декабрьская строка: до таблицы обзвона гасла в 18:00 как `not_reached`.
    # Звонка не было, смена статуса — сегодня: ни в один счётчик и в очередь не входит.
    await _calls(pool, d1, 1, status="not_reached", started_at=None, updated_at=msk(18))
    await _waiting(pool, d1, 2)

    # Третья кампания сегодня не звонила: блока нет, но номера в очереди.
    await _waiting(pool, d3, 1)

    mail = await _report_at(pool, msk(20, 5))

    assert len(mail.sent) == 1
    text, kind, ref = mail.sent[0]
    assert (kind, ref) == (MAIL_LEADCALL_DAY_REPORT, "2026-12-14")
    assert text == (
        "📞 Автообзвон за 14.12\n"
        "«Автообзвон — 1 — лиды»\n"
        "Набрали: 8\n"
        "Ответила линия: 5\n"
        "Нажали 1: 3 (бонусы начислены: 2)\n"
        "Нажали 2: 1\n"
        "Линия не ответила: 2\n"
        "Итог неизвестен: 1\n"
        "АТС не создала звонок: 1\n"
        "Пропущено перед звонком: 2\n"
        "Снято по слову владельца: 0\n"
        "Кампания закончилась, не дождались: 1\n"
        "Сделок ждут утра: 3\n"
        "«Автообзвон — 2 — клиенты»\n"
        "Набрали: 3\n"
        "Ответила линия: 1\n"
        "Нажали 1: 0 (бонусы начислены: 0)\n"
        "Нажали 2: 0\n"
        "Линия не ответила: 2\n"
        "Итог неизвестен: 0\n"
        "АТС не создала звонок: 0\n"
        "Пропущено перед звонком: 0\n"
        "Снято по слову владельца: 0\n"
        "Кампания закончилась, не дождались: 0\n"
        "Сделок ждут утра: 0\n"
        "В очереди: 7 (Автообзвон — 1 — лиды — 2, Автообзвон — 2 — клиенты — 4, "
        "Автообзвон — 3 — старые — 1)"
    )
    assert await _reports(pool) == [DAY]

async def test_report_on_removed_only(pool):
    """Звонков за день нет, но строки сняты по слову владельца — итог уходит."""
    stopped = await _campaign(pool, "Снятая кампания", status="stopped")
    day_id = await _day(pool, stopped, msk(9, day=12))
    await _calls(pool, day_id, 1, outcome="no_answer", started_at=msk(11, day=12))
    await _calls(pool, day_id, 2, status="removed", started_at=None, updated_at=msk(10, 1))
    await _waiting(pool, day_id, 1)                    # снятая кампания не в очереди

    mail = await _report_at(pool, msk(20, 5))

    assert [text for text, _, _ in mail.sent] == [
        "📞 Автообзвон за 14.12\n"
        "«Снятая кампания»\n"
        "Набрали: 0\n"
        "Ответила линия: 0\n"
        "Нажали 1: 0 (бонусы начислены: 0)\n"
        "Нажали 2: 0\n"
        "Линия не ответила: 0\n"
        "Итог неизвестен: 0\n"
        "АТС не создала звонок: 0\n"
        "Пропущено перед звонком: 0\n"
        "Снято по слову владельца: 2\n"
        "Кампания закончилась, не дождались: 0\n"
        "Сделок ждут утра: 0\n"
        "В очереди: 0"
    ]

async def test_report_skips_quiet_day(pool):
    """Праздник или пауза весь день: звонков и смен статуса за день нет — итога нет."""
    k1 = await _campaign(pool, L1)
    yesterday = await _day(pool, k1, msk(9, day=13))
    await _calls(pool, yesterday, 2, outcome="no_answer", started_at=msk(15, day=13))
    await _calls(pool, yesterday, 1, status="skipped", started_at=None,
                 updated_at=msk(16, day=13))
    await _calls(pool, yesterday, 1, status="removed", started_at=None,
                 updated_at=msk(23, 59, day=13))
    await _calls(pool, yesterday, 1, status="expired", started_at=None,
                 updated_at=msk(0, 0, day=13))
    # История АТС пришла после полуночи: строка сменилась сегодня, но звонок — вчерашний.
    await _calls(pool, yesterday, 1, outcome="answered", started_at=msk(17, 57, day=13),
                 updated_at=msk(0, 10))
    today = await _day(pool, k1, msk(9))
    await _calls(pool, today, 3, status="planned", started_at=None, updated_at=msk(9))
    await _pause(pool, msk(9, 30))

    mail = FakeMail()
    for at in (msk(20, 5), msk(23, 59)):
        await LeadcallReport(pool, pool, mail, now=Clock(at)).tick()

    assert mail.sent == []
    assert await _reports(pool) == []

async def test_report_shows_pause(pool):
    k1 = await _campaign(pool, L1)
    day_id = await _day(pool, k1)
    await _calls(pool, day_id, 1, outcome="no_answer")
    await _waiting(pool, day_id, 3)
    await _pause(pool, msk(10, day=12), resumed_at=msk(11, day=13))   # снятая — не в счёт
    await _pause(pool, msk(14, 31))

    mail = await _report_at(pool, msk(20, 5))

    assert len(mail.sent) == 1
    assert mail.sent[0][0].split("\n")[-3:] == [
        "Сделок ждут утра: 0",
        "В очереди: 3 (Автообзвон — 1 — лиды — 3)",
        "Автообзвон на паузе с 14.12 14:31, ждут: 3",
    ]

async def test_report_once_per_day(pool):
    day_id = await _day(pool, await _campaign(pool, L1))
    await _calls(pool, day_id, 1, outcome="answered")
    mail = FakeMail()
    clock = Clock(msk(20, 4, 59))
    report = LeadcallReport(pool, pool, mail, now=clock)

    await report.tick()
    assert mail.sent == []

    clock.at = msk(20, 5)
    await report.tick()
    clock.at = msk(20, 10)
    await report.tick()
    await LeadcallReport(pool, pool, mail, now=Clock(msk(21))).tick()

    assert len(mail.sent) == 1
    text, kind, ref = mail.sent[0]
    assert text.startswith("📞 Автообзвон за 14.12\n«Автообзвон — 1 — лиды»\nНабрали: 1\n")
    assert kind == MAIL_LEADCALL_DAY_REPORT
    assert ref == "2026-12-14"
    assert await _reports(pool) == [DAY]

async def test_report_after_restart_late(pool):
    day_id = await _day(pool, await _campaign(pool, L1))
    await _calls(pool, day_id, 2, outcome="no_answer")
    mail = FakeMail()

    await LeadcallReport(pool, pool, mail, now=Clock(msk(21, 30))).tick()

    assert len(mail.sent) == 1
    assert "Линия не ответила: 2" in mail.sent[0][0]
    assert await _reports(pool) == [DAY]

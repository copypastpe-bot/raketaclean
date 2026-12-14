"""Итог дня автообзвона владельцу в 20:05 МСК.

ТЗ 2026-12-12, задача 6. Нужен Postgres: DSN в переменной TEST_DB_DSN, без него
тесты пропускаются (как test_leadcall_store.py). `public.leadcall_applied`
рабочего бота — свой урезанный набросок (только нужные колонки), как
test_leadcall_store.py заводит свои `public.leads` и прочие. Часы управляемые:
«сейчас» задаёт тест. Телефоны выдуманные (`99900000NN`).
"""

import itertools
import os
from datetime import date, datetime
from pathlib import Path

import pytest

from adminbot import db
from adminbot.amo.fields import MOSCOW_TZ
from adminbot.leadcall.report import (
    MAIL_LEADCALL_DAY_REPORT, LeadcallReport, day_labels, day_stats, day_text)

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

L1 = "Автообзвон — 1 — лиды"
L2 = "Автообзвон — 2 — лиды"
DAY = date(2026, 12, 14)


def msk(hour, minute=0, second=0, *, day=14):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=MOSCOW_TZ)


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
    return f"99900000{next(_numbers):02d}"


# Порция без кампании невозможна (миграция 024): кампания по метке, декабрьское предложение.
_CAMPAIGN_SQL = (
    "INSERT INTO adminbot.leadcall_campaigns (name, audio, bonus, bonus_expires_at, call_until) "
    "VALUES ($1, 'raketa-1000_v3.wav', 1000, '2027-01-15 23:59:59+03', '2026-12-31') "
    "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id")


async def _day(pool, created_at, label=L1, *, status="planned"):
    async with pool.acquire() as conn:
        campaign_id = await conn.fetchval(_CAMPAIGN_SQL, label)
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days "
            "(campaign_id, created_at, kind, count, label, status) "
            "VALUES ($1, $2, 'fresh', 100, $3, $4) RETURNING id",
            campaign_id, created_at, label, status)


async def _calls(pool, day_id, n, *, status="done", outcome=None, started=True,
                 deal_status=None):
    ids = []
    async with pool.acquire() as conn:
        for _ in range(n):
            ids.append(await conn.fetchval(
                "INSERT INTO adminbot.leadcall_calls "
                "(day_id, phone10, status, outcome, started_at, deal_status) "
                "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
                day_id, _phone(), status, outcome, msk(11) if started else None, deal_status))
    return ids


async def _applied(pool, call_id, action):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.leadcall_applied (call_id, action) VALUES ($1, $2)",
            call_id, action)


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


async def test_day_text_exact(pool):
    # Вчерашний заказ (23:30 МСК 13.12) в итог 14.12 не входит.
    yesterday = await _day(pool, msk(23, 30, day=13), "Вчерашняя метка")
    [old] = await _calls(pool, yesterday, 1, outcome="pressed_1", deal_status="queued")
    await _applied(pool, old, "bonus")

    # 00:30 МСК 14.12 — это ещё 13.12 по UTC, но день — 14.12.
    d1 = await _day(pool, msk(0, 30), L1)
    d2 = await _day(pool, msk(12), L2, status="stopped")  # Р-26 (1): остановлен по Р-22/Р-24
    await _day(pool, msk(13), L1, status="rehearsed")     # та же метка — в заголовке один раз

    p1 = await _calls(pool, d1, 2, outcome="pressed_1", deal_status="queued")
    p1 += await _calls(pool, d1, 1, outcome="pressed_1", deal_status="created")
    await _applied(pool, p1[0], "bonus")
    await _applied(pool, p1[1], "bonus")
    [p2] = await _calls(pool, d1, 1, outcome="pressed_2")
    await _applied(pool, p2, "stop")
    await _calls(pool, d1, 2, outcome="answered")
    await _calls(pool, d1, 3, outcome="no_answer")
    await _calls(pool, d1, 1, status="failed")                  # АТС не создала звонок
    await _calls(pool, d1, 4, status="not_reached", started=False)
    await _calls(pool, d2, 2, outcome="answered")
    await _calls(pool, d2, 2, outcome="no_answer")
    await _calls(pool, d2, 2, status="not_reached", started=False)

    labels = await day_labels(pool, DAY)
    stats = await day_stats(pool, pool, DAY)

    assert labels == [L1, L2]
    # Р-24 (3): строка `failed` (АТС не создала звонок) — не в «Набрали», а отдельно.
    assert (stats.dialed, stats.not_created) == (13, 1)
    # Р-26 (1): not_reached остановленного заказа — своя строка, «не успели» — только обычного.
    assert (stats.not_reached, stats.stopped) == (4, 2)
    assert day_text(DAY, labels, stats) == (
        "📞 Автообзвон за 14.12 — «Автообзвон — 1 — лиды, Автообзвон — 2 — лиды»\n"
        "Набрали: 13\n"
        "Ответила линия: 8\n"
        "Нажали 1: 3 (бонусы начислены: 2)\n"
        "Нажали 2: 1\n"
        "Линия не ответила: 5\n"
        "Итог неизвестен: 0\n"
        "АТС не создала звонок: 1\n"
        "Не успели до 18:00: 4\n"
        "Обзвон остановлен, номера вернулись в список: 2\n"
        "Сделок ждут утра: 2"
    )


async def test_report_once_per_day(pool):
    day_id = await _day(pool, msk(9))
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
    # Перезапуск службы: новый объект, отметка — из базы.
    await LeadcallReport(pool, pool, mail, now=Clock(msk(21))).tick()

    assert len(mail.sent) == 1
    text, kind, ref = mail.sent[0]
    assert text.startswith("📞 Автообзвон за 14.12 — «Автообзвон — 1 — лиды»\nНабрали: 1\n")
    assert kind == MAIL_LEADCALL_DAY_REPORT
    assert ref == "2026-12-14"
    assert await _reports(pool) == [DAY]


async def test_report_after_restart_late(pool):
    day_id = await _day(pool, msk(9))
    await _calls(pool, day_id, 2, outcome="no_answer")
    mail = FakeMail()

    # Служба лежала в 20:05 и поднялась в 21:30 того же дня — итог уходит сразу.
    await LeadcallReport(pool, pool, mail, now=Clock(msk(21, 30))).tick()

    assert len(mail.sent) == 1
    assert "Линия не ответила: 2" in mail.sent[0][0]
    assert await _reports(pool) == [DAY]


async def test_no_report_without_calls(pool):
    # Вчера заказ и звонки были, а итог не ушёл (служба лежала) — сегодня его не досылаем.
    day_id = await _day(pool, msk(9, day=13))
    await _calls(pool, day_id, 1, outcome="answered")
    mail = FakeMail()
    report = LeadcallReport(pool, pool, mail, now=Clock(msk(20, 5)))

    await report.tick()

    assert mail.sent == []
    assert await _reports(pool) == []

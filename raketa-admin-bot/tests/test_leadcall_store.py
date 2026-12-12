"""Postgres автообзвона: кандидаты из базы рабочего бота, своё состояние, заказ дня.

ТЗ 2026-12-12, задача 1. Нужен Postgres: DSN в переменной TEST_DB_DSN. Без него
тесты пропускаются (как в test_db_schema.py). `public.leads`, `public.clients`,
`public.orders`, `public.staff` — свои урезанные наброски (только нужные
колонки), как `test_feedback_store.py` заводит свою копию `public.orders`:
общий `tests/fixtures/bot_schema_min.sql` не трогаем — им пользуются другие тесты.
Телефоны выдуманные (`7999000000N`).
"""

import asyncio
import os
import random
from datetime import datetime, timezone
from pathlib import Path

import asyncpg
import pytest

from adminbot import db
from adminbot.config import Settings
from adminbot.leadcall.days import (
    MAIL_LEADCALL_DAY_FAILED, MAIL_LEADCALL_REHEARSAL, LeadcallLoop, process_new_days)
from adminbot.leadcall.select import Candidate
from adminbot.leadcall.store import PgLeadcallStore, load_candidates

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

FRESH = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
FRESHER = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)
OLD = datetime(2025, 10, 10, 9, 0, tzinfo=timezone.utc)

_BOT_TABLES = ("leads", "clients", "orders", "staff")


@pytest.fixture
async def pool():
    pool = await db.create_pool(TEST_DB_DSN, min_size=1, max_size=2)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA IF EXISTS adminbot CASCADE")
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
        for table in _BOT_TABLES:
            await conn.execute(f"DROP TABLE IF EXISTS public.{table}")
        await conn.execute(
            """
            CREATE TABLE public.leads (
                id          bigint PRIMARY KEY,
                name        text,
                phone       text,
                created_at  timestamptz NOT NULL DEFAULT now(),
                promo_stop  boolean NOT NULL DEFAULT false
            );
            CREATE TABLE public.clients (
                id             integer PRIMARY KEY,
                full_name      text,
                phone          text,
                status         text NOT NULL DEFAULT 'lead',
                created_at     timestamptz DEFAULT now(),
                last_updated   timestamptz DEFAULT now(),
                promo_opt_out  boolean NOT NULL DEFAULT false
            );
            CREATE TABLE public.orders (
                id            bigint PRIMARY KEY,
                phone         text,
                phone_digits  text,
                client_id     bigint
            );
            CREATE TABLE public.staff (
                id     bigint PRIMARY KEY,
                phone  text
            );
            """
        )
    try:
        yield pool
    finally:
        async with pool.acquire() as conn:
            for table in _BOT_TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS public.{table}")
        await pool.close()


async def _lead(pool, lead_id, phone, *, name=None, created_at=FRESH, stop=False):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.leads (id, name, phone, created_at, promo_stop) "
            "VALUES ($1, $2, $3, $4, $5)", lead_id, name, phone, created_at, stop)


async def _card(pool, client_id, phone, *, status="lead", opt_out=False, created_at=FRESH):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.clients (id, phone, status, promo_opt_out, created_at) "
            "VALUES ($1, $2, $3, $4, $5)", client_id, phone, status, opt_out, created_at)


async def _day(pool, kind, count, *, label="Автообзвон — 1 — лиды", phones=None):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days (kind, count, label, phones) "
            "VALUES ($1, $2, $3, $4) RETURNING id", kind, count, label, phones)


async def _day_row(pool, day_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT status, planned_count, last_error, processed_at "
            "FROM adminbot.leadcall_days WHERE id = $1", day_id)


async def _calls(pool, day_id=None):
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT day_id, phone10, source, lead_id, client_id, lead_name, status "
            "FROM adminbot.leadcall_calls WHERE $1::bigint IS NULL OR day_id = $1 ORDER BY id",
            day_id)


def _settings(*, dry_run):
    return Settings(tg_token="t", owner_tg_id=1, bot_db_dsn="x", own_db_dsn="x",
                    amo_base_url="https://amo.example", amo_token="t",
                    leadcall_enabled=True, leadcall_dry_run=dry_run)


class FakeMail:
    def __init__(self):
        self.sent = []

    async def send(self, text, *, kind, ref=None, reply_markup=None):
        self.sent.append((text, kind, ref))
        return 1


def _manual(phone10):
    return Candidate(phone10=phone10, source="manual", lead_id=None, client_id=None,
                     name=None, created_at=FRESH, fresh=False)


# --- кандидаты ---

async def test_candidates_skip_client_stop_staff(pool):
    await _lead(pool, 1, "+7 999 000-00-01", name="Ирина")             # свежий лид — звоним
    await _lead(pool, 2, "89990000002", created_at=OLD)                 # старый лид — звоним
    await _card(pool, 3, "+79990000003")                                # карточка-лид — звоним
    await _lead(pool, 4, "79990000004")                                 # стал клиентом
    await _card(pool, 4, "+79990000004", status="client")
    await _lead(pool, 5, "79990000005")                                 # есть заказ
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.orders (id, phone, phone_digits) VALUES (50, NULL, '79990000005')")
    await _lead(pool, 6, "79990000006", stop=True)                      # «стоп» в таблице лидов…
    await _card(pool, 6, "+79990000006")                                # …и карточка того же человека
    await _card(pool, 7, "+79990000007", opt_out=True)                  # отказ от промо в карточке
    await _lead(pool, 8, "79990000008")                                 # сотрудник
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO public.staff (id, phone) VALUES (1, '+7 (999) 000-00-08')")

    cands = {c.phone10: c for c in await load_candidates(pool)}

    assert set(cands) == {"9990000001", "9990000002", "9990000003"}
    assert (cands["9990000001"].source, cands["9990000001"].lead_id,
            cands["9990000001"].name, cands["9990000001"].fresh) == ("leads", 1, "Ирина", True)
    assert cands["9990000002"].fresh is False
    assert (cands["9990000003"].source, cands["9990000003"].client_id,
            cands["9990000003"].fresh) == ("card", 3, True)


async def test_candidates_merge_lead_and_card(pool):
    await _lead(pool, 1, "89990000001", created_at=OLD)
    await _card(pool, 9, "+79990000001")

    cands = await load_candidates(pool)

    assert len(cands) == 1
    assert (cands[0].source, cands[0].lead_id, cands[0].client_id, cands[0].fresh) == (
        "both", 1, 9, True)


async def test_phone_from_name_when_phone_empty(pool):
    await _lead(pool, 1, None, name="+7 999 000-00-07")                 # телефон в поле «имя»
    await _lead(pool, 2, "", name="Ирина")                              # номера нет нигде

    cands = await load_candidates(pool)

    assert [c.phone10 for c in cands] == ["9990000007"]
    assert cands[0].name is None                                        # телефон — не имя


# --- своё состояние ---

async def test_second_call_same_phone_rejected_by_index(pool):
    store = PgLeadcallStore(pool)
    first = await _day(pool, "fresh", 1)
    second = await _day(pool, "fresh", 1)
    await store.plan_day(first, [_manual("9990000001")])

    with pytest.raises(asyncpg.UniqueViolationError):
        await store.plan_day(second, [_manual("9990000001")])

    assert await store.called_phones() == {"9990000001"}
    assert (await _day_row(pool, second))["status"] == "new"            # откатилось целиком

    async with pool.acquire() as conn:                                  # день не дошёл до номера
        await conn.execute("UPDATE adminbot.leadcall_calls SET status = 'not_reached'")
    assert await store.called_phones() == set()
    await store.plan_day(second, [_manual("9990000001")])
    assert len(await _calls(pool, second)) == 1


# --- заказ дня ---

async def test_rehearsal_writes_no_calls(pool):
    await _lead(pool, 1, "79990000001", created_at=FRESH)
    await _lead(pool, 2, "79990000002", created_at=FRESHER)
    await _lead(pool, 3, "79990000003", created_at=OLD)
    day_id = await _day(pool, "fresh", 5, label="Автообзвон — 1 — лиды")
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(dry_run=True), random.Random(1))

    assert handled == 1
    assert await _calls(pool) == []
    row = await _day_row(pool, day_id)
    assert (row["status"], row["planned_count"]) == ("rehearsed", 2)
    assert row["processed_at"] is not None
    assert mail.sent == [(
        "🧪 Репетиция автообзвона «Автообзвон — 1 — лиды»: в списке 2 номеров "
        "(2 свежих, 0 старых). Первые 5: +79990000002, +79990000001.",
        MAIL_LEADCALL_REHEARSAL, day_id)]
    assert await process_new_days(PgLeadcallStore(pool), pool, mail,
                                  _settings(dry_run=True), random.Random(1)) == 0


async def test_phones_day_plans_exact_list(pool):
    await _lead(pool, 1, "79990000001")
    await _lead(pool, 2, "79990000002")
    day_id = await _day(pool, "phones", 2, phones=["9990000005", "9990000002"])
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(dry_run=False), random.Random(1))

    assert handled == 1
    calls = await _calls(pool, day_id)
    assert [(c["phone10"], c["source"], c["status"]) for c in calls] == [
        ("9990000005", "manual", "planned"), ("9990000002", "manual", "planned")]
    row = await _day_row(pool, day_id)
    assert (row["status"], row["planned_count"]) == ("planned", 2)
    assert mail.sent == []


async def test_fresh_day_plans_without_already_called(pool):
    await _lead(pool, 1, "79990000001", name="Ирина", created_at=FRESHER)
    await _lead(pool, 2, "79990000002", created_at=FRESH)
    await _lead(pool, 3, "79990000003", created_at=OLD)
    store = PgLeadcallStore(pool)
    await store.plan_day(await _day(pool, "phones", 1, phones=["9990000001"]),
                         [_manual("9990000001")])
    day_id = await _day(pool, "fresh", 5)

    await process_new_days(store, pool, FakeMail(), _settings(dry_run=False), random.Random(1))

    calls = await _calls(pool, day_id)
    assert [(c["phone10"], c["source"], c["lead_id"]) for c in calls] == [
        ("9990000002", "leads", 2)]


async def test_failed_day_leaves_no_calls_and_next_day_goes_on(pool, caplog):
    """Сбой разбора — failed с текстом, строк нет; следующий заказ разбирается."""
    store = PgLeadcallStore(pool)
    await store.plan_day(await _day(pool, "phones", 1, phones=["9990000001"]),
                         [_manual("9990000001")])
    broken = await _day(pool, "phones", 2, phones=["9990000002", "9990000001"])
    bad_format = await _day(pool, "phones", 1, phones=["+79990000003"])
    good = await _day(pool, "phones", 1, phones=["9990000004"])
    mail = FakeMail()

    handled = await process_new_days(store, pool, mail, _settings(dry_run=False),
                                     random.Random(1))

    assert handled == 3
    # Р-26 (2): по каждому неразобранному заказу — одно сообщение владельцу сразу,
    # причина — тот же текст, что в last_error (телефоны замаскированы).
    assert mail.sent == [
        (f"⚠️ Автообзвон «Автообзвон — 1 — лиды»: заказ №{day_id} не запущен. "
         f"Причина: {(await _day_row(pool, day_id))['last_error']}.",
         MAIL_LEADCALL_DAY_FAILED, day_id)
        for day_id in (broken, bad_format)]
    assert "9990000003" not in mail.sent[1][0] and "…0003" in mail.sent[1][0]
    broken_error = (await _day_row(pool, broken))["last_error"]
    assert "9990000001" not in broken_error and "…0001" in broken_error
    assert "9990000001" not in caplog.text and "…0001" in caplog.text
    for day_id in (broken, bad_format):
        row = await _day_row(pool, day_id)
        assert row["status"] == "failed" and row["last_error"]
        assert await _calls(pool, day_id) == []
    assert "9990000003" not in (await _day_row(pool, bad_format))["last_error"]
    assert (await _day_row(pool, good))["status"] == "planned"


async def test_phones_rehearsal_counts_fresh_and_old(pool):
    await _lead(pool, 1, "79990000001", created_at=FRESH)
    await _lead(pool, 2, "79990000002", created_at=OLD)
    await _day(pool, "phones", 3, label="Проба", phones=["9990000001", "9990000002",
                                                         "9990000009"])
    mail = FakeMail()

    await process_new_days(PgLeadcallStore(pool), pool, mail, _settings(dry_run=True),
                           random.Random(1))

    assert mail.sent[0][0] == (
        "🧪 Репетиция автообзвона «Проба»: в списке 3 номеров (1 свежих, 2 старых). "
        "Первые 5: +79990000001, +79990000002, +79990000009.")
    assert await _calls(pool) == []


# --- цикл ---

async def test_loop_survives_failing_tick():
    """Сбой одного шага — в лог; остальные шаги и следующий проход идут дальше."""
    calls = []
    stop = asyncio.Event()

    async def broken():
        calls.append("broken")
        raise RuntimeError("сбой")

    async def fine():
        calls.append("fine")

    async def sleep(_sec):
        if calls.count("fine") >= 2:
            stop.set()

    await LeadcallLoop([broken, fine], sleep=sleep).run_forever(stop)

    assert calls == ["broken", "fine", "broken", "fine"]

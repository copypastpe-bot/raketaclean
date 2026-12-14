"""Postgres автообзвона: кандидаты из базы рабочего бота, своё состояние, заказ дня.

ТЗ 2026-12-12, задача 1. Нужен Postgres: DSN в переменной TEST_DB_DSN. Без него
тесты пропускаются (как в test_db_schema.py). `public.leads`, `public.clients`,
`public.orders`, `public.staff`, `public.cleaning_orders` — свои урезанные наброски (только нужные
колонки), как `test_feedback_store.py` заводит свою копию `public.orders`:
общий `tests/fixtures/bot_schema_min.sql` не трогаем — им пользуются другие тесты.
Телефоны выдуманные (`7999000000N`).
"""

import asyncio
import os
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import asyncpg
import pytest

from adminbot import db
from adminbot.config import Settings
from adminbot.leadcall.days import (
    CALL_WINDOW_END, MAIL_LEADCALL_DAY_FAILED, MAIL_LEADCALL_REHEARSAL, LeadcallLoop,
    process_new_days, validate_campaign)
from adminbot.leadcall.engine import CALL_LAST_START
from adminbot.leadcall.select import Candidate
from adminbot.leadcall.store import (
    LeadcallCampaign, PgLeadcallStore, load_candidates, precall_reason)

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))
MIGRATION_024 = ROOT / "migrations" / "024_leadcall_campaigns.sql"

# Декабрьское предложение (ТЗ 2026-12-14, «Глобальные ограничения»).
DEC_AUDIO = "raketa-1000_v3.wav"
DEC_BONUS = 1000
DEC_EXPIRES = datetime(2027, 1, 15, 23, 59, 59, tzinfo=timezone(timedelta(hours=3)))
DEC_CALL_UNTIL = date(2026, 12, 31)

FRESH = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
FRESHER = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)
OLD = datetime(2025, 10, 10, 9, 0, tzinfo=timezone.utc)

_BOT_TABLES = ("cleaning_orders", "leads", "clients", "orders", "staff")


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
                client_id     bigint,
                created_at    timestamptz NOT NULL DEFAULT now()
            );
            CREATE TABLE public.staff (
                id     bigint PRIMARY KEY,
                phone  text
            );
            CREATE TABLE public.cleaning_orders (
                id          bigint PRIMARY KEY,
                client_id   bigint NOT NULL,
                created_at  timestamptz NOT NULL DEFAULT now(),
                deleted_at  timestamptz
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


async def _campaign(pool, name, *, probe=False, expires=DEC_EXPIRES, call_until=DEC_CALL_UNTIL):
    """Кампания с декабрьским предложением; та же по имени — её номер."""
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_campaigns "
            "(name, audio, bonus, bonus_expires_at, call_until, probe) "
            "VALUES ($1, $2, $3, $4, $5, $6) "
            "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id",
            name, DEC_AUDIO, DEC_BONUS, expires, call_until, probe)


async def _day(pool, kind, count, *, label="Автообзвон — 1 — лиды", phones=None,
               campaign_id=None, status="new"):
    if campaign_id is None:
        campaign_id = await _campaign(pool, label)
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days (campaign_id, kind, count, label, phones, status) "
            "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
            campaign_id, kind, count, label, phones, status)


async def _insert_call(pool, day_id, phone10, *, status="planned", probe=False, **fields):
    names = ["day_id", "phone10", "status", "probe", *fields]
    values = [day_id, phone10, status, probe, *fields.values()]
    async with pool.acquire() as conn:
        return await conn.fetchval(
            f"INSERT INTO adminbot.leadcall_calls ({', '.join(names)}) "
            f"VALUES ({', '.join(f'${i}' for i in range(1, len(names) + 1))}) RETURNING id",
            *values)


async def _day_row(pool, day_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT status, planned_count, skipped_count, last_error, processed_at "
            "FROM adminbot.leadcall_days WHERE id = $1", day_id)


async def _calls(pool, day_id=None):
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT day_id, phone10, source, lead_id, client_id, lead_name, status, probe "
            "FROM adminbot.leadcall_calls WHERE $1::bigint IS NULL OR day_id = $1 ORDER BY id",
            day_id)


def _settings(audio_dir, *, dry_run, probe_phone=""):
    return Settings(tg_token="t", owner_tg_id=1, bot_db_dsn="x", own_db_dsn="x",
                    amo_base_url="https://amo.example", amo_token="t",
                    leadcall_enabled=True, leadcall_dry_run=dry_run,
                    leadcall_audio_dir=str(audio_dir), leadcall_probe_phone=probe_phone)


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
    await store.plan_day(first, [_manual("9990000001")], skipped_count=0, probe=False)

    with pytest.raises(asyncpg.UniqueViolationError):
        await store.plan_day(second, [_manual("9990000001")], skipped_count=0, probe=False)

    assert await store.called_phones() == {"9990000001"}
    assert (await _day_row(pool, second))["status"] == "new"            # откатилось целиком

    async with pool.acquire() as conn:                                  # день не дошёл до номера
        await conn.execute("UPDATE adminbot.leadcall_calls SET status = 'not_reached'")
    assert await store.called_phones() == set()
    await store.plan_day(second, [_manual("9990000001")], skipped_count=0, probe=False)
    assert len(await _calls(pool, second)) == 1


# --- кампании (ТЗ 2026-12-14, задача 1) ---

async def test_migration_024_twice(pool):
    """Обёртка обновления гоняет все миграции на каждом выкате: второй прогон — без
    ошибок, без дублей дней «не звоним» и без потери строк с новыми статусами.

    Дубли номера, которые разрешает 024, а старый индекс 023 не пропустил бы:
    повторная 023 не должна строить его снова (выкат бы встал)."""
    day_id = await _day(pool, "phones", 1, phones=["9990000001"])
    probe_day = await _day(pool, "phones", 1,
                           campaign_id=await _campaign(pool, "Проба", probe=True))
    await _insert_call(pool, day_id, "9990000001", status="skipped", skip_reason="уже звонили")
    await _insert_call(pool, day_id, "9990000001")
    await _insert_call(pool, probe_day, "9990000002", status="done", probe=True)
    await _insert_call(pool, probe_day, "9990000002", probe=True)

    async with pool.acquire() as conn:
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
        skip_days = [row["day"] for row in await conn.fetch(
            "SELECT day FROM adminbot.leadcall_skip_days ORDER BY day")]
        campaigns = await conn.fetchval("SELECT count(*) FROM adminbot.leadcall_campaigns")
        calls = await conn.fetch(
            "SELECT phone10, status, skip_reason FROM adminbot.leadcall_calls ORDER BY id")
        indexes = await conn.fetch(
            "SELECT to_regclass('adminbot.uq_leadcall_calls_phone') AS old, "
            "to_regclass('adminbot.uq_leadcall_calls_phone_called') AS new")

    assert skip_days == [date(2026, 12, 31) + timedelta(days=i) for i in range(9)]
    assert skip_days[-1] == date(2027, 1, 8)
    assert campaigns == 2
    assert [tuple(c) for c in calls] == [
        ("9990000001", "skipped", "уже звонили"), ("9990000001", "planned", None),
        ("9990000002", "done", None), ("9990000002", "planned", None)]
    assert (indexes[0]["old"], indexes[0]["new"] is not None) == (None, True)


async def test_removed_skip_day_stays_removed(pool):
    """День «не звоним», убранный агентом, повторный прогон 024 не возвращает."""
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM adminbot.leadcall_skip_days WHERE day = '2027-01-02'")
        await conn.execute(MIGRATION_024.read_text())
        skip_days = {row["day"] for row in await conn.fetch(
            "SELECT day FROM adminbot.leadcall_skip_days")}

    assert len(skip_days) == 8 and date(2027, 1, 2) not in skip_days


async def test_backfill_december(pool):
    """Заказы как на сервере 14.12 → кампания на каждую метку и пробная для №2."""
    l1, l2 = "Автообзвон — 1 — лиды", "Автообзвон — 2 — клиенты"
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA adminbot CASCADE")
        for migration in MIGRATIONS:
            if migration.name < "024":
                await conn.execute(migration.read_text())
        old_index_before = await conn.fetchval(
            "SELECT to_regclass('adminbot.uq_leadcall_calls_phone')")
        await conn.executemany(
            "INSERT INTO adminbot.leadcall_days (id, kind, count, label, phones, status) "
            "VALUES ($1, $2, $3, $4, $5, $6)",
            [(1, "fresh", 100, l1, None, "rehearsed"),
             (2, "phones", 1, l1, ["9990000001"], "planned"),           # проба владельца 13.12
             (3, "fresh", 100, l1, None, "planned"),
             (4, "phones", 93, l2, ["9990000004", "9990000005"], "planned")])
        await conn.executemany(                                 # строк меньше, чем на сервере
            "INSERT INTO adminbot.leadcall_calls (day_id, phone10, status) VALUES ($1, $2, $3)",
            [(2, "9990000001", "done"), (3, "9990000002", "done"),
             (3, "9990000003", "not_reached"), (4, "9990000004", "done"),
             (4, "9990000005", "planned")])

        for _ in range(2):
            await conn.execute(MIGRATION_024.read_text())

        campaigns = await conn.fetch(
            "SELECT name, audio, bonus, bonus_expires_at, call_until, probe, status "
            "FROM adminbot.leadcall_campaigns ORDER BY name")
        days = {row["id"]: row["name"] for row in await conn.fetch(
            "SELECT d.id, c.name FROM adminbot.leadcall_days d "
            "JOIN adminbot.leadcall_campaigns c ON c.id = d.campaign_id")}
        probe_calls = {row["day_id"]: row["probe"] for row in await conn.fetch(
            "SELECT DISTINCT day_id, probe FROM adminbot.leadcall_calls")}
        not_null = await conn.fetchval(
            "SELECT attnotnull FROM pg_attribute "
            "WHERE attrelid = 'adminbot.leadcall_days'::regclass AND attname = 'campaign_id'")
        old_index_after = await conn.fetchval(
            "SELECT to_regclass('adminbot.uq_leadcall_calls_phone')")

    probe_name = "Проба владельца 13.12"
    assert sorted(tuple(c) for c in campaigns) == sorted(
        (name, DEC_AUDIO, DEC_BONUS, DEC_EXPIRES, DEC_CALL_UNTIL, probe, "active")
        for name, probe in [(l1, False), (l2, False), (probe_name, True)])
    assert days == {1: l1, 2: probe_name, 3: l1, 4: l2}
    assert probe_calls == {2: True, 3: False, 4: False}
    assert not_null is True
    assert old_index_before is not None and old_index_after is None   # «до 024» — старый индекс есть


async def test_probe_ignores_ban_index(pool):
    """Часть 1 (база): пробная строка номер не держит; две обычные `planned` — нарушение."""
    probe_day = await _day(pool, "phones", 1,
                           campaign_id=await _campaign(pool, "Проба", probe=True))
    day = await _day(pool, "phones", 1)
    other = await _day(pool, "phones", 1)

    await _insert_call(pool, probe_day, "9990000001", status="done", probe=True)
    await _insert_call(pool, probe_day, "9990000001", status="planned", probe=True)
    await _insert_call(pool, day, "9990000001")
    with pytest.raises(asyncpg.UniqueViolationError):
        await _insert_call(pool, other, "9990000001")


async def test_called_phones_excludes_skipped(pool):
    """«Звонили» — только обычные строки planned/dialing/waiting_history/done/failed."""
    day = await _day(pool, "phones", 1)
    probe_day = await _day(pool, "phones", 1,
                           campaign_id=await _campaign(pool, "Проба", probe=True))
    called = ["planned", "dialing", "waiting_history", "done", "failed"]
    not_called = ["skipped", "removed", "expired", "not_reached"]
    for n, status in enumerate(called + not_called, start=1):
        await _insert_call(pool, day, f"99900000{n:02d}", status=status)
    await _insert_call(pool, probe_day, "9990000099", status="done", probe=True)

    assert await PgLeadcallStore(pool).called_phones() == {
        f"99900000{n:02d}" for n in range(1, len(called) + 1)}


async def test_store_reads_campaign(pool):
    """Порция, звонок и строка для amoCRM несут кампанию и её предложение."""
    store = PgLeadcallStore(pool)
    campaign_id = await _campaign(pool, "Автообзвон — 3 — клиенты")
    day_id = await _day(pool, "phones", 1, phones=["9990000001"], campaign_id=campaign_id)
    async with pool.acquire() as conn:
        queued_at = await conn.fetchval(
            "SELECT created_at FROM adminbot.leadcall_days WHERE id = $1", day_id)

    campaign = await store.campaign(campaign_id)
    assert (campaign.id, campaign.name, campaign.audio, campaign.bonus,
            campaign.bonus_expires_at, campaign.call_until, campaign.probe,
            campaign.status) == (campaign_id, "Автообзвон — 3 — клиенты", DEC_AUDIO,
                                 DEC_BONUS, DEC_EXPIRES, DEC_CALL_UNTIL, False, "active")
    [day] = await store.new_days()
    assert (day.id, day.campaign) == (day_id, campaign)

    call_id = await _insert_call(pool, day_id, "9990000001")
    call = await store.next_planned()
    assert (call.id, call.campaign_id, call.probe, call.queued_at) == (
        call_id, campaign_id, False, queued_at)

    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE adminbot.leadcall_calls SET status = 'done', outcome = 'pressed_1', "
            "deal_status = 'queued' WHERE id = $1", call_id)
    crm = await store.next_queued_deal()
    assert (crm.id, crm.label, crm.bonus, crm.bonus_expires_at) == (
        call_id, "Автообзвон — 3 — клиенты", DEC_BONUS, DEC_EXPIRES)


# --- предохранитель кампании (ТЗ 2026-12-14, задача 2) ---

MSK = timezone(timedelta(hours=3))
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=MSK)
OWNER = "9990000001"                                                    # номер владельца для пробы


@pytest.fixture
def audio_dir(tmp_path):
    """Папка записей с декабрьской записью."""
    (tmp_path / DEC_AUDIO).write_bytes(b"RIFF")
    return tmp_path


def _offer(**changes):
    """Декабрьское предложение; `changes` — что в нём сломать."""
    fields = dict(id=1, name="Автообзвон — 1 — лиды", audio=DEC_AUDIO, bonus=DEC_BONUS,
                  bonus_expires_at=DEC_EXPIRES, call_until=DEC_CALL_UNTIL, probe=False,
                  status="active")
    fields.update(changes)
    return LeadcallCampaign(**fields)


def _validate(campaign, audio_dir, *, kind="phones", phones=("9990000002",), probe_phone=OWNER):
    return validate_campaign(campaign, kind=kind, phones=phones, now=NOW, audio_dir=audio_dir,
                             probe_phone=probe_phone)


def test_validate_december_offer_passes(audio_dir):
    assert _validate(_offer(), audio_dir) is None                       # 1000 бонусов — проходит
    assert _validate(_offer(), audio_dir, kind="fresh", phones=None) is None
    assert _validate(_offer(probe=True), audio_dir, phones=(OWNER, OWNER)) is None
    # 92 дня от 14.12.2026 — 16.03.2027: последний день срока, который ещё проходит.
    assert _validate(_offer(bonus_expires_at=datetime(2027, 3, 16, 23, 59, 59, tzinfo=MSK)),
                     audio_dir) is None
    # Срок позже конца окна звонков последнего дня «звоним до» (17:58 МСК) — проходит.
    assert _validate(_offer(bonus_expires_at=datetime(2027, 1, 15, 23, 59, 59, tzinfo=MSK),
                            call_until=date(2027, 1, 15)), audio_dir) is None


def test_validate_window_end_matches_engine():
    """Предохранитель и движок считают конец окна звонков одинаково."""
    assert CALL_WINDOW_END == CALL_LAST_START


@pytest.mark.parametrize("changes, call, reason", [
    pytest.param(dict(status="stopped", bonus=1001), {}, "кампания снята", id="stopped"),
    pytest.param(dict(bonus=1001), {}, "бонусов 1001 — больше предела 1000", id="bonus_over"),
    pytest.param(dict(bonus=0), {}, "бонусов 0 — меньше 1", id="bonus_under"),
    pytest.param(dict(bonus_expires_at=NOW - timedelta(minutes=1)), {},
                 "срок бонусов 14.12.2026 уже прошёл", id="expiry_past"),
    pytest.param(dict(bonus_expires_at=datetime(2027, 3, 17, 0, 0, tzinfo=MSK)), {},
                 "срок бонусов 17.03.2027 дальше чем через 3 месяца", id="expiry_too_far"),
    pytest.param(dict(call_until=date(2026, 12, 13)), {},
                 "дата «звоним до» 13.12.2026 уже прошла", id="call_until_past"),
    pytest.param(dict(call_until=date(2027, 1, 16)), {},
                 "«звоним до» 16.01.2027 позже срока бонусов 15.01.2027",
                 id="call_until_after_expiry"),
    pytest.param(dict(bonus_expires_at=datetime(2027, 1, 15, 0, 0, tzinfo=MSK),
                      call_until=date(2027, 1, 15)), {},
                 "«звоним до» 15.01.2027 позже срока бонусов 15.01.2027",
                 id="expiry_before_last_call_window"),
    pytest.param(dict(audio="нет.wav"), {}, "нет файла записи нет.wav", id="no_audio"),
    pytest.param(dict(probe=True), dict(phones=(OWNER,), probe_phone=""),
                 "не задан номер владельца для пробы (LEADCALL_PROBE_PHONE)",
                 id="probe_no_owner"),
    pytest.param(dict(probe=True), dict(phones=(OWNER, "9990000002")),
                 "в пробной кампании номер не владельца", id="probe_other_phone"),
    pytest.param(dict(probe=True), dict(kind="fresh", phones=None),
                 "в пробной кампании номер не владельца", id="probe_not_phones"),
])
def test_validate_rejects(audio_dir, changes, call, reason):
    assert _validate(_offer(**changes), audio_dir, **call) == reason


def test_validate_rejects_audio_outside_folder(tmp_path):
    """Запись — только простое имя файла: `../` и абсолютный путь из папки записей не уводят,
    даже если такой файл есть."""
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (tmp_path / "x.wav").write_bytes(b"RIFF")

    for name in ("../x.wav", "/etc/passwd"):
        assert _validate(_offer(audio=name), audio_dir) == f"нет файла записи {name}"


# --- заказ дня ---

async def test_rehearsal_writes_no_calls(pool, audio_dir):
    await _lead(pool, 1, "79990000001", created_at=FRESH)
    await _lead(pool, 2, "79990000002", created_at=FRESHER)
    await _lead(pool, 3, "79990000003", created_at=OLD)
    day_id = await _day(pool, "fresh", 5, label="Автообзвон — 1 — лиды")
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(audio_dir, dry_run=True), random.Random(1),
                                     now=NOW)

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
                                  _settings(audio_dir, dry_run=True), random.Random(1),
                                  now=NOW) == 0


async def test_phones_day_plans_exact_list(pool, audio_dir):
    await _lead(pool, 1, "79990000001")
    await _lead(pool, 2, "79990000002")
    day_id = await _day(pool, "phones", 2, phones=["9990000005", "9990000002"])
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(audio_dir, dry_run=False), random.Random(1),
                                     now=NOW)

    assert handled == 1
    calls = await _calls(pool, day_id)
    assert [(c["phone10"], c["source"], c["status"]) for c in calls] == [
        ("9990000005", "manual", "planned"), ("9990000002", "manual", "planned")]
    row = await _day_row(pool, day_id)
    assert (row["status"], row["planned_count"]) == ("planned", 2)
    assert mail.sent == []


async def test_fresh_day_plans_without_already_called(pool, audio_dir):
    await _lead(pool, 1, "79990000001", name="Ирина", created_at=FRESHER)
    await _lead(pool, 2, "79990000002", created_at=FRESH)
    await _lead(pool, 3, "79990000003", created_at=OLD)
    store = PgLeadcallStore(pool)
    await store.plan_day(await _day(pool, "phones", 1, phones=["9990000001"], status="planned"),
                         [_manual("9990000001")], skipped_count=0, probe=False)
    day_id = await _day(pool, "fresh", 5)

    await process_new_days(store, pool, FakeMail(), _settings(audio_dir, dry_run=False),
                           random.Random(1), now=NOW)

    calls = await _calls(pool, day_id)
    assert [(c["phone10"], c["source"], c["lead_id"]) for c in calls] == [
        ("9990000002", "leads", 2)]


class _StaleCalledStore(PgLeadcallStore):
    """Снимок «звонили» устарел: повтор номера ловит уже уникальный индекс."""

    async def called_phones(self):
        return set()


async def test_failed_day_leaves_no_calls_and_next_day_goes_on(pool, caplog, audio_dir):
    """Сбой разбора — failed с текстом, строк нет; следующий заказ разбирается."""
    store = _StaleCalledStore(pool)
    await store.plan_day(await _day(pool, "phones", 1, phones=["9990000001"], status="planned"),
                         [_manual("9990000001")], skipped_count=0, probe=False)
    broken = await _day(pool, "phones", 2, phones=["9990000002", "9990000001"])
    bad_format = await _day(pool, "phones", 1, phones=["+79990000003"])
    good = await _day(pool, "phones", 1, phones=["9990000004"])
    mail = FakeMail()

    handled = await process_new_days(store, pool, mail, _settings(audio_dir, dry_run=False),
                                     random.Random(1), now=NOW)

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


async def test_phones_rehearsal_counts_fresh_and_old(pool, audio_dir):
    """В тексте — название кампании: у новых порций метка пустая."""
    await _lead(pool, 1, "79990000001", created_at=FRESH)
    await _lead(pool, 2, "79990000002", created_at=OLD)
    await _day(pool, "phones", 3, label="", phones=["9990000001", "9990000002", "9990000009"],
               campaign_id=await _campaign(pool, "Автообзвон — 3 — клиенты"))
    mail = FakeMail()

    await process_new_days(PgLeadcallStore(pool), pool, mail, _settings(audio_dir, dry_run=True),
                           random.Random(1), now=NOW)

    assert mail.sent[0][0] == (
        "🧪 Репетиция автообзвона «Автообзвон — 3 — клиенты»: в списке 3 номеров "
        "(1 свежих, 2 старых). "
        "Первые 5: +79990000001, +79990000002, +79990000009.")
    assert await _calls(pool) == []


async def test_phones_batch_skips_called(pool, audio_dir):
    """Уже звонённые (в другой кампании) и дубли внутри порции — пропуск, порция не падает;
    порядок номеров — как в порции. Порция, где пропущены все, — тоже `planned`."""
    other = await _day(pool, "phones", 2, label="Автообзвон — 2 — клиенты", status="planned")
    await _insert_call(pool, other, "9990000002", status="done")
    await _insert_call(pool, other, "9990000004", status="done")
    day_id = await _day(pool, "phones", 5, phones=["9990000003", "9990000002", "9990000001",
                                                   "9990000003", "9990000004"])
    all_called = await _day(pool, "phones", 2, phones=["9990000004", "9990000001"])
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(audio_dir, dry_run=False), random.Random(1),
                                     now=NOW)

    assert handled == 2
    calls = await _calls(pool, day_id)
    assert [(c["phone10"], c["status"], c["probe"]) for c in calls] == [
        ("9990000003", "planned", False), ("9990000001", "planned", False)]
    row = await _day_row(pool, day_id)
    assert (row["status"], row["planned_count"], row["skipped_count"]) == ("planned", 2, 3)
    row = await _day_row(pool, all_called)
    assert (row["status"], row["planned_count"], row["skipped_count"]) == ("planned", 0, 2)
    assert await _calls(pool, all_called) == []
    assert mail.sent == []


async def test_probe_ignores_ban_batch(pool, audio_dir):
    """Часть 2 (порция): номер владельца «звонили» в обычной кампании — пробная порция
    на него ставится; пробная порция с чужим номером — не запущена."""
    store = PgLeadcallStore(pool)
    ordinary = await _day(pool, "phones", 1, phones=[OWNER], status="planned")
    await _insert_call(pool, ordinary, OWNER, status="done")
    probe_campaign = await _campaign(pool, "Проба", probe=True)
    probe_day = await _day(pool, "phones", 1, phones=[OWNER], campaign_id=probe_campaign)
    stranger = await _day(pool, "phones", 1, phones=["9990000002"], campaign_id=probe_campaign)
    mail = FakeMail()

    await process_new_days(store, pool, mail,
                           _settings(audio_dir, dry_run=False, probe_phone=OWNER),
                           random.Random(1), now=NOW)

    calls = await _calls(pool, probe_day)
    assert [(c["phone10"], c["status"], c["probe"]) for c in calls] == [(OWNER, "planned", True)]
    row = await _day_row(pool, probe_day)
    assert (row["status"], row["planned_count"], row["skipped_count"]) == ("planned", 1, 0)
    row = await _day_row(pool, stranger)
    assert (row["status"], row["last_error"]) == (
        "failed", "в пробной кампании номер не владельца")
    assert await _calls(pool, stranger) == []
    assert mail.sent == [(                                   # название кампании, а не метка
        f"⚠️ Автообзвон «Проба»: заказ №{stranger} не запущен. "
        "Причина: в пробной кампании номер не владельца.", MAIL_LEADCALL_DAY_FAILED, stranger)]


@pytest.mark.parametrize("dry_run", [False, True], ids=["live", "rehearsal"])
async def test_invalid_campaign_fails_batch(pool, audio_dir, dry_run):
    """Срок бонусов прошёл — порция `failed`, причина в `last_error`, строк нет, одно
    сообщение владельцу; в репетиции — так же."""
    campaign_id = await _campaign(pool, "Автообзвон — 3 — клиенты",
                                  expires=datetime(2026, 12, 13, 23, 59, 59, tzinfo=MSK),
                                  call_until=date(2026, 12, 13))
    day_id = await _day(pool, "phones", 1, phones=["9990000001"], campaign_id=campaign_id)
    mail = FakeMail()

    handled = await process_new_days(PgLeadcallStore(pool), pool, mail,
                                     _settings(audio_dir, dry_run=dry_run), random.Random(1),
                                     now=NOW)

    reason = "срок бонусов 13.12.2026 уже прошёл"
    assert handled == 1
    row = await _day_row(pool, day_id)
    assert (row["status"], row["last_error"]) == ("failed", reason)
    assert await _calls(pool, day_id) == []
    assert mail.sent == [(
        f"⚠️ Автообзвон «Автообзвон — 3 — клиенты»: заказ №{day_id} не запущен. "
        f"Причина: {reason}.", MAIL_LEADCALL_DAY_FAILED, day_id)]


# --- очередь звонков (ТЗ 2026-12-14, задача 3) ---

QUEUED = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)


async def _order(pool, order_id, *, phone=None, digits=None, created_at):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.orders (id, phone, phone_digits, created_at) "
            "VALUES ($1, $2, $3, $4)", order_id, phone, digits, created_at)


async def test_precall_reason_reads_bot_tables(pool):
    """Сотрудник, отказ, «стоп» (и телефон в «имени»), заказ после постановки — по 10 цифрам."""
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO public.staff (id, phone) VALUES (1, '+7 (999) 000-00-01')")
    await _card(pool, 2, "8 999 000-00-02", opt_out=True)
    await _card(pool, 3, "+79990000003")                                # карточка без отказа
    await _lead(pool, 4, "79990000004", stop=True)
    await _lead(pool, 5, None, name="+7 999 000-00-05", stop=True)      # телефон в поле «имя»
    await _order(pool, 6, phone="+7 999 000-00-06", created_at=QUEUED + timedelta(minutes=1))
    await _order(pool, 7, digits="79990000007", created_at=QUEUED + timedelta(hours=2))
    await _order(pool, 8, digits="79990000008", created_at=QUEUED)    # не позже постановки
    await _order(pool, 9, phone="89990000009", created_at=QUEUED - timedelta(days=30))

    reasons = {n: await precall_reason(pool, f"999000000{n}", QUEUED) for n in range(1, 10)}

    assert reasons == {1: "staff", 2: "opt_out", 3: None, 4: "stop", 5: "stop",
                       6: "ordered", 7: "ordered", 8: None, 9: None}


async def _cleaning(pool, order_id, client_id, *, created_at, deleted_at=None):
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO public.cleaning_orders (id, client_id, created_at, deleted_at) "
            "VALUES ($1, $2, $3, $4)", order_id, client_id, created_at, deleted_at)


async def test_precall_reason_cleaning_after_queue(pool):
    """Проведённая уборка после постановки — `ordered`; уборка до постановки и удалённая — звоним.

    Уборка пишется в `public.cleaning_orders`, телефон — карточки клиента (`client_id`).
    """
    for n in (1, 2, 3, 4):
        await _card(pool, n, f"+7 999 000-00-0{n}", status="client")
    await _cleaning(pool, 1, 1, created_at=QUEUED + timedelta(minutes=5))
    await _cleaning(pool, 2, 2, created_at=QUEUED - timedelta(days=30))
    await _cleaning(pool, 3, 3, created_at=QUEUED + timedelta(minutes=5),
                    deleted_at=QUEUED + timedelta(minutes=10))
    await _cleaning(pool, 4, 4, created_at=QUEUED)                    # не позже постановки

    assert [await precall_reason(pool, f"999000000{n}", QUEUED) for n in (1, 2, 3, 4)] == [
        "ordered", None, None, None]


async def test_precall_reason_first_match(pool):
    """Совпало несколько — первая по порядку: сотрудник, отказ, «стоп», заказ."""
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO public.staff (id, phone) VALUES (1, '79990000001')")
    await _card(pool, 1, "79990000001", opt_out=True)
    await _card(pool, 2, "79990000002", opt_out=True)
    await _lead(pool, 2, "79990000002", stop=True)
    await _lead(pool, 3, "79990000003", stop=True)
    await _order(pool, 3, digits="79990000003", created_at=QUEUED + timedelta(hours=1))

    assert [await precall_reason(pool, f"999000000{n}", QUEUED) for n in (1, 2, 3)] == [
        "staff", "opt_out", "stop"]


async def test_skip_call_only_planned(pool):
    store = PgLeadcallStore(pool)
    day = await _day(pool, "phones", 2)
    planned = await _insert_call(pool, day, "9990000001")
    done = await _insert_call(pool, day, "9990000002", status="done")

    await store.skip_call(planned, "ordered")
    await store.skip_call(done, "ordered")

    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT status, skip_reason FROM adminbot.leadcall_calls "
                                "ORDER BY id")
    assert [tuple(r) for r in rows] == [("skipped", "ordered"), ("done", None)]
    assert await store.called_phones() == {"9990000002"}


async def test_expire_campaigns_and_remove_stopped(pool):
    """«Звоним до» прошла → `expired`; снятая кампания → `removed`; трогают только planned."""
    store = PgLeadcallStore(pool)
    today = date(2026, 12, 14)
    live = await _day(pool, "phones", 1, campaign_id=await _campaign(
        pool, "Сегодня последний день", call_until=today))
    over = await _day(pool, "phones", 2, campaign_id=await _campaign(
        pool, "Закончилась вчера", call_until=today - timedelta(days=1)))
    stopped_id = await _campaign(pool, "Снята", call_until=today - timedelta(days=1))
    stopped = await _day(pool, "phones", 2, campaign_id=stopped_id)
    await _insert_call(pool, live, "9990000001")
    await _insert_call(pool, over, "9990000002")
    await _insert_call(pool, over, "9990000003", status="done")
    await _insert_call(pool, stopped, "9990000004")
    await _insert_call(pool, stopped, "9990000005", status="dialing")
    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                           "stopped_at = now() WHERE id = $1", stopped_id)

    assert await store.expire_campaigns(today) == 1                     # снятую — не трогает
    assert await store.remove_stopped() == 1
    assert (await store.expire_campaigns(today), await store.remove_stopped()) == (0, 0)

    assert [(c["phone10"], c["status"]) for c in await _calls(pool)] == [
        ("9990000001", "planned"), ("9990000002", "expired"), ("9990000003", "done"),
        ("9990000004", "removed"), ("9990000005", "dialing")]


async def test_next_planned_only_active_campaigns(pool):
    """Кампанию сняли в секунду прохода: её planned ещё не `removed`, но в очередь не идут."""
    store = PgLeadcallStore(pool)
    stopped_id = await _campaign(pool, "Снята")
    stopped = await _day(pool, "phones", 1, campaign_id=stopped_id)        # старшая порция
    live = await _day(pool, "phones", 1)
    await _insert_call(pool, stopped, "9990000001")
    second = await _insert_call(pool, live, "9990000002")
    assert (await store.next_planned()).phone10 == "9990000001"

    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                           "stopped_at = now() WHERE id = $1", stopped_id)

    assert (await store.next_planned()).id == second


async def test_start_dialing_only_active_campaign(pool):
    """Кампанию сняли между выбором строки и стартом звонка (запрос шлюза) — звонка нет."""
    store = PgLeadcallStore(pool)
    stopped_id = await _campaign(pool, "Снята")
    stopped = await _insert_call(pool, await _day(pool, "phones", 1, campaign_id=stopped_id),
                                 "9990000001")
    live = await _insert_call(pool, await _day(pool, "phones", 1), "9990000002")
    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                           "stopped_at = now() WHERE id = $1", stopped_id)
    at = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)

    assert await store.start_dialing(stopped, at) is False
    assert await store.start_dialing(live, at) is True
    assert await store.start_dialing(live, at) is False                 # уже взята
    assert [(c["phone10"], c["status"]) for c in await _calls(pool)] == [
        ("9990000001", "planned"), ("9990000002", "dialing")]


async def test_skip_days(pool):
    store = PgLeadcallStore(pool)
    assert await store.is_skip_day(date(2026, 12, 31)) is True      # засев миграции 024
    assert await store.is_skip_day(date(2027, 1, 8)) is True
    assert await store.is_skip_day(date(2027, 1, 9)) is False
    assert await store.is_skip_day(date(2026, 12, 14)) is False


async def test_pause_once_and_waiting_count(pool):
    """Пауза одна: вторая не ставится; снята агентом — активной нет. Ждут — planned не снятых."""
    store = PgLeadcallStore(pool)
    day = await _day(pool, "phones", 3)
    stopped_id = await _campaign(pool, "Снята")
    stopped = await _day(pool, "phones", 1, campaign_id=stopped_id)
    await _insert_call(pool, day, "9990000001")
    await _insert_call(pool, day, "9990000002")
    await _insert_call(pool, day, "9990000003", status="done")
    await _insert_call(pool, stopped, "9990000004")
    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.leadcall_campaigns SET status = 'stopped' "
                           "WHERE id = $1", stopped_id)

    assert await store.active_pause() is None
    assert await store.pause("АТС три звонка подряд не довела до итога") is True
    paused_at = await store.active_pause()
    assert isinstance(paused_at, datetime)
    assert await store.pause("другая причина") is False
    assert await store.waiting_count() == 2

    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.leadcall_pauses SET resumed_at = now() "
                           "WHERE resumed_at IS NULL")
        reasons = [r["reason"] for r in await conn.fetch(
            "SELECT reason FROM adminbot.leadcall_pauses ORDER BY id")]
    assert reasons == ["АТС три звонка подряд не довела до итога"]
    assert await store.active_pause() is None
    assert await store.pause("снова") is True


async def test_in_a_row_all_campaigns_after_resume(pool):
    """Счёт «подряд» — по всем кампаниям, только звонки, начатые после снятия последней паузы."""
    store = PgLeadcallStore(pool)
    first = await _day(pool, "phones", 2)
    second = await _day(pool, "phones", 2, campaign_id=await _campaign(pool, "Другая"))
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)
    await _insert_call(pool, first, "9990000001", status="failed", started_at=t0)
    await _insert_call(pool, second, "9990000002", status="failed",
                       started_at=t0 + timedelta(minutes=5))
    await _insert_call(pool, first, "9990000003", status="failed",
                       started_at=t0 + timedelta(minutes=10))
    await _insert_call(pool, second, "9990000004")                       # не начат — не в счёт
    assert await store.failed_in_a_row(3) is True
    assert await store.unknown_in_a_row(3) is False

    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO adminbot.leadcall_pauses (paused_at, reason, resumed_at) "
                           "VALUES ($1, 'сбой', $2)", t0 + timedelta(minutes=11),
                           t0 + timedelta(minutes=20))
    assert await store.failed_in_a_row(3) is False                      # до снятия — не в счёт
    for n, minutes in ((5, 21), (6, 26), (7, 31)):
        await _insert_call(pool, first if n % 2 else second, f"999000000{n}", status="done",
                           outcome="unknown", started_at=t0 + timedelta(minutes=minutes))
    assert await store.unknown_in_a_row(3) is True
    assert await store.failed_in_a_row(1) is False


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

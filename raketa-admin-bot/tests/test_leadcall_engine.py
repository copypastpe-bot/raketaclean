"""Цикл автообзвона: звонок автоинформатором, итог звонка, очередь и пауза робота.

ТЗ 2026-12-12, задача 2; ТЗ 2026-12-14 «таблица обзвона», задача 3. Нужен Postgres:
DSN в переменной TEST_DB_DSN, без него тесты пропускаются (как test_leadcall_store.py).
АТС — подделка `FakeInformer` (в сеть не ходит), часы управляемые: «сейчас» задаёт тест.
Проверка перед звонком читает `public.*` — урезанные наброски, как в
test_leadcall_store.py. Телефоны выдуманные (`7999000000N`).
"""

import asyncio
import dataclasses
import logging
import os
import random
from datetime import date, datetime
from pathlib import Path

import aiohttp
import pytest

from adminbot import db
from adminbot.amo.fields import MOSCOW_TZ
from adminbot.autocall.pbx import PbxError
from adminbot.config import Settings
from adminbot.leadcall.engine import (
    MAIL_LEADCALL_PAUSED, PRECALL_SKIPS_PER_TICK, LeadcallEngine)
from adminbot.leadcall.informer import ContactResult, InformerState
from adminbot.leadcall.store import PgLeadcallStore

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

P1, P2 = "9990000001", "9990000002"
# Папка записей — своя на каждый тест (`audio_dir`): робот проверяет файл перед звонком,
# подделка АТС файл не читает.
AUDIO_DIR = ""
AUDIO_FILES = ("raketa-1000_v3.wav", "test-7.wav", "test-8.wav")
TRUNK = "79040437523"


def msk(hour, minute=0, second=0, *, day=14):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=MOSCOW_TZ)


_BOT_TABLES = ("cleaning_orders", "leads", "clients", "orders", "staff")
_BOT_SCHEMA = """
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


@pytest.fixture
async def pool():
    pool = await db.create_pool(TEST_DB_DSN, min_size=1, max_size=2)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA IF EXISTS adminbot CASCADE")
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
        for table in _BOT_TABLES:
            await conn.execute(f"DROP TABLE IF EXISTS public.{table}")
        await conn.execute(_BOT_SCHEMA)
    try:
        yield pool
    finally:
        async with pool.acquire() as conn:
            for table in _BOT_TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS public.{table}")
        await pool.close()


@pytest.fixture(autouse=True)
def audio_dir(tmp_path, monkeypatch):
    """Папка записей с файлами кампаний тестов; `AUDIO_DIR` указывает на неё."""
    for name in AUDIO_FILES:
        (tmp_path / name).write_bytes(b"RIFF")
    monkeypatch.setitem(globals(), "AUDIO_DIR", str(tmp_path))
    return tmp_path


LABEL = "Автообзвон — 1 — лиды"


# Порция без кампании невозможна (миграция 024): кампания по имени, декабрьское предложение.
async def _campaign(pool, name=LABEL, *, call_until=date(2026, 12, 31), probe=False,
                    audio="raketa-1000_v3.wav"):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_campaigns "
            "(name, audio, bonus, bonus_expires_at, call_until, probe) "
            "VALUES ($1, $4, 1000, '2027-01-15 23:59:59+03', $2, $3) "
            "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id",
            name, call_until, probe, audio)


async def _day(pool, *, created_at, status="planned", phones=None, campaign_id=None):
    if campaign_id is None:
        campaign_id = await _campaign(pool)
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days "
            "(campaign_id, created_at, kind, count, label, phones, status) "
            "VALUES ($1, $2, 'phones', 0, '', $3, $4) RETURNING id",
            campaign_id, created_at, phones, status)


async def _call(pool, day_id, phone10, *, status="planned", started_at=None, probe=False):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_calls (day_id, phone10, status, started_at, probe) "
            "VALUES ($1, $2, $3, $4, $5) RETURNING id", day_id, phone10, status, started_at,
            probe)


async def _sql(pool, query, *args):
    async with pool.acquire() as conn:
        await conn.execute(query, *args)


async def _skip_reason(pool, call_id):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT skip_reason FROM adminbot.leadcall_calls WHERE id = $1", call_id)


async def _row(pool, call_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT status, informer_id, started_at, finished_at, answered, digit, outcome, "
            "deal_status, last_error FROM adminbot.leadcall_calls WHERE id = $1", call_id)


async def _day_status(pool, day_id):
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT status FROM adminbot.leadcall_days WHERE id = $1",
                                   day_id)


async def _call_ids(pool):
    async with pool.acquire() as conn:
        return [row["id"] for row in await conn.fetch(
            "SELECT id FROM adminbot.leadcall_calls ORDER BY id")]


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


class FakeInformer:
    """Подделка АТС: помнит, что создано и удалено; ответы задаёт тест."""

    def __init__(self):
        self.created = []
        self.deleted = []
        self.searched = []
        self.history_calls = []
        self.found = {}
        self.states = {}
        self.records = []
        self.create_error = None
        self.delete_error = None
        self.find_error = None
        self.history_error = None
        self.gateway_error = None
        self.gateway_asked = 0

    async def gateway_for(self, number):
        assert number == TRUNK
        self.gateway_asked += 1
        if self.gateway_error is not None:
            raise self.gateway_error
        return "gw-hash"

    async def create(self, *, name, phone11, audio_path, gateway, hours="(10:00-18:00)"):
        if self.create_error is not None:
            raise self.create_error
        self.created.append({"name": name, "phone11": phone11, "audio_path": audio_path,
                             "gateway": gateway})
        return f"inf-{len(self.created)}"

    async def get(self, informer_id):
        return self.states.get(informer_id, InformerState(status="PLAY", finished=[], awaiting=1))

    async def delete(self, informer_id):
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(informer_id)

    async def find_by_name(self, name):
        self.searched.append(name)
        if self.find_error is not None:
            raise self.find_error
        return self.found.get(name)

    async def history(self, *, since, until):
        self.history_calls.append((since, until))
        if self.history_error is not None:
            raise self.history_error
        return list(self.records)

    def finish(self, informer_id, *, success):
        self.states[informer_id] = InformerState(
            status="FINISH", finished=[ContactResult("79990000001", success, None)], awaiting=0)


GAP_SEC = 270       # пауза в тестах своя: боевой темп меняется словом владельца (Р-46)


def _settings(*, dry_run=False):
    return Settings(tg_token="t", owner_tg_id=1, bot_db_dsn="x", own_db_dsn="x",
                    amo_base_url="https://amo.example", amo_token="t",
                    leadcall_enabled=True, leadcall_dry_run=dry_run,
                    leadcall_audio_dir=AUDIO_DIR, leadcall_gap_sec=GAP_SEC)


def _engine(pool, informer, clock, *, dry_run=False):
    return LeadcallEngine(PgLeadcallStore(pool), informer, pool, FakeMail(),
                          _settings(dry_run=dry_run), bot_pool=pool,
                          rng=random.Random(1), now=clock)


def _pressed_record(phone10, digit, at):
    ts = int(at.timestamp())
    return {"accountcode": "outbound", "caller_id_number": "0000",
            "destination_number": "+7" + phone10, "gateway": TRUNK,
            "start_stamp": str(ts),
            "events": [{"type": "dtmf", "digit": digit, "timestamp": str(ts + 15)},
                       {"type": "transfer", "number": "5010"}]}


def _silent_record(phone10, at):
    """Робот дозвонился, ничего не нажали: телефон лида в `caller_id_number`."""
    return {"accountcode": "outbound", "caller_id_number": "+7" + phone10,
            "destination_number": "", "gateway": TRUNK,
            "start_stamp": str(int(at.timestamp())), "events": []}


# --- окно, пауза, автозвонок ---

async def test_no_call_before_10_and_from_18(pool):
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    second = await _call(pool, day, P2)
    fake, clock = FakeInformer(), Clock(msk(9, 59, 59))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert fake.created == []

    clock.at = msk(10)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1]

    fake.finish("inf-1", success=False)
    clock.at = msk(10, 1)
    await engine.tick()                        # первый звонок доведён: линия не ответила

    clock.at = msk(18)
    await engine.tick()
    assert len(fake.created) == 1
    assert (await _row(pool, second))["status"] == "planned"  # не сгорает — ждёт утра


async def test_no_new_call_from_17_58(pool):
    """Р-22 (2): АТС набирает через минуту, позже 17:58 звонок ушёл бы после 18:00."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(17, 58))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert fake.created == []
    assert (await _row(pool, first))["status"] == "planned"   # ждёт следующего утра

    clock.at = msk(17, 57, 59)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_waits_while_autocall_calling(pool):
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO adminbot.autocall_leads (lead_id, phone10, status) "
                           "VALUES (1, '9990000009', 'calling')")
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert fake.created == []

    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.autocall_leads SET status = 'done'")
    clock.at = msk(11, 0, 30)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_gap_between_calls(pool):
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    await _call(pool, day, P2)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    fake.finish("inf-1", success=False)
    clock.at = msk(11, 1)
    await engine.tick()                        # первый доведён, второй — не раньше паузы

    clock.at = msk(11, 4, 29)                  # 269 с после начала первого
    await engine.tick()
    assert len(fake.created) == 1

    clock.at = msk(11, 4, 30)                  # 270 с — пауза GAP_SEC
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1, "7" + P2]


async def test_call_uses_campaign_audio(pool):
    """Задача 4: запись звонка — файл кампании строки в папке записей."""
    first = await _day(pool, created_at=msk(8),
                       campaign_id=await _campaign(pool, "Тест — 7", audio="test-7.wav"))
    second = await _day(pool, created_at=msk(8, 5),
                        campaign_id=await _campaign(pool, "Тест — 8", audio="test-8.wav"))
    await _call(pool, first, P1)
    await _call(pool, second, P2)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    fake.finish("inf-1", success=False)
    clock.at = msk(11, 1)
    await engine.tick()
    clock.at = msk(11, 4, 30)
    await engine.tick()

    assert [(c["phone11"], c["audio_path"]) for c in fake.created] == [
        ("7" + P1, str(Path(AUDIO_DIR) / "test-7.wav")),
        ("7" + P2, str(Path(AUDIO_DIR) / "test-8.wav"))]


async def test_start_dialing_refused_logged(pool, caplog):
    """Кампанию сняли, пока шёл запрос шлюза: звонка нет, в логе — строка и причина."""
    campaign_id = await _campaign(pool)
    call = await _call(pool, await _day(pool, created_at=msk(8), campaign_id=campaign_id), P1)
    fake = FakeInformer()
    gateway_for = fake.gateway_for

    async def stopped_meanwhile(number):
        await _sql(pool, "UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                         "stopped_at = now() WHERE id = $1", campaign_id)
        return await gateway_for(number)

    fake.gateway_for = stopped_meanwhile
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")
    await _engine(pool, fake, Clock(msk(11))).tick()

    assert fake.created == [] and (await _row(pool, call))["status"] == "planned"
    assert (f"звонок №{call} на …0001 не начат — кампания снята или строка уже не в очереди"
            in caplog.text)
    assert P1 not in caplog.text


# --- итог звонка ---

async def test_unknown_after_10_minutes(pool):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    await _call(pool, day, P2)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    fake.finish("inf-1", success=True)
    clock.at = msk(11, 1)
    await engine.tick()
    assert (await _row(pool, first))["status"] == "waiting_history"

    clock.at = msk(11, 10, 59)
    await engine.tick()
    row = await _row(pool, first)
    assert row["status"] == "waiting_history"
    assert len(fake.created) == 1              # активный звонок не доведён — новый не начат

    clock.at = msk(11, 11)                     # 10 минут после конца звонка, записи нет
    await engine.tick()
    row = await _row(pool, first)
    assert (row["status"], row["outcome"], row["deal_status"]) == ("done", "unknown", None)
    assert row["answered"] is True
    assert fake.deleted == ["inf-1"]


async def test_restart_mid_call_no_second_call(pool):
    """Упали между намерением и ответом АТС: автоинформатор находится по имени."""
    day = await _day(pool, created_at=msk(8))
    stuck = await _call(pool, day, P1, status="dialing", started_at=msk(11))
    await _call(pool, day, P2)
    fake, clock = FakeInformer(), Clock(msk(11, 6))
    fake.found[f"Автообзвон {stuck}"] = "inf-old"
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert fake.created == []
    assert fake.searched == [f"Автообзвон {stuck}"]
    row = await _row(pool, stuck)
    assert (row["status"], row["informer_id"]) == ("dialing", "inf-old")


async def test_dialing_without_informer_not_found_fails(pool):
    day = await _day(pool, created_at=msk(8))
    stuck = await _call(pool, day, P1, status="dialing", started_at=msk(11))
    fake, clock = FakeInformer(), Clock(msk(11, 1))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    row = await _row(pool, stuck)
    assert (row["status"], row["last_error"]) == ("failed", "звонок не создан")
    assert fake.created == []


async def test_pressed_1_queues_deal(pool, tmp_path):
    """Заказ дня разбирается в том же проходе, звонок, «1» в истории → сделка в очередь."""
    (tmp_path / "raketa-1000_v3.wav").write_bytes(b"RIFF")   # запись кампании есть
    await _day(pool, created_at=msk(8), status="new", phones=[P1])
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    engine.settings = dataclasses.replace(engine.settings, leadcall_audio_dir=str(tmp_path))

    await engine.tick()
    [call_id] = await _call_ids(pool)
    assert fake.created == [{"name": f"Автообзвон {call_id}", "phone11": "7" + P1,
                             "audio_path": str(tmp_path / "raketa-1000_v3.wav"),
                             "gateway": "gw-hash"}]
    row = await _row(pool, call_id)
    assert (row["status"], row["informer_id"], row["started_at"]) == ("dialing", "inf-1", msk(11))

    fake.finish("inf-1", success=True)
    clock.at = msk(11, 1)
    await engine.tick()
    fake.records = [_pressed_record(P1, "1", msk(11, 0, 40))]
    clock.at = msk(11, 1, 30)
    await engine.tick()

    row = await _row(pool, call_id)
    assert (row["status"], row["outcome"], row["digit"], row["deal_status"]) == (
        "done", "pressed_1", "1", "queued")
    assert row["answered"] is True and row["finished_at"] == msk(11, 1)
    assert fake.history_calls[-1] == (msk(10, 59), msk(11, 1, 30))
    assert fake.deleted == ["inf-1"]


async def test_create_failure_marks_failed(pool):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    await _call(pool, day, P2)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = PbxError("auto-informers: bad audio")
    engine = _engine(pool, fake, clock)

    await engine.tick()
    row = await _row(pool, first)
    assert row["status"] == "failed" and "bad audio" in row["last_error"]

    fake.create_error = None
    clock.at = msk(11, 4, 30)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P2]


@pytest.mark.parametrize("no_answer", [asyncio.TimeoutError(),
                                       aiohttp.ServerDisconnectedError()])
async def test_create_timeout_keeps_dialing_and_finds_by_name(pool, no_answer):
    """АТС не ответила на создание: строка ждёт, следующий проход ищет звонок по имени."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = no_answer
    engine = _engine(pool, fake, clock)

    await engine.tick()
    row = await _row(pool, first)
    assert (row["status"], row["informer_id"], row["last_error"]) == ("dialing", None, None)

    fake.create_error = None
    fake.found[f"Автообзвон {first}"] = "inf-late"
    clock.at = msk(11, 0, 30)
    await engine.tick()
    assert (await _row(pool, first))["informer_id"] == "inf-late"

    fake.finish("inf-late", success=False)
    clock.at = msk(11, 1)
    await engine.tick()
    row = await _row(pool, first)
    assert (row["status"], row["outcome"]) == ("done", "no_answer")
    assert fake.created == [] and fake.deleted == ["inf-late"]


# --- зависший звонок: 15 минут без FINISH (Р-24 (1)) ---

@pytest.mark.parametrize("history_error", [None, PbxError("mongo_history: сбой")])
async def test_dialing_unknown_after_15_minutes(pool, history_error):
    """Звонок создан, FINISH нет 15 минут: один взгляд в историю; записи нет — «неизвестно»."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.history_error = history_error
    engine = _engine(pool, fake, clock)
    await engine.tick()                        # звонок создан, АТС его не доводит

    clock.at = msk(11, 14, 59)
    await engine.tick()
    assert (await _row(pool, first))["status"] == "dialing"
    assert fake.history_calls == []

    clock.at = msk(11, 15)
    await engine.tick()
    row = await _row(pool, first)
    assert (row["status"], row["outcome"], row["deal_status"]) == ("done", "unknown", None)
    assert fake.history_calls == [(msk(10, 59), msk(11, 15))]
    assert fake.deleted == ["inf-1"]


async def test_dialing_timeout_history_has_press(pool):
    """FINISH так и не пришёл, а в истории запись робота с «1» — нажатие не теряется."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    await engine.tick()

    fake.records = [_pressed_record(P1, "1", msk(11, 0, 40))]
    clock.at = msk(11, 15)
    await engine.tick()

    row = await _row(pool, first)
    assert (row["status"], row["outcome"], row["digit"], row["deal_status"]) == (
        "done", "pressed_1", "1", "queued")
    assert row["answered"] is True
    assert fake.history_calls == [(msk(10, 59), msk(11, 15))]
    assert fake.deleted == ["inf-1"]


async def test_dialing_timeout_history_without_press_unknown(pool):
    """FINISH нет 15 минут, в истории запись робота без нажатия — не доказательство: «неизвестно»."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    await engine.tick()

    fake.records = [_silent_record(P1, msk(11, 0, 40))]
    clock.at = msk(11, 15)
    await engine.tick()

    row = await _row(pool, first)
    assert (row["status"], row["outcome"], row["deal_status"]) == ("done", "unknown", None)
    assert row["finished_at"] == msk(11, 15)
    assert fake.deleted == ["inf-1"]


async def test_find_by_name_error_after_15_minutes_fails(pool):
    """Поиск по имени падает: до 15 минут — ждём, после — «звонок не создан» (ветка прежняя)."""
    day = await _day(pool, created_at=msk(8))
    stuck = await _call(pool, day, P1, status="dialing", started_at=msk(11))
    fake, clock = FakeInformer(), Clock(msk(11, 14, 59))
    fake.find_error = PbxError("auto-informers: сбой")
    engine = _engine(pool, fake, clock)

    with pytest.raises(PbxError):
        await engine.tick()
    assert (await _row(pool, stuck))["status"] == "dialing"

    clock.at = msk(11, 15)
    await engine.tick()
    row = await _row(pool, stuck)
    assert (row["status"], row["last_error"]) == ("failed", "звонок не создан")
    assert fake.history_calls == [] and fake.created == []


# --- сбои создания: пауза робота (Р-29, уточняет Р-22 (1)) и маска ---

P3, P4, P5 = "9990000003", "9990000004", "9990000005"


async def test_pause_after_three_failures(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4, P5)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    fake.create_error = PbxError("auto-informers: bad audio")
    await engine.tick()                        # сбой 1: АТС ответила ошибкой

    fake.create_error = asyncio.TimeoutError()
    clock.at = msk(11, 4, 30)
    await engine.tick()                        # АТС не ответила — ищем по имени
    clock.at = msk(11, 5)
    await engine.tick()                        # сбой 2: по имени не нашёлся — «звонок не создан»
    assert (await _row(pool, ids[1]))["last_error"] == "звонок не создан"
    assert engine.mail.sent == []

    fake.create_error = PbxError("auto-informers: bad audio")
    clock.at = msk(11, 9)
    await engine.tick()                        # сбой 3 подряд — пауза всего робота

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "failed", "failed", "failed", "planned", "planned"]   # номера со сбоем — «звонили»
    assert engine.mail.sent == [(
        "⛔ Автообзвон на паузе: АТС три раза подряд не создала звонок. "
        "Ошибка: PbxError: auto-informers: bad audio. В очереди ждут: 2. "
        "Снять паузу — скажите агенту.", "leadcall_paused", ids[2])]
    assert await engine.store.active_pause() is not None
    assert await _day_status(pool, day) == "planned"

    fake.create_error = None
    for at in (msk(11, 13, 30), msk(10, day=15)):
        clock.at = at
        await engine.tick()                    # пауза — до слова владельца, и назавтра тоже
    assert fake.created == [] and len(engine.mail.sent) == 1


async def test_success_between_failures_resets(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4, P5)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    error = PbxError("auto-informers: bad audio")

    fake.create_error = error
    await engine.tick()                        # сбой
    fake.create_error = None
    clock.at = msk(11, 4, 30)
    await engine.tick()                        # успех: звонок создан
    fake.finish("inf-1", success=False)
    clock.at = msk(11, 5)
    await engine.tick()
    fake.create_error = error
    clock.at = msk(11, 9)
    await engine.tick()                        # сбой
    clock.at = msk(11, 13, 30)
    await engine.tick()                        # сбой

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "failed", "done", "failed", "failed", "planned"]
    assert engine.mail.sent == []
    assert await _day_status(pool, day) == "planned"


async def test_failures_count_across_campaigns(pool):
    """Р-29: счёт «подряд» — по всем кампаниям и порциям, а не по заказу дня."""
    old = await _day(pool, created_at=msk(8, day=13),
                     campaign_id=await _campaign(pool, "Другая кампания"))
    await _call(pool, old, P1, status="failed", started_at=msk(17, 0, day=13))
    await _call(pool, old, P2, status="failed", started_at=msk(17, 5, day=13))
    today = await _day(pool, created_at=msk(8))
    first = await _call(pool, today, P3)
    second = await _call(pool, today, P4)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = PbxError("auto-informers: bad audio")
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert (await _row(pool, first))["status"] == "failed"
    assert (await _row(pool, second))["status"] == "planned"
    assert [kind for _, kind, _ in engine.mail.sent] == [MAIL_LEADCALL_PAUSED]


async def test_create_failure_error_masked_in_log_and_db(pool, caplog):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = PbxError("auto-informers: номер 79990000001 не принят")
    engine = _engine(pool, fake, clock)
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")

    await engine.tick()

    row = await _row(pool, first)
    assert row["status"] == "failed"
    assert row["last_error"] == "PbxError: auto-informers: номер …0001 не принят"
    assert "не создан" in caplog.text and "…0001" in caplog.text
    assert "9990000001" not in caplog.text


async def test_no_answer_trace_masked_in_log(pool, caplog):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = asyncio.TimeoutError("таймаут номер 79990000001")
    engine = _engine(pool, fake, clock)
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")

    await engine.tick()

    assert "АТС не ответила" in caplog.text and "…0001" in caplog.text
    assert "9990000001" not in caplog.text
    assert (await _row(pool, first))["status"] == "dialing"


# --- шлюз АТС не получен: пауза без сжигания номеров (Р-29, уточняет Р-22: «сломан ключ») ---

async def test_pause_after_three_gateway_failures(pool, caplog):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3)]
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.gateway_error = PbxError("trunks/get.json: транк 79040437523 не найден")
    engine = _engine(pool, fake, clock)
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")

    await engine.tick()                        # сбой 1: номер не тронут
    clock.at = msk(11, 4, 30)
    await engine.tick()                        # сбой 2: через паузу между звонками
    assert [(await _row(pool, i))["status"] for i in ids] == ["planned"] * 3
    assert engine.mail.sent == []
    clock.at = msk(11, 9)
    await engine.tick()                        # сбой 3 подряд — пауза робота

    rows = [await _row(pool, i) for i in ids]
    assert [row["status"] for row in rows] == ["planned"] * 3
    assert all(row["started_at"] is None for row in rows)
    assert fake.gateway_asked == 3 and fake.created == []
    assert engine.mail.sent == [(
        "⛔ Автообзвон на паузе: АТС не даёт создать звонок (ключ или номер обзвона). "
        "Ошибка: PbxError: trunks/get.json: транк …7523 не найден. В очереди ждут: 3. "
        "Снять паузу — скажите агенту.", "leadcall_paused", ids[0])]
    assert "9040437523" not in caplog.text

    fake.gateway_error = None
    clock.at = msk(11, 13, 30)
    await engine.tick()                        # пауза: шлюз не спрашиваем
    assert fake.gateway_asked == 3 and fake.created == [] and len(engine.mail.sent) == 1

    fake.gateway_error = PbxError("trunks/get.json: сбой")
    await _sql(pool, "UPDATE adminbot.leadcall_pauses SET resumed_at = $1 "
                     "WHERE resumed_at IS NULL", msk(11, 14))   # агент снял паузу
    clock.at = msk(11, 18)
    await engine.tick()                        # после паузы счёт шлюза с нуля: сбой 1
    assert fake.gateway_asked == 4 and len(engine.mail.sent) == 1


async def test_gateway_failure_waits_gap(pool):
    """Сбой шлюза — попытка звонка: следующая попытка не раньше паузы между звонками."""
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3)]
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.gateway_error = PbxError("trunks/get.json: сбой")
    engine = _engine(pool, fake, clock)

    await engine.tick()                        # сбой 1 в 11:00:00
    for at in (msk(11, 0, 30), msk(11, 2), msk(11, 4, 29)):
        clock.at = at
        await engine.tick()                    # пауза 270 с не вышла — шлюз не спрашиваем
    assert fake.gateway_asked == 1
    clock.at = msk(11, 4, 30)
    await engine.tick()                        # сбой 2: пауза вышла
    clock.at = msk(11, 8, 59)
    await engine.tick()                        # рано
    assert fake.gateway_asked == 2 and engine.mail.sent == []
    clock.at = msk(11, 9)
    await engine.tick()                        # сбой 3 подряд — пауза робота

    assert fake.gateway_asked == 3
    assert [(await _row(pool, i))["status"] for i in ids] == ["planned"] * 3
    assert [kind for _, kind, _ in engine.mail.sent] == [MAIL_LEADCALL_PAUSED]


async def test_gateway_success_resets(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    error = PbxError("trunks/get.json: сбой")

    fake.gateway_error = error
    await engine.tick()                        # сбой 1
    clock.at = msk(11, 4, 30)
    await engine.tick()                        # сбой 2
    fake.gateway_error = None
    clock.at = msk(11, 9)
    await engine.tick()                        # успех: звонок создан, счёт с нуля
    fake.finish("inf-1", success=False)
    clock.at = msk(11, 9, 30)
    await engine.tick()                        # итог звонка
    fake.gateway_error = error
    clock.at = msk(11, 13, 30)
    await engine.tick()                        # сбой 1
    clock.at = msk(11, 18)
    await engine.tick()                        # сбой 2

    assert fake.gateway_asked == 5
    assert [(await _row(pool, i))["status"] for i in ids] == ["done", "planned", "planned"]
    assert engine.mail.sent == []
    assert await _day_status(pool, day) == "planned"


# --- три «неизвестно» подряд: пауза робота (Р-29, уточняет Р-24 (2)) ---

async def test_pause_after_three_unknown(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4, P5)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()                        # звонок 1 — FINISH не придёт
    clock.at = msk(11, 15)
    await engine.tick()                        # неизвестно 1: 15 минут без FINISH
    clock.at = msk(11, 15, 30)
    await engine.tick()                        # звонок 2
    fake.finish("inf-2", success=True)
    clock.at = msk(11, 16)
    await engine.tick()                        # линия ответила — ждём историю
    clock.at = msk(11, 26)
    await engine.tick()                        # неизвестно 2: 10 минут без записи
    assert engine.mail.sent == []
    clock.at = msk(11, 26, 30)
    await engine.tick()                        # звонок 3
    clock.at = msk(11, 41, 30)
    await engine.tick()                        # неизвестно 3 подряд — пауза робота

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "done", "done", "done", "planned", "planned"]
    assert engine.mail.sent == [(
        "⛔ Автообзвон на паузе: АТС три звонка подряд не довела до итога. "
        "В очереди ждут: 2. Снять паузу — скажите агенту.", "leadcall_paused", ids[2])]
    assert await _day_status(pool, day) == "planned"

    clock.at = msk(11, 46)
    await engine.tick()
    assert len(fake.created) == 3 and len(engine.mail.sent) == 1


async def test_answered_between_unknown_resets(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4, P5)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()                        # звонок 1
    clock.at = msk(11, 15)
    await engine.tick()                        # неизвестно
    clock.at = msk(11, 15, 30)
    await engine.tick()                        # звонок 2
    fake.finish("inf-2", success=True)
    clock.at = msk(11, 16)
    await engine.tick()                        # линия ответила — ждём историю
    fake.records = [_silent_record(P2, msk(11, 15, 40))]
    clock.at = msk(11, 16, 30)
    await engine.tick()                        # робот в истории без нажатия — «ответила»
    fake.records = []
    clock.at = msk(11, 20)
    await engine.tick()                        # звонок 3
    clock.at = msk(11, 35)
    await engine.tick()                        # неизвестно
    clock.at = msk(11, 35, 30)
    await engine.tick()                        # звонок 4
    clock.at = msk(11, 50, 30)
    await engine.tick()                        # неизвестно

    assert [(await _row(pool, i))["outcome"] for i in ids] == [
        "unknown", "answered", "unknown", "unknown", None]
    assert (await _row(pool, ids[4]))["status"] == "planned"
    assert engine.mail.sent == []


async def test_pause_counts_only_after_resume(pool):
    """Пауза снята агентом: сбои до снятия не считаются, одиночный сбой паузу не ставит."""
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4, P5)]
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.create_error = PbxError("auto-informers: bad audio")
    engine = _engine(pool, fake, clock)
    for at in (msk(11), msk(11, 4, 30), msk(11, 9)):
        clock.at = at
        await engine.tick()                    # три сбоя подряд — пауза
    assert len(engine.mail.sent) == 1

    await _sql(pool, "UPDATE adminbot.leadcall_pauses SET resumed_at = $1 "
                     "WHERE resumed_at IS NULL", msk(12))      # агент снял паузу
    clock.at = msk(12, 0, 30)
    await engine.tick()                        # сбой после снятия — первый, паузы нет
    assert (await _row(pool, ids[3]))["status"] == "failed"
    assert await engine.store.active_pause() is None and len(engine.mail.sent) == 1

    fake.create_error = None
    clock.at = msk(12, 5)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P5]


async def test_pause_set_when_queue_count_fails(pool, caplog):
    """Очередь не посчиталась — пауза всё равно стоит, письмо уходит без слов про очередь.

    Счётчики сбоев обнуляются при любом ответе `pause()`: и когда пауза поставлена,
    и когда она уже стояла (тогда — молча, без второго письма и без подсчёта очереди).
    """
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    engine = _engine(pool, FakeInformer(), Clock(msk(11)))
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")
    counted = []

    async def broken():
        counted.append(1)
        raise ConnectionError("база недоступна, номер 79990000001")

    engine.store.waiting_count = broken
    engine._gateway_failures = engine._precall_failures = 2
    await engine._pause("АТС три звонка подряд не довела до итога", 7)

    assert await engine.store.active_pause() is not None
    assert (engine._gateway_failures, engine._precall_failures) == (0, 0)
    assert engine.mail.sent == [(
        "⛔ Автообзвон на паузе: АТС три звонка подряд не довела до итога. "
        "Снять паузу — скажите агенту.", MAIL_LEADCALL_PAUSED, 7)]
    assert "ConnectionError" in caplog.text and "…0001" in caplog.text
    assert "9990000001" not in caplog.text

    engine._gateway_failures = engine._precall_failures = 2
    await engine._pause("АТС три звонка подряд не довела до итога", 8)   # пауза уже стоит
    assert (engine._gateway_failures, engine._precall_failures) == (0, 0)
    assert len(engine.mail.sent) == 1 and len(counted) == 1


# --- файл записи — перед каждым звонком, до шлюза (ответ владельца 15.12) ---

async def _no_audio_pauses(pool, call, fake, engine, audio):
    """Пауза сразу, до шлюза и до `start_dialing`: номер `planned`, сбоев АТС нет."""
    row = await _row(pool, call)
    assert (row["status"], row["started_at"]) == ("planned", None)
    assert fake.gateway_asked == 0 and fake.created == []
    assert engine.mail.sent == [(
        f"⛔ Автообзвон на паузе: нет файла записи {audio}. В очереди ждут: 1. "
        "Снять паузу — скажите агенту.", MAIL_LEADCALL_PAUSED, call)]
    assert await engine.store.active_pause() is not None
    assert await engine.store.failed_in_a_row(1) is False


@pytest.mark.parametrize("probe", [False, True])
async def test_missing_audio_pauses_before_call(pool, probe):
    """Файла записи нет — пауза робота; и для пробной строки."""
    day = await _day(pool, created_at=msk(8), campaign_id=await _campaign(
        pool, "Без записи", probe=probe, audio="missing.wav"))
    call = await _call(pool, day, P1, probe=probe)
    fake = FakeInformer()
    engine = _engine(pool, fake, Clock(msk(11)))

    await engine.tick()

    await _no_audio_pauses(pool, call, fake, engine, "missing.wav")


async def test_unreadable_audio_pauses_before_call(pool, audio_dir):
    """Файл записи есть, но не читается — то же, что нет файла (M1 итогового ревью)."""
    locked = audio_dir / "locked.wav"
    locked.write_bytes(b"RIFF")
    locked.chmod(0)
    day = await _day(pool, created_at=msk(8), campaign_id=await _campaign(
        pool, "Запись не читается", audio="locked.wav"))
    call = await _call(pool, day, P1)
    fake = FakeInformer()
    engine = _engine(pool, fake, Clock(msk(11)))

    await engine.tick()

    await _no_audio_pauses(pool, call, fake, engine, "locked.wav")


# --- очередь: не сгорает, «звоним до», снятие, дни «не звоним» (ТЗ 2026-12-14, задача 3) ---

async def test_planned_survive_end_of_day(pool):
    """Строки planned переживают 18:00 и полночь и звонятся утром."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(18, 5))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert (await _row(pool, first))["status"] == "planned"
    clock.at = msk(0, 5, day=15)
    await engine.tick()
    assert (await _row(pool, first))["status"] == "planned"
    assert fake.created == []

    clock.at = msk(10, day=15)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1]
    assert (await _row(pool, first))["status"] == "dialing"


async def test_campaign_expired_after_call_until(pool):
    """«Звоним до» вчера — строки `expired`, звонка нет; «звоним до» сегодня — звоним."""
    over = await _day(pool, created_at=msk(8, day=13), campaign_id=await _campaign(
        pool, "Закончилась вчера", call_until=date(2026, 12, 13)))
    old = await _call(pool, over, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert (await _row(pool, old))["status"] == "expired"
    assert fake.created == []

    today = await _day(pool, created_at=msk(9), campaign_id=await _campaign(
        pool, "Сегодня последний день", call_until=date(2026, 12, 14)))
    fresh = await _call(pool, today, P2)
    clock.at = msk(11, 0, 30)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P2]
    assert (await _row(pool, fresh))["status"] == "dialing"


async def test_stopped_campaign_rows_removed(pool):
    """Кампанию сняли: её planned → `removed`, идущий звонок доводится как обычно."""
    campaign_id = await _campaign(pool)
    day = await _day(pool, created_at=msk(8), campaign_id=campaign_id)
    running = await _call(pool, day, P1, status="dialing", started_at=msk(10, 59))
    waiting = [await _call(pool, day, phone) for phone in (P2, P3)]
    await PgLeadcallStore(pool).set_informer(running, "inf-old")
    await _sql(pool, "UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                     "stopped_at = now() WHERE id = $1", campaign_id)
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.finish("inf-old", success=False)
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert [(await _row(pool, i))["status"] for i in waiting] == ["removed"] * 2
    row = await _row(pool, running)
    assert (row["status"], row["outcome"]) == ("done", "no_answer")
    clock.at = msk(11, 5)
    await engine.tick()
    assert fake.created == []


async def test_skip_day_no_calls(pool):
    """День «не звоним»: новый звонок не начинается, строки ждут следующего дня."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    await _sql(pool, "INSERT INTO adminbot.leadcall_skip_days (day, note) "
                     "VALUES ('2026-12-14', 'тест')")
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert fake.created == [] and fake.gateway_asked == 0
    assert (await _row(pool, first))["status"] == "planned"

    clock.at = msk(10, day=15)
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_skip_day_keeps_queue_untouched(pool):
    """День «не звоним»: очередь не убирается — строки отмечаются в первый рабочий день
    и попадают в его итог (уточнение владельца 14.12)."""
    over = await _day(pool, created_at=msk(8, day=12), campaign_id=await _campaign(
        pool, "Закончилась вчера", call_until=date(2026, 12, 13)))
    expired = await _call(pool, over, P1)
    stopped_id = await _campaign(pool, "Снята")
    removed = await _call(pool, await _day(pool, created_at=msk(8), campaign_id=stopped_id), P2)
    await _sql(pool, "UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                     "stopped_at = now() WHERE id = $1", stopped_id)
    await _sql(pool, "INSERT INTO adminbot.leadcall_skip_days (day, note) "
                     "VALUES ('2026-12-14', 'тест')")
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert [(await _row(pool, i))["status"] for i in (expired, removed)] == ["planned"] * 2

    clock.at = msk(9, day=15)                  # первый рабочий день, до окна звонков
    await engine.tick()
    assert [(await _row(pool, i))["status"] for i in (expired, removed)] == [
        "expired", "removed"]
    assert fake.created == []


async def test_stopped_numbers_moved_to_new_campaign_same_tick(pool):
    """I1 итогового ревью: агент снял кампанию и в том же проходе поставил её номера
    в новую. Очередь убирается до разбора порций: старые строки `removed`, «звонили»
    не считаются — новая порция ставит все номера."""
    old_id = await _campaign(pool, "Снята")
    old_day = await _day(pool, created_at=msk(8), campaign_id=old_id)
    old = [await _call(pool, old_day, phone) for phone in (P1, P2)]
    await _sql(pool, "UPDATE adminbot.leadcall_campaigns SET status = 'stopped', "
                     "stopped_at = now() WHERE id = $1", old_id)
    new_day = await _day(pool, created_at=msk(9), status="new", phones=[P1, P2],
                         campaign_id=await _campaign(pool, "Исправленная"))
    engine = _engine(pool, FakeInformer(), Clock(msk(9, 30)))   # до окна звонков

    await engine.tick()

    assert [(await _row(pool, i))["status"] for i in old] == ["removed"] * 2
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT phone10, status FROM adminbot.leadcall_calls "
                                "WHERE day_id = $1 ORDER BY phone10", new_day)
        skipped = await conn.fetchval(
            "SELECT skipped_count FROM adminbot.leadcall_days WHERE id = $1", new_day)
    assert [(r["phone10"], r["status"]) for r in rows] == [(P1, "planned"), (P2, "planned")]
    assert skipped == 0


async def test_skip_day_read_once_per_tick(pool):
    """День «не звоним» читается один раз за проход — и для уборки очереди, и для звонков."""
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    fake = FakeInformer()
    engine = _engine(pool, fake, Clock(msk(11)))
    asked = []
    read = engine.store.is_skip_day

    async def counted(day):
        asked.append(day)
        return await read(day)

    engine.store.is_skip_day = counted
    await engine.tick()

    assert asked == [date(2026, 12, 14)]
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


# --- проверка перед звонком (ТЗ 2026-12-14, задача 3) ---

async def _order(pool, order_id, *, phone=None, digits=None, created_at):
    await _sql(pool, "INSERT INTO public.orders (id, phone, phone_digits, created_at) "
                     "VALUES ($1, $2, $3, $4)", order_id, phone, digits, created_at)


async def test_precall_old_order_does_not_block(pool):
    """Заказ после постановки в очередь — пропуск `ordered`; старый заказ звонку не мешает.

    Пропуск паузу между звонками не тратит: следующая строка звонится в том же проходе.
    """
    day = await _day(pool, created_at=msk(8))                 # номера встали в очередь в 8:00
    ordered = await _call(pool, day, P1)
    client = await _call(pool, day, P2)
    await _order(pool, 1, digits="7" + P1, created_at=msk(9))            # заказал, пока ждал
    await _order(pool, 2, phone="+7" + P2, created_at=msk(12, day=1))    # заказ до постановки
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    row = await _row(pool, ordered)
    assert (row["status"], row["started_at"]) == ("skipped", None)
    assert await _skip_reason(pool, ordered) == "ordered"
    assert [c["phone11"] for c in fake.created] == ["7" + P2]
    assert (await _row(pool, client))["status"] == "dialing"


async def test_precall_cleaning_after_queue_skips(pool):
    """Уборка после постановки — пропуск `ordered`; уборка до постановки и удалённая — звоним."""
    day = await _day(pool, created_at=msk(8))                 # номера встали в очередь в 8:00
    ids = [await _call(pool, day, phone) for phone in (P1, P2)]
    for n, phone in enumerate((P1, P2), start=1):
        await _sql(pool, "INSERT INTO public.clients (id, phone, status) "
                         "VALUES ($1, $2, 'client')", n, "+7" + phone)
    # P1 — уборка, пока ждал; P2 — уборка до постановки и удалённая уборка после неё.
    await _sql(pool, "INSERT INTO public.cleaning_orders (id, client_id, created_at, deleted_at) "
                     "VALUES (1, 1, $1, NULL), (2, 2, $2, NULL), (3, 2, $1, $3)",
               msk(9), msk(12, day=1), msk(9, 30))
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert [(await _row(pool, i))["status"] for i in ids] == ["skipped", "dialing"]
    assert await _skip_reason(pool, ids[0]) == "ordered"
    assert [c["phone11"] for c in fake.created] == ["7" + P2]


async def test_precall_staff_optout_stop(pool):
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3, P4)]
    await _sql(pool, "INSERT INTO public.staff (id, phone) VALUES (1, $1)", "+7 " + P1)
    await _sql(pool, "INSERT INTO public.clients (id, phone, status, promo_opt_out) "
                     "VALUES (2, $1, 'client', true)", "8" + P2)
    await _sql(pool, "INSERT INTO public.leads (id, name, phone, promo_stop) "
                     "VALUES (3, $1, NULL, true)", "+7" + P3)          # телефон в поле «имя»
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "skipped", "skipped", "skipped", "dialing"]
    assert [await _skip_reason(pool, i) for i in ids] == ["staff", "opt_out", "stop", None]
    assert [c["phone11"] for c in fake.created] == ["7" + P4]


async def _booking(pool, event_id, *phones, day, status="done", kind="order"):
    await _sql(pool, "INSERT INTO adminbot.gcal_events "
                     "(event_id, kind, order_date, phone10, event_data, status) "
                     "VALUES ($1, $2, $3, $4, jsonb_build_object('phones', $5::text[]), $6)",
               event_id, kind, day, phones[0], list(phones), status)


async def test_precall_calendar_booking_skips(pool):
    """Запись в календаре на сегодня или позже — пропуск `booked`, по любому телефону записи."""
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2, P3)]
    await _booking(pool, "today", P1, day=date(2026, 12, 14))
    await _booking(pool, "second-phone", "9990009999", P2, day=date(2026, 12, 20))
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert [(await _row(pool, i))["status"] for i in ids] == ["skipped", "skipped", "dialing"]
    assert [await _skip_reason(pool, i) for i in ids] == ["booked", "booked", None]
    assert [c["phone11"] for c in fake.created] == ["7" + P3]


@pytest.mark.parametrize("booking", [
    {"day": date(2026, 12, 13)},                                # запись уже прошла
    {"day": date(2026, 12, 20), "status": "cancelled"},         # заказ отменён
    {"day": date(2026, 12, 20), "kind": "block"},               # не заказ: занятое время
])
async def test_precall_calendar_does_not_block(pool, booking):
    day = await _day(pool, created_at=msk(8))
    await _call(pool, day, P1)
    await _booking(pool, "event", P1, **booking)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()

    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_precall_skips_limited_per_tick(pool):
    """За проход — не больше 10 пропусков (решение координатора): остальное — следующим проходом."""
    assert PRECALL_SKIPS_PER_TICK == 10
    day = await _day(pool, created_at=msk(8))
    staff = [f"99900001{n:02d}" for n in range(PRECALL_SKIPS_PER_TICK + 1)]
    ids = [await _call(pool, day, phone) for phone in staff]
    await _call(pool, day, P1)
    for n, phone in enumerate(staff, start=1):
        await _sql(pool, "INSERT INTO public.staff (id, phone) VALUES ($1, $2)", n, "7" + phone)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert [(await _row(pool, i))["status"] for i in ids] == ["skipped"] * 10 + ["planned"]
    assert fake.created == [] and fake.gateway_asked == 0

    clock.at = msk(11, 0, 30)
    await engine.tick()                        # 11-й пропущен, следующий звонится
    assert (await _row(pool, ids[10]))["status"] == "skipped"
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_pause_finishes_active_call_without_precall(pool, monkeypatch):
    """На паузе идущий звонок доводится до итога; новый не начинается, проверка не вызывается."""
    asked = []

    async def precall(bot_pool, phone10, queued_at):
        asked.append(phone10)
        return "staff"

    monkeypatch.setattr("adminbot.leadcall.engine.precall_reason", precall)
    day = await _day(pool, created_at=msk(8))
    running = await _call(pool, day, P1, status="dialing", started_at=msk(10, 59))
    waiting = await _call(pool, day, P2)
    await PgLeadcallStore(pool).set_informer(running, "inf-old")
    await _sql(pool, "INSERT INTO adminbot.leadcall_pauses (reason) VALUES ('тест')")
    fake, clock = FakeInformer(), Clock(msk(11))
    fake.finish("inf-old", success=False)
    engine = _engine(pool, fake, clock)

    await engine.tick()
    row = await _row(pool, running)
    assert (row["status"], row["outcome"]) == ("done", "no_answer")

    clock.at = msk(11, 5)
    await engine.tick()
    assert (await _row(pool, waiting))["status"] == "planned"
    assert asked == [] and fake.created == [] and fake.gateway_asked == 0


async def test_probe_skips_precall(pool):
    """Пробная строка — мимо проверки (Р-29): номер владельца звонится, даже если он сотрудник."""
    probe_day = await _day(pool, created_at=msk(8), campaign_id=await _campaign(
        pool, "Проба владельца", probe=True))
    probe = await _call(pool, probe_day, P1, probe=True)
    await _sql(pool, "INSERT INTO public.staff (id, phone) VALUES (1, $1)", "7" + P1)
    await _order(pool, 1, digits="7" + P1, created_at=msk(9))
    fake, clock = FakeInformer(), Clock(msk(11))

    await _engine(pool, fake, clock).tick()

    assert (await _row(pool, probe))["status"] == "dialing"
    assert [c["phone11"] for c in fake.created] == ["7" + P1]


async def test_probe_called_first(pool):
    """Пробные строки — раньше всех: порция пробы, добавленная после обычной, звонится первой."""
    day = await _day(pool, created_at=msk(8))
    usual = [await _call(pool, day, phone) for phone in (P2, P3)]
    probe_day = await _day(pool, created_at=msk(9), campaign_id=await _campaign(
        pool, "Проба владельца", probe=True))
    probe = await _call(pool, probe_day, P1, probe=True)
    fake, clock = FakeInformer(), Clock(msk(11))

    await _engine(pool, fake, clock).tick()

    assert [c["phone11"] for c in fake.created] == ["7" + P1]
    assert (await _row(pool, probe))["status"] == "dialing"
    assert [(await _row(pool, i))["status"] for i in usual] == ["planned"] * 2


# --- база бота не читается при проверке перед звонком: четвёртый стоп-кран (14.12) ---

class FlakyPrecall:
    """Подмена `precall_reason`: по очереди отдаёт заданные итоги; исключение — бросает."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.asked = []

    async def __call__(self, bot_pool, phone10, queued_at):
        self.asked.append(phone10)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


async def test_pause_after_three_precall_failures(pool, monkeypatch, caplog):
    error = ConnectionRefusedError("база бота недоступна, номер 79990000001")
    precall = FlakyPrecall([error, error, error, error])
    monkeypatch.setattr("adminbot.leadcall.engine.precall_reason", precall)
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")

    for at in (msk(11), msk(11, 0, 30)):
        clock.at = at
        await engine.tick()                    # сбои 1 и 2: звонка нет, номер не тронут
    assert engine.mail.sent == []
    clock.at = msk(11, 1)
    await engine.tick()                        # сбой 3 подряд — пауза робота

    row = await _row(pool, first)
    assert (row["status"], row["started_at"]) == ("planned", None)
    assert fake.created == [] and fake.gateway_asked == 0
    assert engine.mail.sent == [(
        "⛔ Автообзвон на паузе: не читается база бота для проверки перед звонком. "
        "Ошибка: ConnectionRefusedError: база бота недоступна, номер …0001. "
        "В очереди ждут: 1. Снять паузу — скажите агенту.", "leadcall_paused", first)]
    assert "9990000001" not in caplog.text

    clock.at = msk(11, 1, 30)
    await engine.tick()                        # пауза: проверку не зовём
    assert len(precall.asked) == 3

    await _sql(pool, "UPDATE adminbot.leadcall_pauses SET resumed_at = $1 "
                     "WHERE resumed_at IS NULL", msk(11, 2))   # агент снял паузу
    clock.at = msk(11, 2, 30)
    await engine.tick()                        # после паузы счёт с нуля: сбой 1
    assert len(precall.asked) == 4 and len(engine.mail.sent) == 1
    assert await engine.store.active_pause() is None


async def test_precall_failures_reset_by_success(pool, monkeypatch):
    """Два сбоя проверки и успешная проверка — паузы нет, счёт с нуля."""
    error = ConnectionRefusedError("база бота недоступна")
    precall = FlakyPrecall([error, error, None, error, error])
    monkeypatch.setattr("adminbot.leadcall.engine.precall_reason", precall)
    day = await _day(pool, created_at=msk(8))
    ids = [await _call(pool, day, phone) for phone in (P1, P2)]
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)

    for at in (msk(11), msk(11, 0, 30), msk(11, 1)):
        clock.at = at
        await engine.tick()                    # сбой, сбой, успех — звонок P1
    assert [c["phone11"] for c in fake.created] == ["7" + P1]
    fake.finish("inf-1", success=False)
    clock.at = msk(11, 1, 30)
    await engine.tick()                        # итог звонка
    for at in (msk(11, 5, 30), msk(11, 6)):
        clock.at = at
        await engine.tick()                    # ещё два сбоя — после успеха их два, не четыре

    assert engine.mail.sent == [] and await engine.store.active_pause() is None
    assert (await _row(pool, ids[1]))["status"] == "planned"
    assert precall.outcomes == []


async def test_delete_failure_keeps_outcome(pool):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(11))
    engine = _engine(pool, fake, clock)
    await engine.tick()

    fake.finish("inf-1", success=False)
    fake.delete_error = PbxError("auto-informers/inf-1: сбой")
    clock.at = msk(11, 1)
    await engine.tick()

    row = await _row(pool, first)
    assert (row["status"], row["outcome"], row["answered"]) == ("done", "no_answer", False)
    assert row["finished_at"] == msk(11, 1)

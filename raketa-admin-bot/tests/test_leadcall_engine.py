"""Цикл автообзвона: звонок автоинформатором и итог звонка.

ТЗ 2026-12-12, задача 2. Нужен Postgres: DSN в переменной TEST_DB_DSN, без него
тесты пропускаются (как test_leadcall_store.py). АТС — подделка `FakeInformer`
(в сеть не ходит), часы управляемые: «сейчас» задаёт тест. Телефоны выдуманные
(`7999000000N`).
"""

import asyncio
import dataclasses
import logging
import os
import random
from datetime import datetime
from pathlib import Path

import aiohttp
import pytest

from adminbot import db
from adminbot.amo.fields import MOSCOW_TZ
from adminbot.autocall.pbx import PbxError
from adminbot.config import Settings
from adminbot.leadcall.engine import LeadcallEngine
from adminbot.leadcall.informer import ContactResult, InformerState
from adminbot.leadcall.store import PgLeadcallStore

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

P1, P2 = "9990000001", "9990000002"
AUDIO = "/opt/raketa-admin-bot/audio/test.wav"
TRUNK = "79040437523"


def msk(hour, minute=0, second=0, *, day=14):
    return datetime(2026, 12, day, hour, minute, second, tzinfo=MOSCOW_TZ)


@pytest.fixture
async def pool():
    pool = await db.create_pool(TEST_DB_DSN, min_size=1, max_size=2)
    async with pool.acquire() as conn:
        await conn.execute("DROP SCHEMA IF EXISTS adminbot CASCADE")
        for migration in MIGRATIONS:
            await conn.execute(migration.read_text())
    try:
        yield pool
    finally:
        await pool.close()


# Порция без кампании невозможна (миграция 024): кампания по метке, декабрьское предложение.
_CAMPAIGN_SQL = (
    "INSERT INTO adminbot.leadcall_campaigns (name, audio, bonus, bonus_expires_at, call_until) "
    "VALUES ($1, 'raketa-1000_v3.wav', 1000, '2027-01-15 23:59:59+03', '2026-12-31') "
    "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id")


async def _day(pool, *, created_at, status="planned", phones=None):
    async with pool.acquire() as conn:
        campaign_id = await conn.fetchval(_CAMPAIGN_SQL, "Автообзвон — 1 — лиды")
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days "
            "(campaign_id, created_at, kind, count, label, phones, status) "
            "VALUES ($1, $2, 'phones', 0, 'Автообзвон — 1 — лиды', $3, $4) RETURNING id",
            campaign_id, created_at, phones, status)


async def _call(pool, day_id, phone10, *, status="planned", started_at=None):
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_calls (day_id, phone10, status, started_at) "
            "VALUES ($1, $2, $3, $4) RETURNING id", day_id, phone10, status, started_at)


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


def _settings(*, dry_run=False):
    return Settings(tg_token="t", owner_tg_id=1, bot_db_dsn="x", own_db_dsn="x",
                    amo_base_url="https://amo.example", amo_token="t",
                    leadcall_enabled=True, leadcall_dry_run=dry_run,
                    leadcall_audio_path=AUDIO)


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
    assert (await _row(pool, second))["status"] == "not_reached"


async def test_no_new_call_from_17_58(pool):
    """Р-22 (2): АТС набирает через минуту, позже 17:58 звонок ушёл бы после 18:00."""
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    fake, clock = FakeInformer(), Clock(msk(17, 58))
    engine = _engine(pool, fake, clock)

    await engine.tick()
    assert fake.created == []
    assert (await _row(pool, first))["status"] == "planned"   # гаснет только в 18:00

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

    clock.at = msk(11, 4, 30)                  # 270 с — пауза LEADCALL_GAP_SEC по умолчанию
    await engine.tick()
    assert [c["phone11"] for c in fake.created] == ["7" + P1, "7" + P2]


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
                             "audio_path": AUDIO, "gateway": "gw-hash"}]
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


# --- сбои создания: стоп дня (Р-22 (1)) и маска ---

LABEL = "Автообзвон — 1 — лиды"
P3, P4, P5 = "9990000003", "9990000004", "9990000005"


async def test_three_create_failures_stop_day(pool):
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
    await engine.tick()                        # сбой 3 подряд — стоп дня

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "failed", "failed", "failed", "not_reached", "not_reached"]
    assert engine.mail.sent == [(
        f"⛔ Автообзвон «{LABEL}» остановлен: АТС три раза подряд не создала звонок. "
        "Ошибка: PbxError: auto-informers: bad audio. "
        "Оставшиеся номера (2) вернутся в следующие заказы.",
        "leadcall_day_stopped", day)]
    assert await _day_status(pool, day) == "stopped"          # Р-26 (1): строка в итоге дня

    fake.create_error = None
    clock.at = msk(11, 13, 30)
    await engine.tick()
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


async def test_failures_of_other_day_not_counted(pool):
    old = await _day(pool, created_at=msk(8, day=13))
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
    assert engine.mail.sent == []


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


# --- шлюз АТС не получен: стоп заказа без сжигания номеров (Р-22: «сломан ключ») ---

async def test_three_gateway_failures_stop_day_no_burn(pool, caplog):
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
    await engine.tick()                        # сбой 3 подряд — стоп заказа

    rows = [await _row(pool, i) for i in ids]
    assert [row["status"] for row in rows] == ["not_reached"] * 3
    assert all(row["started_at"] is None for row in rows)
    assert fake.gateway_asked == 3 and fake.created == []
    assert engine.mail.sent == [(
        f"⛔ Автообзвон «{LABEL}» остановлен: АТС не даёт создать звонок "
        "(ключ или номер обзвона). Ошибка: PbxError: trunks/get.json: транк …7523 не найден. "
        "Оставшиеся номера (3) вернутся в следующие заказы.",
        "leadcall_day_stopped_gateway", day)]
    assert await _day_status(pool, day) == "stopped"
    assert "9040437523" not in caplog.text

    fake.gateway_error = None
    clock.at = msk(11, 13, 30)
    await engine.tick()
    assert fake.created == [] and len(engine.mail.sent) == 1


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
    await engine.tick()                        # сбой 3 подряд — стоп заказа

    assert fake.gateway_asked == 3
    assert [(await _row(pool, i))["status"] for i in ids] == ["not_reached"] * 3
    assert [kind for _, kind, _ in engine.mail.sent] == ["leadcall_day_stopped_gateway"]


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


# --- три «неизвестно» подряд: стоп дня (Р-24 (2)) ---

async def test_three_unknown_stop_day(pool):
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
    await engine.tick()                        # неизвестно 3 подряд — стоп дня

    assert [(await _row(pool, i))["status"] for i in ids] == [
        "done", "done", "done", "not_reached", "not_reached"]
    assert engine.mail.sent == [(
        f"⛔ Автообзвон «{LABEL}» остановлен: АТС три звонка подряд не довела до итога. "
        "Оставшиеся номера (2) вернутся в следующие заказы.",
        "leadcall_day_stopped_unknown", day)]
    assert await _day_status(pool, day) == "stopped"          # Р-26 (1): строка в итоге дня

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


# --- конец дня ---

async def test_planned_become_not_reached_at_18(pool):
    day = await _day(pool, created_at=msk(8))
    first = await _call(pool, day, P1)
    second = await _call(pool, day, P2)
    done = await _call(pool, day, "9990000003", status="done", started_at=msk(11))
    fake, clock = FakeInformer(), Clock(msk(18))

    await _engine(pool, fake, clock).tick()

    assert [(await _row(pool, i))["status"] for i in (first, second, done)] == [
        "not_reached", "not_reached", "done"]
    later = await _day(pool, created_at=msk(8, day=15))
    await _call(pool, later, P1)               # номер снова доступен будущим заказам


async def test_planned_of_past_days_become_not_reached(pool):
    """Служба лежала в 18:00: вчерашние planned гаснут утром, сегодняшние ждут 10:00."""
    yesterday = await _day(pool, created_at=msk(8, day=13))
    today = await _day(pool, created_at=msk(8))
    old = await _call(pool, yesterday, P1)
    fresh = await _call(pool, today, P2)
    fake, clock = FakeInformer(), Clock(msk(9))

    await _engine(pool, fake, clock).tick()

    assert (await _row(pool, old))["status"] == "not_reached"
    assert (await _row(pool, fresh))["status"] == "planned"
    assert fake.created == []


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

"""amoCRM автообзвона: очередь сделок для нажавших «1» и метка в поле контакта.

ТЗ 2026-12-12, задача 3; ТЗ 2026-12-14 «таблица обзвона», задача 4: название сделки,
примечание и число метки — из кампании. Нужен Postgres: DSN в переменной TEST_DB_DSN, без него
тесты пропускаются (как test_leadcall_engine.py). amoCRM — подделка `FakeAmo`
из tests/fakes.py (в сеть не ходит), часы управляемые: «сейчас» задаёт тест.
Телефоны выдуманные (`7999000000N`).
"""

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from adminbot import db
from adminbot.amo import ids
from adminbot.amo.client import AmoError, Intent
from adminbot.amo.fields import MOSCOW_TZ
from adminbot.autocall.leads import AUTOCALL_TAGS, LEADCALL_TAG, PROMO_TAG
from adminbot.config import Settings
from adminbot.leadcall.crm import LeadcallCrm, note_text
from adminbot.leadcall.store import PgLeadcallStore
from adminbot.promo_callback.sync import FALLBACK_NAME
from tests.fakes import FakeAmo

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
pytestmark = pytest.mark.skipif(not TEST_DB_DSN, reason="TEST_DB_DSN не задан — нужен Postgres")

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "migrations").glob("*.sql"))

LABEL = "Автообзвон — 1 — лиды"
DEC_EXPIRES = datetime(2027, 1, 15, 23, 59, 59, tzinfo=MOSCOW_TZ)   # декабрьское предложение
P1, P2, P3 = "9990000001", "9990000002", "9990000003"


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


# Порция без кампании невозможна (миграция 024): по умолчанию — декабрьское предложение.
_CAMPAIGN_SQL = (
    "INSERT INTO adminbot.leadcall_campaigns (name, audio, bonus, bonus_expires_at, call_until) "
    "VALUES ($1, 'raketa-1000_v3.wav', $2, $3, '2026-12-31') "
    "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id")


async def _day(pool, campaign=LABEL, *, bonus=1000, bonus_expires_at=DEC_EXPIRES):
    async with pool.acquire() as conn:
        campaign_id = await conn.fetchval(_CAMPAIGN_SQL, campaign, bonus, bonus_expires_at)
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_days "
            "(campaign_id, created_at, kind, count, label, status) "
            "VALUES ($1, $2, 'phones', 0, '', 'planned') RETURNING id", campaign_id, msk(8))


def _dec_note(pressed_at):
    """Примечание декабрьской кампании по умолчанию (`_day` без параметров)."""
    return note_text(pressed_at, bonus=1000, bonus_expires_at=DEC_EXPIRES, campaign=LABEL)


async def _call(pool, day_id, phone10, *, outcome, deal_status=None, finished_at=None):
    """Строка законченного звонка; нажавшему «1» — сделка в очереди, как у задачи 2."""
    if outcome == "pressed_1" and deal_status is None:
        deal_status = "queued"
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO adminbot.leadcall_calls "
            "(day_id, phone10, status, outcome, started_at, finished_at, deal_status) "
            "VALUES ($1, $2, 'done', $3, $4, $5, $6) RETURNING id",
            day_id, phone10, outcome, msk(9), finished_at or msk(9, 1), deal_status)


async def _row(pool, call_id):
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT deal_status, deal_id, deal_created_at, metka_status, last_error "
            "FROM adminbot.leadcall_calls WHERE id = $1", call_id)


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


class CrmAmo(FakeAmo):
    """Общий двойник amoCRM плюс запись числового поля контакта."""

    async def set_contact_number_field(self, contact_id, *, field_id, value):
        self._maybe_fail("set_contact_number_field")
        self.calls.append(("set_contact_number_field", (contact_id, field_id, value)))
        return Intent(action="set_contact_number_field", entity="contact",
                      entity_id=contact_id,
                      payload={"custom_fields_values": [
                          {"field_id": field_id, "values": [{"value": value}]}]},
                      performed=not self.dry_run)


def _contact(contact_id, *phones):
    return {"id": contact_id, "custom_fields_values": [
        {"field_code": "PHONE", "values": [{"value": phone} for phone in phones]}]}


def _settings(*, dry_run=False):
    return Settings(tg_token="t", owner_tg_id=1, bot_db_dsn="x", own_db_dsn="x",
                    amo_base_url="https://amo.example", amo_token="t",
                    leadcall_enabled=True, leadcall_dry_run=dry_run)


def _crm(pool, amo, clock, mail=None, *, dry_run=False):
    return LeadcallCrm(PgLeadcallStore(pool), amo, pool, mail or FakeMail(),
                       _settings(dry_run=dry_run), now=clock)


# --- сделка ---

async def test_deal_fields_tags_source(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1", finished_at=msk(11, 58))
    amo = CrmAmo()
    amo.contacts = [_contact(501, "+7" + P1)]

    await _crm(pool, amo, Clock(msk(12))).tick()

    [lead] = amo.calls_of("create_lead")
    assert lead["name"] == LABEL                                   # название кампании
    assert lead["pipeline_id"] == ids.PIPELINE_PRIMARY
    assert lead["status_id"] == ids.PRIM_STAGE_NEW_LEAD           # «Новый лид»
    assert lead["contact_id"] == 501                               # найденный контакт
    assert lead["tags"] == [PROMO_TAG, LEADCALL_TAG]
    assert LEADCALL_TAG == "автообзвон" and LEADCALL_TAG not in AUTOCALL_TAGS
    assert ids.SOURCE_ENUM_ACTIVE_SALE == 892307
    assert lead["custom_fields"] == [
        {"field_id": ids.FIELD_SOURCE, "values": [{"enum_id": 892307}]}]   # «Активная продажа»
    assert amo.calls_of("create_contact") == []

    row = await _row(pool, call)
    assert row["deal_status"] == "created"
    assert row["deal_id"] is not None and row["deal_id"] in amo.leads
    assert row["deal_created_at"] == msk(12)
    assert amo.calls_of("add_note") == [(row["deal_id"], _dec_note(msk(11, 58)))]


def test_note_text_exact():
    expected = ("🤖 Автообзвон 14.12 12:05: нажал «1». Начислено 1000 бонусов до 15.01, "
                "кампания «Автообзвон — 1 — лиды».")
    assert _dec_note(msk(12, 5)) == expected
    # Оба времени — по Москве: 09:05 UTC — 12:05; 20:59:59 UTC 15.01 — 23:59:59 того же дня.
    assert note_text(datetime(2026, 12, 14, 9, 5, tzinfo=timezone.utc), bonus=1000,
                     bonus_expires_at=datetime(2027, 1, 15, 20, 59, 59, tzinfo=timezone.utc),
                     campaign=LABEL) == expected
    # 21:30 UTC 31.01 — уже 01.02 по Москве.
    assert note_text(msk(12, 5), bonus=500, campaign="Тест — 7",
                     bonus_expires_at=datetime(2027, 1, 31, 21, 30, tzinfo=timezone.utc)) == (
        "🤖 Автообзвон 14.12 12:05: нажал «1». Начислено 500 бонусов до 01.02, "
        "кампания «Тест — 7».")


async def test_deal_name_and_note_from_campaign(pool):
    """Задача 4: название сделки и примечание — из кампании строки."""
    day = await _day(pool, "Тест — 7", bonus=500,
                     bonus_expires_at=datetime(2027, 2, 1, 23, 59, 59, tzinfo=MOSCOW_TZ))
    call = await _call(pool, day, P1, outcome="pressed_1", finished_at=msk(11, 20, day=15))
    amo = CrmAmo()
    amo.contacts = [_contact(501, "+7" + P1)]

    await _crm(pool, amo, Clock(msk(11, 30, day=15))).tick()

    [lead] = amo.calls_of("create_lead")
    assert lead["name"] == "Тест — 7"
    row = await _row(pool, call)
    assert row["deal_status"] == "created"
    assert amo.calls_of("add_note") == [(row["deal_id"], (
        "🤖 Автообзвон 15.12 11:20: нажал «1». Начислено 500 бонусов до 01.02, "
        "кампания «Тест — 7»."))]


async def test_deal_gap_10_minutes(pool):
    day = await _day(pool)
    first = await _call(pool, day, P1, outcome="pressed_1")
    second = await _call(pool, day, P2, outcome="pressed_1")
    amo, clock = CrmAmo(), Clock(msk(12))
    crm = _crm(pool, amo, clock)

    await crm.tick()
    assert len(amo.calls_of("create_lead")) == 1
    # Контакта с этим номером нет — заводится новый с запасным именем.
    assert amo.calls_of("create_contact") == [(FALLBACK_NAME, "+7" + P1)]
    assert (await _row(pool, first))["deal_status"] == "created"

    clock.at = msk(12, 9, 59)
    await crm.tick()
    assert len(amo.calls_of("create_lead")) == 1
    assert (await _row(pool, second))["deal_status"] == "queued"

    clock.at = msk(12, 10)
    await crm.tick()
    assert len(amo.calls_of("create_lead")) == 2
    assert (await _row(pool, second))["deal_status"] == "created"


async def test_no_deal_while_autocall_calling(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO adminbot.autocall_leads (lead_id, phone10, status) "
                           "VALUES (1, '9990000009', 'calling')")
    amo, clock = CrmAmo(), Clock(msk(12))
    crm = _crm(pool, amo, clock)

    await crm.tick()
    assert amo.calls_of("create_lead") == []
    assert (await _row(pool, call))["deal_status"] == "queued"

    async with pool.acquire() as conn:
        await conn.execute("UPDATE adminbot.autocall_leads SET status = 'done'")
    clock.at = msk(12, 0, 30)
    await crm.tick()
    assert len(amo.calls_of("create_lead")) == 1


async def test_no_deal_after_20_until_10(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock = CrmAmo(), Clock(msk(20))
    crm = _crm(pool, amo, clock)

    await crm.tick()
    clock.at = msk(23, 30)
    await crm.tick()
    clock.at = msk(9, 59, 59, day=15)
    await crm.tick()
    assert amo.calls_of("create_lead") == []
    assert (await _row(pool, call))["deal_status"] == "queued"

    clock.at = msk(10, day=15)
    await crm.tick()
    assert len(amo.calls_of("create_lead")) == 1
    assert (await _row(pool, call))["deal_status"] == "created"


async def test_retry_after_crash_no_second_deal(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock = CrmAmo(), Clock(msk(12))
    amo.fail_on = "add_note"

    await _crm(pool, amo, clock).tick()
    row = await _row(pool, call)
    assert len(amo.calls_of("create_lead")) == 1
    assert row["deal_id"] is not None and row["deal_created_at"] == msk(12)
    assert row["deal_status"] == "queued"            # сделка есть, примечания нет
    assert "add_note" in row["last_error"]

    # Перезапуск службы: новый объект, память о сбоях пуста. 10-минутная пауза
    # к строке со сделкой не применяется — только примечание, второй сделки нет.
    amo.fail_on = None
    clock.at = msk(12, 0, 30)
    await _crm(pool, amo, clock).tick()
    row = await _row(pool, call)
    assert len(amo.calls_of("create_lead")) == 1
    assert amo.calls_of("add_note") == [(row["deal_id"], _dec_note(msk(9, 1)))]
    assert row["deal_status"] == "created" and row["last_error"] is None


async def test_deal_three_failures_owner_message(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock, mail = CrmAmo(), Clock(msk(12)), FakeMail()

    async def broken_create_lead(**fields):
        raise AmoError(400, "телефон 79990000001 уже занят")

    amo.create_lead = broken_create_lead
    crm = _crm(pool, amo, clock, mail)

    for second in (0, 30):
        clock.at = msk(12, 0, second)
        await crm.tick()
        row = await _row(pool, call)
        assert row["deal_status"] == "queued" and mail.sent == []
    assert row["last_error"] == "amoCRM 400: телефон …0001 уже занят"   # телефон маской

    clock.at = msk(12, 1)
    await crm.tick()
    row = await _row(pool, call)
    assert row["deal_status"] == "failed"
    assert "79990000001" not in row["last_error"]
    [(text, _kind, ref)] = mail.sent
    assert text == ("Автообзвон: не завёл сделку по +79990000001 — позвоните сами. "
                    "Ошибка: amoCRM 400: телефон …0001 уже занят")
    assert ref == call

    clock.at = msk(12, 20)
    await crm.tick()                                  # сдался — больше не пробует
    assert len(mail.sent) == 1


async def test_note_fails_three_times_deal_kept_no_owner_message(pool, caplog):
    """Сделка есть, примечание не записалось трижды: `created`, владельцу не пишем."""
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock, mail = CrmAmo(), Clock(msk(12)), FakeMail()
    amo.fail_on = "add_note"
    crm = _crm(pool, amo, clock, mail)
    caplog.set_level(logging.INFO, logger="adminbot.leadcall")

    for second in (0, 30):
        clock.at = msk(12, 0, second)
        await crm.tick()
        row = await _row(pool, call)
        assert row["deal_status"] == "queued" and row["deal_id"] is not None

    clock.at = msk(12, 1)
    await crm.tick()
    row = await _row(pool, call)
    assert row["deal_status"] == "created" and row["deal_id"] in amo.leads
    assert len(amo.calls_of("create_lead")) == 1
    assert mail.sent == []                            # иначе позвонят двое
    assert f"#{row['deal_id']}" in caplog.text and "…0001" in caplog.text
    assert "9990000001" not in caplog.text

    amo.fail_on = None
    clock.at = msk(12, 1, 30)
    await crm.tick()                                  # сдался — примечание больше не пробует
    assert amo.calls_of("add_note") == [] and mail.sent == []


async def test_save_deal_fails_once_no_second_deal(pool):
    """Сделка заведена, номер в базу не записался: повтор пишет номер, второй сделки нет."""
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock = CrmAmo(), Clock(msk(12))
    store = PgLeadcallStore(pool)
    real_save_deal = store.save_deal
    broken = [RuntimeError("база недоступна")]

    async def flaky_save_deal(call_id, deal_id, created_at):
        if broken:
            raise broken.pop()
        await real_save_deal(call_id, deal_id, created_at)

    store.save_deal = flaky_save_deal
    crm = LeadcallCrm(store, amo, pool, FakeMail(), _settings(), now=clock)

    await crm.tick()
    row = await _row(pool, call)
    assert len(amo.calls_of("create_lead")) == 1
    assert (row["deal_status"], row["deal_id"]) == ("queued", None)

    clock.at = msk(12, 0, 30)
    await crm.tick()
    row = await _row(pool, call)
    assert len(amo.calls_of("create_lead")) == 1
    assert row["deal_id"] in amo.leads and row["deal_status"] == "created"
    assert row["deal_created_at"] == msk(12)          # когда сделку завели, а не когда записали
    assert amo.calls_of("add_note") == [(row["deal_id"], _dec_note(msk(9, 1)))]


def _flaky_final_status(store, **final):
    """Запись итога (`deal_status`/`metka_status` = failed) в базу падает один раз."""
    real_set_crm_status = store.set_crm_status
    broken = [RuntimeError("база недоступна")]

    async def set_crm_status(call_id, **fields):
        if broken and all(fields.get(key) == value for key, value in final.items()):
            raise broken.pop()
        await real_set_crm_status(call_id, **fields)

    store.set_crm_status = set_crm_status


async def test_deal_failed_status_not_saved_no_new_amo_request(pool):
    day = await _day(pool)
    call = await _call(pool, day, P1, outcome="pressed_1")
    amo, clock, mail = CrmAmo(), Clock(msk(12)), FakeMail()
    attempts = []

    async def broken_create_lead(**fields):
        attempts.append(fields)
        raise AmoError(400, "сделка не создана")

    amo.create_lead = broken_create_lead
    store = PgLeadcallStore(pool)
    _flaky_final_status(store, deal_status="failed")
    crm = LeadcallCrm(store, amo, pool, mail, _settings(), now=clock)

    for second in (0, 30, 59):
        clock.at = msk(12, 0, second)
        await crm.tick()
    assert len(attempts) == 3
    assert (await _row(pool, call))["deal_status"] == "queued"     # итог не записался
    assert mail.sent == []
    amo_calls = list(amo.calls)

    clock.at = msk(12, 1, 30)
    await crm.tick()                                  # только запись итога, amoCRM не зовём
    assert len(attempts) == 3 and amo.calls == amo_calls
    assert (await _row(pool, call))["deal_status"] == "failed"
    assert len(mail.sent) == 1


# --- метка в «Бонусных баллах» контакта: число бонусов кампании ---

async def test_metka_all_contacts(pool):
    day = await _day(pool)
    answered = await _call(pool, day, P1, outcome="answered")
    pressed_2 = await _call(pool, day, P3, outcome="pressed_2")
    amo = CrmAmo()
    amo.contacts = [_contact(601, "+7" + P1), _contact(602, "8" + P1, "+79990000099"),
                    _contact(603, "+7 (999) 000-00-01"), _contact(604, "+7" + P2),
                    _contact(605, "+7" + P3)]

    await _crm(pool, amo, Clock(msk(21))).tick()      # у метки окна нет

    assert amo.calls_of("set_contact_number_field") == [
        (601, ids.FIELD_CONTACT_BONUS, 1000), (602, ids.FIELD_CONTACT_BONUS, 1000),
        (603, ids.FIELD_CONTACT_BONUS, 1000), (605, ids.FIELD_CONTACT_BONUS, 1000)]
    assert ids.FIELD_CONTACT_BONUS == 1407397
    assert (await _row(pool, answered))["metka_status"] == "done"
    assert (await _row(pool, pressed_2))["metka_status"] == "done"
    assert amo.calls_of("create_lead") == []


async def test_metka_uses_campaign_bonus(pool):
    """Задача 4: в «Бонусных баллах» контакта — бонусы кампании строки, а не 1000."""
    day = await _day(pool, "Тест — 7", bonus=500,
                     bonus_expires_at=datetime(2027, 2, 1, 23, 59, 59, tzinfo=MOSCOW_TZ))
    call = await _call(pool, day, P1, outcome="answered")
    amo = CrmAmo()
    amo.contacts = [_contact(611, "+7" + P1)]

    await _crm(pool, amo, Clock(msk(12))).tick()

    assert amo.calls_of("set_contact_number_field") == [(611, ids.FIELD_CONTACT_BONUS, 500)]
    assert (await _row(pool, call))["metka_status"] == "done"


async def test_metka_not_for_pressed_1_or_no_answer(pool):
    day = await _day(pool)
    calls = [await _call(pool, day, P1, outcome="pressed_1", deal_status="created"),
             await _call(pool, day, P2, outcome="no_answer"),
             await _call(pool, day, P3, outcome="unknown")]
    amo = CrmAmo()
    amo.contacts = [_contact(701, "+7" + P1), _contact(702, "+7" + P2), _contact(703, "+7" + P3)]

    await _crm(pool, amo, Clock(msk(12))).tick()

    assert amo.calls_of("set_contact_number_field") == []
    for call in calls:
        assert (await _row(pool, call))["metka_status"] is None


async def test_metka_no_contact_and_failed_after_three(pool):
    day = await _day(pool)
    lonely = await _call(pool, day, P1, outcome="answered")
    broken = await _call(pool, day, P2, outcome="pressed_2")
    amo, clock, mail = CrmAmo(), Clock(msk(12)), FakeMail()
    amo.contacts = [_contact(801, "+7" + P2)]
    amo.fail_on = "set_contact_number_field"
    crm = _crm(pool, amo, clock, mail)

    await crm.tick()
    assert (await _row(pool, lonely))["metka_status"] == "no_contact"
    assert (await _row(pool, broken))["metka_status"] is None

    for second in (30, 59):
        clock.at = msk(12, 0, second)
        await crm.tick()
    row = await _row(pool, broken)
    assert row["metka_status"] == "failed" and "set_contact_number_field" in row["last_error"]
    assert mail.sent == []                            # о метке владельцу не пишем


async def test_metka_failed_status_not_saved_no_new_amo_request(pool):
    day = await _day(pool)
    call = await _call(pool, day, P2, outcome="answered")
    amo, clock = CrmAmo(), Clock(msk(12))
    amo.contacts = [_contact(801, "+7" + P2)]
    amo.fail_on = "set_contact_number_field"
    store = PgLeadcallStore(pool)
    _flaky_final_status(store, metka_status="failed")
    crm = LeadcallCrm(store, amo, pool, FakeMail(), _settings(), now=clock)

    for second in (0, 30, 59):
        clock.at = msk(12, 0, second)
        await crm.tick()
    assert len(amo.calls_of("find_contacts_by_phone")) == 3
    assert (await _row(pool, call))["metka_status"] is None         # итог не записался

    clock.at = msk(12, 1, 30)
    await crm.tick()                                  # только запись итога, amoCRM не зовём
    assert len(amo.calls_of("find_contacts_by_phone")) == 3
    assert (await _row(pool, call))["metka_status"] == "failed"


async def test_rehearsal_touches_nothing(pool):
    day = await _day(pool)
    deal = await _call(pool, day, P1, outcome="pressed_1")
    metka = await _call(pool, day, P2, outcome="answered")
    amo = CrmAmo(dry_run=True)
    amo.contacts = [_contact(901, "+7" + P1), _contact(902, "+7" + P2)]

    await _crm(pool, amo, Clock(msk(12)), dry_run=True).tick()

    assert amo.calls == []
    assert (await _row(pool, deal))["deal_status"] == "queued"
    assert (await _row(pool, metka))["metka_status"] is None

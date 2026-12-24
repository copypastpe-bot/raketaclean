"""Уборка: перед подтверждением спрашиваем ДР клиента, как в химчистке.

ТЗ 2026-12-24 «ДР в уборке»: у химчистки мастер видит шаг `maybe_bday`
(bot.py), у уборки его не было — клиенты уборки оставались без ДР и не
получали поздравление и 300 бонусов (их начисляет общий `run_birthday_jobs`).
Вопрос — только если ДР в базе нет; «-» пропускает; ответ ДД.ММ сохраняется
строкой ISO с условным 2000 годом.
"""

import os
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock
from unittest.mock import AsyncMock

import asyncpg

import cleaning.handlers as handlers
from cleaning.format import format_order_provided_alert
from cleaning.fsm import CleaningOrderFSM


class FakeUser:
    def __init__(self, user_id=555):
        self.id = user_id


class FakeMessage:
    def __init__(self, text, user_id=555):
        self.text = text
        self.from_user = FakeUser(user_id)
        self.answer = mock.AsyncMock()


class FakeState:
    def __init__(self, data=None):
        self._data: dict = dict(data or {})
        self.state = None

    async def get_data(self):
        return dict(self._data)

    async def update_data(self, **kwargs):
        self._data.update(kwargs)

    async def set_state(self, state):
        self.state = state

    async def clear(self):
        self._data = {}
        self.state = None


class FakeConn:
    def __init__(self, client_row=None):
        self.client_row = client_row

    async def fetchrow(self, query, *args):
        return self.client_row


class FakeAcquire:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        return False


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return FakeAcquire(self.conn)


def _client(birthday):
    return {
        "id": 7,
        "full_name": "Иванова",
        "phone": "+79040000000",
        "address": None,
        "birthday": birthday,
        "status": "client",
        "bonus_balance": 0,
    }


class GotPhoneRemembersBirthdayTests(unittest.IsolatedAsyncioTestCase):
    async def test_client_with_birthday(self):
        from datetime import date

        state = FakeState()
        await handlers.got_phone(
            FakeMessage("+79040000000"), state, pool=FakePool(FakeConn(_client(date(2000, 5, 11))))
        )
        self.assertTrue((await state.get_data())["client_has_birthday"])

    async def test_client_without_birthday(self):
        state = FakeState()
        await handlers.got_phone(FakeMessage("+79040000000"), state, pool=FakePool(FakeConn(_client(None))))
        self.assertFalse((await state.get_data())["client_has_birthday"])

    async def test_new_client(self):
        state = FakeState()
        await handlers.got_phone(FakeMessage("+79040000009"), state, pool=FakePool(FakeConn(None)))
        self.assertFalse((await state.get_data())["client_has_birthday"])


class AskBdayOrConfirmTests(unittest.IsolatedAsyncioTestCase):
    async def test_asks_when_client_has_no_birthday(self):
        state = FakeState({"client_has_birthday": False})
        msg = FakeMessage("Готово")
        with mock.patch.object(handlers, "_show_confirm", mock.AsyncMock()) as confirm:
            await handlers._ask_bday_or_confirm(msg, state)
        confirm.assert_not_awaited()
        self.assertEqual(state.state, CleaningOrderFSM.maybe_bday)
        self.assertEqual(msg.answer.await_args.args[0], handlers.BDAY_QUESTION)
        self.assertTrue((await state.get_data())["bday_asked"])

    async def test_skips_when_client_has_birthday(self):
        state = FakeState({"client_has_birthday": True})
        with mock.patch.object(handlers, "_show_confirm", mock.AsyncMock()) as confirm:
            await handlers._ask_bday_or_confirm(FakeMessage("Готово"), state)
        confirm.assert_awaited_once()
        self.assertIsNone(state.state)

    async def test_asks_only_once_per_order(self):
        state = FakeState({"client_has_birthday": False, "bday_asked": True})
        with mock.patch.object(handlers, "_show_confirm", mock.AsyncMock()) as confirm:
            await handlers._ask_bday_or_confirm(FakeMessage("Дима"), state)
        confirm.assert_awaited_once()

    async def test_expense_done_goes_through_birthday_step(self):
        state = FakeState({"client_has_birthday": False})
        msg = FakeMessage("Готово")
        with mock.patch.object(handlers, "_show_confirm", mock.AsyncMock()) as confirm:
            await handlers.got_expense_category(msg, state)
        confirm.assert_not_awaited()
        self.assertEqual(state.state, CleaningOrderFSM.maybe_bday)


class GotOrderBdayTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, text):
        state = FakeState({"bday_asked": True})
        state.state = CleaningOrderFSM.maybe_bday
        msg = FakeMessage(text)
        with mock.patch.object(handlers, "_show_confirm", mock.AsyncMock()) as confirm:
            await handlers.got_order_bday(msg, state)
        return state, msg, confirm

    async def test_dash_skips(self):
        state, _, confirm = await self._run("-")
        confirm.assert_awaited_once()
        self.assertIsNone((await state.get_data())["new_birthday"])

    async def test_valid_date_stored_as_iso(self):
        state, _, confirm = await self._run("05.11")
        confirm.assert_awaited_once()
        self.assertEqual((await state.get_data())["new_birthday"], "2000-11-05")

    async def test_feb_29_accepted(self):
        state, _, confirm = await self._run("29.02")
        confirm.assert_awaited_once()
        self.assertEqual((await state.get_data())["new_birthday"], "2000-02-29")

    async def test_bad_inputs_reasked(self):
        for text in ("31.02", "5.11", "05.13", "05.11.1990", "завтра"):
            with self.subTest(text=text):
                state, msg, confirm = await self._run(text)
                confirm.assert_not_awaited()
                self.assertEqual(msg.answer.await_args.args[0], handlers.BDAY_FORMAT_ERROR)
                self.assertEqual(state.state, CleaningOrderFSM.maybe_bday)
                self.assertNotIn("new_birthday", await state.get_data())


class BdayDisplayAndReportTests(unittest.TestCase):
    def test_display(self):
        self.assertEqual(handlers._bday_display("2000-11-05"), "05.11")
        self.assertIsNone(handlers._bday_display(None))
        self.assertIsNone(handlers._bday_display("мусор"))

    def _report(self, **extra):
        return format_order_provided_alert(
            order_id=12,
            foreman_name="Оля",
            client_phone="+79040000000",
            client_name="Иванова",
            address=None,
            total_amount=Decimal("5500"),
            payments=[("Наличные", Decimal("5500"))],
            expenses=[],
            bonuses_used=Decimal("0"),
            bonuses_earned=Decimal("275"),
            profit=Decimal("5500"),
            balance_after=Decimal("10000"),
            **extra,
        )

    def test_report_has_birthday_line(self):
        self.assertIn("🎂 ДР: 05.11", self._report(birthday_display="05.11"))

    def test_report_without_birthday(self):
        self.assertNotIn("ДР", self._report())


TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "cleaning_birthday_test"
CLIENT = 801
FOREMAN_TG = 998


class _DbMessage:
    def __init__(self):
        self.from_user = type("U", (), {"id": FOREMAN_TG})()
        self.answer = AsyncMock()


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class ProvestiSavesBirthdayTests(unittest.IsolatedAsyncioTestCase):
    """Живая база, как в tests/test_bonus_cleaning.py: урезанные таблицы в своей
    схеме; касса, остатки и письма мокнуты."""

    async def asyncSetUp(self):
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.execute(f"CREATE SCHEMA {SCHEMA}")
        await admin.close()
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2,
            server_settings={"search_path": SCHEMA})
        async with self.pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE clients (
                    id bigint PRIMARY KEY,
                    full_name text,
                    phone text,
                    address text,
                    birthday date,
                    bonus_balance integer NOT NULL DEFAULT 0,
                    last_updated timestamptz
                );
                CREATE TABLE bonus_transactions (
                    id bigserial PRIMARY KEY,
                    delta integer NOT NULL,
                    reason text,
                    created_at timestamptz DEFAULT now(),
                    happened_at timestamptz DEFAULT now(),
                    client_id bigint,
                    expires_at timestamptz,
                    meta jsonb NOT NULL DEFAULT '{}'
                );
                CREATE TABLE cleaning_foremen (
                    id serial PRIMARY KEY, fn text, ln text, tg_user_id bigint,
                    is_active boolean NOT NULL DEFAULT true
                );
                CREATE TABLE cleaning_orders (
                    id serial PRIMARY KEY, client_id bigint, foreman_id integer,
                    address text, comment text, total_amount numeric,
                    bonuses_used integer, bonuses_earned integer,
                    client_op_id text UNIQUE
                );
                CREATE TABLE cleaning_order_payments (
                    order_id integer, method text, amount numeric
                );
            """)
            await conn.execute(
                "INSERT INTO cleaning_foremen (fn, ln, tg_user_id) VALUES ('Ольга', '', $1)",
                FOREMAN_TG)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _provesti(self, new_birthday):
        data = {
            "client_id": CLIENT,
            "total_amount": "5500",
            "bonus_spend": 0,
            "payments": [{"method": "Наличные", "amount": "5500"}],
            "client_op_id": f"op-bday-{new_birthday}",
            "comment": None,
            "expenses": [],
            "is_wire_payment": False,
            "phone_norm": "+70000000001",
            "client_name": None,
            "new_birthday": new_birthday,
        }
        report = AsyncMock()
        with mock.patch.object(handlers, "record_income", AsyncMock()), \
             mock.patch.object(handlers, "record_expense", AsyncMock()), \
             mock.patch.object(handlers, "get_cleaning_balance", AsyncMock(return_value=Decimal("0"))), \
             mock.patch.object(handlers, "get_olya_balance", AsyncMock(return_value=Decimal("0"))), \
             mock.patch.object(handlers, "_enqueue_cleaning_completed_notifications", AsyncMock()), \
             mock.patch.object(handlers, "_enqueue_cleaning_order_report", report):
            await handlers.do_provesti(_DbMessage(), FakeState(data), pool=self.pool)
        async with self.pool.acquire() as conn:
            bday = await conn.fetchval("SELECT birthday FROM clients WHERE id=$1", CLIENT)
        return bday, report

    async def test_empty_birthday_is_saved(self):
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, full_name) VALUES ($1, 'Клиент')", CLIENT)
        bday, report = await self._provesti("2000-11-05")
        self.assertEqual(bday, date(2000, 11, 5))
        self.assertEqual(report.await_args.kwargs["birthday_display"], "05.11")

    async def test_known_birthday_not_overwritten(self):
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO clients (id, full_name, birthday) VALUES ($1, 'Клиент', $2)",
                CLIENT, date(1990, 3, 8))
        bday, _ = await self._provesti("2000-11-05")
        self.assertEqual(bday, date(1990, 3, 8))

    async def test_skipped_birthday_writes_nothing(self):
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, full_name) VALUES ($1, 'Клиент')", CLIENT)
        bday, report = await self._provesti(None)
        self.assertIsNone(bday)
        self.assertIsNone(report.await_args.kwargs["birthday_display"])


if __name__ == "__main__":
    unittest.main()

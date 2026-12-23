"""Уборка: перед подтверждением спрашиваем ДР клиента, как в химчистке.

ТЗ 2026-12-24 «ДР в уборке»: у химчистки мастер видит шаг `maybe_bday`
(bot.py), у уборки его не было — клиенты уборки оставались без ДР и не
получали поздравление и 300 бонусов (их начисляет общий `run_birthday_jobs`).
Вопрос — только если ДР в базе нет; «-» пропускает; ответ ДД.ММ сохраняется
строкой ISO с условным 2000 годом.
"""

import unittest
from decimal import Decimal
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()

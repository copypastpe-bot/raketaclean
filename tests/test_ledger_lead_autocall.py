"""Подарок автообзвона лидов в расчёте бонусов по журналу, без базы.

Нажавшему «1» рабочий бот пишет строку `lead_autocall` с бонусами и сроком кампании;
здесь — декабрьская: 1000 до конца дня 15.01.2027 МСК (ТЗ `docs/plans/2026-12-12-автообзвон-лидов.md`,
задача 4; `docs/plans/2026-12-14-таблица-обзвона.md`, задача 6; Р-14 (17), Р-20 (1)).
Для расчёта это обычная пачка: до срока живёт, в срок сгорает.
"""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from loyalty.ledger import LedgerRow, compute_state, next_burn

MSK = ZoneInfo("Europe/Moscow")
GIVEN_AT = datetime(2026, 12, 15, 11, 30, tzinfo=MSK)
BONUS = 1000
EXPIRES_AT = datetime(2027, 1, 15, 23, 59, 59, tzinfo=MSK)


def gift_row() -> LedgerRow:
    return LedgerRow(
        id=1,
        delta=BONUS,
        reason="lead_autocall",
        happened_at=GIVEN_AT,
        expires_at=EXPIRES_AT,
        order_id=None,
        meta={"source": "leadcall", "call_id": 7, "label": "Автообзвон — 1 — лиды"},
    )


class LeadAutocallLedgerTests(unittest.TestCase):
    def test_lead_autocall_is_lot_until_jan_15(self):
        state = compute_state([gift_row()], datetime(2027, 1, 14, 12, tzinfo=MSK))

        self.assertEqual(state.balance, 1000)
        self.assertEqual(state.burned, [])
        amount, moment = next_burn(state)
        self.assertEqual(amount, 1000)
        self.assertEqual(moment.astimezone(MSK).date(), datetime(2027, 1, 15).date())
        self.assertEqual(moment, datetime(2027, 1, 15, 23, 59, 59, tzinfo=MSK))

    def test_lead_autocall_burns_after(self):
        state = compute_state([gift_row()], datetime(2027, 1, 16, 9, tzinfo=MSK))

        self.assertEqual(state.balance, 0)
        self.assertEqual(state.burned, [(1, 1000)])
        self.assertIsNone(next_burn(state))


if __name__ == "__main__":
    unittest.main()

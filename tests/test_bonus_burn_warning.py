"""Расчёт «кому и что предупредить» о сгорании бонусов, без базы.

Окно: за 5 дней до сгорания по Москве; после простоя догоняем пропущенные
даты, но не прошедшие. Отбор: живые порции со сроком, сумма по дате сгорания.
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from loyalty.burn_warning import DueBurn, due_burns, warning_window
from loyalty.ledger import LedgerRow

MSK = ZoneInfo("Europe/Moscow")
T = date(2027, 1, 11)
AS_OF = datetime(2027, 1, 11, 15, 0, tzinfo=MSK)
WINDOW = (date(2027, 1, 16), date(2027, 1, 16))


def at(day: int, month: int = 1, hour: int = 12, minute: int = 0) -> datetime:
    """Московское время: январь — 2027, декабрь — 2026."""
    return datetime(2027 if month == 1 else 2026, month, day, hour, minute, tzinfo=MSK)


def row(row_id, delta, reason, happened, expires=None, meta=None):
    return LedgerRow(
        id=row_id,
        delta=delta,
        reason=reason,
        happened_at=happened,
        expires_at=expires,
        order_id=None,
        meta=meta or {},
    )


class WarningWindowTests(unittest.TestCase):
    def test_first_run_only_exactly_five_days(self):
        self.assertEqual(warning_window(None, T), (date(2027, 1, 16), date(2027, 1, 16)))

    def test_next_day_after_run(self):
        self.assertEqual(
            warning_window(T - timedelta(days=1), T),
            (date(2027, 1, 16), date(2027, 1, 16)),
        )

    def test_already_ran_today(self):
        self.assertIsNone(warning_window(T, T))

    def test_catch_up_after_downtime(self):
        self.assertEqual(
            warning_window(T - timedelta(days=3), T),
            (date(2027, 1, 14), date(2027, 1, 16)),
        )

    def test_long_downtime_never_in_past(self):
        self.assertEqual(
            warning_window(T - timedelta(days=30), T),
            (date(2027, 1, 12), date(2027, 1, 16)),
        )


class DueBurnsTests(unittest.TestCase):
    def test_partial_lot_amount_is_remaining(self):
        rows = [
            row(1, 300, "accrual", at(1, 12), at(16, hour=16, minute=16)),
            row(2, -100, "spend", at(5, 1)),
        ]
        self.assertEqual(
            due_burns(rows, AS_OF, window=WINDOW, has_birthday=False),
            [DueBurn(date(2027, 1, 16), 200, (1,))],
        )

    def test_birthday_skipped_when_birthday_set(self):
        rows = [row(1, 300, "birthday", at(16, 12), at(16))]
        self.assertEqual(due_burns(rows, AS_OF, window=WINDOW, has_birthday=True), [])
        self.assertEqual(
            due_burns(rows, AS_OF, window=WINDOW, has_birthday=False),
            [DueBurn(date(2027, 1, 16), 300, (1,))],
        )

    def test_lead_autocall_never_warned(self):
        rows = [row(1, 1000, "lead_autocall", at(1, 12), at(16))]
        self.assertEqual(due_burns(rows, AS_OF, window=WINDOW, has_birthday=False), [])
        self.assertEqual(due_burns(rows, AS_OF, window=WINDOW, has_birthday=True), [])

    def test_same_date_lots_summed(self):
        rows = [
            row(1, 150, "accrual", at(1, 12), at(16, hour=10)),
            row(2, 200, "promo", at(2, 12), at(16, hour=20)),
        ]
        self.assertEqual(
            due_burns(rows, AS_OF, window=WINDOW, has_birthday=False),
            [DueBurn(date(2027, 1, 16), 350, (1, 2))],
        )

    def test_two_dates_in_catch_up_window(self):
        rows = [
            row(1, 400, "accrual", at(1, 12), at(16)),
            row(2, 250, "promo", at(2, 12), at(14)),
            row(3, 90, "accrual", at(3, 12), at(20)),
        ]
        self.assertEqual(
            due_burns(
                rows,
                AS_OF,
                window=(date(2027, 1, 14), date(2027, 1, 16)),
                has_birthday=False,
            ),
            [
                DueBurn(date(2027, 1, 14), 250, (2,)),
                DueBurn(date(2027, 1, 16), 400, (1,)),
            ],
        )

    def test_fully_spent_lot_not_warned(self):
        rows = [
            row(1, 200, "accrual", at(1, 12), at(16)),
            row(2, -200, "spend", at(5, 1)),
        ]
        self.assertEqual(due_burns(rows, AS_OF, window=WINDOW, has_birthday=False), [])

    def test_burn_date_is_moscow_date(self):
        rows = [
            row(1, 300, "accrual", at(1, 12), datetime(2027, 1, 15, 21, 30, tzinfo=timezone.utc)),
        ]
        result = due_burns(rows, AS_OF, window=WINDOW, has_birthday=False)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].burn_date, date(2027, 1, 16))
        self.assertEqual(result[0].amount, 300)

    def test_manual_and_reset_lots_warned(self):
        rows = [
            row(1, 0, "reset", at(1, 12), at(16, hour=9), meta={"balance": 50}),
            row(2, 100, "manual_adjustment", at(2, 12), at(16, hour=18)),
        ]
        self.assertEqual(
            due_burns(rows, AS_OF, window=WINDOW, has_birthday=False),
            [DueBurn(date(2027, 1, 16), 150, (1, 2))],
        )


if __name__ == "__main__":
    unittest.main()

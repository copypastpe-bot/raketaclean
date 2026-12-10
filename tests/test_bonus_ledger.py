"""Расчёт остатков бонусов по журналу движений, без базы.

Правило: каждое начисление — отдельная пачка со своим сроком. Трата съедает
пачки, начиная с той, что сгорает раньше. Сгорает только несъеденный остаток
пачки в момент её срока. Строки робота `expire` и строки `correction` в расчёт
не идут.

Суммы и даты взяты из настоящих историй клиентов; номера клиентов здесь
не пишутся.
"""
import unittest
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from loyalty.ledger import LedgerRow, compute_state, next_burn

MSK = ZoneInfo("Europe/Moscow")


def at(day: str, hour: int = 12, minute: int = 0) -> datetime:
    d, m, y = (int(part) for part in day.split("."))
    return datetime(y, m, d, hour, minute, tzinfo=MSK)


def row(row_id, delta, reason, happened, expires=None, order_id=None, meta=None):
    happened_at = happened if isinstance(happened, datetime) else at(happened)
    if expires is None or isinstance(expires, datetime):
        expires_at = expires
    else:
        expires_at = at(expires)
    return LedgerRow(
        id=row_id,
        delta=delta,
        reason=reason,
        happened_at=happened_at,
        expires_at=expires_at,
        order_id=order_id,
        meta=meta or {},
    )


def burn_day(result):
    amount, moment = result
    return amount, moment.astimezone(MSK).date()


class BonusLedgerTests(unittest.TestCase):
    def test_spent_bonuses_do_not_burn(self):
        rows = [
            row(1, 300, "birthday", "19.01.2025", "19.01.2026"),
            row(2, 1165, "accrual", "30.10.2025", "30.10.2026"),
            row(3, -1465, "spend", "11.11.2025"),
            row(4, 496, "accrual", "11.11.2025", "11.11.2026"),
            row(5, -300, "expire", "19.01.2026"),
            row(6, 300, "birthday", "19.01.2026", "19.01.2027"),
            row(7, -496, "expire", "31.10.2026"),
        ]
        state = compute_state(rows, at("10.12.2026"))
        self.assertEqual(state.balance, 300)
        self.assertEqual(state.uncovered, 0)
        # Потраченные 300 и 1165 не сгорают; честно сгорело только 496.
        self.assertEqual(state.burned, [(4, 496)])
        self.assertEqual(burn_day(next_burn(state)), (300, date(2027, 1, 19)))

    def test_same_order_spend_before_accrual(self):
        # Строки переданы в обратном порядке: порядок задаёт время и номер, а не список.
        rows = [
            row(4, 496, "accrual", "11.11.2025", "11.11.2026"),
            row(3, -1465, "spend", "11.11.2025"),
            row(2, 1165, "accrual", "30.10.2025", "30.10.2026"),
            row(1, 300, "birthday", "19.01.2025", "19.01.2026"),
        ]
        state = compute_state(rows, at("12.11.2025"))
        self.assertEqual(state.balance, 496)
        self.assertEqual(state.uncovered, 0)
        self.assertEqual([lot.source_id for lot in state.lots], [4])

        # Без подарка трате не хватает 300; бонусы этого же заказа она взять не может.
        short = compute_state(rows[:3], at("12.11.2025"))
        self.assertEqual(short.balance, 496)
        self.assertEqual(short.uncovered, 300)

    def test_double_birthday_burn_not_repeated(self):
        rows = [
            row(1, 300, "birthday", "01.10.2025", "01.10.2026"),
            row(2, 1020, "accrual", "30.10.2025", "30.10.2026"),
            row(3, -300, "expire", "01.10.2026"),
            row(4, -300, "expire", "01.10.2026"),
            row(5, 300, "birthday", "01.10.2026", "01.10.2027"),
        ]
        state = compute_state(rows, at("10.12.2026"))
        self.assertEqual(state.balance, 300)
        self.assertEqual(state.burned, [(1, 300), (2, 1020)])

    def test_spend_takes_nearest_expiry_first(self):
        rows = [
            row(1, 300, "birthday", "07.08.2025", "07.08.2026"),
            row(2, 1110, "accrual", "30.10.2025", "30.10.2026"),
            row(3, -1400, "spend", "11.11.2025"),
            row(4, 495, "accrual", "11.11.2025", "11.11.2026"),
            row(5, 300, "birthday", "07.08.2026", "07.08.2027"),
            row(6, -505, "spend", "14.09.2026"),
            row(7, 364, "accrual", "14.09.2026", "14.09.2027"),
        ]
        state = compute_state(rows, at("10.12.2026"))
        self.assertEqual(state.balance, 664)
        self.assertEqual(state.uncovered, 0)
        self.assertEqual(burn_day(next_burn(state)), (300, date(2027, 8, 7)))

        # Более позднее начисление с более ранним сроком тратится первым.
        newer_first = compute_state(
            [
                row(1, 500, "accrual", "01.01.2026", "01.01.2027"),
                row(2, 300, "promo", "01.02.2026", "01.03.2026"),
                row(3, -300, "spend", "15.02.2026"),
            ],
            at("10.03.2026"),
        )
        self.assertEqual(newer_first.balance, 500)
        self.assertEqual(newer_first.burned, [])

    def test_birthday_gift_does_not_stack(self):
        rows = [
            row(1, 300, "birthday", "01.10.2025", "15.10.2026"),
            row(2, 300, "birthday", "01.10.2026", "01.10.2027"),
        ]
        state = compute_state(rows, at("05.10.2026"))
        self.assertEqual(state.balance, 300)
        self.assertEqual([lot.source_id for lot in state.lots], [2])
        self.assertEqual(state.burned, [(1, 300)])

    def test_reversal_takes_same_order_first(self):
        rows = [
            row(1, 200, "promo", "01.09.2026", "01.11.2026"),
            row(2, 500, "accrual", "05.09.2026", "05.09.2027", order_id=7),
            row(3, -500, "reversal", "06.09.2026", order_id=7),
        ]
        state = compute_state(rows, at("10.09.2026"))
        self.assertEqual(state.balance, 200)
        self.assertEqual(len(state.lots), 1)
        self.assertEqual(state.lots[0].reason, "promo")
        self.assertEqual(state.lots[0].remaining, 200)

    def test_expiry_exactly_at_moment_burns(self):
        # Срок ровно в момент следующей строки: пачка уже сгорела.
        rows = [
            row(1, 100, "accrual", "01.01.2026", "01.03.2026"),
            row(2, 50, "accrual", "01.03.2026"),
        ]
        state = compute_state(rows, at("02.03.2026"))
        self.assertEqual(state.burned, [(1, 100)])
        self.assertEqual(state.balance, 50)

        # Срок ровно в момент as_of: тоже сгорела.
        at_as_of = compute_state(rows[:1], at("01.03.2026"))
        self.assertEqual(at_as_of.burned, [(1, 100)])
        self.assertEqual(at_as_of.balance, 0)

    def test_reversal_shortfall_goes_general_order(self):
        rows = [
            row(1, 400, "accrual", "01.09.2026", "01.09.2027"),
            row(2, 200, "promo", "02.09.2026", "01.11.2026"),
            row(3, 300, "accrual", "05.09.2026", "05.09.2027", order_id=7),
            row(4, -500, "reversal", "06.09.2026", order_id=7),
        ]
        state = compute_state(rows, at("10.09.2026"))
        # 300 снято с заказа 7, нехватка 200 — с ближайшего срока (промо), а не в долг.
        self.assertEqual(state.uncovered, 0)
        self.assertEqual(state.balance, 400)
        self.assertEqual([lot.source_id for lot in state.lots], [1])
        self.assertEqual(state.lots[0].remaining, 400)

    def _base_rows(self):
        return [
            row(1, 300, "birthday", "07.08.2025", "07.08.2026"),
            row(2, 1110, "accrual", "30.10.2025", "30.10.2026"),
            row(3, -1400, "spend", "11.11.2025"),
            row(4, 495, "accrual", "11.11.2025", "11.11.2026"),
        ]

    def test_correction_rows_ignored(self):
        base = compute_state(self._base_rows(), at("01.01.2026"))
        rows = self._base_rows() + [
            row(10, 500, "correction", "01.12.2025"),
            row(11, -700, "correction", "02.12.2025"),
        ]
        state = compute_state(rows, at("01.01.2026"))
        self.assertEqual(base.balance, 505)
        self.assertEqual(state.balance, base.balance)
        self.assertEqual(state.uncovered, base.uncovered)

    def test_expire_rows_ignored(self):
        base = compute_state(self._base_rows(), at("01.01.2026"))
        rows = self._base_rows() + [
            row(10, -495, "expire", "01.12.2025"),
            row(11, -10, "expire", "02.12.2025"),
            row(12, 100, "expire", "03.12.2025"),
        ]
        state = compute_state(rows, at("01.01.2026"))
        self.assertEqual(base.balance, 505)
        self.assertEqual(state.balance, base.balance)
        self.assertEqual(state.uncovered, base.uncovered)

    def test_reset_replaces_history(self):
        rows = [
            row(1, 200, "accrual", "01.03.2026", "01.03.2027"),
            row(2, -500, "spend", "02.03.2026"),
            row(3, 150, "accrual", "05.03.2026", "05.03.2027"),
        ]
        before = compute_state(rows, at("10.12.2026"))
        self.assertEqual(before.uncovered, 300)
        self.assertEqual(before.balance, 150)

        rows.append(
            row(4, 0, "reset", "10.12.2026", "10.12.2027", meta={"balance": 380})
        )
        state = compute_state(rows, at("10.12.2026", 13))
        self.assertEqual(state.balance, 380)
        self.assertEqual(state.uncovered, 0)
        self.assertEqual(len(state.lots), 1)
        self.assertEqual(state.lots[0].source_id, 4)
        self.assertEqual(state.lots[0].expires_at, at("10.12.2027"))
        # Обнулённое сбросом начисление не считается сгоревшим.
        self.assertEqual(state.burned, [])

    def test_no_expiry_never_burns(self):
        rows = [
            row(1, 500, "accrual", "01.01.2020"),
            row(2, 200, "promo", "01.02.2020", "01.03.2020"),
            row(3, -100, "spend", "15.02.2020"),
        ]
        state = compute_state(rows, at("01.01.2035"))
        # Трата взяла начисление со сроком, начисление без срока цело и не сгорает.
        self.assertEqual(state.balance, 500)
        self.assertEqual(state.burned, [(2, 100)])
        self.assertIsNone(next_burn(state))

    def test_uncovered_spend_counted(self):
        rows = [
            row(1, 100, "accrual", "01.03.2026", "01.03.2027"),
            row(2, -250, "spend", "02.03.2026"),
            row(3, -50, "spend", "03.03.2026"),
            row(4, 300, "accrual", "04.03.2026", "04.03.2027"),
        ]
        state = compute_state(rows, at("10.03.2026"))
        self.assertEqual(state.uncovered, 200)
        self.assertEqual(state.balance, 300)

    def test_next_burn_sums_one_moscow_day(self):
        # Сроки приходят из базы во времени UTC; день сгорания считается по Москве.
        def utc(moment):
            return moment.astimezone(timezone.utc)

        rows = [
            row(1, 100, "accrual", "01.03.2026", utc(at("20.03.2026", 1))),
            row(2, 200, "accrual", "02.03.2026", utc(at("20.03.2026", 23, 30))),
            row(3, 400, "accrual", "03.03.2026", utc(at("21.03.2026", 0, 30))),
        ]
        state = compute_state(rows, at("10.03.2026"))
        amount, moment = next_burn(state)
        self.assertEqual(amount, 300)
        self.assertEqual(moment, at("20.03.2026", 1))
        self.assertEqual(moment.astimezone(MSK).date(), date(2026, 3, 20))


if __name__ == "__main__":
    unittest.main()

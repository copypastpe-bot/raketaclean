"""Ежедневное сгорание и подарок ко дню рождения на расчёте по журналу (`loyalty/store.py`).

Робот сжигал начисления целиком, даже потраченные: клиент тратил бонусы, а через
год у него сгорало ещё столько же с остатка. Теперь сгорает только то, что
по журналу осталось несъеденным (ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`,
задача 2).

Живая база, как в tests/test_wire_unlink.py: DSN в TEST_DB_DSN, без него
тесты пропускаются. Таблицы — урезанные копии боевых в своей схеме. Суммы
и даты взяты из настоящих историй; номера клиентов не пишутся.
"""

import asyncio
import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import asyncpg

import bot
from loyalty import store
from loyalty.ledger import compute_state
from loyalty.store import load_all_ledgers, load_ledger, settle_client

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_settle_test"
MSK = ZoneInfo("Europe/Moscow")
CLIENT = 501

def at(day: str, hour: int = 12) -> datetime:
    d, m, y = (int(part) for part in day.split("."))
    return datetime(y, m, d, hour, tzinfo=MSK)

@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BonusSettleTests(unittest.IsolatedAsyncioTestCase):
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
                    bonus_balance integer NOT NULL DEFAULT 0,
                    birthday date,
                    notifications_enabled boolean,
                    promo_opt_out boolean NOT NULL DEFAULT false,
                    last_updated timestamptz
                );
                CREATE TABLE bonus_transactions (
                    id bigserial PRIMARY KEY,
                    phone text,
                    delta integer NOT NULL,
                    reason text,
                    created_at timestamptz DEFAULT now(),
                    happened_at timestamptz DEFAULT now(),
                    client_id bigint,
                    order_id bigint,
                    expires_at timestamptz,
                    meta jsonb NOT NULL DEFAULT '{}'
                );
            """)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _client(self, conn, balance, *, client_id=CLIENT, birthday=None):
        await conn.execute(
            "INSERT INTO clients (id, bonus_balance, birthday) VALUES ($1, $2, $3)",
            client_id, balance, birthday)

    async def _tx(self, conn, delta, reason, happened, expires=None, *,
                  client_id=CLIENT, order_id=None, meta=None) -> int:
        return await conn.fetchval(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at, order_id, meta)
            VALUES ($1, $2, $3, $4, $4, $5, $6, $7::jsonb)
            RETURNING id
            """,
            client_id, delta, reason, happened, expires, order_id, json.dumps(meta or {}))

    async def _elena_until_october(self, conn) -> int:
        """История «Елены» до 31.10.2026 без строк робота; возвращает номер начисления 496."""
        await self._tx(conn, 300, "birthday", at("19.01.2025"), at("19.01.2026"))
        await self._tx(conn, 1165, "accrual", at("30.10.2025"), at("30.10.2026"))
        await self._tx(conn, -1465, "spend", at("11.11.2025"))
        order_lot = await self._tx(conn, 496, "accrual", at("11.11.2025"), at("11.11.2026"))
        await self._tx(conn, 300, "birthday", at("19.01.2026"), at("19.01.2027"))
        return order_lot

    async def _card(self, conn, client_id=CLIENT) -> int:
        return await conn.fetchval("SELECT bonus_balance FROM clients WHERE id=$1", client_id)

    async def _expire_rows(self, conn, client_id=CLIENT):
        return await conn.fetch(
            "SELECT delta, meta FROM bonus_transactions "
            "WHERE client_id=$1 AND reason='expire' ORDER BY id", client_id)

    async def test_settle_burns_only_unspent(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 796)        # карточка = сумма журнала
            order_lot = await self._elena_until_october(conn)

            burned = await settle_client(conn, CLIENT, at("12.11.2026"))

            card = await self._card(conn)
            expires = await self._expire_rows(conn)

        # 1165 за заказ съела трата 11.11.2025 — они не горят; горит только 496.
        self.assertEqual(burned, 496)
        self.assertEqual(card, 300)
        self.assertEqual(len(expires), 1)
        self.assertEqual(expires[0]["delta"], -496)
        self.assertEqual(json.loads(expires[0]["meta"]),
                         {"rule": "ledger", "sources": [order_lot]})

    async def test_settle_is_idempotent(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 796)
            await self._elena_until_october(conn)
            now = at("12.11.2026")

            first = await settle_client(conn, CLIENT, now)
            rows_after_first = await conn.fetchval("SELECT count(*) FROM bonus_transactions")
            second = await settle_client(conn, CLIENT, now)
            rows_after_second = await conn.fetchval("SELECT count(*) FROM bonus_transactions")
            card = await self._card(conn)

        self.assertEqual(first, 496)
        self.assertEqual(second, 0)
        self.assertEqual(rows_after_second, rows_after_first)
        self.assertEqual(card, 300)

    async def test_settle_never_makes_card_negative(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 0)          # журнал разошёлся с карточкой
            await self._elena_until_october(conn)

            burned = await settle_client(conn, CLIENT, at("12.11.2026"))
            card = await self._card(conn)

        self.assertEqual(burned, 496)
        self.assertEqual(card, 0)

    async def test_cleaning_cancel_reversal_takes_same_cleaning_first(self):
        """Уборка пишет номер в meta, обычный заказ — в столбец; номера могут совпасть.

        Снятие при отмене уборки 7 берёт начисление уборки 7, а не обычного
        заказа 7, который сгорает раньше. Остаток заказа 7 горит в свой срок.
        """
        async with self.pool.acquire() as conn:
            await self._client(conn, 500)
            order_lot = await self._tx(conn, 500, "accrual", at("01.03.2026"), at("01.10.2026"),
                                       order_id=7)
            cleaning_lot = await self._tx(conn, 500, "accrual", at("01.04.2026"), at("01.04.2027"),
                                          meta={"source": "cleaning", "order_id": 7})
            await self._tx(conn, -500, "reversal", at("02.04.2026"),
                           meta={"source": "cleaning_cancel", "order_id": 7})

            rows = await load_ledger(conn, CLIENT)
            burned = await settle_client(conn, CLIENT, at("02.10.2026"))
            expires = await self._expire_rows(conn)

        by_id = {r.id: r for r in rows}
        self.assertEqual(by_id[order_lot].order_id, 7)
        self.assertEqual(by_id[cleaning_lot].order_id, -7)
        self.assertEqual(burned, 500)
        self.assertEqual(json.loads(expires[0]["meta"])["sources"], [order_lot])

    async def test_load_all_ledgers_groups_by_client_and_skips_no_client(self):
        async with self.pool.acquire() as conn:
            await self._tx(conn, 100, "accrual", at("01.03.2026"), client_id=1)
            await self._tx(conn, 200, "accrual", at("01.03.2026"), client_id=2)
            await self._tx(conn, -50, "spend", at("02.03.2026"), client_id=1)
            await self._tx(conn, 999, "accrual", at("01.03.2026"), client_id=None)

            ledgers = await load_all_ledgers(conn)

        self.assertEqual(sorted(ledgers), [1, 2])
        self.assertEqual(sorted(r.delta for r in ledgers[1]), [-50, 100])
        self.assertEqual(compute_state(ledgers[1], at("10.12.2026")).balance, 50)

    async def test_expire_old_bonuses_settles_every_client(self):
        """Ежедневный обход: каждому клиенту — сгорание по журналу; строки без клиента не трогаем."""
        now = datetime.now(timezone.utc)
        days = lambda n: now + timedelta(days=n)  # noqa: E731
        async with self.pool.acquire() as conn:
            await self._client(conn, 600)        # карточка = сумма журнала
            await self._tx(conn, 500, "accrual", days(-400), days(-35))
            await self._tx(conn, -200, "spend", days(-300))
            await self._tx(conn, 300, "accrual", days(-100), days(265))
            await self._client(conn, 400, client_id=CLIENT + 1)
            await self._tx(conn, 400, "accrual", days(-100), days(265), client_id=CLIENT + 1)
            await self._tx(conn, 999, "accrual", days(-400), days(-35), client_id=None)

            with patch.object(bot, "_enqueue_bonus_change", new=AsyncMock()) as notify:
                expired, errors = await bot._expire_old_bonuses(conn)
            card = await self._card(conn)
            other_card = await self._card(conn, CLIENT + 1)
            no_client = await conn.fetchval(
                "SELECT count(*) FROM bonus_transactions WHERE client_id IS NULL")

        # Из 500 трата съела 200 — сгорают 300, а не все 500.
        self.assertEqual((expired, errors), (1, []))
        self.assertEqual(card, 300)
        self.assertEqual(other_card, 400)
        self.assertEqual(no_client, 1)
        notify.assert_awaited_once()
        self.assertEqual(notify.await_args.kwargs["client_id"], CLIENT)
        self.assertEqual(notify.await_args.kwargs["delta"], -300)
        self.assertEqual(notify.await_args.kwargs["balance_after"], 300)

    async def test_settle_waits_for_client_and_reads_ledger_after(self):
        """Два сгорания в одну секунду: второе ждёт строку клиента и читает журнал после первого."""
        now = datetime.now(timezone.utc)
        async with self.pool.acquire() as conn:
            await self._client(conn, 500)
            await self._tx(conn, 500, "accrual", now - timedelta(days=400), now - timedelta(days=1))

        first = await self.pool.acquire()
        second = await self.pool.acquire()
        try:
            tx = first.transaction()
            await tx.start()
            burned_first = await settle_client(first, CLIENT, now)
            task = asyncio.create_task(settle_client(second, CLIENT, now))
            await asyncio.sleep(0.3)
            self.assertFalse(task.done())
            await tx.commit()
            burned_second = await asyncio.wait_for(task, timeout=5)
            card = await self._card(second)
            expires = await self._expire_rows(second)
        finally:
            await self.pool.release(first)
            await self.pool.release(second)

        self.assertEqual((burned_first, burned_second), (500, 0))
        self.assertEqual(card, 0)
        self.assertEqual([row["delta"] for row in expires], [-500])

    async def test_expire_old_bonuses_does_not_repeat_burn_from_elsewhere(self):
        """Ручная правка или письмо сожгли клиента между «снимком» и обходом — обход не сжигает второй раз."""
        now = datetime.now(timezone.utc)
        days = lambda n: now + timedelta(days=n)  # noqa: E731
        async with self.pool.acquire() as conn:
            await self._client(conn, 600)
            await self._tx(conn, 500, "accrual", days(-400), days(-35))
            await self._tx(conn, -200, "spend", days(-300))
            await self._tx(conn, 300, "accrual", days(-100), days(265))

        other = await self.pool.acquire()

        async def burned_elsewhere_first(conn, client_id, at_moment, *args, **kwargs):
            await settle_client(other, client_id, at_moment)
            return await settle_client(conn, client_id, at_moment, *args, **kwargs)

        try:
            async with self.pool.acquire() as conn:
                with patch.object(bot, "settle_client", new=burned_elsewhere_first), \
                     patch.object(bot, "_enqueue_bonus_change", new=AsyncMock()) as notify:
                    expired, errors = await bot._expire_old_bonuses(conn)
                card = await self._card(conn)
                expires = await self._expire_rows(conn)
        finally:
            await self.pool.release(other)

        self.assertEqual((expired, errors), (0, []))
        self.assertEqual(card, 300)
        self.assertEqual([row["delta"] for row in expires], [-300])
        notify.assert_not_awaited()

    async def test_next_expire_date_skips_spent_lot(self):
        """Ближайшая дата сгорания — по остаткам, а не по первому начислению со сроком."""
        now = datetime.now(timezone.utc)
        async with self.pool.acquire() as conn:
            await self._client(conn, 300)
            await self._tx(conn, 500, "accrual", now - timedelta(days=300), now + timedelta(days=10))
            await self._tx(conn, -500, "spend", now - timedelta(days=200))
            later = now + timedelta(days=40)
            await self._tx(conn, 300, "accrual", now - timedelta(days=100), later)

            expire_at = await bot._get_next_bonus_expire_date(conn, CLIENT)

        self.assertEqual(expire_at, later)

    async def test_birthday_congrats_balance_without_old_gift(self):
        """Старый подарок истекает через секунду после запуска: в поздравлении 300, а не 600."""
        now = datetime.now(timezone.utc)
        today = datetime.now(MSK).date()
        async with self.pool.acquire() as conn:
            await self._client(conn, 300, birthday=date(1990, today.month, today.day))
            old_gift = await self._tx(conn, 300, "birthday", now - timedelta(days=365),
                                      now + timedelta(seconds=1))

            with patch.object(bot, "_enqueue_bonus_change", new=AsyncMock()) as notify, \
                 patch.object(bot, "_schedule_birthday_congrats", new=AsyncMock()) as congrats:
                processed, errors, lost_old_gift = await bot._accrue_birthday_bonuses(conn)
            card = await self._card(conn)
            expires = await self._expire_rows(conn)

        self.assertEqual((processed, errors, lost_old_gift), (1, [], 1))
        self.assertEqual(card, 300)
        congrats.assert_awaited_once()
        self.assertEqual(congrats.await_args.kwargs["bonus_balance"], 300)
        self.assertEqual(notify.await_args.kwargs["balance_after"], 300)
        self.assertEqual(len(expires), 1)
        self.assertEqual(expires[0]["delta"], -300)
        self.assertEqual(json.loads(expires[0]["meta"]),
                         {"rule": "ledger", "sources": [old_gift]})

    # --- Нечитаемая строка журнала (Р-12 п. 6) ---

    PHONE = "+70000000001"

    async def _broken_client(self, conn, now, *, client_id=CLIENT, birthday=None) -> int:
        """Карточка 600: 500 истекли вчера, 100 с битой пометкой. Возвращает номер битой строки."""
        await self._client(conn, 600, client_id=client_id, birthday=birthday)
        await conn.execute("UPDATE clients SET phone=$1 WHERE id=$2", self.PHONE, client_id)
        await self._tx(conn, 500, "accrual", now - timedelta(days=400), now - timedelta(days=1),
                       client_id=client_id)
        return await self._tx(conn, 100, "accrual", now - timedelta(days=10),
                              now + timedelta(days=300), client_id=client_id, meta=[1])

    async def test_unreadable_row_load_error_names_row(self):
        now = datetime.now(timezone.utc)
        async with self.pool.acquire() as conn:
            not_object = await self._tx(conn, 100, "accrual", now, meta=[1])
            not_number = await self._tx(conn, -100, "reversal", now, client_id=CLIENT + 1,
                                        meta={"source": "cleaning_cancel", "order_id": "семь"})
            errors = []
            for client_id in (CLIENT, CLIENT + 1):
                with self.assertRaises(store.LedgerLoadError) as ctx:
                    await load_ledger(conn, client_id)
                errors.append(ctx.exception)

        self.assertEqual([e.row_id for e in errors], [not_object, not_number])
        self.assertIn(f"строка журнала бонусов {not_object}", str(errors[0]))
        self.assertIn("пометка не объект", str(errors[0]))
        self.assertIn(f"строка журнала бонусов {not_number}", str(errors[1]))
        self.assertIn("номер уборки не число", str(errors[1]))

    async def test_expire_skips_client_with_unreadable_row(self):
        now = datetime.now(timezone.utc)
        async with self.pool.acquire() as conn:
            bad_row = await self._broken_client(conn, now)
            await self._client(conn, 400, client_id=CLIENT + 1)
            await self._tx(conn, 400, "accrual", now - timedelta(days=400),
                           now - timedelta(days=1), client_id=CLIENT + 1)

            with patch.object(bot, "_enqueue_bonus_change", new=AsyncMock()), \
                 self.assertLogs(level="WARNING") as logs:
                expired, errors = await bot._expire_old_bonuses(conn)
            card = await self._card(conn)
            other_card = await self._card(conn, CLIENT + 1)
            bad_expires = await self._expire_rows(conn)

        self.assertEqual(expired, 1)
        self.assertEqual(other_card, 0)
        self.assertEqual(card, 600)
        self.assertEqual(bad_expires, [])
        self.assertEqual(len(errors), 1)
        self.assertIn(f"строка журнала бонусов {bad_row} (клиент {CLIENT})", errors[0])
        log = "\n".join(logs.output)
        self.assertIn(f"строка журнала бонусов {bad_row} (клиент {CLIENT})", log)
        self.assertNotIn(self.PHONE, log)

    async def test_birthday_skips_client_with_unreadable_row(self):
        now = datetime.now(timezone.utc)
        today = datetime.now(MSK).date()
        birthday = date(1990, today.month, today.day)
        async with self.pool.acquire() as conn:
            bad_row = await self._broken_client(conn, now, birthday=birthday)
            await self._client(conn, 0, client_id=CLIENT + 1, birthday=birthday)

            with patch.object(bot, "_enqueue_bonus_change", new=AsyncMock()), \
                 patch.object(bot, "_schedule_birthday_congrats", new=AsyncMock()) as congrats, \
                 self.assertLogs(level="WARNING") as logs:
                processed, errors, _ = await bot._accrue_birthday_bonuses(conn)
            gifts = await conn.fetch(
                "SELECT client_id FROM bonus_transactions WHERE reason='birthday' ORDER BY client_id")
            card = await self._card(conn)
            other_card = await self._card(conn, CLIENT + 1)

        self.assertEqual(processed, 1)
        self.assertEqual([row["client_id"] for row in gifts], [CLIENT + 1])
        self.assertEqual((card, other_card), (600, 300))
        self.assertEqual(congrats.await_args.kwargs["client_id"], CLIENT + 1)
        self.assertEqual(len(errors), 1)
        self.assertIn(f"строка журнала бонусов {bad_row} (клиент {CLIENT})", errors[0])
        log = "\n".join(logs.output)
        self.assertIn(f"строка журнала бонусов {bad_row} (клиент {CLIENT})", log)
        self.assertNotIn(self.PHONE, log)

    async def test_next_expire_date_none_for_unreadable_row(self):
        now = datetime.now(timezone.utc)
        later = now + timedelta(days=40)
        async with self.pool.acquire() as conn:
            bad_row = await self._broken_client(conn, now)
            await self._client(conn, 300, client_id=CLIENT + 1)
            await self._tx(conn, 300, "accrual", now - timedelta(days=100), later,
                           client_id=CLIENT + 1)

            with self.assertLogs(level="WARNING") as logs:
                bad_date = await bot._get_next_bonus_expire_date(conn, CLIENT)
            other_date = await bot._get_next_bonus_expire_date(conn, CLIENT + 1)

        self.assertIsNone(bad_date)
        self.assertEqual(other_date, later)
        log = "\n".join(logs.output)
        self.assertIn(f"строка журнала бонусов {bad_row} (клиент {CLIENT})", log)
        self.assertNotIn(self.PHONE, log)

if __name__ == "__main__":
    unittest.main()

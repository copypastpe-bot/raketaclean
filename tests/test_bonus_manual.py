"""Ручная правка бонусов пишет строку журнала (`loyalty/store.py`, `apply_manual_bonus`).

Админ ставил или менял карточку командой, а журнал об этом не знал: расчёт по
журналу расходился с карточкой. Теперь разница с карточкой — строка
`manual_adjustment`: прибавка живёт год, убавка для расчёта — обычная трата
(ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 3).

Живая база, как в tests/test_bonus_settle.py: DSN в TEST_DB_DSN, без него
тесты пропускаются. Таблицы — урезанные копии боевых в своей схеме.
"""

import asyncio
import json
import os
import unittest
from datetime import datetime, timedelta, timezone

import asyncpg

from loyalty.ledger import compute_state
from loyalty.store import apply_manual_bonus, load_ledger

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_manual_test"
CLIENT = 601
ADMIN = 777
NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def days(n: float) -> datetime:
    return NOW + timedelta(days=n)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BonusManualTests(unittest.IsolatedAsyncioTestCase):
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
                    bonus_balance integer NOT NULL DEFAULT 0,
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

    async def _client(self, conn, balance):
        await conn.execute(
            "INSERT INTO clients (id, bonus_balance) VALUES ($1, $2)", CLIENT, balance)

    async def _tx(self, conn, delta, reason, happened, expires=None) -> int:
        return await conn.fetchval(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at)
            VALUES ($1, $2, $3, $4, $4, $5)
            RETURNING id
            """,
            CLIENT, delta, reason, happened, expires)

    async def _card(self, conn) -> int:
        return await conn.fetchval("SELECT bonus_balance FROM clients WHERE id=$1", CLIENT)

    async def _journal_sum(self, conn) -> int:
        return await conn.fetchval(
            "SELECT COALESCE(SUM(delta), 0) FROM bonus_transactions WHERE client_id=$1", CLIENT)

    async def _manual_rows(self, conn):
        return await conn.fetch(
            "SELECT delta, happened_at, expires_at, meta FROM bonus_transactions "
            "WHERE client_id=$1 AND reason='manual_adjustment' ORDER BY id", CLIENT)

    async def test_add_writes_year_lot(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 300)
            await self._tx(conn, 300, "accrual", days(-100), days(265))

            result = await apply_manual_bonus(
                conn, CLIENT, new_balance=500, actor_id=ADMIN,
                source="client_add_bonus", now=NOW)

            card = await self._card(conn)
            journal = await self._journal_sum(conn)
            manual = await self._manual_rows(conn)
            state = compute_state(await load_ledger(conn, CLIENT), days(300))

        self.assertEqual(result, 500)
        self.assertEqual(card, 500)
        self.assertEqual(journal, card)
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0]["delta"], 200)
        self.assertEqual(manual[0]["happened_at"], NOW)
        self.assertEqual(manual[0]["expires_at"], NOW + timedelta(days=365))
        self.assertEqual(json.loads(manual[0]["meta"]),
                         {"source": "client_add_bonus", "by": ADMIN})
        # Через 300 дней заказ сгорел, а ручная прибавка ещё жива.
        self.assertEqual(state.balance, 200)

    async def test_decrease_is_spend_nearest_first(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 800)
            near = await self._tx(conn, 500, "accrual", days(-300), days(10))
            await self._tx(conn, 300, "accrual", days(-100), days(200))

            result = await apply_manual_bonus(
                conn, CLIENT, new_balance=600, actor_id=ADMIN,
                source="client_add_bonus", now=NOW)

            card = await self._card(conn)
            journal = await self._journal_sum(conn)
            manual = await self._manual_rows(conn)
            state = compute_state(await load_ledger(conn, CLIENT), days(11))

        self.assertEqual(result, 600)
        self.assertEqual(card, 600)
        self.assertEqual(journal, card)
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0]["delta"], -200)
        self.assertIsNone(manual[0]["expires_at"])
        # Убавка съела 200 из ближней пачки: через 11 дней сгорают 300, а не 500.
        self.assertEqual(state.burned, [(near, 300)])
        self.assertEqual(state.balance, 300)

    async def test_set_negative_becomes_zero(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 300)
            await self._tx(conn, 300, "accrual", days(-100), days(265))

            result = await apply_manual_bonus(
                conn, CLIENT, new_balance=-50, actor_id=ADMIN,
                source="client_set_bonus", now=NOW)

            card = await self._card(conn)
            journal = await self._journal_sum(conn)
            manual = await self._manual_rows(conn)

        self.assertEqual(result, 0)
        self.assertEqual(card, 0)
        self.assertEqual(journal, card)
        self.assertEqual([row["delta"] for row in manual], [-300])

    async def test_zero_difference_writes_nothing(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 300)
            await self._tx(conn, 300, "accrual", days(-100), days(265))

            result = await apply_manual_bonus(
                conn, CLIENT, new_balance=300, actor_id=ADMIN,
                source="client_set_bonus", now=NOW)

            card = await self._card(conn)
            journal = await self._journal_sum(conn)
            rows = await conn.fetchval("SELECT count(*) FROM bonus_transactions")

        self.assertEqual(result, 300)
        self.assertEqual(card, 300)
        self.assertEqual(journal, card)
        self.assertEqual(rows, 1)

    async def test_waits_for_concurrent_settle(self):
        """Сгорание в ту же секунду не пропадает: правка ждёт строку клиента и берёт свежую карточку."""
        async with self.pool.acquire() as conn:
            await self._client(conn, 500)
            await self._tx(conn, 500, "accrual", days(-400), days(-1))

        settle = await self.pool.acquire()
        manual_conn = await self.pool.acquire()
        try:
            tx = settle.transaction()
            await tx.start()
            await settle.execute(
                "INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at) "
                "VALUES ($1, -200, 'expire', $2, $2)", CLIENT, NOW)
            await settle.execute(
                "UPDATE clients SET bonus_balance = bonus_balance - 200 WHERE id=$1", CLIENT)

            task = asyncio.create_task(apply_manual_bonus(
                manual_conn, CLIENT, new_balance=400, actor_id=ADMIN,
                source="client_set_bonus", now=NOW))
            await asyncio.sleep(0.3)
            self.assertFalse(task.done())
            await tx.commit()
            result = await asyncio.wait_for(task, timeout=5)

            card = await self._card(manual_conn)
            journal = await self._journal_sum(manual_conn)
            manual = await self._manual_rows(manual_conn)
        finally:
            await self.pool.release(settle)
            await self.pool.release(manual_conn)

        self.assertEqual(result, 400)
        self.assertEqual(card, 400)
        self.assertEqual(journal, card)
        self.assertEqual([row["delta"] for row in manual], [100])


if __name__ == "__main__":
    unittest.main()

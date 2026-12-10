"""Проведение уборки прибавляет и вычитает бонусы, а не ставит карточке готовую цифру.

Уборка читала карточку в начале и в конце записывала «прочитанное − потрачено +
начислено». Сгорание между чтением и записью пропадало из карточки, и карточка
расходилась с журналом навсегда (решение Р-12 п. 2; круг правок 2, G4,
`docs/reports/2026-12-10-бонусы-круг-правок-2.md`).

Живая база, как в tests/test_bonus_settle.py: DSN в TEST_DB_DSN, без него
тесты пропускаются. Таблицы — урезанные копии боевых в своей схеме; касса,
остатки денег и письма клиенту мокнуты.
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest import mock
from unittest.mock import AsyncMock

import asyncpg

import cleaning.handlers as cleaning_handlers
from loyalty.store import settle_client

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_cleaning_test"
CLIENT = 701
FOREMAN_TG = 999


class _Message:
    def __init__(self):
        self.from_user = type("U", (), {"id": FOREMAN_TG})()
        self.answer = AsyncMock()


class _State:
    def __init__(self, data):
        self._data = dict(data)

    async def get_data(self):
        return dict(self._data)

    async def clear(self):
        self._data = {}


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class CleaningBonusBalanceTests(unittest.IsolatedAsyncioTestCase):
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
                CREATE TABLE cleaning_foremen (
                    id serial PRIMARY KEY,
                    fn text,
                    ln text,
                    tg_user_id bigint,
                    is_active boolean NOT NULL DEFAULT true
                );
                CREATE TABLE cleaning_orders (
                    id serial PRIMARY KEY,
                    client_id bigint,
                    foreman_id integer,
                    address text,
                    comment text,
                    total_amount numeric,
                    bonuses_used integer,
                    bonuses_earned integer,
                    client_op_id text UNIQUE
                );
                CREATE TABLE cleaning_order_payments (
                    order_id integer,
                    method text,
                    amount numeric
                );
            """)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def test_burn_between_read_and_write_stays_in_card(self):
        now = datetime.now(timezone.utc)
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO clients (id, full_name, bonus_balance) VALUES ($1, 'Клиент', 1000)",
                CLIENT)
            await conn.execute(
                "INSERT INTO cleaning_foremen (fn, ln, tg_user_id) VALUES ('Ольга', '', $1)",
                FOREMAN_TG)
            await conn.execute(
                """
                INSERT INTO bonus_transactions (client_id, delta, reason, happened_at, expires_at)
                VALUES ($1, 300, 'accrual', $2, $3), ($1, 700, 'accrual', $2, $4)
                """,
                CLIENT, now - timedelta(days=400), now - timedelta(days=1),
                now + timedelta(days=100))

        other = await self.pool.acquire()

        async def burn_meanwhile(conn, **kwargs):
            # Ежедневное сгорание успело между чтением клиента и записью карточки.
            await settle_client(other, CLIENT, datetime.now(timezone.utc))

        notify = AsyncMock()
        data = {
            "client_id": CLIENT,
            "total_amount": "5000",
            "bonus_spend": 200,
            "payments": [{"method": "Наличные", "amount": "4800"}],
            "client_op_id": "op-g4",
            "comment": None,
            "expenses": [],
            "is_wire_payment": False,
            "phone_norm": "+70000000000",
            "client_name": None,
        }
        try:
            with mock.patch.object(cleaning_handlers, "record_income",
                                   AsyncMock(side_effect=burn_meanwhile)), \
                 mock.patch.object(cleaning_handlers, "record_expense", AsyncMock()), \
                 mock.patch.object(cleaning_handlers, "get_cleaning_balance",
                                   AsyncMock(return_value=Decimal("0"))), \
                 mock.patch.object(cleaning_handlers, "get_olya_balance",
                                   AsyncMock(return_value=Decimal("0"))), \
                 mock.patch.object(cleaning_handlers, "_enqueue_cleaning_completed_notifications",
                                   notify), \
                 mock.patch.object(cleaning_handlers, "_enqueue_cleaning_order_report", AsyncMock()):
                await cleaning_handlers.do_provesti(_Message(), _State(data), pool=self.pool)
        finally:
            await self.pool.release(other)

        async with self.pool.acquire() as conn:
            card = await conn.fetchval("SELECT bonus_balance FROM clients WHERE id=$1", CLIENT)
            journal = await conn.fetchval(
                "SELECT SUM(delta) FROM bonus_transactions WHERE client_id=$1", CLIENT)
            earned = await conn.fetchval("SELECT bonuses_earned FROM cleaning_orders")
            burned = await conn.fetchval(
                "SELECT SUM(delta) FROM bonus_transactions WHERE reason='expire'")

        self.assertGreater(earned, 0)
        self.assertEqual(burned, -300)
        # 1000 − 300 сгорело − 200 потрачено + начислено за уборку.
        self.assertEqual(card, 1000 - 300 - 200 + earned)
        self.assertEqual(journal, card)
        self.assertEqual(notify.await_args.kwargs["bonus_balance"], card)


if __name__ == "__main__":
    unittest.main()

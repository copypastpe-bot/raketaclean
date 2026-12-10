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
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg

import bot
from loyalty.ledger import compute_state
from loyalty.store import apply_manual_bonus, load_ledger, settle_client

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
            await self._tx(conn, 200, "accrual", days(-400), days(-1))
            await self._tx(conn, 300, "accrual", days(-100), days(265))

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

    async def _half_expired(self, conn):
        """Карточка 800: из них 500 уже истекли, но ещё не сожжены, 300 живые."""
        await self._client(conn, 800)
        await self._tx(conn, 500, "accrual", days(-400), days(-1))
        await self._tx(conn, 300, "accrual", days(-100), days(265))

    async def test_set_burns_expired_first(self):
        """«Поставить 500» — после правки и после ежедневного сгорания на карточке 500."""
        async with self.pool.acquire() as conn:
            await self._half_expired(conn)

            result = await apply_manual_bonus(
                conn, CLIENT, new_balance=500, actor_id=ADMIN,
                source="client_set_bonus", now=NOW)
            card_after_edit = await self._card(conn)
            daily = await settle_client(conn, CLIENT, days(1))
            card = await self._card(conn)
            journal = await self._journal_sum(conn)

        self.assertEqual(result, 500)
        self.assertEqual(card_after_edit, 500)
        self.assertEqual(daily, 0)
        self.assertEqual(card, 500)
        self.assertEqual(journal, card)

    async def test_add_burns_expired_first(self):
        """«Добавить 100» — 300 живых + 100, и ежедневное сгорание ничего не меняет."""
        async with self.pool.acquire() as conn:
            await self._half_expired(conn)

            result = await apply_manual_bonus(
                conn, CLIENT, add=100, actor_id=ADMIN,
                source="client_add_bonus", now=NOW)
            card_after_edit = await self._card(conn)
            daily = await settle_client(conn, CLIENT, days(1))
            card = await self._card(conn)
            journal = await self._journal_sum(conn)
            manual = await self._manual_rows(conn)

        self.assertEqual(result, 400)
        self.assertEqual(card_after_edit, 400)
        self.assertEqual(daily, 0)
        self.assertEqual(card, 400)
        self.assertEqual(journal, card)
        self.assertEqual([row["delta"] for row in manual], [100])

    async def test_needs_exactly_one_of_set_and_add(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 300)
            for kwargs in ({}, {"new_balance": 500, "add": 100}):
                with self.assertRaises(ValueError):
                    await apply_manual_bonus(
                        conn, CLIENT, actor_id=ADMIN, source="client_set_bonus", now=NOW,
                        **kwargs)
            rows = await conn.fetchval("SELECT count(*) FROM bonus_transactions")

        self.assertEqual(rows, 0)


class _Conn:
    """Без базы: обработчику нужна только запись клиента для ответа админу."""

    def __init__(self):
        self.queries: list[str] = []

    async def fetchrow(self, query, *args):
        self.queries.append(query)
        return {"id": CLIENT, "bonus_balance": 999}


class _Acquire:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        return False


class _Pool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return _Acquire(self.conn)


class ManualBonusHandlersTests(unittest.IsolatedAsyncioTestCase):
    """«Добавить/убавить» передают прибавку, а не остаток, прочитанный до блокировки."""

    async def asyncSetUp(self):
        self.conn = _Conn()
        self.apply = AsyncMock(return_value=0)
        patches = [
            patch.object(bot, "pool", _Pool(self.conn)),
            patch.object(bot, "has_permission", AsyncMock(return_value=True)),
            patch.object(bot, "apply_manual_bonus", self.apply),
            patch.object(bot, "_find_client_by_phone",
                         AsyncMock(return_value={"id": CLIENT, "bonus_balance": 999})),
            patch.object(bot, "_fmt_client_row", MagicMock(return_value="клиент")),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _msg(self, text):
        msg = MagicMock()
        msg.text = text
        msg.from_user.id = ADMIN
        msg.answer = AsyncMock()
        return msg

    async def test_client_add_bonus_passes_add(self):
        await bot.client_add_bonus(self._msg("/client_add_bonus 0000 -50"))

        self.apply.assert_awaited_once()
        kwargs = self.apply.await_args.kwargs
        self.assertEqual(kwargs["add"], -50)
        self.assertNotIn("new_balance", kwargs)

    async def test_client_edit_add_passes_add(self):
        state = MagicMock()
        state.get_data = AsyncMock(
            return_value={"client_id": CLIENT, "edit_field": "Бонусы добавить/убавить"})
        state.update_data = AsyncMock()
        state.set_state = AsyncMock()
        state.clear = AsyncMock()

        await bot.client_edit_apply(self._msg("100"), state)

        self.apply.assert_awaited_once()
        kwargs = self.apply.await_args.kwargs
        self.assertEqual(kwargs["add"], 100)
        self.assertNotIn("new_balance", kwargs)
        self.assertFalse(any("SELECT bonus_balance" in q for q in self.conn.queries))


if __name__ == "__main__":
    unittest.main()

"""Ответ клиента «1» и «стоп» на предупреждение о сгорании бонусов
(bot.py, `handle_wahelp_inbound`, `_burn_warning_owner`, `_record_promo_callback`).

ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 3 (Р-15).

Правило владельца (вопросы 5 и 17 брифа): «1» и «стоп» относятся к последнему
письму, в котором клиента о чём-то спросили. Предупреждение позже просьбы оценить
заказ и позже промо — «1» это «перезвоните» (строка `promo_callbacks` с
`kind='burn_warning'` и цифрами из самого позднего предупреждения, ответ как после
промо), «стоп» — отказ от рассылок. Позже другое письмо — прежние ветки без
изменений. Отвеченное предупреждение второй сделки не заводит.

Живая база, как в tests/test_promo_inbound.py: DSN в TEST_DB_DSN, без него тесты
пропускаются. Таблицы клиентов, промо и заказов — урезанные копии боевых в своей
схеме; `promo_callbacks` и `bonus_burn_warnings` — ровно теми файлами миграций,
что уйдут на прод.
"""

import os
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import asyncpg

import bot

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "burn_warning_inbound_test"
ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = [ROOT / "app" / "migrations" / "0015_promo_callbacks.sql"] + sorted(
    (ROOT / "app" / "migrations").glob("*_bonus_burn_warnings.sql"))

# Только то, что читает и пишет обработчик входящих, — не копия прода.
TABLES_SQL = """
CREATE TABLE clients (
    id serial PRIMARY KEY,
    full_name text,
    phone text,
    phone_digits text,
    wahelp_preferred_channel text,
    wahelp_user_id_wa bigint,
    wahelp_user_id_tg bigint,
    wahelp_user_id_max bigint,
    wahelp_requires_connection boolean,
    promo_opt_out boolean NOT NULL DEFAULT false,
    promo_opt_out_at timestamptz,
    last_updated timestamptz
);
CREATE TABLE promo_reengagements (
    client_id integer PRIMARY KEY,
    last_variant_sent smallint NOT NULL DEFAULT 0,
    last_sent_at timestamptz,
    next_send_at timestamptz,
    responded_at timestamptz,
    response_kind text
);
CREATE TABLE orders (
    id serial PRIMARY KEY,
    client_id integer,
    created_at timestamptz NOT NULL DEFAULT NOW()
);
CREATE TABLE cleaning_orders (
    id serial PRIMARY KEY,
    client_id integer,
    rating_score smallint,
    rating_requested_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT NOW(),
    deleted_at timestamptz
);
"""

CLIENT_PHONE = "+7 916 111-22-33"
CLIENT_DIGITS = "79161112233"


def _payload(text: str) -> dict:
    return {"data": {"destination": "from_client", "message": text, "user": {"phone": "+79161112233"}}}


def _ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BurnWarningInboundTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            await admin.execute(f"CREATE SCHEMA {SCHEMA}")
        finally:
            await admin.close()
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2,
            server_settings={"search_path": SCHEMA},
        )
        async with self.pool.acquire() as conn:
            await conn.execute(TABLES_SQL)
            await bot.ensure_orders_rating_schema(conn)
            for migration in MIGRATIONS:
                await conn.execute(migration.read_text(encoding="utf-8"))
            self.client_id = await conn.fetchval(
                "INSERT INTO clients (full_name, phone, phone_digits) VALUES ($1, $2, $3) RETURNING id",
                "Анна Клиентова", CLIENT_PHONE, CLIENT_DIGITS,
            )
        self.send = mock.AsyncMock(return_value=mock.MagicMock(response=None))
        self.enqueue = mock.AsyncMock()
        self.tg = mock.MagicMock()
        self.tg.send_message = mock.AsyncMock()
        self.patches = [
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "CLIENT_MESSAGING_ENABLED", False),
            mock.patch.object(bot, "send_with_rules", self.send),
            mock.patch.object(bot, "_try_enqueue_notification", self.enqueue),
            mock.patch.object(bot, "bot", self.tg),
            mock.patch.object(bot, "ADMIN_TG_IDS", {111}),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in reversed(self.patches):
            p.stop()
        await self.pool.close()
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        finally:
            await admin.close()

    # --- данные ---

    async def _warning(self, burn_date: date, amount: int, *, created_at: datetime,
                       balance: int = 500) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO bonus_burn_warnings (client_id, burn_date, amount, balance, created_at) "
                "VALUES ($1, $2, $3, $4, $5)",
                self.client_id, burn_date, amount, balance, created_at,
            )

    async def _promo(self, *, sent_at: datetime) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO promo_reengagements (client_id, last_variant_sent, last_sent_at) "
                "VALUES ($1, 1, $2)",
                self.client_id, sent_at,
            )

    async def _order_awaiting_rating(self, *, requested_at: datetime) -> int:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "INSERT INTO orders (client_id, created_at, rating_requested_at) "
                "VALUES ($1, $2, $3) RETURNING id",
                self.client_id, _ago(5), requested_at,
            )

    async def _callbacks(self) -> list:
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                "SELECT source, client_id, phone, name, response_text, kind, burn_amount, burn_date "
                "FROM promo_callbacks ORDER BY id"
            )

    async def _warnings(self) -> list:
        async with self.pool.acquire() as conn:
            return await conn.fetch(
                "SELECT burn_date, responded_at, response_kind FROM bonus_burn_warnings ORDER BY burn_date"
            )

    async def _order_rating(self, order_id: int):
        async with self.pool.acquire() as conn:
            return await conn.fetchval("SELECT rating_score FROM orders WHERE id=$1", order_id)

    async def _promo_state(self) -> asyncpg.Record:
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(
                "SELECT responded_at, response_kind FROM promo_reengagements WHERE client_id=$1",
                self.client_id,
            )

    # --- «1» на предупреждение ---

    async def test_interest_after_warning_creates_burn_callback(self):
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        rows = await self._callbacks()
        self.assertEqual(len(rows), 1)
        self.assertEqual(dict(rows[0]), {
            "source": "client", "client_id": self.client_id, "phone": CLIENT_PHONE,
            "name": "Анна Клиентова", "response_text": "1", "kind": "burn_warning",
            "burn_amount": 200, "burn_date": date(2027, 1, 16),
        })
        self.send.assert_awaited_once()
        self.assertEqual(self.send.await_args.kwargs["text"], bot.CLIENT_PROMO_INTEREST_REPLY)
        warning = (await self._warnings())[0]
        self.assertIsNotNone(warning["responded_at"])
        self.assertEqual(warning["response_kind"], "interest")
        self.tg.send_message.assert_not_awaited()                   # админам — ничего

    async def test_one_callback_for_two_pending_warnings(self):
        """Слабое место 3: две порции в окне догона — одна сделка, оба отвечены."""
        same_run = _ago(1)                    # одна транзакция задачи — одно created_at
        await self._warning(date(2027, 1, 14), 150, created_at=same_run)
        await self._warning(date(2027, 1, 16), 200, created_at=same_run)

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        rows = await self._callbacks()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["burn_date"], date(2027, 1, 16))
        self.assertEqual(rows[0]["burn_amount"], 200)
        warnings = await self._warnings()
        self.assertEqual([w["response_kind"] for w in warnings], ["interest", "interest"])
        self.assertTrue(all(w["responded_at"] is not None for w in warnings))

    async def test_repeat_interest_ignored(self):
        """Слабое место 4: вторая «1» сделки не заводит."""
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(1))

        first = await bot.handle_wahelp_inbound(_payload("1"))
        second = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(len(await self._callbacks()), 1)
        self.send.assert_awaited_once()

    # --- кто последний спросил ---

    async def test_rating_after_warning_wins(self):
        """Слабое место 5: просьба оценить заказ позже предупреждения — «1» это оценка."""
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(2))
        order_id = await self._order_awaiting_rating(requested_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        self.assertEqual(await self._order_rating(order_id), 1)
        self.assertEqual(await self._callbacks(), [])
        self.assertIsNone((await self._warnings())[0]["responded_at"])
        self.assertEqual(self.enqueue.await_args.kwargs["event_key"], "order_rating_response_low_client")

    async def test_warning_after_rating_wins(self):
        order_id = await self._order_awaiting_rating(requested_at=_ago(2))
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        self.assertIsNone(await self._order_rating(order_id))
        rows = await self._callbacks()
        self.assertEqual([r["kind"] for r in rows], ["burn_warning"])
        self.enqueue.assert_not_awaited()                           # оценки не было

    async def test_warning_after_promo_wins(self):
        await self._promo(sent_at=_ago(3))
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        rows = await self._callbacks()
        self.assertEqual([r["kind"] for r in rows], ["burn_warning"])
        self.assertIsNone((await self._promo_state())["responded_at"])

    async def test_promo_after_warning_wins(self):
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(3))
        await self._promo(sent_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        rows = await self._callbacks()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "promo")
        self.assertIsNone(rows[0]["burn_amount"])
        self.assertIsNone(rows[0]["burn_date"])
        self.assertEqual((await self._promo_state())["response_kind"], "interest")
        self.assertIsNone((await self._warnings())[0]["responded_at"])

    # --- «стоп» ---

    async def test_stop_after_warning_opts_out(self):
        await self._warning(date(2027, 1, 16), 200, created_at=_ago(1))

        handled = await bot.handle_wahelp_inbound(_payload("Стоп"))

        self.assertTrue(handled)
        async with self.pool.acquire() as conn:
            client = await conn.fetchrow(
                "SELECT promo_opt_out, promo_opt_out_at FROM clients WHERE id=$1", self.client_id)
        self.assertTrue(client["promo_opt_out"])
        self.assertIsNotNone(client["promo_opt_out_at"])
        self.send.assert_awaited_once()
        self.assertEqual(self.send.await_args.kwargs["text"], bot.STOP_AUTO_REPLY)
        warning = (await self._warnings())[0]
        self.assertEqual(warning["response_kind"], "stop")
        self.assertIsNotNone(warning["responded_at"])
        self.assertEqual(await self._callbacks(), [])

    # --- без предупреждений ---

    async def test_promo_flow_unchanged_without_warning(self):
        await self._promo(sent_at=_ago(3))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        rows = await self._callbacks()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "promo")
        self.assertEqual(rows[0]["source"], "client")
        self.send.assert_awaited_once()
        self.assertEqual(self.send.await_args.kwargs["text"], bot.CLIENT_PROMO_INTEREST_REPLY)
        self.assertEqual((await self._promo_state())["response_kind"], "interest")


if __name__ == "__main__":
    unittest.main()

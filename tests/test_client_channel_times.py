"""Бот помнит, когда клиент писал в мессенджер и когда мессенджер закрылся.

ТЗ docs/plans/2026-12-23-где-писал-клиент.md, задача 2 (Р-42).

`client_channels.last_inbound_at` — последнее сообщение клиента из этого
мессенджера: ставит `mark_client_main_channel`, назад время не идёт.
`client_channels.closed_at` — мессенджер стал `dead` («не подключён») или
`unavailable` из-за зависания письма; «слишком много попыток» его не ставит,
и ничто его не очищает: ни сообщение клиента, ни еженедельная уборка.
Код собеседника, записанный у нескольких клиентов, ставит основной у всех.

На настоящем Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается): своя
схема с минимальной `clients`, `client_channels` — функцией бота, заполнение
`closed_at` — файлом миграции 0022. Флаги подменяются в `crm.wahelp_dispatcher`.
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import asyncpg

import bot
from crm import wahelp_dispatcher as wd

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
MIGRATION = (Path(__file__).resolve().parent.parent
             / "app" / "migrations" / "0022_client_channels_times.sql")
SCHEMA = "client_channel_times_test"

# Только колонки, которые читают отправка и правило основного канала.
TABLES_SQL = f"""
CREATE SCHEMA {SCHEMA};
CREATE TABLE {SCHEMA}.clients (
    id serial PRIMARY KEY,
    full_name text,
    phone text,
    phone_digits text,
    wahelp_preferred_channel text,
    wahelp_user_id_wa bigint,
    wahelp_user_id_tg bigint,
    wahelp_user_id_max bigint,
    wahelp_requires_connection boolean,
    last_updated timestamptz
);
"""

CLIENT_PHONE = "+7 916 111-22-33"
CLIENT_DIGITS = "79161112233"
NUMBER_MAX2 = 135958
RATE_LIMIT_TEXT = "Слишком много попыток"
NOT_CONNECTED_TEXT = "Мессенджер не подключен"

LONG_AGO = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
EARLIER = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


class SenderCodeTests(unittest.TestCase):
    def test_sender_code(self):
        for raw, expected in (
            (4242, 4242), (" 4242 ", 4242), ("abc-4242", None), (True, None),
            (0, None), (-5, None), (None, None),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(bot._sender_code({"user": {"id": raw}}), expected)
        self.assertIsNone(bot._sender_code({}))
        self.assertIsNone(bot._sender_code({"user": "4242"}))


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class ClientChannelTimesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            await admin.execute(TABLES_SQL)
            await admin.execute(f"SET search_path TO {SCHEMA}")
            # Таблица каналов — ровно той функцией, что заводит её на проде.
            await bot.ensure_client_channels_schema(admin)
        finally:
            await admin.close()
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2,
            server_settings={"search_path": SCHEMA},
        )
        for p in (
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "CHANNEL_NUMBER_TO_KIND", {str(NUMBER_MAX2): "clients_max2"}),
            mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True),
            mock.patch.object(wd, "MAX_CHANNEL_ENABLED", False),
            mock.patch.object(wd, "DAILY_SEND_LIMIT", 0),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        finally:
            await admin.close()

    # --- данные ---

    async def _client(self, conn, *, phone=CLIENT_PHONE, digits=CLIENT_DIGITS) -> int:
        return await conn.fetchval(
            """
            INSERT INTO clients (full_name, phone, phone_digits, wahelp_requires_connection)
            VALUES ('Анна Клиентова', $1, $2, false) RETURNING id
            """,
            phone, digits,
        )

    async def _channel(self, conn, client_id: int, key: str, status: str, user_id=None) -> None:
        await conn.execute(
            """
            INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status, priority_set_at)
            VALUES ($1, $2, $3, $4, $5, CASE WHEN $5 = 'priority' THEN $6::timestamptz END)
            """,
            client_id, CLIENT_PHONE, key, user_id, status, EARLIER,
        )

    async def _set(self, conn, client_id: int, key: str, **columns) -> None:
        for column, value in columns.items():
            await conn.execute(
                f"UPDATE client_channels SET {column} = $3 WHERE client_id = $1 AND channel = $2",
                client_id, key, value,
            )

    async def _row(self, conn, client_id: int, key: str):
        return await conn.fetchrow(
            "SELECT * FROM client_channels WHERE client_id = $1 AND channel = $2", client_id, key,
        )

    def _assert_just_now(self, value) -> None:
        self.assertIsNotNone(value)
        self.assertLess(abs(datetime.now(timezone.utc) - value), timedelta(minutes=1))

    async def _send(self, conn, client_id: int, errors: dict[str, wd.WahelpAPIError]) -> wd.SendResult:
        """Письмо по цепочке; каналы из `errors` отвечают ошибкой Wahelp."""
        async def fake_send(channel, *, user_id, text):
            if channel in errors:
                raise errors[channel]
            return {"id": f"sent-{channel}"}

        contact = wd.ClientContact(client_id=client_id, phone=CLIENT_PHONE, name="Анна Клиентова")
        with mock.patch.object(wd, "send_text_message", mock.AsyncMock(side_effect=fake_send)):
            return await wd.send_with_rules(conn, contact, text="Текст", event_key="order_created")

    # --- когда клиент писал ---

    async def test_inbound_sets_last_inbound_at(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "priority", 11)

        # Строки нового MAX ещё нет, затем она уже есть.
        for _ in range(2):
            await bot.handle_wahelp_inbound({"data": {
                "destination": "from_client", "message": None, "channel_id": NUMBER_MAX2,
                "user": {"phone": CLIENT_PHONE, "id": 4242},
            }})
            async with self.pool.acquire() as conn:
                max2 = await self._row(conn, client_id, "max2")
                wa = await self._row(conn, client_id, "wa")
                await self._set(conn, client_id, "max2", last_inbound_at=LONG_AGO)
            self._assert_just_now(max2["last_inbound_at"])
            self.assertIsNone(wa["last_inbound_at"])

    async def test_inbound_at_never_goes_back(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await wd.mark_client_main_channel(conn, client_id, "clients_max2", 4242, inbound_at=EARLIER)
            first = await self._row(conn, client_id, "max2")
            await wd.mark_client_main_channel(conn, client_id, "clients_max2", None, inbound_at=LONG_AGO)
            older = await self._row(conn, client_id, "max2")
            await wd.mark_client_main_channel(conn, client_id, "clients_max2", None, inbound_at=LATER)
            newer = await self._row(conn, client_id, "max2")
        self.assertEqual(first["last_inbound_at"], EARLIER)
        self.assertEqual(older["last_inbound_at"], EARLIER)
        self.assertEqual(newer["last_inbound_at"], LATER)

    # --- когда мессенджер закрылся ---

    async def test_first_hang_keeps_closed_at_empty(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "max2", "priority", 555)
            await bot._mark_hung_channel(conn, client_id, "max2")
            row = await self._row(conn, client_id, "max2")
        self.assertEqual(row["status"], "priority")
        self.assertIsNone(row["closed_at"])

    async def test_hung_twice_sets_closed_at(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "max2", "priority", 555)
            await bot._mark_hung_channel(conn, client_id, "max2")
            await bot._mark_hung_channel(conn, client_id, "max2")
            row = await self._row(conn, client_id, "max2")
        self.assertEqual(row["status"], "unavailable")
        self._assert_just_now(row["closed_at"])

    async def test_hang_sets_closed_at_without_main_rule(self):
        # Не основной канал и выключенное правило: `unavailable` — с первого зависания.
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "empty", 11)
            await self._channel(conn, client_id, "max2", "priority", 555)
            await bot._mark_hung_channel(conn, client_id, "wa")
            with mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", False):
                await bot._mark_hung_channel(conn, client_id, "max2")
            for key in ("wa", "max2"):
                row = await self._row(conn, client_id, key)
                self.assertEqual(row["status"], "unavailable")
                self._assert_just_now(row["closed_at"])

    async def test_dead_sets_closed_at(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "priority", 11)
            await self._channel(conn, client_id, "tg", "empty", 22)
            result = await self._send(conn, client_id, {
                "clients_wa": wd.WahelpAPIError(400, NOT_CONNECTED_TEXT),
            })
            wa = await self._row(conn, client_id, "wa")
            tg = await self._row(conn, client_id, "tg")
        self.assertEqual(result.channel, "clients_tg")
        self.assertEqual(wa["status"], "dead")
        self._assert_just_now(wa["closed_at"])
        self.assertIsNone(tg["closed_at"])

    async def test_rate_limit_does_not_close(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "empty", 11)
            await self._channel(conn, client_id, "tg", "empty", 22)
            await self._channel(conn, client_id, "max2", "empty", 555)
            # Telegram закрывался раньше: лимит прежнее время не трогает.
            await self._set(conn, client_id, "tg", closed_at=LONG_AGO)
            result = await self._send(conn, client_id, {
                "clients_wa": wd.WahelpAPIError(429, RATE_LIMIT_TEXT),
                "clients_tg": wd.WahelpAPIError(429, RATE_LIMIT_TEXT),
            })
            wa = await self._row(conn, client_id, "wa")
            tg = await self._row(conn, client_id, "tg")
        self.assertEqual(result.channel, "clients_max2")
        self.assertEqual((wa["status"], tg["status"]), ("unavailable", "unavailable"))
        self.assertIsNone(wa["closed_at"])
        self.assertEqual(tg["closed_at"], LONG_AGO)

    async def test_client_message_keeps_closed_at(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "max2", "unavailable", 555)
            await self._set(conn, client_id, "max2", closed_at=EARLIER)
            await wd.mark_client_main_channel(conn, client_id, "clients_max2", None)
            row = await self._row(conn, client_id, "max2")
        self.assertEqual(row["status"], "priority")
        self.assertEqual(row["closed_at"], EARLIER)

    async def test_weekly_clear_keeps_closed_at(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "dead", 11)
            await self._channel(conn, client_id, "tg", "unavailable", 22)
            await self._set(conn, client_id, "wa", dead_set_at=LONG_AGO, closed_at=LONG_AGO)
            await self._set(conn, client_id, "tg", unavailable_set_at=EARLIER, closed_at=EARLIER)

        await bot.clear_dead_channels_weekly()

        async with self.pool.acquire() as conn:
            wa = await self._row(conn, client_id, "wa")
            tg = await self._row(conn, client_id, "tg")
        self.assertEqual((wa["status"], tg["status"]), ("empty", "empty"))
        self.assertEqual(wa["closed_at"], LONG_AGO)
        self.assertEqual(tg["closed_at"], EARLIER)

    # --- один собеседник у нескольких клиентов ---

    async def test_shared_code_marks_both_clients(self):
        async with self.pool.acquire() as conn:
            clients = []
            for index in range(2):
                client_id = await self._client(
                    conn, phone=f"+7 900 000-00-0{index}", digits=f"7900000000{index}")
                await self._channel(conn, client_id, "wa", "priority", 11 + index)
                await self._channel(conn, client_id, "max2", "empty", 4242)
                clients.append(client_id)
            stranger = await self._client(conn, phone="+7 900 000-00-09", digits="79000000009")
            await self._channel(conn, stranger, "wa", "priority", 19)
            await self._channel(conn, stranger, "max2", "empty", 9999)

        await bot.handle_wahelp_inbound({"data": {
            "destination": "from_client", "message": None, "channel_id": NUMBER_MAX2,
            "user": {"id": 4242},
        }})

        async with self.pool.acquire() as conn:
            for client_id in clients:
                max2 = await self._row(conn, client_id, "max2")
                self.assertEqual(max2["status"], "priority")
                self._assert_just_now(max2["last_inbound_at"])
                self.assertEqual((await self._row(conn, client_id, "wa"))["status"], "empty")
            other = await self._row(conn, stranger, "max2")
            self.assertEqual(other["status"], "empty")
            self.assertIsNone(other["last_inbound_at"])

    # --- миграция 0022 ---

    async def test_migration_backfill(self):
        cases = (
            # ключ, статус, dead_set_at, unavailable_set_at, ошибка → closed_at
            ("wa", "dead", EARLIER, LONG_AGO, NOT_CONNECTED_TEXT, EARLIER),
            ("tg", "unavailable", LONG_AGO, LATER, "sent_timeout", LATER),
            ("max", "unavailable", None, LATER, RATE_LIMIT_TEXT, None),
            ("max2", "empty", LONG_AGO, None, None, None),
        )
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            for key, status, dead_at, unavailable_at, error, _ in cases:
                await self._channel(conn, client_id, key, status)
                await self._set(conn, client_id, key, dead_set_at=dead_at,
                                unavailable_set_at=unavailable_at, last_error_code=error)
            # Таблица — как на проде до миграции: без новых колонок.
            await conn.execute("ALTER TABLE client_channels "
                               "DROP COLUMN IF EXISTS last_inbound_at, DROP COLUMN IF EXISTS closed_at")
            sql = MIGRATION.read_text(encoding="utf-8")
            await conn.execute(sql)
            for key, *_, expected in cases:
                with self.subTest(key=key):
                    row = await self._row(conn, client_id, key)
                    self.assertEqual(row["closed_at"], expected)
                    self.assertIsNone(row["last_inbound_at"])
            # Повторный запуск уже записанное время не переписывает.
            await self._set(conn, client_id, "wa", closed_at=LATER)
            await conn.execute(sql)
            self.assertEqual((await self._row(conn, client_id, "wa"))["closed_at"], LATER)


if __name__ == "__main__":
    unittest.main()

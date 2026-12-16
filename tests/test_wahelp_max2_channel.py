"""Второй MAX как пятый вид канала `clients_max2` (ключ строки `max2`).

ТЗ docs/plans/2026-12-16-второй-max-и-основной-канал.md, задача 1 (Р-32).

Новый MAX стоит в цепочке перед старым: WhatsApp → Telegram → новый MAX →
старый MAX. Свой выключатель `WAHELP_CLIENTS_MAX2_ENABLED` (по умолчанию
выключен): выключен — канал не участвует ни в отправке, ни в выборе основного,
и строка `max2` в `client_channels` не заводится. Промо и поздравления в новый
MAX — по выключателю промо старого (`WAHELP_CLIENTS_MAX_PROMO_ENABLED`), письма
про бонусы идут. Адрес клиента в новом MAX живёт только в `client_channels`:
колонки в `clients` для него нет.

Флаги подменяются в `crm.wahelp_dispatcher`. Часть с базой — на настоящем
Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается): своя схема с
минимальной `clients`, `client_channels` — ровно функцией бота.
"""

import os
import unittest
from unittest import mock

import asyncpg

import bot
from crm import wahelp_dispatcher as wd
from notifications import outbox

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "wahelp_max2_test"

# Только колонки, которые читают и пишут затронутые функции, — не копия прода:
# `ensure_client_channels_schema` (id, phone, wahelp_user_id_wa/tg/max),
# `_persist_user_id` и `_set_preferred_channel` (wahelp_requires_connection,
# wahelp_preferred_channel, last_updated).
TABLES_SQL = f"""
CREATE SCHEMA {SCHEMA};
CREATE TABLE {SCHEMA}.clients (
    id serial PRIMARY KEY,
    full_name text,
    phone text,
    wahelp_preferred_channel text,
    wahelp_user_id_wa bigint,
    wahelp_user_id_tg bigint,
    wahelp_user_id_max bigint,
    wahelp_requires_connection boolean,
    last_updated timestamptz
);
"""

CLIENT_PHONE = "+7 916 111-22-33"


class Max2ChannelFlagsTests(unittest.TestCase):
    def test_order_max2_before_max(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            self.assertEqual(
                wd.client_channel_order(),
                ["clients_wa", "clients_tg", "clients_max2", "clients_max"],
            )

    def test_order_max2_off(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            self.assertNotIn("clients_max2", wd.client_channel_order())
            self.assertEqual(wd.client_channel_order(), ["clients_wa", "clients_tg", "clients_max"])

    def test_promo_not_in_max2(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_PROMO_ENABLED", False):
            self.assertIs(wd.is_channel_allowed_for_event("clients_max2", "promo_reengage_first"), False)
            self.assertIs(wd.is_channel_allowed_for_event("clients_max2", "birthday_congrats_variant_1"), False)

    def test_bonus_letters_in_max2(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_PROMO_ENABLED", False):
            self.assertIs(wd.is_channel_allowed_for_event("clients_max2", "bonus_burn_warning"), True)
            self.assertIs(wd.is_channel_allowed_for_event("clients_max2", "bonus_correction"), True)

    def test_max2_disabled_not_allowed(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False):
            self.assertIs(wd.is_channel_allowed_for_event("clients_max2", "order_created"), False)

    def test_is_channel_enabled(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            self.assertIs(wd.is_channel_enabled("clients_max2"), False)
            self.assertIs(wd.is_channel_enabled("clients_max"), True)
            self.assertIs(wd.is_channel_enabled("clients_wa"), True)
            self.assertIs(wd.is_channel_enabled("clients_tg"), True)
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", False):
            self.assertIs(wd.is_channel_enabled("clients_max2"), True)
            self.assertIs(wd.is_channel_enabled("clients_max"), False)

    def test_keys_max2_regardless_of_switch(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False):
            self.assertEqual(wd.MAX2_CHANNEL, "clients_max2")
            self.assertEqual(wd.CHANNEL_TO_KEY[wd.MAX2_CHANNEL], "max2")
            self.assertEqual(wd.KEY_TO_CHANNEL["max2"], "clients_max2")
            self.assertEqual(
                wd.KEY_TO_CHANNEL,
                {"wa": "clients_wa", "tg": "clients_tg", "max": "clients_max", "max2": "clients_max2"},
            )

    def test_outbox_key_max2(self):
        self.assertEqual(outbox._map_channel_to_key("clients_max2"), "max2")


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class Max2ChannelRealDbTests(unittest.IsolatedAsyncioTestCase):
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

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        finally:
            await admin.close()

    # --- данные ---

    async def _client(self, conn, *, wa=None, tg=None, max_=None, requires_connection=False) -> int:
        return await conn.fetchval(
            """
            INSERT INTO clients (full_name, phone, wahelp_user_id_wa, wahelp_user_id_tg,
                                 wahelp_user_id_max, wahelp_requires_connection)
            VALUES ($1, $2, $3, $4, $5, $6) RETURNING id
            """,
            "Анна Клиентова", CLIENT_PHONE, wa, tg, max_, requires_connection,
        )

    async def _channel(self, conn, client_id: int, key: str, status: str, user_id=None) -> None:
        await conn.execute(
            """
            INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status, priority_set_at)
            VALUES ($1, $2, $3, $4, $5, CASE WHEN $5 = 'priority' THEN NOW() END)
            """,
            client_id, CLIENT_PHONE, key, user_id, status,
        )

    async def _max2_main_client(self, conn) -> int:
        client_id = await self._client(conn)
        await self._channel(conn, client_id, "wa", "empty")
        await self._channel(conn, client_id, "tg", "empty")
        await self._channel(conn, client_id, "max2", "priority", user_id=555)
        return client_id

    def _contact(self, client_id: int) -> wd.ClientContact:
        return wd.ClientContact(client_id=client_id, phone=CLIENT_PHONE, name="Анна Клиентова")

    # --- тесты ---

    async def test_priority_max2_first(self):
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            async with self.pool.acquire() as conn:
                client_id = await self._max2_main_client(conn)
                attempts = await wd._build_channel_sequence_v2(
                    conn, self._contact(client_id), event_key="order_created",
                )
        self.assertEqual(
            attempts[0],
            wd.ChannelAttempt(channel="clients_max2", address_kind="user_id", user_id=555),
        )

    async def test_promo_skips_max2_main(self):
        # П. 4 «На что смотреть»: промо при основном «новый MAX» не пропадает,
        # а идёт по цепочке WhatsApp → Telegram.
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_PROMO_ENABLED", False):
            async with self.pool.acquire() as conn:
                client_id = await self._max2_main_client(conn)
                attempts = await wd._build_channel_sequence_v2(
                    conn, self._contact(client_id), event_key="promo_reengage_first",
                )
        channels = [a.channel for a in attempts]
        self.assertNotIn("clients_max2", channels)
        self.assertNotIn("clients_max", channels)
        self.assertEqual(channels[:2], ["clients_wa", "clients_tg"])

    async def test_backfill_max2_only_when_enabled(self):
        # Решение координатора R1: выключен — строку `max2` не заводим,
        # цепочка как сегодня; включён — заводим.
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            async with self.pool.acquire() as conn:
                client_id = await self._client(conn)
                attempts = await wd._build_channel_sequence_v2(
                    conn, self._contact(client_id), event_key="order_created",
                )
                keys_off = sorted(await conn.fetchval(
                    "SELECT array_agg(channel) FROM client_channels WHERE client_id = $1", client_id,
                ))
        self.assertEqual(keys_off, ["max", "tg", "wa"])
        self.assertEqual([a.channel for a in attempts], ["clients_wa", "clients_tg", "clients_max"])

        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True):
            async with self.pool.acquire() as conn:
                attempts = await wd._build_channel_sequence_v2(
                    conn, self._contact(client_id), event_key="order_created",
                )
                max2_rows = await conn.fetchval(
                    "SELECT COUNT(*) FROM client_channels WHERE client_id = $1 AND channel = 'max2'",
                    client_id,
                )
        self.assertEqual(max2_rows, 1)
        self.assertEqual(
            [a.channel for a in attempts],
            ["clients_wa", "clients_tg", "clients_max2", "clients_max"],
        )

    async def test_persist_user_id_max2(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn, wa=11, tg=22, max_=33, requires_connection=True)
            await self._channel(conn, client_id, "max2", "empty")
            await wd._persist_user_id(conn, self._contact(client_id), "clients_max2", 777)
            stored = await conn.fetchval(
                "SELECT wahelp_user_id FROM client_channels WHERE client_id = $1 AND channel = 'max2'",
                client_id,
            )
            client = await conn.fetchrow(
                "SELECT wahelp_requires_connection, wahelp_user_id_wa, wahelp_user_id_tg, wahelp_user_id_max "
                "FROM clients WHERE id = $1",
                client_id,
            )
        self.assertEqual(stored, 777)
        self.assertIs(client["wahelp_requires_connection"], False)
        self.assertEqual(
            (client["wahelp_user_id_wa"], client["wahelp_user_id_tg"], client["wahelp_user_id_max"]),
            (11, 22, 33),
        )

    async def test_persist_user_id_max2_creates_row(self):
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await wd._persist_user_id(conn, self._contact(client_id), "clients_max2", 777)
            row = await conn.fetchrow(
                "SELECT wahelp_user_id, status FROM client_channels "
                "WHERE client_id = $1 AND channel = 'max2'",
                client_id,
            )
        self.assertIsNotNone(row)
        self.assertEqual((row["wahelp_user_id"], row["status"]), (777, "empty"))

    async def test_send_via_channel_max2_uses_stored_id(self):
        send = mock.AsyncMock(return_value={"success": True})
        ensure = mock.AsyncMock(return_value=999)
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True), \
                mock.patch.object(wd, "DAILY_SEND_LIMIT", 0), \
                mock.patch.object(wd, "send_text_message", send), \
                mock.patch.object(wd, "ensure_user_in_channel", ensure):
            async with self.pool.acquire() as conn:
                client_id = await self._client(conn)
                await self._channel(conn, client_id, "max2", "empty", user_id=555)
                result = await wd.send_via_channel(
                    conn, self._contact(client_id), "clients_max2",
                    text="Текст", event_key="order_created",
                )
        self.assertEqual(result.channel, "clients_max2")
        send.assert_awaited_once()
        self.assertEqual(send.await_args.args, ("clients_max2",))
        self.assertEqual(send.await_args.kwargs["user_id"], 555)
        ensure.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

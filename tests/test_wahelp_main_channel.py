"""Основной канал клиента — мессенджер, из которого он написал нам сам.

ТЗ docs/plans/2026-12-16-второй-max-и-основной-канал.md, задача 3 (Р-32).

Входящее от клиента (метки `from_client`, `from`) ставит его мессенджер в
`client_channels` в `priority`, прочие основные — в `empty`; строка канала
заводится, если её не было, мёртвый и недоступный канал оживают. Клиент — по
номеру (`clients.phone_digits`), без номера — по коду собеседника
(`data["user"]["id"]`) в строке этого канала. Не узнали клиента, канал не из
четырёх клиентских (`leads`, чужой uuid, без канала), канал выключен, правило
выключено (`WAHELP_MAIN_CHANNEL_RULE_ENABLED`), метка не клиента — строки не
меняются. Ошибка правила обработчик не роняет.

На настоящем Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается): своя
схема с минимальными `clients`, `orders`, `promo_reengagements`; `client_channels`
и поля оценки у `orders` — функциями бота, таблицы уборок — файлами миграций
(0006, 0010, 0016), как в tests/test_cleaning_rating_inbound.py. Флаги
подменяются в `crm.wahelp_dispatcher`, uuid каналов — в `bot.CHANNEL_UUID_TO_KIND`.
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
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "app" / "migrations"
SCHEMA = "wahelp_main_channel_test"

# Только колонки, которые читают обработчик входящих и правило основного канала.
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
CREATE TABLE {SCHEMA}.promo_reengagements (
    client_id integer PRIMARY KEY,
    last_variant_sent smallint NOT NULL DEFAULT 0,
    last_sent_at timestamptz,
    next_send_at timestamptz,
    responded_at timestamptz,
    response_kind text
);
CREATE TABLE {SCHEMA}.orders (
    id serial PRIMARY KEY,
    client_id integer,
    created_at timestamptz NOT NULL DEFAULT NOW()
);
"""

CLIENT_PHONE = "+7 916 111-22-33"
CLIENT_DIGITS = "79161112233"

UUID_WA = "uuid-wa-0001"
UUID_TG = "uuid-tg-0002"
UUID_MAX = "uuid-max-0003"
UUID_MAX2 = "uuid-max2-0004"
UUID_LEADS = "uuid-leads-0005"
UUID_MAP = {
    UUID_WA: "clients_wa",
    UUID_TG: "clients_tg",
    UUID_MAX: "clients_max",
    UUID_MAX2: "clients_max2",
    UUID_LEADS: "leads",
}

# Р-36: настоящие входящие несут номер канала (`channel_id`), а не uuid.
NUMBER_WA = 15016
NUMBER_TG = 41245
NUMBER_MAX = 90006
NUMBER_MAX2 = 135958
NUMBER_MAP = {
    str(NUMBER_WA): "clients_wa",
    str(NUMBER_TG): "clients_tg",
    str(NUMBER_MAX): "clients_max",
    str(NUMBER_MAX2): "clients_max2",
}
CHECK_MARK = "WAHelp сверка кода"

_NO_CHANNEL = object()


def _migration(name: str) -> str:
    return (MIGRATIONS_DIR / name).read_text(encoding="utf-8")


def _payload(uuid=UUID_MAX2, *, text="Здравствуйте", phone=CLIENT_PHONE, user_id=None,
             destination="from_client") -> dict:
    user = {}
    if phone is not None:
        user["phone"] = phone
    if user_id is not None:
        user["id"] = user_id
    data = {"destination": destination, "message": text, "user": user}
    if uuid is not _NO_CHANNEL:
        data["channel"] = {"uuid": uuid}
    return {"data": data}


def _real_payload(number=NUMBER_MAX2, *, text="Здравствуйте", phone=CLIENT_PHONE, user_id=None,
                  uid=None, number_in_user_only=False) -> dict:
    """Входящее, как его шлёт Wahelp (журнал 17.12): номер канала в `channel_id`
    и `user.channel_id`, объекта `channel` нет."""
    user = {"channel_id": number}
    if phone is not None:
        user["phone"] = phone
    if user_id is not None:
        user["id"] = user_id
    if uid is not None:
        user["uid"] = uid
    data = {"destination": "from_client", "message": text, "user": user}
    if not number_in_user_only:
        data["channel_id"] = number
    return {"data": data}


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class MainChannelRuleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            await admin.execute(TABLES_SQL)
            await admin.execute(f"SET search_path TO {SCHEMA}")
            # Таблица каналов — ровно той функцией, что заводит её на проде.
            await bot.ensure_client_channels_schema(admin)
            await bot.ensure_orders_rating_schema(admin)
            await admin.execute(_migration("0006_cleaning.sql"))
            await admin.execute(_migration("0010_cleaning_orders_comment.sql"))
            await admin.execute(_migration("0016_cleaning_orders_rating.sql"))
        finally:
            await admin.close()
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2,
            server_settings={"search_path": SCHEMA},
        )
        self.enqueue = mock.AsyncMock()
        self.tg = mock.MagicMock()
        self.tg.send_message = mock.AsyncMock()
        self.patches = [
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "CLIENT_MESSAGING_ENABLED", False),
            mock.patch.object(bot, "CHANNEL_UUID_TO_KIND", dict(UUID_MAP)),
            mock.patch.object(bot, "CHANNEL_NUMBER_TO_KIND", dict(NUMBER_MAP)),
            mock.patch.object(bot, "_try_enqueue_notification", self.enqueue),
            mock.patch.object(bot, "bot", self.tg),
            mock.patch.object(bot, "ADMIN_TG_IDS", {111}),
            mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True),
            mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True),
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

    async def _client(self, *, phone=CLIENT_PHONE, digits=CLIENT_DIGITS,
                      channels=(("wa", "priority", 11), ("tg", "empty", None), ("max", "empty", None))) -> int:
        """Клиент и его строки каналов: (ключ, статус, код собеседника)."""
        async with self.pool.acquire() as conn:
            client_id = await conn.fetchval(
                "INSERT INTO clients (full_name, phone, phone_digits) VALUES ($1, $2, $3) RETURNING id",
                "Анна Клиентова", phone, digits,
            )
            for key, status, user_id in channels:
                await conn.execute(
                    """
                    INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status,
                                                 priority_set_at, dead_set_at, unavailable_set_at)
                    VALUES ($1, $2, $3, $4, $5,
                            CASE WHEN $5 = 'priority' THEN NOW() - INTERVAL '1 day' END,
                            CASE WHEN $5 = 'dead' THEN NOW() - INTERVAL '1 day' END,
                            CASE WHEN $5 = 'unavailable' THEN NOW() - INTERVAL '1 hour' END)
                    """,
                    client_id, phone, key, user_id, status,
                )
        return client_id

    async def _rows(self, client_id: int) -> dict[str, asyncpg.Record]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT channel, status, wahelp_user_id, priority_set_at, unavailable_set_at "
                "FROM client_channels WHERE client_id = $1",
                client_id,
            )
        return {row["channel"]: row for row in rows}

    async def _statuses(self, client_id: int) -> dict[str, str]:
        return {key: row["status"] for key, row in (await self._rows(client_id)).items()}

    async def _snapshot(self) -> list[tuple]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM client_channels ORDER BY client_id, channel"
            )
        return [tuple(row) for row in rows]

    async def _set_requires_connection(self, client_id: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE clients SET wahelp_requires_connection = true WHERE id = $1", client_id,
            )

    async def _requires_connection(self) -> list[tuple]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, wahelp_requires_connection FROM clients ORDER BY id"
            )
        return [tuple(row) for row in rows]

    async def _order_awaiting_rating(self, client_id: int) -> int:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "INSERT INTO orders (client_id, created_at, rating_requested_at) "
                "VALUES ($1, $2, $3) RETURNING id",
                client_id,
                datetime.now(timezone.utc) - timedelta(days=3),
                datetime.now(timezone.utc) - timedelta(days=1),
            )

    # --- клиент написал — его мессенджер основной ---

    async def test_message_makes_max2_main(self):
        client_id = await self._client()

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, user_id=4242))

        rows = await self._rows(client_id)
        self.assertEqual(rows["max2"]["status"], "priority")
        self.assertEqual(rows["max2"]["wahelp_user_id"], 4242)
        self.assertIsNotNone(rows["max2"]["priority_set_at"])
        self.assertEqual(rows["wa"]["status"], "empty")
        self.assertEqual(rows["tg"]["status"], "empty")
        self.assertEqual(rows["max"]["status"], "empty")

    async def _last_inbound(self, client_id: int, key: str):
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT last_inbound_at FROM client_channels WHERE client_id = $1 AND channel = $2",
                client_id, key,
            )

    _TG_MAIN = (("wa", "empty", 11), ("tg", "priority", 12), ("max", "empty", None))

    async def test_updated_event_does_not_move_main(self):
        client_id = await self._client(channels=self._TG_MAIN)
        for field in ("event", "action"):
            with self.subTest(field=field):
                payload = _real_payload(NUMBER_WA, user_id=11)
                payload[field] = " Channel.Message.Updated "

                await bot.handle_wahelp_inbound(payload)

                self.assertEqual((await self._statuses(client_id))["tg"], "priority")
                self.assertEqual((await self._statuses(client_id))["wa"], "empty")
                self.assertIsNone(await self._last_inbound(client_id, "wa"))

    async def test_updated_event_keeps_closed_and_flag(self):
        client_id = await self._client(channels=(("wa", "unavailable", 11), ("tg", "priority", 12),
                                                 ("max", "empty", None)))
        await self._set_requires_connection(client_id)
        snapshot = await self._snapshot()

        payload = _real_payload(NUMBER_WA, user_id=11)
        payload["event"] = "channel.message.updated"
        await bot.handle_wahelp_inbound(payload)

        self.assertEqual(await self._snapshot(), snapshot)
        self.assertEqual(await self._requires_connection(), [(client_id, True)])

    async def test_created_event_moves_main(self):
        client_id = await self._client(channels=self._TG_MAIN)
        payload = _real_payload(NUMBER_WA, user_id=11)
        payload["event"] = "channel.message.created"

        await bot.handle_wahelp_inbound(payload)

        self.assertEqual((await self._statuses(client_id))["wa"], "priority")
        self.assertEqual((await self._statuses(client_id))["tg"], "empty")

    async def test_message_switches_back(self):
        client_id = await self._client()
        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, user_id=4242))

        # Код собеседника не пришёл — прежний код строки остаётся.
        await bot.handle_wahelp_inbound(_payload(UUID_WA))

        rows = await self._rows(client_id)
        self.assertEqual(rows["wa"]["status"], "priority")
        self.assertEqual(rows["wa"]["wahelp_user_id"], 11)
        self.assertEqual(rows["max2"]["status"], "empty")
        self.assertEqual(rows["max2"]["wahelp_user_id"], 4242)

    async def test_dead_channel_revived(self):
        client_id = await self._client(channels=(
            ("wa", "priority", 11), ("tg", "dead", 22), ("max", "empty", None),
        ))

        await bot.handle_wahelp_inbound(_payload(UUID_TG))

        self.assertEqual(
            await self._statuses(client_id),
            {"wa": "empty", "tg": "priority", "max": "empty"},
        )

    async def test_unavailable_channel_revived(self):
        client_id = await self._client(channels=(
            ("wa", "priority", 11), ("tg", "empty", None), ("max", "unavailable", 33),
        ))

        await bot.handle_wahelp_inbound(_payload(UUID_MAX))

        rows = await self._rows(client_id)
        self.assertEqual(rows["max"]["status"], "priority")
        self.assertIsNone(rows["max"]["unavailable_set_at"])
        self.assertEqual(rows["wa"]["status"], "empty")

    async def test_recognized_by_account(self):
        client_id = await self._client(channels=(
            ("wa", "priority", 11), ("tg", "empty", None), ("max2", "empty", 4242),
        ))
        # У другого клиента тот же код, но в другом мессенджере — не он.
        other_id = await self._client(phone="+7 900 000-00-01", digits="79000000001", channels=(
            ("wa", "empty", None), ("tg", "priority", 4242),
        ))

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone=None, user_id=4242))

        statuses = await self._statuses(client_id)
        self.assertEqual(statuses["max2"], "priority")
        self.assertEqual(statuses["wa"], "empty")
        self.assertEqual(await self._statuses(other_id), {"wa": "empty", "tg": "priority"})

    async def test_phone_formats(self):
        # П. 3 «На что смотреть»: номер в другом написании находит клиента.
        client_id = await self._client()

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone="8 916 111-22-33"))
        self.assertEqual((await self._statuses(client_id))["max2"], "priority")

        await bot.handle_wahelp_inbound(_payload(UUID_TG, phone="+7 (916) 111-22-33"))
        statuses = await self._statuses(client_id)
        self.assertEqual(statuses["tg"], "priority")
        self.assertEqual(statuses["max2"], "empty")

    async def test_phone_as_number(self):
        # Номер пришёл числом, а не строкой — не падаем, клиента находим.
        client_id = await self._client()

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone=79161112233))

        self.assertEqual((await self._statuses(client_id))["max2"], "priority")

    # --- пометка «нет ни одного мессенджера» (Р-35 п. 1) ---

    async def test_message_clears_requires_connection(self):
        client_id = await self._client(channels=(
            ("wa", "dead", 11), ("tg", "dead", 22), ("max", "dead", 33),
        ))
        await self._set_requires_connection(client_id)

        await bot.handle_wahelp_inbound(_payload(UUID_WA))

        self.assertEqual(await self._requires_connection(), [(client_id, False)])
        self.assertEqual((await self._statuses(client_id))["wa"], "priority")

    async def test_rule_off_keeps_requires_connection(self):
        client_id = await self._client(channels=(
            ("wa", "dead", 11), ("tg", "dead", 22), ("max", "dead", 33),
        ))
        await self._set_requires_connection(client_id)

        with mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", False):
            await bot.handle_wahelp_inbound(_payload(UUID_WA))

        self.assertEqual(await self._requires_connection(), [(client_id, True)])

    # --- строки не меняются ---

    async def test_unknown_sender_untouched(self):
        client_id = await self._client(channels=(
            ("wa", "priority", 11), ("tg", "empty", None), ("max2", "empty", 4242),
        ))
        await self._set_requires_connection(client_id)
        before = await self._snapshot()
        flags_before = await self._requires_connection()

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone="+7 999 000-00-00", user_id=9999))
        # Код собеседника не число — его как будто нет (решение координатора).
        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone=None, user_id="abc-4242"))
        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, phone=None))

        self.assertEqual(await self._snapshot(), before)
        self.assertEqual(await self._requires_connection(), flags_before)

    async def test_unmapped_channel_untouched(self):
        # П. 1 «На что смотреть»: канал не из карты — строки не меняются.
        await self._client()
        before = await self._snapshot()

        await bot.handle_wahelp_inbound(_payload("uuid-unknown-9999", user_id=4242))
        await bot.handle_wahelp_inbound(_payload(UUID_LEADS, user_id=4242))
        await bot.handle_wahelp_inbound(_payload(_NO_CHANNEL, user_id=4242))

        self.assertEqual(await self._snapshot(), before)

    async def test_max2_switch_off_untouched(self):
        # П. 2 «На что смотреть»: новый MAX выключен — основной не меняется.
        client_id = await self._client()

        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False):
            await bot.handle_wahelp_inbound(_payload(UUID_MAX2, user_id=4242))

        rows = await self._rows(client_id)
        self.assertEqual(rows["wa"]["status"], "priority")
        self.assertNotIn("max2", rows)

    async def test_rule_off_untouched(self):
        await self._client()
        before = await self._snapshot()

        with mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", False):
            await bot.handle_wahelp_inbound(_payload(UUID_MAX2, user_id=4242))

        self.assertEqual(await self._snapshot(), before)

    async def test_operator_label_untouched(self):
        await self._client()
        before = await self._snapshot()

        await bot.handle_wahelp_inbound(_payload(UUID_MAX2, user_id=4242, destination="from_amocrm"))

        self.assertEqual(await self._snapshot(), before)

    # --- канал по номеру канала Wahelp (Р-36) ---

    async def _check_lines(self, payload: dict) -> list[str]:
        with self.assertLogs(bot.logger, level="INFO") as logs:
            await bot.handle_wahelp_inbound(payload)
        return [line for line in logs.output if CHECK_MARK in line]

    async def test_channel_number_makes_main(self):
        client_id = await self._client()

        await bot.handle_wahelp_inbound(_real_payload(NUMBER_MAX2, user_id=4242))

        rows = await self._rows(client_id)
        self.assertEqual(rows["max2"]["status"], "priority")
        self.assertEqual(rows["max2"]["wahelp_user_id"], 4242)
        self.assertEqual(rows["wa"]["status"], "empty")

    async def test_channel_number_from_user_only(self):
        client_id = await self._client()

        await bot.handle_wahelp_inbound(_real_payload(str(NUMBER_TG), number_in_user_only=True))

        self.assertEqual((await self._statuses(client_id))["tg"], "priority")

    async def test_whatsapp_number_is_client_not_leads(self):
        # У «лидов» и клиентов один WhatsApp: по uuid он «лиды», по номеру — клиентский.
        client_id = await self._client(channels=(
            ("wa", "empty", 11), ("tg", "priority", None), ("max", "empty", None),
        ))
        payload = _real_payload(NUMBER_WA)
        payload["data"]["channel"] = {"uuid": UUID_LEADS}

        await bot.handle_wahelp_inbound(payload)

        statuses = await self._statuses(client_id)
        self.assertEqual(statuses["wa"], "priority")
        self.assertEqual(statuses["tg"], "empty")

    async def test_unknown_number_untouched(self):
        await self._client()
        before = await self._snapshot()

        await bot.handle_wahelp_inbound(_real_payload(99999, user_id=4242))
        await bot.handle_wahelp_inbound(_real_payload("15016abc", user_id=4242))

        self.assertEqual(await self._snapshot(), before)

    async def test_rule_ignores_uid(self):
        # Р-36: правило ищет клиента без `uid`; «да», оценки и «стоп» — как раньше.
        await self._client(channels=(("wa", "priority", 11), ("max2", "empty", None)))
        before = await self._snapshot()
        payload = _real_payload(NUMBER_MAX2, phone=None, uid=CLIENT_PHONE)

        await bot.handle_wahelp_inbound(payload)

        self.assertEqual(await self._snapshot(), before)
        data = payload["data"]
        self.assertEqual(bot._inbound_phone_digits(data), CLIENT_DIGITS)
        self.assertIsNone(bot._inbound_phone_digits(data, use_uid=False))

    # --- сверка кода собеседника в журнале (Р-36) ---

    async def test_code_check_with_rule_off(self):
        await self._client(channels=(("wa", "priority", 11), ("tg", "empty", None)))
        before = await self._snapshot()

        with mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", False):
            same = await self._check_lines(_real_payload(NUMBER_WA, user_id=11))
            other = await self._check_lines(_real_payload(NUMBER_WA, user_id=12))
            none_stored = await self._check_lines(_real_payload(NUMBER_TG, user_id=5))
            no_code = await self._check_lines(_real_payload(NUMBER_WA))
            stranger = await self._check_lines(
                _real_payload(NUMBER_WA, phone="+7 999 000-00-00", user_id=11))
            no_phone = await self._check_lines(_real_payload(NUMBER_WA, phone=None, user_id=11))

        self.assertEqual(len(same), 1, same)
        self.assertIn("канал clients_wa; клиент по телефону: найден; код: совпал", same[0])
        self.assertIn("код: другой", other[0])
        self.assertIn("канал clients_tg; клиент по телефону: найден; код: запомненного нет",
                      none_stored[0])
        self.assertIn("код: во входящем нет", no_code[0])
        self.assertIn("клиент по телефону: не найден; код: —", stranger[0])
        self.assertIn("клиент по телефону: телефона нет; код: —", no_phone[0])
        # Правило выключено — строки не меняются; в журнале ни номера, ни кода.
        self.assertEqual(await self._snapshot(), before)
        journal = "\n".join(same + other + none_stored + no_code + stranger + no_phone)
        for secret in ("1112233", "0000000", "=11", " 11;", " 12"):
            self.assertNotIn(secret, journal)

    async def test_code_check_for_disabled_max2(self):
        # Новый MAX выключен — сверка в журнале есть, строки не меняются.
        client_id = await self._client()

        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False):
            lines = await self._check_lines(_real_payload(NUMBER_MAX2, user_id=4242))

        self.assertEqual(len(lines), 1, lines)
        self.assertIn("канал clients_max2; клиент по телефону: найден; код: запомненного нет",
                      lines[0])
        self.assertNotIn("max2", await self._rows(client_id))

    async def test_no_code_check_for_unknown_channel(self):
        await self._client()

        lines = await self._check_lines(_real_payload(99999, user_id=4242))

        self.assertEqual(lines, [])

    # --- ответ бота и устойчивость ---

    async def test_reply_goes_to_new_main(self):
        # Ответ на оценку уходит через очередь писем (`_try_enqueue_notification`),
        # её отправщик берёт цепочку `_build_channel_sequence_v2`. Проверяем внутри
        # подменённой постановки: новый MAX уже основной и стоит в цепочке первым.
        client_id = await self._client()
        order_id = await self._order_awaiting_rating(client_id)
        seen = {}

        async def fake_enqueue(conn, *, event_key, client_id, payload, scheduled_at=None):
            seen["status"] = await conn.fetchval(
                "SELECT status FROM client_channels WHERE client_id = $1 AND channel = 'max2'",
                client_id,
            )
            attempts = await wd._build_channel_sequence_v2(
                conn,
                wd.ClientContact(client_id=client_id, phone=CLIENT_PHONE, name="Анна Клиентова"),
                event_key=event_key,
            )
            seen["first"] = (attempts[0].channel, attempts[0].user_id)
            seen["event_key"] = event_key
            seen["order_id"] = payload["order_id"]

        self.enqueue.side_effect = fake_enqueue

        handled = await bot.handle_wahelp_inbound(_payload(UUID_MAX2, text="5", user_id=4242))

        self.assertTrue(handled)
        self.assertEqual(seen["status"], "priority")
        self.assertEqual(seen["first"], ("clients_max2", 4242))
        self.assertEqual(seen["event_key"], "order_rating_response_high_client")
        self.assertEqual(seen["order_id"], order_id)

    async def test_rule_error_does_not_break_handler(self):
        client_id = await self._client()
        order_id = await self._order_awaiting_rating(client_id)
        boom = mock.AsyncMock(side_effect=RuntimeError(f"сбой {CLIENT_DIGITS}"))

        with mock.patch.object(wd, "mark_client_main_channel", boom), \
                self.assertLogs(bot.logger, level="WARNING") as logs:
            handled = await bot.handle_wahelp_inbound(_payload(UUID_MAX2, text="5", user_id=4242))

        boom.assert_awaited_once()
        self.assertTrue(handled)
        async with self.pool.acquire() as conn:
            score = await conn.fetchval("SELECT rating_score FROM orders WHERE id = $1", order_id)
        self.assertEqual(score, 5)
        self.enqueue.assert_awaited_once()
        # В журнале ошибки правила — ни номера, ни текста.
        journal = "\n".join(logs.output)
        self.assertIn("основной канал", journal)
        self.assertNotIn("1112233", journal)


if __name__ == "__main__":
    unittest.main()

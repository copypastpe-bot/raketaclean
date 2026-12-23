"""Ответы без номера: клиента узнаём по коду собеседника (bot.py, `handle_wahelp_inbound`).

ТЗ docs/plans/2026-12-23-где-писал-клиент.md, задача 5 (Р-42 п. 1 и 4).

Новый MAX не передаёт номер клиента: `user.phone` пусто, в `user.uid` — код
аккаунта, есть только код собеседника `user.id`. По нему бот находит клиентов в
`client_channels` этого же мессенджера. «Да» и «нет» относятся к последнему
заданному вопросу о заказе, оценка, «стоп» и «1» — к последнему ушедшему письму,
которое просит именно такой ответ. Есть номер — код не смотрим. Выключено
(`LAST_CHANNEL_LOOKUP_ENABLED` или правило основного канала) — всё как раньше.

На настоящем Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается): своя
схема, каналы, ожидания, очередь писем и поля оценки — функциями бота, заявки и
предупреждения — файлами миграций. Подтверждение заказа — в репетиции: в amoCRM
никто не ходит, статус ожидания в базе меняется.
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import asyncpg

import bot
from crm import last_channel
from crm import wahelp_dispatcher as wd
from notifications.outbox import ensure_notification_schema

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "app" / "migrations"
SCHEMA = "inbound_reply_by_code_test"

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
CREATE TABLE leads (
    id bigserial PRIMARY KEY,
    full_name text,
    name text,
    phone text,
    wahelp_user_id_leads bigint,
    wahelp_requires_connection boolean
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
    rating_comment text,
    rating_requested_at timestamptz,
    rating_replied_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT NOW(),
    deleted_at timestamptz
);
"""

NUMBER_TG = 41245
NUMBER_MAX2 = 135958
NUMBER_MAP = {str(NUMBER_TG): "clients_tg", str(NUMBER_MAX2): "clients_max2"}

ANNA = ("Анна Клиентова", "+7 916 111-22-33", "79161112233")
MAMA = ("Мама Анны", "+7 916 444-55-66", "79164445566")
CODE = 555001
UNKNOWN_CODE = 555999
UID = "123456789"


def _payload(text: str, *, code=CODE, phone="", uid=UID, number=NUMBER_MAX2) -> dict:
    """Входящее из нового MAX: номера нет, код собеседника — в `user.id`."""
    return {"data": {
        "destination": "from_client", "message": text, "channel_id": number,
        "user": {"id": code, "phone": phone, "uid": uid, "channel_id": number},
    }}


def _ago(**kwargs) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**kwargs)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class InboundReplyByCodeTests(unittest.IsolatedAsyncioTestCase):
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
            await bot.ensure_client_channels_schema(conn)
            await bot.ensure_orders_rating_schema(conn)
            await ensure_notification_schema(conn)
            await bot.ensure_client_messaging_schema(conn)
            for name in ("0015_promo_callbacks.sql", "0020_bonus_burn_warnings.sql"):
                await conn.execute((MIGRATIONS_DIR / name).read_text(encoding="utf-8"))
        self.send = mock.AsyncMock(return_value=mock.MagicMock(response=None))
        self.enqueue = mock.AsyncMock()
        self.notify_owner = mock.AsyncMock()
        self.tg = mock.MagicMock()
        self.tg.send_message = mock.AsyncMock()
        self.patches = [
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "CLIENT_MESSAGING_ENABLED", True),
            mock.patch.object(bot, "CLIENT_MESSAGING_DRY_RUN", True),
            mock.patch.object(bot, "CHANNEL_NUMBER_TO_KIND", dict(NUMBER_MAP)),
            mock.patch.object(bot, "send_with_rules", self.send),
            mock.patch.object(bot, "_try_enqueue_notification", self.enqueue),
            mock.patch.object(bot, "_confirmation_notify_owner", self.notify_owner),
            mock.patch.object(bot, "bot", self.tg),
            mock.patch.object(bot, "ADMIN_TG_IDS", {111}),
            mock.patch.object(last_channel, "LOOKUP_ENABLED", True),
            mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True),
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

    async def _client(self, who=ANNA, *, code=CODE, channel="max2") -> int:
        async with self.pool.acquire() as conn:
            client_id = await conn.fetchval(
                "INSERT INTO clients (full_name, phone, phone_digits) VALUES ($1, $2, $3) RETURNING id",
                *who,
            )
            await conn.execute(
                "INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id) "
                "VALUES ($1, $2, $3, $4)",
                client_id, who[1], channel, code,
            )
        return client_id

    async def _question(self, client_id: int, who=ANNA, *, lead_id: int, asked_sent_at: datetime,
                        created_at: datetime | None = None) -> int:
        """Ожидание подтверждения: вопрос о заказе клиенту уже ушёл."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO order_confirmations (lead_id, deal_id, client_id, phone_digits, order_at, "
                "status, asked_at, asked_sent_at, created_at) "
                "VALUES ($1, $1, $2, $3, NOW() + INTERVAL '1 day', 'planned', $4, $4, $5)",
                lead_id, client_id, who[2], asked_sent_at, created_at or asked_sent_at,
            )
        return lead_id

    async def _letter(self, client_id: int, event_key: str, *, sent_at: datetime,
                      channel: str = "clients_max2", payload: str = "{}") -> int:
        """Ушедшее письмо — как его записывает `mark_outbox_sent`: очередь и сообщение."""
        async with self.pool.acquire() as conn:
            outbox_id = await conn.fetchval(
                "INSERT INTO notification_outbox (event_key, recipient_kind, client_id, template, "
                "payload, status, sent_at) VALUES ($1, 'client', $2, '', $3::jsonb, 'sent', $4) RETURNING id",
                event_key, client_id, payload, sent_at,
            )
            await conn.execute(
                "INSERT INTO notification_messages (outbox_id, client_id, event_key, channel, "
                "message_text, sent_at) VALUES ($1, $2, $3, $4, '', $5)",
                outbox_id, client_id, event_key, channel, sent_at,
            )
        return outbox_id

    async def _order_to_rate(self, client_id: int, *, requested_at: datetime,
                             channel: str = "clients_max2") -> int:
        """Заказ, по которому клиента попросили об оценке, и само письмо-просьба."""
        async with self.pool.acquire() as conn:
            order_id = await conn.fetchval(
                "INSERT INTO orders (client_id, created_at, rating_requested_at) "
                "VALUES ($1, $2, $3) RETURNING id",
                client_id, _ago(days=5), requested_at,
            )
        await self._letter(client_id, "order_rating_reminder", sent_at=requested_at,
                           channel=channel, payload=f'{{"order_id": {order_id}}}')
        return order_id

    async def _promo(self, client_id: int, *, sent_at: datetime) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO promo_reengagements (client_id, last_variant_sent, last_sent_at) "
                "VALUES ($1, 1, $2)",
                client_id, sent_at,
            )
        await self._letter(client_id, "promo_reengage_first", sent_at=sent_at, channel="clients_wa")

    async def _fetchval(self, sql: str, *args):
        async with self.pool.acquire() as conn:
            return await conn.fetchval(sql, *args)

    async def _status(self, lead_id: int) -> str:
        return await self._fetchval("SELECT status FROM order_confirmations WHERE lead_id=$1", lead_id)

    async def _rating(self, order_id: int):
        return await self._fetchval("SELECT rating_score FROM orders WHERE id=$1", order_id)

    async def _opted_out(self, client_id: int) -> bool:
        return await self._fetchval("SELECT promo_opt_out FROM clients WHERE id=$1", client_id)

    # --- один клиент ---

    async def test_yes_by_code_confirms(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("Да"))

        self.assertTrue(handled)
        self.assertEqual(await self._status(lead_id), "confirmed")
        self.notify_owner.assert_not_awaited()

    async def test_no_by_code_calls_owner(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("Нет"))

        self.assertTrue(handled)
        self.assertEqual(await self._status(lead_id), "refused")
        self.notify_owner.assert_awaited_once()

    async def test_unclear_answer_by_code_calls_owner(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("А можно попозже?"))

        self.assertTrue(handled)
        self.assertEqual(await self._status(lead_id), "owner_notified")
        self.assertIn("А можно попозже?", self.notify_owner.await_args.args[0])

    async def test_rating_by_code(self):
        client_id = await self._client()
        order_id = await self._order_to_rate(client_id, requested_at=_ago(hours=3))

        handled = await bot.handle_wahelp_inbound(_payload("5"))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(order_id), 5)
        self.assertEqual(self.enqueue.await_args.kwargs["client_id"], client_id)

    async def test_stop_by_code(self):
        client_id = await self._client()
        await self._promo(client_id, sent_at=_ago(days=1))

        handled = await bot.handle_wahelp_inbound(_payload("Стоп"))

        self.assertTrue(handled)
        self.assertTrue(await self._opted_out(client_id))
        self.assertEqual(self.send.await_args.kwargs["text"], bot.STOP_AUTO_REPLY)

    async def test_interest_by_code(self):
        client_id = await self._client()
        await self._promo(client_id, sent_at=_ago(days=1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        self.assertEqual(await self._fetchval("SELECT client_id FROM promo_callbacks"), client_id)
        self.assertEqual(self.send.await_args.kwargs["text"], bot.CLIENT_PROMO_INTEREST_REPLY)

    async def test_interest_reply_goes_to_sender_messenger(self):
        """Ответ бота на «1» идёт в новый MAX тому же собеседнику, а не в прежний основной."""
        client_id = await self._client()
        await self._fetchval(
            "INSERT INTO client_channels (client_id, channel, wahelp_user_id, status, priority_set_at) "
            "VALUES ($1, 'wa', 11, 'priority', NOW() - INTERVAL '1 day')", client_id)
        await self._promo(client_id, sent_at=_ago(days=1))
        self.send.side_effect = wd.send_with_rules          # настоящая отправка до Wahelp
        send_text = mock.AsyncMock(return_value={})

        with mock.patch.object(wd, "send_text_message", send_text), \
                mock.patch.object(wd, "DAILY_SEND_LIMIT", 0):
            handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        send_text.assert_awaited_once()
        self.assertEqual(send_text.await_args.args, ("clients_max2",))
        self.assertEqual(send_text.await_args.kwargs["user_id"], CODE)

    # --- повтор старого сообщения (`channel.message.updated`, Р-43) ---

    async def test_repeat_is_not_an_answer(self):
        """Wahelp прислал старое сообщение заново — ответом на новый вопрос оно не станет.
        Так и с номером при выключенном выключателе, и по коду при включённом."""
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))
        order_id = await self._order_to_rate(client_id, requested_at=_ago(hours=3))
        await self._promo(client_id, sent_at=_ago(days=1))

        for lookup, phone in ((True, ""), (False, ANNA[2])):
            for text in ("Да", "Нет", "А можно попозже?", "5", "Стоп", "1"):
                with self.subTest(lookup=lookup, text=text), \
                        mock.patch.object(last_channel, "LOOKUP_ENABLED", lookup):
                    repeat = {"event": "channel.message.updated", **_payload(text, phone=phone)}

                    self.assertFalse(await bot.handle_wahelp_inbound(repeat))

                    self.assertEqual(await self._status(lead_id), "planned")
                    self.assertIsNone(await self._rating(order_id))
                    self.assertFalse(await self._opted_out(client_id))
                    self.assertEqual(await self._fetchval("SELECT count(*) FROM promo_callbacks"), 0)
        self.notify_owner.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_first_delivery_is_an_answer(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(
            {"event": "channel.message.created", **_payload("Да")})

        self.assertTrue(handled)
        self.assertEqual(await self._status(lead_id), "confirmed")

    # --- один собеседник у двух клиентов ---

    async def test_shared_yes_goes_to_last_question(self):
        """«Да» — про заказ, о котором спросили последним, а не про последнее письмо
        и не про последнее заведённое ожидание."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        asked_last = await self._question(anna, ANNA, lead_id=501, asked_sent_at=_ago(hours=1),
                                          created_at=_ago(days=3))
        asked_before = await self._question(mama, MAMA, lead_id=502, asked_sent_at=_ago(hours=4),
                                            created_at=_ago(days=1))
        await self._letter(mama, "order_created", sent_at=_ago(minutes=5))

        handled = await bot.handle_wahelp_inbound(_payload("Да"))

        self.assertTrue(handled)
        self.assertEqual(await self._status(asked_last), "confirmed")
        self.assertEqual(await self._status(asked_before), "planned")

        # Второй заказ ждёт своего ответа: следующее «да» — уже про него.
        self.assertTrue(await bot.handle_wahelp_inbound(_payload("Да")))
        self.assertEqual(await self._status(asked_before), "confirmed")

    async def test_shared_rating_goes_to_last_letter(self):
        """Оценка — тому, кому последним ушло письмо, ждущее цифры; мессенджер
        письма любой, «заказ принят» ответа не ждёт."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        anna_order = await self._order_to_rate(anna, requested_at=_ago(hours=1), channel="clients_wa")
        mama_order = await self._order_to_rate(mama, requested_at=_ago(hours=4))
        await self._letter(mama, "order_created", sent_at=_ago(minutes=5))

        handled = await bot.handle_wahelp_inbound(_payload("4"))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(anna_order), 4)
        self.assertIsNone(await self._rating(mama_order))

    async def test_shared_stop_goes_to_last_letter(self):
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        await self._promo(anna, sent_at=_ago(days=1))
        await self._promo(mama, sent_at=_ago(days=3))

        handled = await bot.handle_wahelp_inbound(_payload("Стоп"))

        self.assertTrue(handled)
        self.assertTrue(await self._opted_out(anna))
        self.assertFalse(await self._opted_out(mama))

    async def test_shared_without_waiting_letters(self):
        """Писем, ждущих цифры или «стоп», не было — ответ не разобран, как без номера."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        await self._letter(anna, "order_created", sent_at=_ago(hours=1))
        lead_id = await self._question(mama, MAMA, lead_id=502, asked_sent_at=_ago(hours=4))

        for text in ("5", "Стоп", "1"):
            with self.subTest(text=text):
                self.assertFalse(await bot.handle_wahelp_inbound(_payload(text)))
        self.assertFalse(await self._opted_out(anna) or await self._opted_out(mama))
        self.send.assert_not_awaited()

        self.assertTrue(await bot.handle_wahelp_inbound(_payload("Да")))
        self.assertEqual(await self._status(lead_id), "confirmed")

    async def test_shared_stop_skips_rating_letter(self):
        """«Стоп» — ответ на промо, а не на просьбу об оценке, хоть она и ушла позже."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        await self._promo(anna, sent_at=_ago(days=1))
        mama_order = await self._order_to_rate(mama, requested_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("Стоп"))

        self.assertTrue(handled)
        self.assertTrue(await self._opted_out(anna))
        self.assertFalse(await self._opted_out(mama))
        self.assertIsNone(await self._rating(mama_order))

    async def test_shared_rating_skips_promo_letter(self):
        """«5» — ответ на просьбу об оценке, а не на промо, хоть оно и ушло позже."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        mama_order = await self._order_to_rate(mama, requested_at=_ago(days=1))
        # Заказ дочери без просьбы об оценке: чужая пятёрка не должна лечь в него.
        anna_order = await self._fetchval("INSERT INTO orders (client_id) VALUES ($1) RETURNING id", anna)
        await self._promo(anna, sent_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("5"))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(mama_order), 5)
        self.assertIsNone(await self._rating(anna_order))

    async def test_shared_one_after_rating_letter(self):
        """«1» — и оценка, и отклик: последнее письмо любого вида. Здесь — просьба об оценке."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        await self._promo(anna, sent_at=_ago(days=1))
        mama_order = await self._order_to_rate(mama, requested_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(mama_order), 1)
        self.assertEqual(await self._fetchval("SELECT COUNT(*) FROM promo_callbacks"), 0)

    async def test_shared_one_after_promo_letter(self):
        """То же, а последнее письмо — промо."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        mama_order = await self._order_to_rate(mama, requested_at=_ago(days=1))
        await self._promo(anna, sent_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("1"))

        self.assertTrue(handled)
        self.assertEqual(await self._fetchval("SELECT client_id FROM promo_callbacks"), anna)
        self.assertIsNone(await self._rating(mama_order))

    async def test_shared_one_with_text_is_rating(self):
        """«1» со словами — только оценка (откликом считается чистая «1»)."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        mama_order = await self._order_to_rate(mama, requested_at=_ago(days=1))
        await self._promo(anna, sent_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("1 плохо почистили"))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(mama_order), 1)
        self.assertEqual(await self._fetchval("SELECT COUNT(*) FROM promo_callbacks"), 0)

    async def test_reply_client_digits_events(self):
        """Какое письмо какой ответ просит. Маме раньше ушли оба вида; письмо Анне —
        последнее: просит такой ответ — выбрана Анна, не просит — мама."""
        anna, mama = await self._client(ANNA), await self._client(MAMA)
        await self._letter(mama, "order_rating_reminder", sent_at=_ago(days=2))
        await self._letter(mama, "promo_reengage_first", sent_at=_ago(days=2))
        clients = [{"id": anna, "phone_digits": ANNA[2]}, {"id": mama, "phone_digits": MAMA[2]}]
        rating, offer = {"rating", "interest"}, {"stop", "interest"}
        asks = {
            "order_rating_reminder": rating,
            "cleaning_order_rating_reminder": rating,
            "order_completed_summary_and_rating": rating,
            "bonus_burn_warning": offer,
            "promo_reengage_first": offer,
            "promo_reengage_second": offer,
            "birthday_congrats_variant_2": offer,
            "order_created": set(),
            "order_confirm_request": set(),
            "order_completed_summary": set(),
            "order_rating_response_high_client": set(),
        }

        for event_key, replies in asks.items():
            await self._letter(anna, event_key, sent_at=_ago(hours=1))
            for reply in ("rating", "stop", "interest"):
                with self.subTest(event_key=event_key, reply=reply):
                    async with self.pool.acquire() as conn:
                        digits = await bot._reply_client_digits(conn, clients, reply=reply)
                    self.assertEqual(digits, ANNA[2] if reply in replies else MAMA[2])
            await self._fetchval("DELETE FROM notification_messages WHERE client_id=$1", anna)

    async def test_client_without_phone_is_skipped(self):
        """Второй клиент с этим кодом без номера не мешает первому."""
        anna = await self._client(ANNA)
        await self._client(("Без номера", None, None))
        order_id = await self._order_to_rate(anna, requested_at=_ago(hours=3))
        await self._fetchval("DELETE FROM notification_messages")     # выбирать не из кого

        self.assertTrue(await bot.handle_wahelp_inbound(_payload("5")))
        self.assertEqual(await self._rating(order_id), 5)

    # --- по коду не ищем или не нашли ---

    async def test_unknown_code_as_before(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))
        await self._order_to_rate(client_id, requested_at=_ago(hours=3))

        for text in ("Да", "5"):
            with self.subTest(text=text):
                self.assertFalse(await bot.handle_wahelp_inbound(_payload(text, code=UNKNOWN_CODE)))
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_unknown_code_uid_as_before(self):
        """Кода не знаем, а в `uid` — номер клиента: находим по нему, как сейчас."""
        client_id = await self._client()
        order_id = await self._order_to_rate(client_id, requested_at=_ago(hours=3))

        handled = await bot.handle_wahelp_inbound(_payload("5", code=UNKNOWN_CODE, uid=ANNA[2]))

        self.assertTrue(handled)
        self.assertEqual(await self._rating(order_id), 5)

    async def test_code_goes_before_uid(self):
        """Код аккаунта в `uid`, похожий на чужой номер, ответ не уводит."""
        anna = await self._client(ANNA)
        mama = await self._client(MAMA, code=777002)
        anna_lead = await self._question(anna, ANNA, lead_id=501, asked_sent_at=_ago(hours=4))
        mama_lead = await self._question(mama, MAMA, lead_id=502, asked_sent_at=_ago(hours=1))

        handled = await bot.handle_wahelp_inbound(_payload("Да", uid=MAMA[2]))

        self.assertTrue(handled)
        self.assertEqual(await self._status(anna_lead), "confirmed")
        self.assertEqual(await self._status(mama_lead), "planned")

    async def test_phone_wins_over_code(self):
        anna = await self._client(ANNA)
        mama = await self._client(MAMA, code=777002)
        anna_lead = await self._question(anna, ANNA, lead_id=501, asked_sent_at=_ago(hours=1))
        mama_lead = await self._question(mama, MAMA, lead_id=502, asked_sent_at=_ago(hours=4))

        handled = await bot.handle_wahelp_inbound(_payload("Да", phone=MAMA[1]))

        self.assertTrue(handled)
        self.assertEqual(await self._status(mama_lead), "confirmed")
        self.assertEqual(await self._status(anna_lead), "planned")

    async def test_unknown_phone_does_not_fall_to_code(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("Да", phone="+7 926 000-11-22"))

        self.assertFalse(handled)
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_switch_off_as_before(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))
        order_id = await self._order_to_rate(client_id, requested_at=_ago(hours=3))

        for module, name in ((last_channel, "LOOKUP_ENABLED"), (wd, "MAIN_CHANNEL_RULE_ENABLED")):
            for text in ("Да", "5"):
                with self.subTest(switch=name, text=text), mock.patch.object(module, name, False):
                    self.assertFalse(await bot.handle_wahelp_inbound(_payload(text)))
        self.assertEqual(await self._status(lead_id), "planned")
        self.assertIsNone(await self._rating(order_id))

    async def test_short_phone_is_not_phone(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("Да", phone="123456789"))

        self.assertTrue(handled)
        self.assertEqual(await self._status(lead_id), "confirmed")

    async def test_short_phone_switch_off_as_before(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        with mock.patch.object(last_channel, "LOOKUP_ENABLED", False):
            self.assertFalse(await bot.handle_wahelp_inbound(_payload("Да", phone="123456789")))
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_short_phone_unknown_code_as_before(self):
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        self.assertFalse(await bot.handle_wahelp_inbound(
            _payload("Да", phone="123456789", code=UNKNOWN_CODE)))
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_code_of_other_channel_ignored(self):
        client_id = await self._client(channel="tg")
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        handled = await bot.handle_wahelp_inbound(_payload("Да"))

        self.assertFalse(handled)
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_not_client_channel_ignored(self):
        """Канал не из клиентских — по коду никого не ищем."""
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        self.assertFalse(await bot.handle_wahelp_inbound(_payload("Да", number=777)))
        self.assertEqual(await self._status(lead_id), "planned")

    async def test_huge_code_does_not_break(self):
        """Код больше, чем помещается в базу: обработчик цел, в журнале — только вид ошибки."""
        huge = str(2**63)
        client_id = await self._client()
        lead_id = await self._question(client_id, lead_id=501, asked_sent_at=_ago(hours=2))

        with self.assertLogs(bot.logger, level="WARNING") as logs:
            handled = await bot.handle_wahelp_inbound(_payload("Да", code=huge))

        self.assertFalse(handled)
        self.assertEqual(await self._status(lead_id), "planned")
        lines = [line for line in logs.output if "клиент по коду собеседника" in line]
        self.assertEqual(len(lines), 1, logs.output)
        self.assertNotIn(huge, "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()

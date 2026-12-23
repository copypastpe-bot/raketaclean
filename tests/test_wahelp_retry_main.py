"""Повтор и отправка не снимают основной канал клиента (Р-32).

ТЗ docs/plans/2026-12-16-второй-max-и-основной-канал.md, задача 4, и решение
координатора R2 (добавка к задаче 4).

При включённом правиле основного канала (`WAHELP_MAIN_CHANNEL_RULE_ENABLED`)
строка `client_channels` со статусом `priority` остаётся основной, когда:
письмо по ней висит 10 минут без «доставлено» (`_mark_hung_channel` в повторе —
только ошибка `sent_timeout`), Wahelp ответил «слишком много попыток» (только
отметка ошибки, письмо уходит в следующий канал), письмо по ней ушло удачно
(статус и `priority_set_at` прежние). Отчёт «доставлено» о повторе в другом
мессенджере основной не отбирает. Правило выключено — всё как раньше:
`unavailable` со сбросом `priority_set_at`, после удачной отправки — `empty`.

На настоящем Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается): своя
схема с минимальной `clients`, `client_channels` и очередь писем — функциями
бота. Флаги подменяются в `crm.wahelp_dispatcher`.
"""

import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import asyncpg

import bot
from crm import wahelp_dispatcher as wd
from notifications import outbox

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "wahelp_retry_main_test"

# Только колонки, которые читают отправка, повтор и отчёт о доставке.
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
PRIORITY_AT = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
RATE_LIMIT_TEXT = "Слишком много попыток"


class _StopRetryLoop(BaseException):
    """Прерывает бесконечный цикл повтора после первого прохода.

    Не `Exception`: цикл ловит `Exception` и идёт на следующий круг.
    """


_real_sleep = asyncio.sleep


async def _sleep_stops_loop(delay, *args, **kwargs):
    # Паузы цикла повтора — минута и больше; короткие ожидания пропускаем как есть.
    if delay and delay >= 1:
        raise _StopRetryLoop()
    return await _real_sleep(delay, *args, **kwargs)


def _midday_tz() -> timezone:
    """Пояс, где сейчас около полудня: окно повтора «с начала дня и старше 10 минут»
    не пустое в любое время прогона (в первые 10 минут суток по Москве оно пустое)."""
    hour = datetime.now(timezone.utc).hour
    return timezone(timedelta(hours=12 - hour))


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class RetryKeepsMainChannelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(TEST_DB_DSN)
        try:
            await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            await admin.execute(TABLES_SQL)
            await admin.execute(f"SET search_path TO {SCHEMA}")
            # Таблица каналов и очередь писем — ровно теми функциями, что заводят их на проде.
            await bot.ensure_client_channels_schema(admin)
            await outbox.ensure_notification_schema(admin)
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

    async def _client(self, conn) -> int:
        return await conn.fetchval(
            """
            INSERT INTO clients (full_name, phone, wahelp_requires_connection)
            VALUES ($1, $2, false) RETURNING id
            """,
            "Анна Клиентова", CLIENT_PHONE,
        )

    async def _channel(self, conn, client_id: int, key: str, status: str, user_id=None) -> None:
        await conn.execute(
            """
            INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status, priority_set_at)
            VALUES ($1, $2, $3, $4, $5, CASE WHEN $5 = 'priority' THEN $6::timestamptz END)
            """,
            client_id, CLIENT_PHONE, key, user_id, status, PRIORITY_AT,
        )

    async def _max2_main_client(self, conn) -> int:
        client_id = await self._client(conn)
        await self._channel(conn, client_id, "wa", "empty", user_id=11)
        await self._channel(conn, client_id, "tg", "empty", user_id=22)
        await self._channel(conn, client_id, "max2", "priority", user_id=555)
        return client_id

    async def _row(self, conn, client_id: int, key: str):
        return await conn.fetchrow(
            """
            SELECT status, priority_set_at, unavailable_set_at, last_error_at, last_error_code, last_success_at
            FROM client_channels
            WHERE client_id = $1 AND channel = $2
            """,
            client_id, key,
        )

    async def _sent_message(self, conn, client_id: int, channel: str, provider_id: str, *,
                            sent_at=None) -> None:
        outbox_id = await conn.fetchval(
            """
            INSERT INTO notification_outbox (event_key, recipient_kind, client_id, template, payload, status)
            VALUES ('order_created', 'client', $1, 'Текст', '{}'::jsonb, 'sent') RETURNING id
            """,
            client_id,
        )
        await conn.execute(
            """
            INSERT INTO notification_messages (outbox_id, client_id, event_key, channel, message_text,
                                               wahelp_message_id, status, sent_at)
            VALUES ($1, $2, 'order_created', $3, 'Текст', $4, 'sent', COALESCE($5, NOW()))
            """,
            outbox_id, client_id, channel, provider_id, sent_at,
        )

    def _contact(self, client_id: int) -> wd.ClientContact:
        return wd.ClientContact(client_id=client_id, phone=CLIENT_PHONE, name="Анна Клиентова")

    def _flags(self, *, rule: bool):
        return [
            mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", rule),
            mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True),
            mock.patch.object(wd, "MAX_CHANNEL_ENABLED", False),
            mock.patch.object(wd, "DAILY_SEND_LIMIT", 0),
        ]

    def _start(self, patches) -> None:
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    # --- зависание 10 минут: _mark_hung_channel ---

    async def test_hung_main_kept(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await bot._mark_hung_channel(conn, client_id, "max2")
            row = await self._row(conn, client_id, "max2")
        self.assertEqual(row["status"], "priority")
        self.assertEqual(row["priority_set_at"], PRIORITY_AT)
        self.assertEqual(row["last_error_code"], "sent_timeout")
        self.assertIsNotNone(row["last_error_at"])
        self.assertIsNone(row["unavailable_set_at"])

    async def test_hung_main_reset_when_rule_off(self):
        self._start(self._flags(rule=False))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await bot._mark_hung_channel(conn, client_id, "max2")
            row = await self._row(conn, client_id, "max2")
        self.assertEqual(row["status"], "unavailable")
        self.assertIsNone(row["priority_set_at"])
        self.assertIsNotNone(row["unavailable_set_at"])
        self.assertEqual(row["last_error_code"], "sent_timeout")

    async def test_hung_other_channel(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await bot._mark_hung_channel(conn, client_id, "wa")
            wa = await self._row(conn, client_id, "wa")
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(wa["status"], "unavailable")
        self.assertIsNotNone(wa["unavailable_set_at"])
        self.assertEqual(wa["last_error_code"], "sent_timeout")
        self.assertEqual(max2["status"], "priority")

    # --- два зависания основного подряд (Р-35 п. 2) ---

    async def test_second_hang_drops_main(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await bot._mark_hung_channel(conn, client_id, "max2")
            first = await self._row(conn, client_id, "max2")
            await bot._mark_hung_channel(conn, client_id, "max2")
            second = await self._row(conn, client_id, "max2")
        self.assertEqual(first["status"], "priority")
        self.assertEqual(second["status"], "unavailable")
        self.assertIsNone(second["priority_set_at"])
        self.assertIsNotNone(second["unavailable_set_at"])
        self.assertEqual(second["last_error_code"], "sent_timeout")

    async def test_delivery_between_hangs_keeps_main(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await self._sent_message(conn, client_id, "clients_max2", "late-max2-1")
            await bot._mark_hung_channel(conn, client_id, "max2")
        # «Доставлено» по основному пришло после первого зависания — счёт с нуля.
        await outbox.apply_provider_status_update(
            self.pool, {"data": {"id": "late-max2-1", "status": "delivered"}},
        )
        async with self.pool.acquire() as conn:
            await bot._mark_hung_channel(conn, client_id, "max2")
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(max2["status"], "priority")
        self.assertIsNotNone(max2["priority_set_at"])
        self.assertEqual(max2["last_error_code"], "sent_timeout")

    async def test_client_message_between_hangs_keeps_main(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await bot._mark_hung_channel(conn, client_id, "max2")
            # Клиент написал из нового MAX — счёт с нуля.
            await wd.mark_client_main_channel(conn, client_id, "clients_max2", None)
            await bot._mark_hung_channel(conn, client_id, "max2")
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(max2["status"], "priority")
        self.assertIsNotNone(max2["priority_set_at"])
        self.assertEqual(max2["last_error_code"], "sent_timeout")

    # --- гонка: клиент написал между решением и записью (замечание №1) ---

    async def _race_on_first_update(self, conn, client_id: int):
        """Соединение, где перед первой записью в `client_channels` клиент пишет из нового MAX
        (`mark_client_main_channel` с другого соединения): решение «трогать ли основной»,
        принятое отдельным чтением до записи, этого не увидит."""
        pool = self.pool

        class RaceConn:
            fired = False

            def __getattr__(self, name):
                return getattr(conn, name)

            async def _hook(self, sql):
                if not RaceConn.fired and "UPDATE client_channels" in sql:
                    RaceConn.fired = True
                    async with pool.acquire() as other:
                        await wd.mark_client_main_channel(other, client_id, "clients_max2", None)

            async def execute(self, sql, *args):
                await self._hook(sql)
                return await conn.execute(sql, *args)

            async def fetchval(self, sql, *args):
                await self._hook(sql)
                return await conn.fetchval(sql, *args)

        return RaceConn()

    async def _wa_main_client(self, conn) -> int:
        client_id = await self._client(conn)
        await self._channel(conn, client_id, "wa", "priority", user_id=11)
        await self._channel(conn, client_id, "max2", "empty", user_id=555)
        return client_id

    async def test_success_race_keeps_new_main(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._wa_main_client(conn)
            race = await self._race_on_first_update(conn, client_id)
            await wd._resolve_dead_channel(race, client_id, "clients_max2")
            max2 = await self._row(conn, client_id, "max2")
            wa = await self._row(conn, client_id, "wa")
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(wa["status"], "empty")

    async def test_rate_limit_race_keeps_new_main(self):
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._wa_main_client(conn)
            race = await self._race_on_first_update(conn, client_id)
            await wd._mark_rate_limited(race, client_id, "clients_max2", RATE_LIMIT_TEXT)
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(max2["status"], "priority")
        self.assertIsNone(max2["unavailable_set_at"])

    async def test_retry_skips_main(self):
        self._start(self._flags(rule=True))
        send = mock.AsyncMock(
            return_value=wd.SendResult(channel="clients_wa", response={"message_id": "retry-wa-1"}),
        )
        self._start([
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "WAHELP_CLIENTS_MAX_ENABLED", False),
            mock.patch.object(bot, "MOSCOW_TZ", _midday_tz()),
            mock.patch.object(bot, "send_via_channel", send),
        ])
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await self._sent_message(
                conn, client_id, "clients_max2", "first-max2-1",
                sent_at=datetime.now(timezone.utc) - timedelta(minutes=15),
            )
        # Сон подменён только на время повтора: закрытие пула в очистке спит по-настоящему.
        with mock.patch.object(bot.asyncio, "sleep", _sleep_stops_loop), \
                self.assertRaises(_StopRetryLoop):
            await bot.retry_pending_sent_messages()
        async with self.pool.acquire() as conn:
            max2 = await self._row(conn, client_id, "max2")
            retried = await conn.fetchval(
                "SELECT retry_attempted FROM notification_messages WHERE wahelp_message_id = 'first-max2-1'",
            )
            retry_channel = await conn.fetchval(
                "SELECT channel FROM notification_messages WHERE wahelp_message_id = 'retry-wa-1'",
            )
        send.assert_awaited_once()
        self.assertEqual(send.await_args.args[2], "clients_wa")
        self.assertIs(retried, True)
        self.assertEqual(retry_channel, "clients_wa")
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(max2["priority_set_at"], PRIORITY_AT)
        self.assertEqual(max2["last_error_code"], "sent_timeout")

    # --- отчёт «доставлено» о повторе ---

    async def test_delivered_retry_keeps_main(self):
        # П. 5 «На что смотреть»: «доставлено» по повтору в WhatsApp основной у нового MAX не отбирает.
        self._start(self._flags(rule=True))
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            await self._sent_message(conn, client_id, "clients_wa", "retry-wa-1")
        handled = await outbox.apply_provider_status_update(
            self.pool, {"data": {"id": "retry-wa-1", "status": "delivered"}},
        )
        async with self.pool.acquire() as conn:
            wa = await self._row(conn, client_id, "wa")
            max2 = await self._row(conn, client_id, "max2")
        self.assertIs(handled, True)
        self.assertEqual(wa["status"], "empty")
        self.assertIsNotNone(wa["last_success_at"])
        self.assertEqual(max2["status"], "priority")

    # --- «слишком много попыток» ---

    async def _rate_limited_send(self, *, rule: bool):
        async def fake_send(channel, *, user_id, text):
            if channel == "clients_tg":
                raise wd.WahelpAPIError(429, RATE_LIMIT_TEXT)
            return {"id": f"sent-{channel}"}

        self._start(self._flags(rule=rule))
        self._start([mock.patch.object(wd, "send_text_message", mock.AsyncMock(side_effect=fake_send))])
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, "wa", "empty", user_id=11)
            await self._channel(conn, client_id, "tg", "priority", user_id=22)
            await self._channel(conn, client_id, "max2", "empty", user_id=555)
            result = await wd.send_with_rules(
                conn, self._contact(client_id), text="Текст", event_key="order_created",
            )
            tg = await self._row(conn, client_id, "tg")
        return result, tg

    async def test_rate_limit_keeps_main(self):
        result, tg = await self._rate_limited_send(rule=True)
        self.assertEqual(result.channel, "clients_wa")
        self.assertEqual(tg["status"], "priority")
        self.assertEqual(tg["priority_set_at"], PRIORITY_AT)
        self.assertIn(RATE_LIMIT_TEXT, tg["last_error_code"])
        self.assertIsNone(tg["unavailable_set_at"])

    async def test_rate_limit_resets_main_when_rule_off(self):
        result, tg = await self._rate_limited_send(rule=False)
        self.assertEqual(result.channel, "clients_wa")
        self.assertEqual(tg["status"], "unavailable")
        self.assertIsNone(tg["priority_set_at"])

    async def test_rate_limit_via_channel_keeps_main(self):
        # Повтор (`send_via_channel`) — то же правило, что у цепочки.
        self._start(self._flags(rule=True))
        self._start([mock.patch.object(
            wd, "send_text_message", mock.AsyncMock(side_effect=wd.WahelpAPIError(429, RATE_LIMIT_TEXT)),
        )])
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            with self.assertRaises(wd.WahelpAPIError):
                await wd.send_via_channel(
                    conn, self._contact(client_id), "clients_max2", text="Текст", event_key="order_created",
                )
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(max2["priority_set_at"], PRIORITY_AT)
        self.assertIn(RATE_LIMIT_TEXT, max2["last_error_code"])

    # --- удачная отправка (решение R2) ---

    async def _send_via_max2_main(self, *, rule: bool):
        self._start(self._flags(rule=rule))
        send = mock.AsyncMock(return_value={"id": "first-max2-1"})
        self._start([mock.patch.object(wd, "send_text_message", send)])
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            result = await wd.send_with_rules(
                conn, self._contact(client_id), text="Текст", event_key="order_created",
            )
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(result.channel, "clients_max2")
        return client_id, max2

    async def test_success_keeps_main(self):
        _, max2 = await self._send_via_max2_main(rule=True)
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(max2["priority_set_at"], PRIORITY_AT)

    async def test_success_resets_main_when_rule_off(self):
        _, max2 = await self._send_via_max2_main(rule=False)
        self.assertEqual(max2["status"], "empty")

    async def test_success_via_channel_keeps_main(self):
        # Повтор (`send_via_channel`) — то же правило, что у цепочки.
        self._start(self._flags(rule=True))
        self._start([mock.patch.object(wd, "send_text_message", mock.AsyncMock(return_value={"id": "m"}))])
        async with self.pool.acquire() as conn:
            client_id = await self._max2_main_client(conn)
            result = await wd.send_via_channel(
                conn, self._contact(client_id), "clients_max2", text="Текст", event_key="order_created",
            )
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(result.channel, "clients_max2")
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(max2["priority_set_at"], PRIORITY_AT)

    # --- код собеседника при повторе: сначала строка канала, потом колонка `clients` ---

    async def _retry_via(self, channel, key, *, row_code, kind="client", **codes):
        """Повтор в `channel`: в строке канала код `row_code`, в колонках `clients` — `codes`.
        Возвращает, на какой код ушло письмо, и код в строке после отправки."""
        self._start(self._flags(rule=True))
        send = mock.AsyncMock(return_value={"id": "m"})
        self.ensure = mock.AsyncMock(return_value=888)
        self._start([
            mock.patch.object(wd, "MAX_CHANNEL_ENABLED", True),
            mock.patch.object(wd, "send_text_message", send),
            mock.patch.object(wd, "ensure_user_in_channel", self.ensure),
        ])
        async with self.pool.acquire() as conn:
            client_id = await self._client(conn)
            await self._channel(conn, client_id, key, "empty", user_id=row_code)
            contact = wd.ClientContact(client_id=client_id, phone=CLIENT_PHONE, name="Анна Клиентова",
                                       recipient_kind=kind, **codes)
            await wd.send_via_channel(conn, contact, channel, text="Текст", event_key="order_created")
            stored = await conn.fetchval(
                "SELECT wahelp_user_id FROM client_channels WHERE client_id = $1 AND channel = $2",
                client_id, key,
            )
        send.assert_awaited_once()
        self.assertEqual(send.await_args.args, (channel,))
        return send.await_args.kwargs["user_id"], stored

    async def test_retry_uses_code_from_channel_row(self):
        # Код назвал робот: он только в строке канала, колонка в `clients` пуста.
        for channel, key in (("clients_tg", "tg"), ("clients_wa", "wa"), ("clients_max", "max")):
            with self.subTest(channel=channel):
                self.assertEqual(await self._retry_via(channel, key, row_code=777), (777, 777))
                self.ensure.assert_not_awaited()

    async def test_retry_uses_column_when_row_has_no_code(self):
        sent_to, _ = await self._retry_via("clients_tg", "tg", row_code=None, tg_user_id=22)
        self.assertEqual(sent_to, 22)
        self.ensure.assert_not_awaited()

    async def test_retry_prefers_row_over_column(self):
        self.assertEqual(await self._retry_via("clients_tg", "tg", row_code=777, tg_user_id=22), (777, 777))

    async def test_retry_without_any_code_goes_by_phone(self):
        self.assertEqual(await self._retry_via("clients_tg", "tg", row_code=None), (888, 888))
        self.ensure.assert_awaited_once()

    async def test_retry_of_lead_ignores_client_row(self):
        # Номер лида может совпасть с номером клиента: чужая строка канала лиду не адрес.
        sent_to, _ = await self._retry_via("clients_tg", "tg", row_code=777, kind="lead", tg_user_id=22)
        self.assertEqual(sent_to, 22)

    async def test_main_survives_send_then_retry_delivery(self):
        client_id, _ = await self._send_via_max2_main(rule=True)
        async with self.pool.acquire() as conn:
            await self._sent_message(conn, client_id, "clients_wa", "retry-wa-1")
        await outbox.apply_provider_status_update(
            self.pool, {"data": {"id": "retry-wa-1", "status": "delivered"}},
        )
        async with self.pool.acquire() as conn:
            wa = await self._row(conn, client_id, "wa")
            max2 = await self._row(conn, client_id, "max2")
        self.assertEqual(max2["status"], "priority")
        self.assertEqual(max2["priority_set_at"], PRIORITY_AT)
        self.assertEqual(wa["status"], "empty")


if __name__ == "__main__":
    unittest.main()

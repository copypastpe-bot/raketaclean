"""Перед письмом из очереди бот спрашивает робота, где клиент писал последним.

ТЗ docs/plans/2026-12-23-где-писал-клиент.md, задача 4 (Р-41, Р-42).

Три слоя. Работник очереди (`NotificationWorker`, заглушки базы и отправки):
когда он зовёт `refresh_channel` и что делает с ответом. Вопрос роботу
(`bot._refresh_client_channel`): кого не спрашиваем и что при сбое. И весь путь
письма на настоящем Postgres (DSN в `TEST_DB_DSN`, без него класс пропускается):
письмо ставится в очередь, работник его берёт, подменены только ответ робота
и сам Wahelp.
"""

import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import asyncpg

import bot
from crm import last_channel as lc
from crm import wahelp_dispatcher as wd
from notifications.outbox import (
    PRE_SEND_OK,
    NotificationOutboxEntry,
    PreSendVerdict,
    enqueue_notification,
    ensure_notification_schema,
)
from notifications.rules import load_notification_rules
from notifications.worker import NotificationWorker

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "worker_last_channel_test"
MSK = ZoneInfo("Europe/Moscow")
DAY = datetime(2026, 12, 23, 14, 0, tzinfo=MSK)
NIGHT = datetime(2026, 12, 23, 23, 30, tzinfo=MSK)
MORNING = datetime(2026, 12, 24, 10, 0, tzinfo=MSK)
RULES = load_notification_rules(
    Path(__file__).resolve().parent.parent / "docs" / "notification_rules.json")

CLIENT_PHONE = "+7 916 123-45-67"
PHONE10 = "9161234567"
FLAG_REASON = "wahelp requires connection"

# Только то, чего не заводят функции схемы, — не копия прода.
CLIENTS_SQL = f"""
CREATE SCHEMA {SCHEMA};
SET search_path TO {SCHEMA};
CREATE TABLE clients (
    id                serial PRIMARY KEY,
    full_name         text,
    phone             text,
    phone_digits      text,
    bot_tg_user_id    bigint,
    bot_started       boolean,
    preferred_contact text,
    last_updated      timestamptz
);
"""


def _entry(**changes) -> NotificationOutboxEntry:
    values = dict(
        id=77, event_key="order_created", recipient_kind="client", client_id=1268,
        template="Заказ принят", payload={}, locale="ru-RU", scheduled_at=None, attempts=1,
        client_phone=CLIENT_PHONE, client_name="Анна", client_preferred_channel=None,
        client_user_id_wa=None, client_user_id_tg=None, client_user_id_max=None,
        client_requires_connection=False, notifications_enabled=True,
    )
    return NotificationOutboxEntry(**{**values, **changes})


class FakePool:
    """Пул с одной связью-заглушкой; пишет в `log`, когда связь взяли."""

    def __init__(self, log=None):
        self.log = log if log is not None else []

    def acquire(self):
        self.log.append("acquire")
        conn = mock.MagicMock()
        context = mock.MagicMock()
        context.__aenter__ = mock.AsyncMock(return_value=conn)
        context.__aexit__ = mock.AsyncMock(return_value=False)
        return context


class WorkerRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def _handle(self, entry, refresh, *, now=DAY, before_send=None):
        """Провести письмо через работника. Возвращает заглушки отправки, отмены и отсрочки."""
        worker = NotificationWorker(FakePool(), RULES, refresh_channel=refresh,
                                    before_send=before_send, client_quiet_hours=True)
        with mock.patch("notifications.worker._now", return_value=now), \
                mock.patch("notifications.worker.send_with_rules") as send, \
                mock.patch("notifications.worker.mark_outbox_sent"), \
                mock.patch("notifications.worker.mark_outbox_failure"), \
                mock.patch("notifications.worker.cancel_outbox_entry") as cancel, \
                mock.patch("notifications.worker.defer_outbox_entry") as defer:
            send.return_value = mock.Mock(channel="clients_wa", response=None)
            await worker._handle_entry(entry)
        return send, cancel, defer

    async def test_refresh_before_send(self):
        log = []

        async def before_send(entry):
            log.append("before_send")
            return PRE_SEND_OK

        async def refresh(entry):
            log.append(("refresh", entry.id))
            return True

        worker = NotificationWorker(FakePool(), RULES, refresh_channel=refresh, before_send=before_send)
        with mock.patch("notifications.worker.send_with_rules") as send, \
                mock.patch("notifications.worker.mark_outbox_sent"):
            async def record(*args, **kwargs):
                log.append("send")
                return mock.Mock(channel="clients_wa", response=None)

            send.side_effect = record
            await worker._handle_entry(_entry())
        self.assertEqual(log, ["before_send", ("refresh", 77), "send"])

    async def test_flagged_lifted_is_sent(self):
        refresh = mock.AsyncMock(return_value=True)
        send, cancel, _ = await self._handle(_entry(client_requires_connection=True), refresh)
        refresh.assert_awaited_once()
        cancel.assert_not_called()
        send.assert_awaited_once()
        self.assertIs(send.await_args.args[1].requires_connection, False)

    async def test_flagged_not_lifted_cancelled(self):
        refresh = mock.AsyncMock(return_value=False)
        send, cancel, _ = await self._handle(_entry(client_requires_connection=True), refresh)
        refresh.assert_awaited_once()
        send.assert_not_called()
        cancel.assert_awaited_once()
        self.assertEqual(cancel.await_args.args[2], FLAG_REASON)

    async def test_answer_does_not_stop_unflagged_letter(self):
        # Пометку мог поставить сбой прошлого письма из той же порции: это письмо
        # идёт как раньше, отменится — только взятое из очереди уже с пометкой.
        send, cancel, _ = await self._handle(_entry(), mock.AsyncMock(return_value=False))
        send.assert_awaited_once()
        cancel.assert_not_called()

    async def test_refresh_error_letter_sent(self):
        refresh = mock.AsyncMock(side_effect=RuntimeError(f"сбой {PHONE10}"))
        with self.assertLogs("notifications.worker", level="WARNING") as logs:
            send, cancel, _ = await self._handle(_entry(), refresh)
        send.assert_awaited_once()
        cancel.assert_not_called()
        self.assertIn("RuntimeError", "\n".join(logs.output))
        self.assertNotIn(PHONE10, "\n".join(logs.output))

    async def test_refresh_error_flagged_cancelled_as_before(self):
        refresh = mock.AsyncMock(side_effect=RuntimeError("сбой"))
        send, cancel, _ = await self._handle(_entry(client_requires_connection=True), refresh)
        send.assert_not_called()
        self.assertEqual(cancel.await_args.args[2], FLAG_REASON)

    async def test_stop_during_refresh_is_not_swallowed(self):
        for flagged in (False, True):
            with self.subTest(flagged=flagged), self.assertRaises(asyncio.CancelledError):
                await self._handle(_entry(client_requires_connection=flagged),
                                   mock.AsyncMock(side_effect=asyncio.CancelledError))

    async def test_no_refresh_when_cancelled_or_night(self):
        verdicts = {action: mock.AsyncMock(return_value=PreSendVerdict(action, "причина"))
                    for action in ("cancel", "retry")}
        for name, entry, options in (
            ("заказа больше нет", _entry(), {"before_send": verdicts["cancel"]}),
            ("CRM не ответила", _entry(), {"before_send": verdicts["retry"]}),
            ("ночь", _entry(), {"now": NIGHT}),
            ("письма выключены", _entry(notifications_enabled=False), {}),
            ("телефона нет", _entry(client_phone=None), {}),
        ):
            with self.subTest(name):
                refresh = mock.AsyncMock(return_value=True)
                send, _, _ = await self._handle(entry, refresh, **options)
                refresh.assert_not_awaited()
                send.assert_not_called()

    async def test_flagged_lifted_at_night_waits_until_morning(self):
        refresh = mock.AsyncMock(return_value=True)
        send, cancel, defer = await self._handle(
            _entry(client_requires_connection=True), refresh, now=NIGHT)
        refresh.assert_awaited_once()
        send.assert_not_called()
        cancel.assert_not_called()
        self.assertEqual(defer.await_args.args[1:], (77, MORNING))

    async def test_flag_is_checked_before_missing_phone(self):
        for lifted, reason in ((False, FLAG_REASON), (True, "client phone missing")):
            with self.subTest(lifted=lifted):
                refresh = mock.AsyncMock(return_value=lifted)
                send, cancel, _ = await self._handle(
                    _entry(client_requires_connection=True, client_phone=None), refresh)
                send.assert_not_called()
                self.assertEqual(cancel.await_args.args[2], reason)


class RefreshClientChannelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = []
        self.robot = mock.Mock()
        self.robot.fetch = mock.AsyncMock(side_effect=self._fetch)
        self.answer = []
        self.apply = mock.AsyncMock(return_value=True)
        for target, name, value in (
            (bot, "pool", FakePool(self.log)),
            (bot, "last_channel_client", self.robot),
            (lc, "LOOKUP_ENABLED", True),
            (wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            (lc, "apply_last_channels", self.apply),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def _fetch(self, phone):
        self.log.append("fetch")
        return self.answer

    async def _assert_as_without_robot(self, **changes):
        for flagged in (False, True):
            with self.subTest(flagged=flagged):
                entry = _entry(client_requires_connection=flagged, **changes)
                self.assertIs(await bot._refresh_client_channel(entry), not flagged)

    async def test_answer_is_applied_without_holding_connection(self):
        self.answer = [lc.LastChannel("clients_max2", 901, datetime.now(timezone.utc))]
        for result in (True, False):
            with self.subTest(result=result):
                self.log.clear()
                self.apply.return_value = result
                self.assertIs(await bot._refresh_client_channel(_entry()), result)
                self.assertEqual(self.robot.fetch.await_args.args, (CLIENT_PHONE,))
                self.assertEqual(self.apply.await_args.args[1:], (1268, self.answer))
                # Связь с базой берётся после ответа робота, а не на время вопроса.
                self.assertEqual(self.log, ["fetch", "acquire"])

    async def test_switch_off_no_request(self):
        for lookup, main_rule in ((False, True), (True, False)):
            with mock.patch.object(lc, "LOOKUP_ENABLED", lookup), \
                    mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", main_rule):
                await self._assert_as_without_robot()
        self.robot.fetch.assert_not_awaited()
        self.apply.assert_not_awaited()

    async def test_lead_not_asked(self):
        await self._assert_as_without_robot(recipient_kind="lead")
        self.robot.fetch.assert_not_awaited()
        self.apply.assert_not_awaited()

    async def test_robot_silent_as_before(self):
        self.answer = None
        await self._assert_as_without_robot()
        self.apply.assert_not_awaited()

    async def test_error_as_before_and_no_personal_data_in_log(self):
        self.apply.side_effect = RuntimeError(f"сбой {PHONE10}")
        with self.assertLogs(level="WARNING") as logs:
            await self._assert_as_without_robot()
        text = "\n".join(logs.output)
        self.assertIn("RuntimeError", text)
        self.assertNotIn(PHONE10, text)

    async def test_stop_is_not_swallowed(self):
        self.robot.fetch.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await bot._refresh_client_channel(_entry())

    async def test_no_address_as_switched_off(self):
        with mock.patch.object(bot, "last_channel_client", None), self.assertNoLogs(level="WARNING"):
            await self._assert_as_without_robot()
        self.apply.assert_not_awaited()


class MakeClientTests(unittest.TestCase):
    URL = "https://robot.example/wahelp/last-channel"
    KEY = "test-lookup-key"

    def _make(self, url, key, *, enabled=True):
        with mock.patch.object(bot, "CRM_AGENT_LOOKUP_URL", url), \
                mock.patch.object(bot, "CRM_AGENT_LOOKUP_KEY", key), \
                mock.patch.object(lc, "LOOKUP_ENABLED", enabled), \
                mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", True), \
                mock.patch.object(lc, "LastChannelClient", autospec=True) as factory:
            return bot._make_last_channel_client(), factory

    def test_client_knows_channels_and_owner(self):
        with self.assertNoLogs(level="WARNING"):
            client, factory = self._make(self.URL, self.KEY)
        self.assertIs(client, factory.return_value)
        factory.assert_called_once_with(self.URL, self.KEY, bot.CHANNEL_NUMBER_TO_KIND,
                                        notify=bot._confirmation_notify_owner)

    def test_empty_address_or_key_is_one_warning(self):
        for url, key in (("", self.KEY), (self.URL, ""), ("", "")):
            with self.subTest(url=url, key=key):
                with self.assertLogs(level="WARNING") as logs:
                    client, factory = self._make(url, key)
                self.assertIsNone(client)
                factory.assert_not_called()
                self.assertEqual(len(logs.output), 1)
                self.assertNotIn(self.KEY, logs.output[0])
                self.assertNotIn(self.URL, logs.output[0])

    def test_switched_off_no_warning(self):
        with self.assertNoLogs(level="WARNING"):
            client, _ = self._make("", "", enabled=False)
        self.assertIsNone(client)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class LetterPathTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(TEST_DB_DSN)
        self.addAsyncCleanup(self._drop, admin)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.execute(CLIENTS_SQL)
        await ensure_notification_schema(admin)
        await bot.ensure_client_channels_schema(admin)
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2, server_settings={"search_path": SCHEMA})
        self.addAsyncCleanup(self.pool.close)
        self.now = datetime.now(timezone.utc)
        self.client_id = await self.pool.fetchval(
            "INSERT INTO clients (full_name, phone, phone_digits) VALUES ('Анна', $1, $2) RETURNING id",
            CLIENT_PHONE, "7" + PHONE10)
        self.robot = mock.Mock()
        self.robot.fetch = mock.AsyncMock(
            return_value=[lc.LastChannel("clients_max2", 901, self.now - timedelta(hours=1))])
        self.wahelp = mock.AsyncMock(return_value={"data": {"id": "msg-1"}})
        for target, name, value in (
            (bot, "pool", self.pool),
            (bot, "last_channel_client", self.robot),
            (lc, "LOOKUP_ENABLED", True),
            (wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            (wd, "MAX2_CHANNEL_ENABLED", True),
            (wd, "DAILY_SEND_LIMIT", 0),
            (wd, "send_text_message", self.wahelp),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def _drop(self, admin):
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _channel(self, key, status, user_id):
        await self.pool.execute(
            """
            INSERT INTO client_channels (client_id, phone, channel, status, wahelp_user_id, priority_set_at)
            VALUES ($1, $2, $3, $4, $5, CASE WHEN $4 = 'priority' THEN NOW() END)
            """,
            self.client_id, CLIENT_PHONE, key, status, user_id)

    async def _send_letter(self):
        """Письмо «заказ принят» через очередь и работника; возвращает его строку."""
        async with self.pool.acquire() as conn:
            letter_id = await enqueue_notification(
                conn, RULES, event_key="order_created", client_id=self.client_id, payload={},
                scheduled_at=self.now - timedelta(minutes=1))
        worker = NotificationWorker(self.pool, RULES, refresh_channel=bot._refresh_client_channel)
        self.assertTrue(await worker._process_once())
        return await self.pool.fetchrow(
            "SELECT status, last_error FROM notification_outbox WHERE id = $1", letter_id)

    def _assert_sent_to(self, channel, user_id):
        self.wahelp.assert_awaited_once()
        self.assertEqual(self.wahelp.await_args.args, (channel,))
        self.assertEqual(self.wahelp.await_args.kwargs["user_id"], user_id)

    async def test_letter_goes_to_max2(self):
        await self._channel("wa", "priority", 555)
        letter = await self._send_letter()
        self.robot.fetch.assert_awaited_once()
        self._assert_sent_to("clients_max2", 901)
        self.assertEqual(letter["status"], "sent")

    async def test_robot_silent_letter_goes_to_former_main(self):
        self.robot.fetch.return_value = None
        await self._channel("wa", "priority", 555)
        letter = await self._send_letter()
        self._assert_sent_to("clients_wa", 555)
        self.assertEqual(letter["status"], "sent")

    async def _flag(self, issue_at):
        await self._channel("wa", "dead", 555)
        await self.pool.execute(
            "UPDATE clients SET wahelp_requires_connection = true WHERE id = $1", self.client_id)
        await self.pool.execute(
            """
            INSERT INTO wahelp_delivery_issues (entity_kind, entity_id, channel, phone, reason, created_at)
            VALUES ('client', $1, 'clients_wa', $2, 'нет мессенджера', $3)
            """,
            self.client_id, CLIENT_PHONE, issue_at)

    async def test_flagged_client_wrote_later_letter_goes_to_max2(self):
        await self._flag(self.now - timedelta(days=1))
        letter = await self._send_letter()
        self.robot.fetch.assert_awaited_once()
        self._assert_sent_to("clients_max2", 901)
        self.assertEqual(letter["status"], "sent")

    async def test_flagged_after_last_message_letter_cancelled(self):
        await self._flag(self.now - timedelta(minutes=5))
        letter = await self._send_letter()
        self.robot.fetch.assert_awaited_once()
        self.wahelp.assert_not_awaited()
        self.assertEqual((letter["status"], letter["last_error"]), ("cancelled", FLAG_REASON))


if __name__ == "__main__":
    unittest.main()

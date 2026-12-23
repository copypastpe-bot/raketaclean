"""Рабочий бот спрашивает робота crm-agent, где клиент писал последним.

ТЗ docs/plans/2026-12-23-где-писал-клиент.md, задача 3 (Р-41, Р-42).

Запрос (`LastChannelClient.fetch`) — на местном сервере aiohttp: что уходит
роботу, что бот принимает из ответа, когда ответа нет (`None`) и когда об этом
узнаёт владелец. Применение (`apply_last_channels`) — на настоящем Postgres (DSN
в `TEST_DB_DSN`, без него класс пропускается): своя схема с минимальной
`clients`, `client_channels` — функцией бота. Флаги подменяются в модулях.
"""

import asyncio
import json
import logging
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

import asyncpg
from aiohttp import web
from aiohttp.test_utils import TestServer, unused_port

import bot
from crm import last_channel as lc
from crm import wahelp_dispatcher as wd

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "last_channel_test"

# Только колонки, которые читают правила последнего мессенджера.
TABLES_SQL = f"""
CREATE SCHEMA {SCHEMA};
CREATE TABLE {SCHEMA}.clients (
    id serial PRIMARY KEY,
    full_name text,
    phone text,
    phone_digits text,
    wahelp_user_id_wa bigint,
    wahelp_user_id_tg bigint,
    wahelp_user_id_max bigint,
    wahelp_requires_connection boolean NOT NULL DEFAULT false,
    last_updated timestamptz
);
CREATE TABLE {SCHEMA}.wahelp_delivery_issues (
    id bigserial PRIMARY KEY,
    entity_kind text NOT NULL,
    entity_id bigint NOT NULL,
    channel text,
    phone text,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT NOW()
);
"""

CLIENT_PHONE = "+7 916 123-45-67"
PHONE10 = "9161234567"
LOOKUP_KEY = "test-lookup-key"
PATH = "/wahelp/last-channel"
NUMBER_MAP = {"15016": "clients_wa", "41245": "clients_tg", "135958": "clients_max2"}

ALERT_TEXT = (
    "Не знаю, где клиенты писали последним: робот crm-agent не отвечает на вопросы. "
    "Письма клиентам уходят по старым правилам."
)
RECOVERED_TEXT = (
    "Связь с роботом crm-agent вернулась: письма снова уходят туда, где клиент писал последним."
)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 23, hour, minute, tzinfo=timezone.utc)


def _record(channel="135958", user_id=901, last_at="2026-12-23T13:31:02+00:00") -> dict:
    return {"channel": channel, "user_id": user_id, "last_at": last_at}


class SwitchTests(unittest.TestCase):
    def test_lookup_enabled_needs_both_switches(self):
        for lookup, main_rule, expected in (
            (True, True, True), (True, False, False), (False, True, False), (False, False, False),
        ):
            with self.subTest(lookup=lookup, main_rule=main_rule), \
                    mock.patch.object(lc, "LOOKUP_ENABLED", lookup), \
                    mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", main_rule):
                self.assertIs(lc.lookup_enabled(), expected)


class FetchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests: list[dict] = []
        self.payload: object = {"channels": []}
        self.status = 200
        self.raw: bytes | None = None
        self.release = asyncio.Event()
        self.release.set()

        async def handler(request: web.Request) -> web.Response:
            self.requests.append({
                "url": str(request.url),
                "key": request.headers.get("X-Lookup-Key"),
                "body": await request.json(),
            })
            await self.release.wait()
            body = self.raw if self.raw is not None else json.dumps(self.payload).encode()
            headers = {"Location": "/elsewhere"} if self.status == 302 else None
            return web.Response(status=self.status, body=body, headers=headers,
                                content_type="application/json")

        async def elsewhere(request: web.Request) -> web.Response:
            self.requests.append({"url": str(request.url), "key": request.headers.get("X-Lookup-Key")})
            return web.json_response({"channels": []})

        app = web.Application()
        app.router.add_post(PATH, handler)
        app.router.add_get("/elsewhere", elsewhere)
        self.server = TestServer(app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        self.notify = mock.AsyncMock()
        self.client = self._client()

    def _client(self, *, url=None, timeout=3.0) -> lc.LastChannelClient:
        return lc.LastChannelClient(
            url or str(self.server.make_url(PATH)), LOOKUP_KEY, NUMBER_MAP,
            notify=self.notify, timeout=timeout,
        )

    def _messages(self) -> list[str]:
        return [call.args[0] for call in self.notify.await_args_list]

    async def _fail(self, times: int) -> None:
        self.status = 500
        for _ in range(times):
            self.assertIsNone(await self.client.fetch(CLIENT_PHONE))
        self.status = 200

    # --- запрос и ответ ---

    async def test_fetch_ok(self):
        self.payload = {"channels": [
            _record(), _record("15016", 77, "2026-12-22T10:00:00.250000+03:00"),
        ]}
        for phone in (CLIENT_PHONE, "8 (916) 123-45-67", "79161234567", PHONE10):
            with self.subTest(phone=phone):
                self.requests.clear()
                items = await self.client.fetch(phone)
                self.assertEqual(items, [
                    lc.LastChannel("clients_max2", 901, datetime(2026, 12, 23, 13, 31, 2, tzinfo=timezone.utc)),
                    lc.LastChannel("clients_wa", 77, datetime(2026, 12, 22, 7, 0, 0, 250000, tzinfo=timezone.utc)),
                ])
                (request,) = self.requests
                self.assertEqual(request["key"], LOOKUP_KEY)
                self.assertEqual(request["body"], {"phone": PHONE10})
                self.assertNotIn(PHONE10, request["url"])

    async def test_fetch_empty_answer_is_empty_list(self):
        self.assertEqual(await self.client.fetch(CLIENT_PHONE), [])
        self.assertEqual(len(self.requests), 1)

    async def test_fetch_unknown_channel_skipped(self):
        self.payload = {"channels": [_record("999999"), _record()]}
        items = await self.client.fetch(CLIENT_PHONE)
        self.assertEqual([item.kind for item in items], ["clients_max2"])

    async def test_fetch_bad_records_skipped(self):
        bad = [
            None, "текст", {}, _record(channel=["135958"]),
            _record(user_id=None), _record(user_id="901"), _record(user_id=True), _record(user_id=1.5),
            _record(user_id=0), _record(user_id=-5), _record(user_id=2 ** 63),
            _record(last_at=None), _record(last_at=1766496662), _record(last_at="вчера"),
            _record(last_at="2026-12-23T13:31:02"), _record(last_at="0001-01-01T00:00:00+05:00"),
        ]
        for raw in bad:
            with self.subTest(raw=raw):
                self.payload = {"channels": [raw, _record("15016", 77)]}
                items = await self.client.fetch(CLIENT_PHONE)
                self.assertEqual([(item.kind, item.user_id) for item in items], [("clients_wa", 77)])

    async def test_fetch_timeout_none(self):
        self.release.clear()
        self.addCleanup(self.release.set)
        self.assertIsNone(await self._client(timeout=0.1).fetch(CLIENT_PHONE))

    async def test_fetch_no_connection_none(self):
        client = self._client(url=f"http://127.0.0.1:{unused_port()}{PATH}")
        self.assertIsNone(await client.fetch(CLIENT_PHONE))

    async def test_fetch_500_none(self):
        self.payload = {"channels": [_record()]}
        for status in (500, 503, 404, 400, 302):
            with self.subTest(status=status):
                self.requests.clear()
                self.status = status
                self.assertIsNone(await self.client.fetch(CLIENT_PHONE))
                # Перенаправление не выполняется: ключ по чужому адресу не уходит.
                self.assertEqual(len(self.requests), 1)

    async def test_fetch_garbage_none(self):
        for raw in (b"", b"<html>", b"\xff\xfe", b"[]", b"null", b"{}",
                    b'{"channels": null}', b'{"channels": {"channel": "135958"}}'):
            with self.subTest(raw=raw):
                self.raw = raw
                self.assertIsNone(await self.client.fetch(CLIENT_PHONE))

    async def test_fetch_foreign_phone_no_request(self):
        for phone in ("+381 64 123-45-67", "8 800 555-35-35", "+7 495 123-45-67", "916123", "", None):
            with self.subTest(phone=phone):
                self.assertEqual(await self.client.fetch(phone), [])
        self.assertEqual(self.requests, [])

    # --- сообщения владельцу ---

    async def test_alert_on_third_only_once(self):
        await self._fail(2)
        self.assertEqual(self._messages(), [])
        await self._fail(1)
        self.assertEqual(self._messages(), [ALERT_TEXT])
        await self._fail(4)
        self.assertEqual(self._messages(), [ALERT_TEXT])

    async def test_alert_recovered(self):
        await self._fail(3)
        # Пустой ответ — тоже ответ робота.
        await self.client.fetch(CLIENT_PHONE)
        await self.client.fetch(CLIENT_PHONE)
        self.assertEqual(self._messages(), [ALERT_TEXT, RECOVERED_TEXT])
        # Следующий обрыв — новое сообщение, снова на третьем сбое.
        await self._fail(3)
        self.assertEqual(self._messages(), [ALERT_TEXT, RECOVERED_TEXT, ALERT_TEXT])

    async def test_success_resets_count(self):
        await self._fail(2)
        await self.client.fetch(CLIENT_PHONE)
        await self._fail(2)
        self.assertEqual(self._messages(), [])

    async def test_foreign_phone_is_not_an_answer(self):
        await self._fail(2)
        await self.client.fetch("+381 64 123-45-67")
        await self._fail(1)
        self.assertEqual(self._messages(), [ALERT_TEXT])
        await self.client.fetch("+381 64 123-45-67")
        self.assertEqual(self._messages(), [ALERT_TEXT])

    async def test_notify_error_stays_inside(self):
        self.notify.side_effect = RuntimeError("секрет из ошибки")
        self.payload = {"channels": [_record()]}
        with self.assertLogs(lc.logger, logging.WARNING) as logs:
            await self._fail(3)
            items = await self.client.fetch(CLIENT_PHONE)
        self.assertEqual(len(items), 1)
        self.assertEqual(self._messages(), [ALERT_TEXT, RECOVERED_TEXT])
        self.assertIn("RuntimeError", "\n".join(logs.output))
        self.assertNotIn("секрет из ошибки", "\n".join(logs.output))

    # --- журнал ---

    async def test_no_phone_or_key_in_log(self):
        self.payload = {"channels": [_record(user_id=90190190, last_at="вчера"), _record("999999", 90190190)]}
        with self.assertLogs(level=logging.DEBUG) as logs:
            await self.client.fetch(CLIENT_PHONE)
            self.status = 500
            await self.client.fetch(CLIENT_PHONE)
            self.status = 200
            self.raw = f'"{PHONE10} тело ответа"'.encode()
            await self.client.fetch(CLIENT_PHONE)
            self.raw = f"{PHONE10} тело ответа".encode()
            await self.client.fetch(CLIENT_PHONE)
            await self._client(url=f"http://127.0.0.1:{unused_port()}{PATH}").fetch(CLIENT_PHONE)
        # Сбои в журнале есть, личного в нём нет.
        self.assertGreaterEqual(sum(r.name == lc.logger.name for r in logs.records), 4)
        formatter = logging.Formatter()
        text = "\n".join(formatter.format(record) for record in logs.records)
        for secret in (PHONE10, "123-45-67", LOOKUP_KEY, "90190190", "тело ответа", "вчера"):
            self.assertNotIn(secret, text)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class ApplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = await self._connect()
        self.addAsyncCleanup(self._drop)
        await self.conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await self.conn.execute(TABLES_SQL)
        # Таблица каналов — ровно той функцией, что заводит её на проде.
        await bot.ensure_client_channels_schema(self.conn)
        for p in (
            mock.patch.object(wd, "MAIN_CHANNEL_RULE_ENABLED", True),
            mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", True),
            mock.patch.object(wd, "MAX_CHANNEL_ENABLED", False),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.client_id = await self.conn.fetchval(
            """
            INSERT INTO clients (full_name, phone, phone_digits)
            VALUES ('Анна Клиентова', $1, $2) RETURNING id
            """,
            CLIENT_PHONE, "7" + PHONE10,
        )

    async def _connect(self) -> asyncpg.Connection:
        return await asyncpg.connect(TEST_DB_DSN, server_settings={"search_path": SCHEMA})

    async def _drop(self) -> None:
        await self.conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await self.conn.close()

    # --- данные ---

    async def _channel(self, key: str, status: str, user_id=None, **times) -> None:
        columns = {"client_id": self.client_id, "phone": CLIENT_PHONE, "channel": key,
                   "status": status, "wahelp_user_id": user_id, **times}
        places = ", ".join(f"${i}" for i in range(1, len(columns) + 1))
        await self.conn.execute(
            f"INSERT INTO client_channels ({', '.join(columns)}) VALUES ({places})", *columns.values())

    async def _flag(self, *issues_at: datetime) -> None:
        await self.conn.execute(
            "UPDATE clients SET wahelp_requires_connection = true WHERE id = $1", self.client_id)
        for index, at in enumerate(issues_at):
            await self._issue("client", self.client_id, f"clients_{index}", at)

    async def _issue(self, kind: str, entity_id: int, channel: str, at: datetime) -> None:
        await self.conn.execute(
            """
            INSERT INTO wahelp_delivery_issues (entity_kind, entity_id, channel, reason, created_at)
            VALUES ($1, $2, $3, 'нет мессенджера', $4)
            """,
            kind, entity_id, channel, at,
        )

    async def _flagged(self) -> bool:
        return await self.conn.fetchval(
            "SELECT wahelp_requires_connection FROM clients WHERE id = $1", self.client_id)

    async def _row(self, key: str):
        return await self.conn.fetchrow(
            "SELECT * FROM client_channels WHERE client_id = $1 AND channel = $2", self.client_id, key)

    async def _main(self) -> list[str]:
        rows = await self.conn.fetch(
            "SELECT channel FROM client_channels WHERE client_id = $1 AND status = 'priority'", self.client_id)
        return [row["channel"] for row in rows]

    async def _apply(self, *items: lc.LastChannel) -> bool:
        return await lc.apply_last_channels(self.conn, self.client_id, items)

    # --- какой мессенджер последний ---

    async def test_max2_becomes_main(self):
        # Случай клиентки №4173: доставка нашего письма сообщение клиента не перебивает.
        await self._channel("wa", "priority", 11, priority_set_at=_at(16, 38), last_success_at=_at(16, 38))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 901, _at(16, 31))), True)
        self.assertEqual(await self._main(), ["max2"])
        max2 = await self._row("max2")
        self.assertEqual((max2["wahelp_user_id"], max2["last_inbound_at"], max2["phone"]),
                         (901, _at(16, 31), CLIENT_PHONE))
        self.assertEqual((await self._row("wa"))["status"], "empty")

    async def test_bot_knows_newer(self):
        await self._channel("wa", "priority", 11, last_inbound_at=_at(12))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 901, _at(11))), True)
        self.assertEqual(await self._main(), ["wa"])
        max2 = await self._row("max2")
        self.assertEqual((max2["status"], max2["wahelp_user_id"], max2["last_inbound_at"]),
                         ("empty", 901, _at(11)))

    async def test_bot_knows_newer_in_same_channel(self):
        await self._channel("max2", "empty", 555, last_inbound_at=_at(12))
        await self._apply(lc.LastChannel("clients_max2", 555, _at(11)))
        self.assertEqual((await self._row("max2"))["last_inbound_at"], _at(12))

    async def test_two_channels_newest_wins(self):
        await self._apply(lc.LastChannel("clients_max2", 901, _at(13)), lc.LastChannel("clients_wa", 77, _at(9)))
        self.assertEqual(await self._main(), ["max2"])
        self.assertEqual((await self._row("wa"))["wahelp_user_id"], 77)

    async def test_same_time_keeps_main(self):
        await self._channel("wa", "priority", 11, last_inbound_at=_at(11))
        await self._channel("max2", "empty", 555, last_inbound_at=_at(11))
        self.assertIs(await self._apply(), True)
        self.assertEqual(await self._main(), ["wa"])

    async def test_own_code_kept(self):
        await self._channel("max2", "empty", 555)
        await self._apply(lc.LastChannel("clients_max2", 777, _at(12)))
        self.assertEqual((await self._row("max2"))["wahelp_user_id"], 555)
        self.assertEqual(await self._main(), ["max2"])

    async def test_empty_items_use_own_times(self):
        await self._channel("wa", "priority", 11, last_inbound_at=_at(9))
        await self._channel("tg", "empty", 22, last_inbound_at=_at(10))
        self.assertIs(await self._apply(), True)
        self.assertEqual(await self._main(), ["tg"])

    async def test_nothing_known_changes_nothing(self):
        await self._channel("wa", "priority", 11)
        self.assertIs(await self._apply(), True)
        self.assertEqual(await self._main(), ["wa"])
        await self._flag(_at(9))
        self.assertIs(await self._apply(), False)

    # --- закрытый мессенджер ---

    async def test_closed_after_message_stays(self):
        await self._channel("wa", "empty", 11)
        await self._channel("max2", "unavailable", 555, closed_at=_at(12))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 555, _at(11))), True)
        self.assertEqual(await self._main(), [])
        self.assertEqual((await self._row("max2"))["status"], "unavailable")

    async def test_message_after_close_returns(self):
        await self._channel("wa", "priority", 11)
        await self._channel("max2", "unavailable", 555, closed_at=_at(12))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 555, _at(13))), True)
        self.assertEqual(await self._main(), ["max2"])

    # --- пометка «нет ни одного мессенджера» ---

    async def test_flag_removed_by_newer_message(self):
        await self._flag(_at(9), _at(10))
        # Чужие записи не в счёт: лид с тем же id и другой клиент.
        await self._issue("lead", self.client_id, "leads", _at(20))
        await self._issue("client", self.client_id + 1, "clients_wa", _at(20))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 901, _at(11))), True)
        self.assertIs(await self._flagged(), False)
        self.assertEqual(await self._main(), ["max2"])

    async def test_flag_removed_when_already_main(self):
        await self._channel("max2", "priority", 555, last_inbound_at=_at(11))
        await self._flag(_at(10))
        self.assertIs(await self._apply(), True)
        self.assertIs(await self._flagged(), False)

    async def test_flag_kept_if_older(self):
        await self._flag(_at(9), _at(12))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 901, _at(11))), False)
        self.assertIs(await self._flagged(), True)
        self.assertEqual(await self._main(), [])

    async def test_flag_kept_without_issue(self):
        await self._flag()
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 901, _at(11))), False)
        self.assertIs(await self._flagged(), True)

    # --- выключенный канал и лишние записи ---

    async def test_disabled_max2_skipped(self):
        await self._channel("wa", "priority", 11, last_inbound_at=_at(9))
        with mock.patch.object(wd, "MAX2_CHANNEL_ENABLED", False):
            await self._apply(lc.LastChannel("clients_max2", 901, _at(12)))
            self.assertIsNone(await self._row("max2"))
            # Строка осталась с тех пор, когда канал был включён.
            await self._channel("max2", "empty", 555, last_inbound_at=_at(12))
            self.assertIs(await self._apply(), True)
        self.assertEqual(await self._main(), ["wa"])

    async def test_already_main_no_write(self):
        await self._channel("max2", "priority", 555, priority_set_at=_at(8), last_inbound_at=_at(8))
        self.assertIs(await self._apply(lc.LastChannel("clients_max2", 555, _at(12))), True)
        row = await self._row("max2")
        self.assertEqual(row["priority_set_at"], _at(8))
        self.assertEqual(row["last_inbound_at"], _at(12))

    # --- одновременно с сообщением клиента ---

    async def test_waits_for_simultaneous_message(self):
        """Клиент пишет в WhatsApp ровно в миг, когда бот применяет ответ робота про MAX."""
        await self._channel("tg", "priority", 22)
        await self._channel("wa", "empty", 11)
        inbound = await self._connect()
        self.addAsyncCleanup(inbound.close)
        watcher = await self._connect()
        self.addAsyncCleanup(watcher.close)
        async with inbound.transaction():
            # `mark_client_main_channel` сначала берёт строку WhatsApp…
            await inbound.execute(
                "UPDATE client_channels SET updated_at = NOW() WHERE client_id = $1 AND channel = 'wa'",
                self.client_id,
            )
            task = asyncio.create_task(self._apply(lc.LastChannel("clients_max2", 901, _at(11))))
            while not await watcher.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE pid = $1 AND wait_event_type = 'Lock')",
                self.conn.get_server_pid(),
            ):
                self.assertFalse(task.done(), "решение принято, не дождавшись сообщения клиента")
                await asyncio.sleep(0.02)
            # …и только потом прежнюю основную: встречной блокировки быть не должно.
            await wd.mark_client_main_channel(inbound, self.client_id, "clients_wa", 11, inbound_at=_at(12))
        self.assertIs(await task, True)
        self.assertEqual(await self._main(), ["wa"])
        self.assertEqual((await self._row("max2"))["wahelp_user_id"], 901)


if __name__ == "__main__":
    unittest.main()

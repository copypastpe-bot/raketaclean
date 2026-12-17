"""Запись устройства входящих WAHelp (bot.py, `_inbound_shape`, Р-32, задача 2).

На пробе второго MAX нужно увидеть, передал ли MAX номер клиента и в каком поле
лежит код собеседника. Для этого каждое входящее от клиента пишется в журнал
одной строкой: вид канала, имена ключей и только вид значений у `user` и
`contact` («есть номер (N цифр)», «число из N цифр», «пусто»). Ни цифр номера,
ни текста сообщения, ни имён в журнал не попадает; uuid канала — только
последние 4 знака.
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import bot

CLIENT_PHONE = "+7 916 111-22-33"
CLIENT_DIGITS = "79161112233"
SHAPE_MARK = "WAHelp входящее"


class _FakeConn:
    async def fetchrow(self, *args, **kwargs):
        return None


class _FakeAcquire:
    async def __aenter__(self):
        return _FakeConn()

    async def __aexit__(self, *exc):
        return False


class _FakePool:
    def acquire(self):
        return _FakeAcquire()


class InboundShapeTests(unittest.TestCase):
    def test_shape_hides_phone_and_text(self):
        data = {"destination": "from_client", "message": "Да, жду в 10",
                "user": {"phone": CLIENT_PHONE, "id": 4242},
                "channel": {"uuid": "abc-1234"}}

        shape = bot._inbound_shape(data)

        for secret in ("916", "1112233", "Да, жду"):
            self.assertNotIn(secret, shape)
        self.assertNotIn("4242", shape)
        self.assertIn("id=число из 4 цифр", shape)
        self.assertIn("phone=есть номер (11 цифр)", shape)
        self.assertIn("1234", shape)

    def test_shape_known_channel(self):
        data = {"destination": "from_client",
                "channel": {"uuid": "abc-9876"}}

        with mock.patch.dict(bot.CHANNEL_UUID_TO_KIND, {"abc-9876": "clients_max2"}):
            shape = bot._inbound_shape(data)

        self.assertIn("clients_max2", shape)
        self.assertNotIn("9876", shape)

    def test_shape_channel_number(self):
        # Р-36: Wahelp присылает номер канала, а не uuid — по нему и узнаём.
        data = {"destination": "from_client", "channel_id": 135958,
                "user": {"channel_id": 135958, "phone": CLIENT_PHONE}}

        with mock.patch.dict(bot.CHANNEL_NUMBER_TO_KIND, {"135958": "clients_max2"}):
            shape = bot._inbound_shape(data)
        self.assertTrue(shape.startswith("канал clients_max2 (номер 135958)"), shape)

        unknown = bot._inbound_shape({"channel_id": 77777})
        self.assertTrue(unknown.startswith("канал неизвестный, номер 77777, uuid нет"), unknown)

        junk = bot._inbound_shape({"channel_id": "77777; DROP"})
        self.assertTrue(junk.startswith("канал неизвестный, номер нет, uuid нет"), junk)

    def test_shape_sanitizes_and_limits_names(self):
        data = {"a\nb": 1, "k" * 200: 2}
        shape = bot._inbound_shape(data)
        self.assertNotIn("\n", shape)
        self.assertNotIn("k" * 33, shape)

        many = {f"key{i:02d}": 1 for i in range(25)}
        self.assertIn("…+5", bot._inbound_shape(many))

    def test_shape_no_user(self):
        data = {"destination": "from_client", "message": "Да"}

        shape = bot._inbound_shape(data)

        self.assertIsInstance(shape, str)
        self.assertIn("user: нет", shape)


class InboundShapeLogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        pending = {
            "lead_id": 501, "deal_id": 502, "client_id": 7, "status": "owner_notified",
            "order_at": datetime.now(timezone.utc) + timedelta(hours=12),
            "phone_digits": CLIENT_DIGITS, "notified_at": datetime.now(timezone.utc),
            "asked_sent_at": datetime.now(timezone.utc) - timedelta(hours=2),
            "full_name": "Влада", "phone": CLIENT_PHONE,
        }
        patches = [
            mock.patch.object(bot, "pool", _FakePool()),
            mock.patch.object(bot, "CLIENT_MESSAGING_ENABLED", True),
            mock.patch.object(bot, "_confirmation_pending_for",
                              mock.AsyncMock(return_value=pending)),
            mock.patch.object(bot, "_confirmation_accept", mock.AsyncMock()),
            mock.patch.object(bot, "_confirmation_call_owner", mock.AsyncMock()),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    async def _shape_lines(self, destination: str) -> list[str]:
        payload = {"data": {"destination": destination, "message": "Да",
                            "user": {"phone": CLIENT_PHONE}}}
        with mock.patch.object(bot.logger, "info") as info:
            await bot.handle_wahelp_inbound(payload)
        lines = []
        for call in info.call_args_list:
            fmt, *args = call.args
            line = fmt % tuple(args) if args else fmt
            if SHAPE_MARK in line:
                lines.append(line)
        return lines

    async def test_inbound_logs_shape_once(self):
        lines = await self._shape_lines("from_client")

        self.assertEqual(len(lines), 1, lines)
        self.assertNotIn(CLIENT_DIGITS[-4:], lines[0])
        self.assertNotIn("Да", lines[0])

        self.assertEqual(await self._shape_lines("from_operator"), [])


if __name__ == "__main__":
    unittest.main()

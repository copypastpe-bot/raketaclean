"""Письма «Корректировка бонусов» тем, кому исправление прошлого вернуло бонусы.

Разовое исправление (`scripts/bonus_correction.py`) оставляет у строки возврата
`meta.notify='pending'`. Ежедневная задача в 11:00 пишет десяти клиентам в день:
первыми — у кого бонусы сгорают раньше; остаток 0 — письма нет
(ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 5).

Живая база, как в tests/test_bonus_settle.py: DSN в TEST_DB_DSN, без него
тесты пропускаются. Таблицы — урезанные копии боевых в своей схеме. Текст письма
проверяется по строке очереди тем же `render_template`, что у работника рассылки.
"""

import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import asyncpg

import bot
from notifications.outbox import render_template
from notifications.rules import load_notification_rules

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_letters_test"
MSK = ZoneInfo("Europe/Moscow")
RULES = load_notification_rules(
    Path(__file__).resolve().parent.parent / "docs" / "notification_rules.json")


def at(day: str, hour: int = 12) -> datetime:
    d, m, y = (int(part) for part in day.split("."))
    return datetime(y, m, d, hour, tzinfo=MSK)


NOW = at("10.12.2026", 11)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BonusCorrectionLettersTests(unittest.IsolatedAsyncioTestCase):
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
                    full_name text,
                    phone text,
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
                CREATE TABLE notification_outbox (
                    id bigserial PRIMARY KEY,
                    event_key text NOT NULL,
                    recipient_kind text NOT NULL,
                    client_id integer,
                    template text NOT NULL,
                    payload jsonb NOT NULL,
                    locale text NOT NULL DEFAULT 'ru-RU',
                    status text NOT NULL DEFAULT 'pending',
                    scheduled_at timestamptz NOT NULL DEFAULT NOW()
                );
            """)
            await bot.ensure_daily_job_schema(conn)
        rules = patch.object(bot, "notification_rules", RULES)
        rules.start()
        self.addCleanup(rules.stop)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _tx(self, conn, client_id, delta, reason, happened, expires=None, meta=None) -> int:
        return await conn.fetchval(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at, meta)
            VALUES ($1, $2, $3, $4, $4, $5, $6::jsonb)
            RETURNING id
            """,
            client_id, delta, reason, happened, expires, json.dumps(meta or {}))

    async def _correction(self, conn, client_id, delta) -> int:
        """Строка возврата, как её пишет `scripts/bonus_correction.py --apply`."""
        return await self._tx(conn, client_id, delta, "correction", at("10.12.2026", 9),
                              meta={"kind": "return", "run": "2026-12-10T06:00:00+00:00",
                                    "notify": "pending"})

    async def _returned_client(self, conn, client_id, amount, expires) -> int:
        """Начисление, которое старый робот сжёг целиком, и возврат его исправлением."""
        await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES ($1, $2)",
                           client_id, amount)
        await self._tx(conn, client_id, amount, "accrual", at("01.12.2026"), expires)
        await self._tx(conn, client_id, -amount, "expire", at("05.12.2026"))
        return await self._correction(conn, client_id, amount)

    async def _twelve_clients(self, conn) -> None:
        """Клиенты 1–11 сгорают через 59…49 дней (11-й раньше всех), у 12-го срока нет."""
        for client_id in range(1, 12):
            await self._returned_client(conn, client_id, 100, NOW + timedelta(days=60 - client_id))
        await self._returned_client(conn, 12, 100, None)

    async def _notify(self, conn, row_id) -> str:
        return await conn.fetchval(
            "SELECT meta->>'notify' FROM bonus_transactions WHERE id = $1", row_id)

    async def _outbox(self, conn):
        return await conn.fetch("SELECT * FROM notification_outbox ORDER BY id")

    async def _text(self, record) -> str:
        return render_template(record["template"], json.loads(record["payload"]))

    async def test_template_renders_like_brief(self):
        event = RULES.get_event("bonus_correction")
        self.assertEqual(event.recipient, "client")
        self.assertEqual(event.delay_minutes, 0)
        self.assertEqual(event.template,
                         "Корректировка бонусов\n+{{bonus}}\nНа счёте: {{total_bonus}}{{burn_line}}")
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES (1, 1229)")
            await self._tx(conn, 1, 300, "accrual", at("01.03.2026"), at("01.03.2027"))
            await self._tx(conn, 1, 929, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, 1, -900, "expire", at("01.09.2026"))
            correction = await self._correction(conn, 1, 900)

            result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = await self._outbox(conn)
            notify = await self._notify(conn, correction)

        self.assertEqual(result, (1, 0))
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["event_key"], "bonus_correction")
        self.assertEqual(outbox[0]["client_id"], 1)
        self.assertEqual(await self._text(outbox[0]),
                         "Корректировка бонусов\n+900\nНа счёте: 1 229\n"
                         "Ближайшее сгорание: 300 — 01.03.2027")
        self.assertEqual(notify, "sent")

    async def test_balance_in_letter_is_card(self):
        # Клиент видит карточку. Трата без покрытия: расчёт 1 229, карточка 200 —
        # «На счёте» 200 и сгорит не больше 200. Карточка 0 при расчёте 500 — без письма.
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES (1, 200), (2, 0)")
            await self._tx(conn, 1, 300, "accrual", at("01.03.2026"), at("01.03.2027"))
            await self._tx(conn, 1, 929, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, 1, -900, "expire", at("01.09.2026"))
            first = await self._correction(conn, 1, 900)
            await self._tx(conn, 2, 500, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, 2, -500, "expire", at("01.09.2026"))
            second = await self._correction(conn, 2, 500)

            result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = await self._outbox(conn)
            notify = [await self._notify(conn, first), await self._notify(conn, second)]

        self.assertEqual(result, (1, 1))
        self.assertEqual([r["client_id"] for r in outbox], [1])
        self.assertEqual(await self._text(outbox[0]),
                         "Корректировка бонусов\n+900\nНа счёте: 200\n"
                         "Ближайшее сгорание: 200 — 01.03.2027")
        self.assertEqual(notify, ["sent", "skipped"])

    async def test_letter_burns_expired_before_sending(self):
        # Начисление 300 истекло в 10:00, письмо в 11:00: сначала сгорание —
        # «На счёте» без этих 300, карточка уменьшена, строка сгорания есть.
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES (1, 1229)")
            await self._tx(conn, 1, 300, "accrual", at("01.12.2025"), at("10.12.2026", 10))
            await self._tx(conn, 1, 929, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, 1, -900, "expire", at("01.09.2026"))
            await self._correction(conn, 1, 900)

            result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = await self._outbox(conn)
            card = await conn.fetchval("SELECT bonus_balance FROM clients WHERE id = 1")
            burned_now = await conn.fetch(
                "SELECT delta FROM bonus_transactions WHERE reason = 'expire' AND happened_at = $1",
                NOW)

        self.assertEqual(result, (1, 0))
        self.assertEqual(await self._text(outbox[0]),
                         "Корректировка бонусов\n+900\nНа счёте: 929\n"
                         "Ближайшее сгорание: 929 — 01.06.2027")
        self.assertEqual(card, 929)
        self.assertEqual([row["delta"] for row in burned_now], [-300])

    async def test_no_burn_line_when_nothing_expires(self):
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES (1, 500)")
            await self._tx(conn, 1, 500, "accrual", at("01.06.2026"))
            await self._tx(conn, 1, -200, "expire", at("01.09.2026"))
            await self._correction(conn, 1, 200)

            result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = await self._outbox(conn)

        self.assertEqual(result, (1, 0))
        self.assertEqual(await self._text(outbox[0]),
                         "Корректировка бонусов\n+200\nНа счёте: 500")

    async def test_takes_ten_nearest_first(self):
        async with self.pool.acquire() as conn:
            await self._twelve_clients(conn)

            first = await bot._send_bonus_correction_letters(conn, NOW)
            today = [r["client_id"] for r in await self._outbox(conn)]
            second = await bot._send_bonus_correction_letters(conn, NOW + timedelta(days=1))
            tomorrow = [r["client_id"] for r in await self._outbox(conn)][len(today):]
            pending = await conn.fetchval(
                "SELECT count(*) FROM bonus_transactions WHERE meta->>'notify' = 'pending'")

        self.assertEqual(first, (10, 0))
        self.assertEqual(today, list(range(11, 1, -1)))
        self.assertEqual(second, (2, 0))
        self.assertEqual(tomorrow, [1, 12])
        self.assertEqual(pending, 0)

    async def test_letter_skipped_when_balance_zero(self):
        async with self.pool.acquire() as conn:
            await conn.execute("INSERT INTO clients (id, bonus_balance) VALUES (1, 0)")
            await self._tx(conn, 1, 500, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, 1, -500, "expire", at("01.09.2026"))
            correction = await self._correction(conn, 1, 500)
            await self._tx(conn, 1, -500, "spend", at("10.12.2026", 10))

            result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = await self._outbox(conn)
            notify = await self._notify(conn, correction)

        self.assertEqual(result, (0, 1))
        self.assertEqual(outbox, [])
        self.assertEqual(notify, "skipped")

    async def test_enqueue_failure_keeps_pending(self):
        # Постановка письма клиенту 1 падает уже после записи в очередь: и письмо,
        # и отметка откатываются, строка остаётся `pending` и уходит на следующий день.
        real_enqueue = bot.enqueue_notification

        async def flaky_enqueue(conn, rules, *, client_id, **kwargs):
            outbox_id = await real_enqueue(conn, rules, client_id=client_id, **kwargs)
            if client_id == 1:
                raise asyncpg.PostgresError("очередь недоступна")
            return outbox_id

        async with self.pool.acquire() as conn:
            first = await self._returned_client(conn, 1, 100, NOW + timedelta(days=30))
            second = await self._returned_client(conn, 2, 100, NOW + timedelta(days=40))

            with patch.object(bot, "enqueue_notification", flaky_enqueue), \
                    self.assertLogs(bot.logger, level="WARNING") as logs:
                today = await bot._send_bonus_correction_letters(conn, NOW)
            today_outbox = [r["client_id"] for r in await self._outbox(conn)]
            today_notify = [await self._notify(conn, first), await self._notify(conn, second)]

            tomorrow = await bot._send_bonus_correction_letters(conn, NOW + timedelta(days=1))
            tomorrow_outbox = [r["client_id"] for r in await self._outbox(conn)]
            tomorrow_notify = await self._notify(conn, first)

        self.assertEqual(today, (1, 0))
        self.assertEqual(today_outbox, [2])
        self.assertEqual(today_notify, ["pending", "sent"])
        self.assertTrue(any("bonus_correction_letters" in line and "очередь недоступна" in line
                            for line in logs.output), logs.output)
        self.assertEqual(tomorrow, (1, 0))
        self.assertEqual(tomorrow_outbox, [2, 1])
        self.assertEqual(tomorrow_notify, "sent")

    async def test_unreadable_row_keeps_letter_pending(self):
        # Строка журнала клиента 1 не читается (пометка — не объект): ему письма
        # нет, строка остаётся `pending`, в журнал работы — номер клиента и строки.
        async with self.pool.acquire() as conn:
            first = await self._returned_client(conn, 1, 100, NOW + timedelta(days=30))
            bad_row = await self._tx(conn, 1, 50, "accrual", at("02.12.2026"),
                                     NOW + timedelta(days=300), meta=[1])
            second = await self._returned_client(conn, 2, 100, NOW + timedelta(days=40))

            with self.assertLogs(bot.logger, level="WARNING") as logs:
                result = await bot._send_bonus_correction_letters(conn, NOW)
            outbox = [r["client_id"] for r in await self._outbox(conn)]
            notify = [await self._notify(conn, first), await self._notify(conn, second)]

        self.assertEqual(result, (1, 0))
        self.assertEqual(outbox, [2])
        self.assertEqual(notify, ["pending", "sent"])
        self.assertTrue(any("клиент 1" in line and f"строка журнала бонусов {bad_row}" in line
                            for line in logs.output), logs.output)

    async def test_second_run_same_day_sends_nothing(self):
        async with self.pool.acquire() as conn:
            await self._twelve_clients(conn)

            first = await bot._send_bonus_correction_letters(conn, NOW)
            second = await bot._send_bonus_correction_letters(conn, NOW + timedelta(hours=2))
            letters = len(await self._outbox(conn))
            pending = await conn.fetchval(
                "SELECT count(*) FROM bonus_transactions WHERE meta->>'notify' = 'pending'")

        self.assertEqual(first, (10, 0))
        self.assertIsNone(second)
        self.assertEqual(letters, 10)
        self.assertEqual(pending, 2)


if __name__ == "__main__":
    unittest.main()

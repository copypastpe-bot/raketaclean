"""Ежедневное предупреждение о сгорании бонусов в 15:00 МСК.

Клиенту, у которого через 5 дней сгорят бонусы, — письмо «🔥 Бонусы сгорают»;
память о том, кому и про какую дату уже писали, — таблица `bonus_burn_warnings`
(ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 2).

Живая база, как в tests/test_bonus_correction_letters.py: DSN в TEST_DB_DSN,
без него тесты пропускаются. Таблицы клиентов, журнала и очереди — урезанные
копии боевых в своей схеме; `promo_callbacks` и `bonus_burn_warnings` создаются
ровно теми файлами миграций, что уйдут на прод. Текст письма проверяется по
строке очереди тем же `render_template`, что у работника рассылки.
"""

import json
import os
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import asyncpg

import bot
from crm.wahelp_dispatcher import is_promo_event
from notifications.outbox import render_template
from notifications.rules import load_notification_rules

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_burn_warnings_test"
MSK = ZoneInfo("Europe/Moscow")
ROOT = Path(__file__).resolve().parent.parent
RULES = load_notification_rules(ROOT / "docs" / "notification_rules.json")
MIGRATIONS = [ROOT / "app" / "migrations" / "0015_promo_callbacks.sql"] + sorted(
    (ROOT / "app" / "migrations").glob("*_bonus_burn_warnings.sql"))


def at(day: str, hour: int = 12, minute: int = 0) -> datetime:
    d, m, y = (int(part) for part in day.split("."))
    return datetime(y, m, d, hour, minute, tzinfo=MSK)


T = at("11.01.2027", 15)
JOB = "bonus_burn_warnings"


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BonusBurnWarningsJobTests(unittest.IsolatedAsyncioTestCase):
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
                    birthday date,
                    bonus_balance integer NOT NULL DEFAULT 0,
                    promo_opt_out boolean NOT NULL DEFAULT false,
                    notifications_enabled boolean NOT NULL DEFAULT true,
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
            for migration in MIGRATIONS:
                await conn.execute(migration.read_text(encoding="utf-8"))
            await bot.ensure_daily_job_schema(conn)
        rules = patch.object(bot, "notification_rules", RULES)
        rules.start()
        self.addCleanup(rules.stop)

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _client(self, conn, client_id, card=500, **flags) -> None:
        await conn.execute(
            """
            INSERT INTO clients (id, bonus_balance, promo_opt_out, notifications_enabled)
            VALUES ($1, $2, $3, $4)
            """,
            client_id, card, flags.get("promo_opt_out", False),
            flags.get("notifications_enabled", True))

    async def _accrual(self, conn, client_id, amount, expires) -> int:
        return await conn.fetchval(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at)
            VALUES ($1, $2, 'accrual', $3, $3, $4)
            RETURNING id
            """,
            client_id, amount, at("01.12.2026"), expires)

    async def _default_client(self, conn, client_id=1, card=500, **flags) -> None:
        """Начисление 200 до 16.01, карточка 500."""
        await self._client(conn, client_id, card, **flags)
        await self._accrual(conn, client_id, 200, at("16.01.2027"))

    async def _run(self, conn, now=T, enabled=True):
        return await bot._send_bonus_burn_warnings(conn, now, enabled=enabled)

    async def _outbox(self, conn):
        return await conn.fetch("SELECT * FROM notification_outbox ORDER BY id")

    async def _warnings(self, conn):
        return await conn.fetch("SELECT * FROM bonus_burn_warnings ORDER BY id")

    async def _last_run(self, conn):
        return await conn.fetchval(
            "SELECT last_run FROM daily_job_runs WHERE job_name = $1", JOB)

    def _text(self, record) -> str:
        return render_template(record["template"], json.loads(record["payload"]))

    async def test_first_run_sends_exact_text(self):
        event = RULES.get_event("bonus_burn_warning")
        self.assertEqual(event.recipient, "client")
        self.assertEqual(event.delay_minutes, 0)
        async with self.pool.acquire() as conn:
            await self._default_client(conn)

            result = await self._run(conn)
            outbox = await self._outbox(conn)
            warnings = await self._warnings(conn)
            last_run = await self._last_run(conn)

        self.assertEqual(result, (1, 0))
        self.assertEqual(len(outbox), 1)
        self.assertEqual(outbox[0]["event_key"], "bonus_burn_warning")
        self.assertEqual(outbox[0]["client_id"], 1)
        self.assertEqual(
            self._text(outbox[0]),
            "🔥 Бонусы сгорают\n16.01 сгорят 200 бонусов.\nНа счёте: 500.\n"
            "Ответьте 1 — перезвоним и запишем на уборку, химчистку или стирку ковров.")
        self.assertEqual(len(warnings), 1)
        row = warnings[0]
        self.assertEqual(
            (row["client_id"], row["burn_date"], row["amount"], row["balance"], row["outbox_id"]),
            (1, date(2027, 1, 16), 200, 500, outbox[0]["id"]))
        self.assertIsNone(row["responded_at"])
        self.assertEqual(last_run, T)

    async def test_first_run_skips_closer_burns(self):
        async with self.pool.acquire() as conn:
            await self._client(conn, 1)
            await self._accrual(conn, 1, 200, at("14.01.2027"))

            result = await self._run(conn)
            outbox = await self._outbox(conn)

        self.assertEqual(result, (0, 0))
        self.assertEqual(outbox, [])

    async def test_catch_up_after_downtime(self):
        # Бот лежал 09–10.01: последний запуск 08.01, сегодня догоняем 14–16.01.
        async with self.pool.acquire() as conn:
            await bot._mark_daily_job_run(conn, JOB, at("08.01.2027", 15))
            await self._client(conn, 1)
            await self._accrual(conn, 1, 200, at("14.01.2027"))

            result = await self._run(conn)
            outbox = await self._outbox(conn)
            warnings = await self._warnings(conn)

        self.assertEqual(result, (1, 0))
        self.assertEqual(len(outbox), 1)
        self.assertTrue(self._text(outbox[0]).startswith(
            "🔥 Бонусы сгорают\n14.01 сгорят 200 бонусов.\nНа счёте: 500.\n"))
        self.assertEqual([w["burn_date"] for w in warnings], [date(2027, 1, 14)])

    async def test_second_run_same_day_sends_nothing(self):
        # Бот перезапущен после 15:00: планировщик сразу зовёт задачу второй раз.
        async with self.pool.acquire() as conn:
            await self._default_client(conn)

            first = await self._run(conn)
            second = await self._run(conn, now=T + timedelta(hours=2))
            outbox = await self._outbox(conn)

        self.assertEqual(first, (1, 0))
        self.assertIsNone(second)
        self.assertEqual(len(outbox), 1)

    async def test_disabled_marks_run_and_sends_nothing(self):
        # Выключено — запуск отмечен, писем нет. Включили на следующий день —
        # письмо только про «ровно через 5 дней» (17.01), 15.01 не догоняем.
        async with self.pool.acquire() as conn:
            await self._client(conn, 1)
            await self._accrual(conn, 1, 100, at("15.01.2027"))
            await self._accrual(conn, 1, 300, at("17.01.2027"))

            disabled = await self._run(conn, enabled=False)
            outbox_disabled = await self._outbox(conn)
            last_run = await self._last_run(conn)
            enabled = await self._run(conn, now=T + timedelta(days=1))
            outbox = await self._outbox(conn)

        self.assertEqual(disabled, (0, 0))
        self.assertEqual(outbox_disabled, [])
        self.assertEqual(last_run, T)
        self.assertEqual(enabled, (1, 0))
        self.assertEqual(len(outbox), 1)
        self.assertTrue(self._text(outbox[0]).startswith(
            "🔥 Бонусы сгорают\n17.01 сгорят 300 бонусов.\nНа счёте: 500.\n"))

    async def test_opted_out_and_disabled_notifications_skipped(self):
        async with self.pool.acquire() as conn:
            await self._default_client(conn, 1, promo_opt_out=True)
            await self._default_client(conn, 2, notifications_enabled=False)

            result = await self._run(conn)
            outbox = await self._outbox(conn)
            warnings = await self._warnings(conn)

        self.assertEqual(result, (0, 0))
        self.assertEqual(outbox, [])
        self.assertEqual(warnings, [])

    async def test_already_warned_date_not_repeated(self):
        async with self.pool.acquire() as conn:
            await self._default_client(conn)
            await conn.execute(
                """
                INSERT INTO bonus_burn_warnings (client_id, burn_date, amount, balance)
                VALUES (1, $1, 200, 500)
                """,
                date(2027, 1, 16))

            result = await self._run(conn)
            outbox = await self._outbox(conn)
            warnings = await self._warnings(conn)

        self.assertEqual(result, (0, 0))
        self.assertEqual(outbox, [])
        self.assertEqual(len(warnings), 1)

    async def test_zero_card_no_letter(self):
        async with self.pool.acquire() as conn:
            await self._default_client(conn, card=0)

            result = await self._run(conn)
            outbox = await self._outbox(conn)
            warnings = await self._warnings(conn)

        self.assertEqual(result, (0, 1))
        self.assertEqual(outbox, [])
        self.assertEqual(warnings, [])

    def test_event_not_promo_prefixed(self):
        # Не промо — письмо идёт и через MAX, даже когда промо туда выключены.
        self.assertEqual(bot.BONUS_BURN_WARNING_EVENT, "bonus_burn_warning")
        self.assertIs(is_promo_event("bonus_burn_warning"), False)


if __name__ == "__main__":
    unittest.main()

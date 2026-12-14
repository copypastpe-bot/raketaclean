"""Рабочий бот применяет итоги автообзвона лидов (bot.py `run_leadcall_apply`, loyalty/leadcall.py).

Админ-бот звонит лидам и пишет итог звонка в `adminbot.leadcall_calls`; в схему
`public` ему писать нельзя. Рабочий бот раз в минуту читает итоги и пишет то, что
админ-боту нельзя: нажал «1» — карточка клиента (новая — со статусом `lead`)
и бонусы `lead_autocall` — число и срок из кампании порции; нажал «2» — «стоп» лиду
из таблицы `leads`, карточку не метим (Р-20 (1), (4)). Сделанное — строка `leadcall_applied`
в той же транзакции: повтор прохода ничего не удваивает
(ТЗ `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 4; бонусы и срок из кампании —
ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`, задача 6).

Живая база, как в tests/test_bonus_manual.py: DSN в TEST_DB_DSN, без него тесты
пропускаются. Таблицы рабочего бота — урезанные копии боевых в своей схеме,
`leadcall_applied` — файлом миграции; таблицы админ-бота заменены таблицами с теми же
колонками в своей схеме (`bot.LEADCALL_CALLS_SOURCE`, `bot.LEADCALL_DAYS_SOURCE`,
`bot.LEADCALL_CAMPAIGNS_SOURCE` подменяются). Телефоны выдуманные.
"""

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import asyncpg

import bot
import loyalty.leadcall as leadcall
from loyalty.leadcall import apply_leadcall_bonus

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "app" / "migrations"
MIGRATION = "0021_leadcall_applied.sql"
SCHEMA = "leadcall_apply_test"
NOW = datetime(2026, 12, 15, 9, 30, tzinfo=timezone.utc)
LABEL = "Автообзвон — 1 — лиды"
MSK = timezone(timedelta(hours=3))
# Декабрьское предложение — кампания порции в большинстве тестов.
BONUS = 1000
EXPIRES_AT = datetime(2027, 1, 15, 23, 59, 59, tzinfo=MSK)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class LeadcallApplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.execute(f"CREATE SCHEMA {SCHEMA}")
        await admin.close()
        self.pool = await asyncpg.create_pool(
            dsn=TEST_DB_DSN, min_size=1, max_size=2,
            server_settings={"search_path": SCHEMA})
        async with self.pool.acquire() as conn:
            # Только то, что читает и пишет проход, — не копия прода.
            await conn.execute("""
                CREATE TABLE clients (
                    id bigserial PRIMARY KEY,
                    full_name text,
                    phone text UNIQUE,
                    phone_digits text GENERATED ALWAYS AS
                        (regexp_replace(phone, '[^0-9]', '', 'g')) STORED,
                    bonus_balance integer NOT NULL DEFAULT 0,
                    status text NOT NULL CHECK (status IN ('lead', 'client')),
                    promo_opt_out boolean NOT NULL DEFAULT false,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    last_updated timestamptz
                );
                CREATE TABLE leads (
                    id bigserial PRIMARY KEY,
                    phone text,
                    promo_stop boolean NOT NULL DEFAULT false,
                    promo_stop_at timestamptz,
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
                -- Те же колонки, что у adminbot.leadcall_campaigns / leadcall_days /
                -- leadcall_calls (raketa-admin-bot/migrations/023_leadcall.sql,
                -- 024_leadcall_campaigns.sql), только нужные проходу.
                CREATE TABLE leadcall_campaigns (
                    id bigserial PRIMARY KEY,
                    name text NOT NULL UNIQUE,
                    bonus int NOT NULL,
                    bonus_expires_at timestamptz NOT NULL
                );
                CREATE TABLE leadcall_days (
                    id bigserial PRIMARY KEY,
                    label text NOT NULL DEFAULT '',
                    campaign_id bigint NOT NULL REFERENCES leadcall_campaigns (id)
                );
                CREATE TABLE leadcall_calls (
                    id bigserial PRIMARY KEY,
                    day_id bigint NOT NULL REFERENCES leadcall_days (id),
                    phone10 text NOT NULL,
                    source text,
                    lead_id bigint,
                    client_id bigint,
                    lead_name text,
                    status text NOT NULL DEFAULT 'done',
                    outcome text
                );
            """)
            await conn.execute((MIGRATIONS_DIR / MIGRATION).read_text(encoding="utf-8"))
            # Метку у новых порций не пишут — название берётся из кампании.
            self.day_id = await self._day(conn, LABEL, BONUS, EXPIRES_AT)
        self.patches = [
            mock.patch.object(bot, "pool", self.pool),
            mock.patch.object(bot, "LEADCALL_APPLY_ENABLED", True),
            mock.patch.object(bot, "LEADCALL_CALLS_SOURCE", f"{SCHEMA}.leadcall_calls"),
            mock.patch.object(bot, "LEADCALL_DAYS_SOURCE", f"{SCHEMA}.leadcall_days"),
            mock.patch.object(bot, "LEADCALL_CAMPAIGNS_SOURCE", f"{SCHEMA}.leadcall_campaigns"),
        ]
        for patch in self.patches:
            patch.start()

    async def asyncTearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _day(self, conn, name, bonus, expires_at) -> int:
        """Кампания с предложением и порция в ней; возвращает порцию."""
        campaign_id = await conn.fetchval(
            """
            INSERT INTO leadcall_campaigns (name, bonus, bonus_expires_at)
            VALUES ($1, $2, $3) RETURNING id
            """,
            name, bonus, expires_at)
        return await conn.fetchval(
            "INSERT INTO leadcall_days (campaign_id) VALUES ($1) RETURNING id", campaign_id)

    async def _call(self, conn, phone10, outcome, *, source="leads", lead_id=None,
                    client_id=None, lead_name=None, day_id=None) -> int:
        return await conn.fetchval(
            """
            INSERT INTO leadcall_calls
                (day_id, phone10, source, lead_id, client_id, lead_name, outcome)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            RETURNING id
            """,
            day_id or self.day_id, phone10, source, lead_id, client_id, lead_name, outcome)

    async def _card(self, conn, phone10):
        return await conn.fetchrow(
            "SELECT * FROM clients WHERE right(phone_digits, 10) = $1", phone10)

    async def _bonus_rows(self, conn, client_id):
        return await conn.fetch(
            "SELECT * FROM bonus_transactions WHERE client_id = $1 AND reason = 'lead_autocall' "
            "ORDER BY id", client_id)

    async def _journal_sum(self, conn, client_id) -> int:
        return await conn.fetchval(
            "SELECT COALESCE(SUM(delta), 0) FROM bonus_transactions WHERE client_id = $1",
            client_id)

    async def _applied(self, conn):
        return await conn.fetch("SELECT * FROM leadcall_applied ORDER BY call_id")

    async def test_new_card_status_lead_with_bonus(self):
        async with self.pool.acquire() as conn:
            call_id = await self._call(conn, "9990000001", "pressed_1", lead_name="Анна")
            await self._call(conn, "9990000011", "answered", lead_name="Борис")

        with mock.patch.object(bot, "LEADCALL_APPLY_ENABLED", False):
            await bot.run_leadcall_apply(now=NOW)
        async with self.pool.acquire() as conn:
            self.assertEqual(await conn.fetchval("SELECT count(*) FROM clients"), 0)
            self.assertEqual(await self._applied(conn), [])

        await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            card = await self._card(conn, "9990000001")
            bonus = await self._bonus_rows(conn, card["id"])
            journal = await self._journal_sum(conn, card["id"])
            applied = await self._applied(conn)
            cards = await conn.fetchval("SELECT count(*) FROM clients")

        self.assertEqual(card["phone"], "+79990000001")
        self.assertEqual(card["status"], "lead")
        self.assertEqual(card["full_name"], "Анна")
        self.assertEqual(card["bonus_balance"], 1000)
        self.assertEqual(journal, 1000)
        self.assertEqual(cards, 1)
        self.assertEqual(len(bonus), 1)
        self.assertEqual(bonus[0]["delta"], 1000)
        self.assertEqual(bonus[0]["happened_at"], NOW)
        self.assertEqual(bonus[0]["expires_at"], EXPIRES_AT)
        self.assertEqual(
            json.loads(bonus[0]["meta"]),
            {"source": "leadcall", "call_id": call_id, "label": LABEL})
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["call_id"], call_id)
        self.assertEqual(applied[0]["action"], "bonus")
        self.assertEqual(applied[0]["client_id"], card["id"])

    async def test_existing_client_card_keeps_status(self):
        async with self.pool.acquire() as conn:
            client_id = await conn.fetchval(
                """
                INSERT INTO clients (full_name, phone, bonus_balance, status)
                VALUES ('Вера', '+79990000002', 500, 'client') RETURNING id
                """)
            await conn.execute(
                """
                INSERT INTO bonus_transactions
                    (client_id, delta, reason, created_at, happened_at, expires_at)
                VALUES ($1, 500, 'accrual', $2, $2, $3)
                """,
                client_id, NOW - timedelta(days=30), NOW + timedelta(days=335))
            await self._call(conn, "9990000002", "pressed_1", source="both",
                             lead_id=None, client_id=client_id, lead_name="Вера лид")

        await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            card = await self._card(conn, "9990000002")
            journal = await self._journal_sum(conn, client_id)
            cards = await conn.fetchval("SELECT count(*) FROM clients")
            applied = await self._applied(conn)

        self.assertEqual(cards, 1)
        self.assertEqual(card["id"], client_id)
        self.assertEqual(card["status"], "client")
        self.assertEqual(card["full_name"], "Вера")
        self.assertEqual(card["bonus_balance"], 1500)
        self.assertEqual(journal, 1500)
        self.assertEqual(applied[0]["client_id"], client_id)

    async def test_name_with_digits_not_used(self):
        async with self.pool.acquire() as conn:
            await self._call(conn, "9990000003", "pressed_1", lead_name="+7 999 000-00-03")
            await self._call(conn, "9990000004", "pressed_1", lead_name="Глеб 8999000")

        await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            phone_name = await self._card(conn, "9990000003")
            short_digits = await self._card(conn, "9990000004")

        self.assertIsNone(phone_name["full_name"])
        self.assertEqual(phone_name["bonus_balance"], 1000)
        self.assertIsNone(short_digits["full_name"])

    async def test_bonus_applied_once(self):
        async with self.pool.acquire() as conn:
            first = await self._call(conn, "9990000005", "pressed_1", lead_name="Дина")
            second = await self._call(conn, "9990000006", "pressed_1", lead_name="Егор")

        real_settle = leadcall.settle_client
        calls = {"n": 0}

        async def settle_fails_once(conn, client_id, now):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("сбой посреди начисления")
            return await real_settle(conn, client_id, now)

        # Первая строка падает посреди начисления (до отметки), вторая проходит.
        with mock.patch.object(leadcall, "settle_client", settle_fails_once):
            await bot.run_leadcall_apply(now=NOW)
        async with self.pool.acquire() as conn:
            applied = await self._applied(conn)
            self.assertEqual([row["call_id"] for row in applied], [second])
            self.assertIsNone(await self._card(conn, "9990000005"))
            self.assertEqual(await conn.fetchval("SELECT count(*) FROM bonus_transactions"), 1)

        # Следующий проход доделывает первую, третий ничего не удваивает.
        await bot.run_leadcall_apply(now=NOW)
        await bot.run_leadcall_apply(now=NOW + timedelta(minutes=1))
        async with self.pool.acquire() as conn:
            card = await self._card(conn, "9990000005")
            # Прямой повтор по тому же звонку — та же карточка, без второго бонуса.
            again = await apply_leadcall_bonus(
                conn, call_id=first, phone10="9990000005", name="Дина", label=LABEL,
                bonus=BONUS, expires_at=EXPIRES_AT, now=NOW + timedelta(minutes=2))
            applied = await self._applied(conn)
            first_card = await self._card(conn, "9990000005")
            second_card = await self._card(conn, "9990000006")
            first_bonus = await self._bonus_rows(conn, first_card["id"])
            second_bonus = await self._bonus_rows(conn, second_card["id"])

        self.assertEqual(again, card["id"])
        self.assertEqual([row["call_id"] for row in applied], [first, second])
        self.assertEqual(len(first_bonus), 1)
        self.assertEqual(len(second_bonus), 1)
        self.assertEqual(first_card["bonus_balance"], 1000)
        self.assertEqual(second_card["bonus_balance"], 1000)

    async def test_bonus_from_campaign(self):
        january = datetime(2027, 2, 1, 23, 59, 59, tzinfo=MSK)
        async with self.pool.acquire() as conn:
            day_id = await self._day(conn, "Автообзвон — 3 — январь", 700, january)
            call_id = await self._call(conn, "9990000009", "pressed_1", lead_name="Зоя",
                                       day_id=day_id)
            # Звонок декабрьской кампании в том же проходе — со своими бонусами.
            await self._call(conn, "9990000010", "pressed_1", lead_name="Ира")

        with self.assertLogs("bot", level="INFO") as logs:
            await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            card = await self._card(conn, "9990000009")
            bonus = await self._bonus_rows(conn, card["id"])
            journal = await self._journal_sum(conn, card["id"])
            december = await self._card(conn, "9990000010")
            december_bonus = await self._bonus_rows(conn, december["id"])

        self.assertEqual(len(bonus), 1)
        self.assertEqual(bonus[0]["delta"], 700)
        self.assertEqual(bonus[0]["expires_at"], january)
        self.assertEqual(
            json.loads(bonus[0]["meta"]),
            {"source": "leadcall", "call_id": call_id, "label": "Автообзвон — 3 — январь"})
        self.assertEqual(card["bonus_balance"], 700)
        self.assertEqual(journal, 700)
        self.assertEqual(december["bonus_balance"], 1000)
        self.assertEqual(december_bonus[0]["expires_at"], EXPIRES_AT)
        self.assertEqual(json.loads(december_bonus[0]["meta"])["label"], LABEL)
        lines = [line for line in logs.output if f"звонок №{call_id} " in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("+700 бонусов", lines[0])

    async def test_pressed_2_sets_leads_promo_stop(self):
        async with self.pool.acquire() as conn:
            lead_id = await conn.fetchval(
                "INSERT INTO leads (phone) VALUES ('+79990000007') RETURNING id")
            call_id = await self._call(conn, "9990000007", "pressed_2", lead_id=lead_id)

        await bot.run_leadcall_apply(now=NOW)
        await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            lead = await conn.fetchrow("SELECT * FROM leads WHERE id = $1", lead_id)
            applied = await self._applied(conn)
            cards = await conn.fetchval("SELECT count(*) FROM clients")
            bonus = await conn.fetchval("SELECT count(*) FROM bonus_transactions")

        self.assertTrue(lead["promo_stop"])
        self.assertIsNotNone(lead["promo_stop_at"])
        self.assertIsNotNone(lead["last_updated"])
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["call_id"], call_id)
        self.assertEqual(applied[0]["action"], "stop")
        self.assertEqual(cards, 0)
        self.assertEqual(bonus, 0)

    async def test_pressed_2_card_only_skip(self):
        async with self.pool.acquire() as conn:
            client_id = await conn.fetchval(
                """
                INSERT INTO clients (full_name, phone, status)
                VALUES ('Жанна', '+79990000008', 'lead') RETURNING id
                """)
            call_id = await self._call(conn, "9990000008", "pressed_2", source="card",
                                       client_id=client_id)

        await bot.run_leadcall_apply(now=NOW)

        async with self.pool.acquire() as conn:
            card = await conn.fetchrow("SELECT * FROM clients WHERE id = $1", client_id)
            applied = await self._applied(conn)

        self.assertFalse(card["promo_opt_out"])
        self.assertEqual(card["status"], "lead")
        self.assertIsNone(card["last_updated"])
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["call_id"], call_id)
        self.assertEqual(applied[0]["action"], "skip")
        self.assertEqual(applied[0]["note"], "стоп — в списке обзвона")
        self.assertIsNone(applied[0]["client_id"])


class MaskPhonesInTextTest(unittest.TestCase):
    def test_masks_phones_keeps_dates_and_ids(self):
        text = ("DETAIL: +7 999 000-00-01 и 79990000001; "
                "2026-12-12 15:00:00, лид 1407397")
        out = bot.mask_phones_in_text(text)
        self.assertEqual(out.count("…0001"), 2)
        self.assertNotIn("9990000001", out)
        self.assertNotIn("999 000", out)
        self.assertIn("2026-12-12 15:00:00", out)
        self.assertIn("1407397", out)


if __name__ == "__main__":
    unittest.main()

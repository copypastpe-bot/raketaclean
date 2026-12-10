"""Разовое исправление прошлого (`scripts/bonus_correction.py`).

Робот сжигал потраченное и оставлял висящие сгорания: журнал разошёлся
с расчётом «как должно быть». Скрипт дописывает строки исправления и ставит
карточку = сумме журнала = расчёту; без `--apply` только показывает
(ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 4).

Живая база, как в tests/test_bonus_settle.py: DSN в TEST_DB_DSN, без него
тесты пропускаются. Имена и телефоны выдуманные.
"""

import csv
import io
import json
import os
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import asyncpg

from loyalty.ledger import compute_state
from loyalty.store import load_ledger, settle_client
from scripts import bonus_correction as bc

TEST_DB_DSN = os.environ.get("TEST_DB_DSN")
SCHEMA = "bonus_correction_test"
MSK = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 12, 10, 12, tzinfo=MSK)

RETURN, TAKE, RESET, SAME = 701, 702, 703, 704

HEADER = [
    "client_id", "имя", "телефон", "группа", "было", "станет", "разница",
    "ближайшее_сгорание_сумма", "ближайшее_сгорание_дата",
]


def at(day: str) -> datetime:
    d, m, y = (int(part) for part in day.split("."))
    return datetime(y, m, d, 12, tzinfo=MSK)


@unittest.skipUnless(TEST_DB_DSN, "TEST_DB_DSN не задан — нужен настоящий Postgres")
class BonusCorrectionTests(unittest.IsolatedAsyncioTestCase):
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
            """)
            # Возврат: робот сжёг 500 целиком, хотя 400 из них клиент потратил.
            await self._client(conn, RETURN, "Тест Возврат", "+79990000001", 300)
            await self._tx(conn, RETURN, 500, "accrual", at("01.10.2025"), at("01.10.2026"))
            await self._tx(conn, RETURN, -400, "spend", at("01.11.2025"))
            await self._tx(conn, RETURN, 700, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, RETURN, -500, "expire", at("01.10.2026"))
            # Лишнее: остаток 500 сгорел 01.10.2026, а робот его не списал.
            await self._client(conn, TAKE, "Тест Лишнее", "+79990000002", 700)
            await self._tx(conn, TAKE, 600, "accrual", at("01.10.2025"), at("01.10.2026"))
            await self._tx(conn, TAKE, 200, "accrual", at("01.08.2026"), at("01.08.2027"))
            await self._tx(conn, TAKE, -100, "spend", at("01.12.2025"))
            # Сброс: трата без покрытия начислениями, карточка не равна журналу.
            await self._client(conn, RESET, "Тест Сброс", "+79990000003", 250)
            await self._tx(conn, RESET, 100, "accrual", at("01.02.2026"), at("01.02.2027"))
            await self._tx(conn, RESET, -300, "spend", at("01.03.2026"))
            # Нечего менять: журнал = расчёт = карточка.
            await self._client(conn, SAME, "Тест Ровно", "+79990000004", 200)
            await self._tx(conn, SAME, 300, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, SAME, -100, "spend", at("01.07.2026"))

    async def asyncTearDown(self):
        await self.pool.close()
        admin = await asyncpg.connect(dsn=TEST_DB_DSN)
        await admin.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        await admin.close()

    async def _client(self, conn, client_id, name, phone, balance):
        await conn.execute(
            "INSERT INTO clients (id, full_name, phone, bonus_balance) VALUES ($1, $2, $3, $4)",
            client_id, name, phone, balance)

    async def _tx(self, conn, client_id, delta, reason, happened, expires=None):
        await conn.execute(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at)
            VALUES ($1, $2, $3, $4, $4, $5)
            """,
            client_id, delta, reason, happened, expires)

    async def _run(self, *, apply: bool) -> tuple[str, str]:
        out, err = io.StringIO(), io.StringIO()
        async with self.pool.acquire() as conn:
            await bc.run(conn, apply=apply, now=NOW, out=out, err=err)
        return out.getvalue(), err.getvalue()

    async def _snapshot(self):
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM bonus_transactions ORDER BY id")
            cards = await conn.fetch("SELECT id, bonus_balance FROM clients ORDER BY id")
        return [dict(r) for r in rows], [dict(r) for r in cards]

    async def test_rehearsal_writes_nothing(self):
        before = await self._snapshot()

        out, err = await self._run(apply=False)

        self.assertEqual(await self._snapshot(), before)
        data = list(csv.reader(io.StringIO(out)))[1:]
        self.assertEqual(sorted(int(row[0]) for row in data), [RETURN, TAKE, RESET])
        self.assertIn("return", err)

    async def test_apply_groups_and_cards(self):
        await self._run(apply=True)

        async with self.pool.acquire() as conn:
            cards = {r["id"]: r["bonus_balance"]
                     for r in await conn.fetch("SELECT id, bonus_balance FROM clients")}
            fixes = await conn.fetch(
                "SELECT client_id, delta, reason, happened_at, expires_at, meta "
                "FROM bonus_transactions WHERE reason IN ('correction', 'reset') ORDER BY client_id")
            sums, balances, settled = {}, {}, {}
            for client_id in (RETURN, TAKE, RESET, SAME):
                rows = await load_ledger(conn, client_id)
                sums[client_id] = sum(row.delta for row in rows)
                balances[client_id] = compute_state(rows, NOW).balance
                settled[client_id] = await settle_client(conn, client_id, NOW)

        expected = {RETURN: 700, TAKE: 200, RESET: 250, SAME: 200}
        self.assertEqual(cards, expected)
        self.assertEqual(sums, expected)
        self.assertEqual(balances, expected)
        # Ежедневное сгорание в тот же момент ничего не находит.
        self.assertEqual(settled, {RETURN: 0, TAKE: 0, RESET: 0, SAME: 0})

        by_client = {r["client_id"]: r for r in fixes}
        self.assertEqual(sorted(by_client), [RETURN, TAKE, RESET])
        metas = {cid: json.loads(r["meta"]) for cid, r in by_client.items()}
        runs = {meta.pop("run") for meta in metas.values()}
        self.assertEqual(len(runs), 1)

        ret = by_client[RETURN]
        self.assertEqual((ret["reason"], ret["delta"], ret["expires_at"]), ("correction", 400, None))
        self.assertEqual(metas[RETURN], {"kind": "return", "notify": "pending"})

        take = by_client[TAKE]
        self.assertEqual((take["reason"], take["delta"], take["expires_at"]), ("correction", -500, None))
        self.assertEqual(metas[TAKE], {"kind": "take"})

        reset = by_client[RESET]
        self.assertEqual((reset["reason"], reset["delta"]), ("reset", 450))
        self.assertEqual(reset["expires_at"], NOW + timedelta(days=365))
        self.assertEqual(metas[RESET], {"balance": 250})
        for row in fixes:
            self.assertEqual(row["happened_at"], NOW)

    async def test_apply_refuses_second_run(self):
        await self._run(apply=True)
        after_first = await self._snapshot()

        with self.assertRaises(bc.AlreadyApplied):
            await self._run(apply=True)

        self.assertEqual(await self._snapshot(), after_first)

    async def test_csv_columns(self):
        out, err = await self._run(apply=False)

        table = list(csv.reader(io.StringIO(out)))
        self.assertEqual(table[0], HEADER)
        rows = {int(row[0]): row for row in table[1:]}
        self.assertEqual(rows[RETURN], [
            str(RETURN), "Тест Возврат", "+79990000001", "return",
            "300", "700", "400", "700", "01.06.2027"])
        self.assertEqual(rows[TAKE], [
            str(TAKE), "Тест Лишнее", "+79990000002", "take",
            "700", "200", "-500", "200", "01.08.2027"])
        self.assertEqual(rows[RESET], [
            str(RESET), "Тест Сброс", "+79990000003", "reset",
            "250", "250", "0", "250", "10.12.2027"])
        self.assertNotIn(SAME, rows)
        # Имена и телефоны — только в CSV, итог в stderr без них.
        for secret in ("+7999", "Тест"):
            self.assertNotIn(secret, err)

    async def _apply_one(self, client_id):
        """`--apply` и итог одного клиента: строки исправления, карточка, сумма журнала."""
        await self._run(apply=True)
        async with self.pool.acquire() as conn:
            fixes = await conn.fetch(
                "SELECT reason, delta, meta FROM bonus_transactions "
                "WHERE client_id = $1 AND reason IN ('correction', 'reset')", client_id)
            card = await conn.fetchval("SELECT bonus_balance FROM clients WHERE id = $1", client_id)
            journal = await conn.fetchval(
                "SELECT COALESCE(sum(delta), 0) FROM bonus_transactions WHERE client_id = $1",
                client_id)
        return fixes, card, journal

    async def test_card_differs_from_journal_goes_to_reset(self):
        # Без недостачи, расчёт 700 больше журнала 300 (как у «возврата»),
        # но карточка 350 не равна журналу: сброс, карточка остаётся своей цифрой.
        client_id = 705
        async with self.pool.acquire() as conn:
            await self._client(conn, client_id, "Тест Разошлось", "+79990000005", 350)
            await self._tx(conn, client_id, 500, "accrual", at("01.10.2025"), at("01.10.2026"))
            await self._tx(conn, client_id, -400, "spend", at("01.11.2025"))
            await self._tx(conn, client_id, 700, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, client_id, -500, "expire", at("01.10.2026"))

        fixes, card, journal = await self._apply_one(client_id)

        self.assertEqual([(r["reason"], r["delta"]) for r in fixes], [("reset", 50)])
        self.assertEqual(json.loads(fixes[0]["meta"])["balance"], 350)
        self.assertEqual((card, journal), (350, 350))

    async def test_negative_card_becomes_zero(self):
        # Трата без покрытия увела карточку и журнал в минус: сброс в ноль.
        client_id = 706
        async with self.pool.acquire() as conn:
            await self._client(conn, client_id, "Тест Минус", "+79990000006", -45)
            await self._tx(conn, client_id, 100, "accrual", at("01.06.2026"), at("01.06.2027"))
            await self._tx(conn, client_id, -145, "spend", at("01.07.2026"))

        fixes, card, journal = await self._apply_one(client_id)

        self.assertEqual([(r["reason"], r["delta"]) for r in fixes], [("reset", 45)])
        self.assertEqual(json.loads(fixes[0]["meta"])["balance"], 0)
        self.assertEqual((card, journal), (0, 0))

    async def test_card_without_journal_goes_to_reset(self):
        # Ни одной строки журнала, карточка 120: клиент в расчёте и уходит в сброс.
        client_id = 707
        async with self.pool.acquire() as conn:
            await self._client(conn, client_id, "Тест Без журнала", "+79990000007", 120)

        fixes, card, journal = await self._apply_one(client_id)

        self.assertEqual([(r["reason"], r["delta"]) for r in fixes], [("reset", 120)])
        self.assertEqual(json.loads(fixes[0]["meta"])["balance"], 120)
        self.assertEqual((card, journal), (120, 120))


if __name__ == "__main__":
    unittest.main()

"""Журнал бонусов из базы и запись честного сгорания.

Чтение строк `bonus_transactions` в `LedgerRow` и одна запись сгорания на клиента:
сгорает разница между суммой журнала и остатком по расчёту `compute_state`.
Строки робота `expire` расчёт не видит, поэтому повторный запуск ничего не сжигает.
"""
from __future__ import annotations

import json
from datetime import datetime

from loyalty.ledger import LedgerRow, compute_state

# Уборки пишут номер заказа не в столбец `order_id`, а в `meta` (cleaning/handlers.py,
# cleaning/admin_ops.py). Номера уборок и обычных заказов идут из разных таблиц
# и могут совпасть, поэтому номер уборки берём со знаком минус.
CLEANING_SOURCES = frozenset({"cleaning", "cleaning_cancel"})

_SELECT = """
    SELECT id,
           client_id,
           delta,
           COALESCE(reason, '') AS reason,
           COALESCE(happened_at, created_at) AS happened_at,
           expires_at,
           order_id,
           meta
    FROM bonus_transactions
"""

def _meta(value) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        return json.loads(value)
    return dict(value)

def _order_id(record, meta: dict) -> int | None:
    if record["order_id"] is not None:
        return int(record["order_id"])
    if meta.get("source") in CLEANING_SOURCES and meta.get("order_id") is not None:
        return -int(meta["order_id"])
    return None

def _row(record) -> LedgerRow:
    meta = _meta(record["meta"])
    return LedgerRow(
        id=record["id"],
        delta=record["delta"],
        reason=record["reason"],
        happened_at=record["happened_at"],
        expires_at=record["expires_at"],
        order_id=_order_id(record, meta),
        meta=meta,
    )

async def load_ledger(conn, client_id: int) -> list[LedgerRow]:
    records = await conn.fetch(_SELECT + " WHERE client_id = $1", client_id)
    return [_row(record) for record in records]

async def load_all_ledgers(conn) -> dict[int, list[LedgerRow]]:
    records = await conn.fetch(_SELECT + " WHERE client_id IS NOT NULL")
    ledgers: dict[int, list[LedgerRow]] = {}
    for record in records:
        ledgers.setdefault(record["client_id"], []).append(_row(record))
    return ledgers

async def settle_client(
    conn,
    client_id: int,
    now: datetime,
    rows: list[LedgerRow] | None = None,
) -> int:
    """Сжигает то, что по журналу сгорело на `now`, но ещё не списано. Возвращает сожжённое."""
    async with conn.transaction():
        if rows is None:
            rows = await load_ledger(conn, client_id)
        state = compute_state(rows, now)
        amount = sum(row.delta for row in rows) - state.balance
        if amount <= 0:
            return 0
        await conn.execute(
            """
            INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at, meta)
            VALUES ($1, $2, 'expire', $3, $3,
                    jsonb_build_object('rule', 'ledger', 'sources', $4::bigint[]))
            """,
            client_id,
            -amount,
            now,
            [source_id for source_id, _ in state.burned],
        )
        await conn.execute(
            """
            UPDATE clients
            SET bonus_balance = GREATEST(COALESCE(bonus_balance, 0) - $1, 0),
                last_updated = NOW()
            WHERE id = $2
            """,
            amount,
            client_id,
        )
    return amount

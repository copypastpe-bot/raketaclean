"""Журнал бонусов из базы и запись честного сгорания.

Чтение строк `bonus_transactions` в `LedgerRow` и одна запись сгорания на клиента:
сгорает разница между суммой журнала и остатком по расчёту `compute_state`.
Строки робота `expire` расчёт не видит, поэтому повторный запуск ничего не сжигает.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from loyalty.ledger import LedgerRow, compute_state

# Добавленные вручную бонусы живут год (бриф `docs/plans/2026-12-10-бонусы-сгорание-brief.md`).
MANUAL_LOT_TTL = timedelta(days=365)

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

class LedgerLoadError(ValueError):
    """Строку журнала нельзя разобрать. В тексте — номер строки и клиента, без телефона.

    Ежедневные задачи пропускают такого клиента и пишут о нём в журнал работы
    (Р-12 п. 6); разовый `scripts/bonus_correction.py` на ней падает.
    """

    def __init__(self, row_id: int, client_id: int | None, reason: str):
        super().__init__(f"строка журнала бонусов {row_id} (клиент {client_id}) не читается: {reason}")
        self.row_id = row_id
        self.client_id = client_id


def _meta(value) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError("пометка не объект")
    return dict(value)

def _order_id(record, meta: dict) -> int | None:
    if record["order_id"] is not None:
        return int(record["order_id"])
    if meta.get("source") in CLEANING_SOURCES and meta.get("order_id") is not None:
        return -int(meta["order_id"])
    return None

def _row(record) -> LedgerRow:
    try:
        meta = _meta(record["meta"])
    except ValueError as exc:
        raise LedgerLoadError(record["id"], record["client_id"], "пометка не объект") from exc
    try:
        order_id = _order_id(record, meta)
    except (TypeError, ValueError) as exc:
        raise LedgerLoadError(record["id"], record["client_id"], "номер уборки не число") from exc
    return LedgerRow(
        id=record["id"],
        delta=record["delta"],
        reason=record["reason"],
        happened_at=record["happened_at"],
        expires_at=record["expires_at"],
        order_id=order_id,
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

async def settle_client(conn, client_id: int, now: datetime) -> int:
    """Сжигает то, что по журналу сгорело на `now`, но ещё не списано. Возвращает сожжённое.

    Сначала берём строку клиента, потом читаем журнал: ежедневный обход, ручная
    правка и письмо сжигают по очереди, и каждый видит сожжённое предыдущим.
    """
    async with conn.transaction():
        await conn.execute("SELECT id FROM clients WHERE id = $1 FOR UPDATE", client_id)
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

async def apply_manual_bonus(
    conn,
    client_id: int,
    *,
    new_balance: int | None = None,
    add: int | None = None,
    actor_id: int,
    source: str,
    now: datetime,
) -> int:
    """Ручная правка: «поставить» (`new_balance`) или «добавить/убавить» (`add`, со знаком).

    Ровно одно из двух. Под блокировкой клиента сначала дожигаем истёкшее на `now`
    (Р-12 п. 1), потом читаем карточку: поставленная цифра не уплывёт в 12:00,
    а прибавка ляжет на живой остаток. Разница с карточкой — строка журнала:
    прибавка живёт год, убавка без срока (для расчёта это трата). Ниже нуля — 0.
    Клиента нет — ничего не пишем, возвращаем 0.
    """
    if (new_balance is None) == (add is None):
        raise ValueError("apply_manual_bonus: нужно ровно одно из new_balance и add")
    async with conn.transaction():
        await settle_client(conn, client_id, now)
        record = await conn.fetchrow(
            "SELECT COALESCE(bonus_balance, 0) AS balance FROM clients WHERE id = $1 FOR UPDATE",
            client_id,
        )
        if record is None:
            return 0
        card = int(record["balance"])
        new_balance = max(int(new_balance if new_balance is not None else card + add), 0)
        delta = new_balance - card
        if delta == 0:
            return new_balance
        await conn.execute(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at, meta)
            VALUES ($1, $2, 'manual_adjustment', $3, $3, $4,
                    jsonb_build_object('source', $5::text, 'by', $6::bigint))
            """,
            client_id,
            delta,
            now,
            now + MANUAL_LOT_TTL if delta > 0 else None,
            source,
            actor_id,
        )
        await conn.execute(
            "UPDATE clients SET bonus_balance = $1, last_updated = NOW() WHERE id = $2",
            new_balance,
            client_id,
        )
    return new_balance

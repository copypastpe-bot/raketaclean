"""Остатки бонусов по журналу движений (`bonus_transactions`), без базы.

Каждое начисление — отдельная пачка со своим сроком. Трата съедает пачки,
начиная с той, что сгорает раньше; пачки без срока — последними. Сгорает только
несъеденный остаток пачки в момент её срока. Подарок ко дню рождения не копится:
новый подарок сжигает остаток прежних.

Строки робота `expire` и строки исправления `correction` в расчёт не идут.
Строка `reset` заменяет всю прежнюю историю одним начислением на `meta['balance']`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

MOSCOW_TZ = ZoneInfo("Europe/Moscow")

IGNORED_REASONS = frozenset({"expire", "correction"})


@dataclass(frozen=True)
class LedgerRow:
    id: int
    delta: int
    reason: str
    happened_at: datetime
    expires_at: datetime | None
    order_id: int | None
    meta: dict


@dataclass
class Lot:
    source_id: int
    reason: str
    order_id: int | None
    expires_at: datetime | None
    amount: int
    remaining: int


@dataclass
class LedgerState:
    lots: list[Lot]
    balance: int
    uncovered: int
    burned: list[tuple[int, int]]


def _spend_order(lot: Lot):
    """Ближайший срок первым, без срока — последними, при равенстве — по номеру."""
    if lot.expires_at is None:
        return (1, 0, lot.source_id)
    return (0, lot.expires_at, lot.source_id)


def _take(lots: Iterable[Lot], need: int) -> int:
    """Списывает `need` с пачек по порядку; возвращает, сколько не хватило."""
    for lot in lots:
        if need == 0:
            break
        take = min(need, lot.remaining)
        lot.remaining -= take
        need -= take
    return need


def compute_state(rows: Iterable[LedgerRow], as_of: datetime) -> LedgerState:
    lots: list[Lot] = []
    burned: list[tuple[int, int]] = []
    uncovered = 0

    def burn(lot: Lot) -> None:
        if lot.remaining > 0:
            burned.append((lot.source_id, lot.remaining))
            lot.remaining = 0

    def expire_until(moment: datetime) -> None:
        for lot in lots:
            if lot.expires_at is not None and lot.expires_at <= moment:
                burn(lot)

    for row in sorted(rows, key=lambda r: (r.happened_at, r.id)):
        expire_until(row.happened_at)
        if row.reason in IGNORED_REASONS:
            continue
        if row.reason == "reset":
            amount = int(row.meta["balance"])
            lots.clear()
            lots.append(Lot(row.id, row.reason, row.order_id, row.expires_at, amount, amount))
            uncovered = 0
            continue
        if row.delta > 0:
            if row.reason == "birthday":
                for lot in lots:
                    if lot.reason == "birthday":
                        burn(lot)
            lots.append(
                Lot(row.id, row.reason, row.order_id, row.expires_at, row.delta, row.delta)
            )
        elif row.delta < 0:
            need = -row.delta
            if row.reason == "reversal" and row.order_id is not None:
                same_order = [lot for lot in lots if lot.order_id == row.order_id]
                need = _take(sorted(same_order, key=_spend_order), need)
            uncovered += _take(sorted(lots, key=_spend_order), need)

    expire_until(as_of)
    live = [lot for lot in lots if lot.remaining > 0]
    return LedgerState(
        lots=live,
        balance=sum(lot.remaining for lot in live),
        uncovered=uncovered,
        burned=burned,
    )


def next_burn(state: LedgerState) -> tuple[int, datetime] | None:
    """Ближайшее сгорание: сумма за московский день и самый ранний срок в этот день."""
    dated = [lot for lot in state.lots if lot.expires_at is not None and lot.remaining > 0]
    if not dated:
        return None
    first = min(lot.expires_at for lot in dated)
    day = first.astimezone(MOSCOW_TZ).date()
    amount = sum(
        lot.remaining for lot in dated if lot.expires_at.astimezone(MOSCOW_TZ).date() == day
    )
    return amount, first

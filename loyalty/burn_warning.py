"""Кому и что предупредить о сгорании бонусов, без базы.

Предупреждаем за `WARN_DAYS_AHEAD` дней до даты сгорания по Москве. Если задача
пропускала дни, догоняем даты, о которых не успели написать, но не прошедшие.
Подарок ко дню рождения не предупреждаем, если у клиента задан день рождения
(придёт новый подарок); бонусы автообзвона лидов не предупреждаем никогда.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable

from loyalty.ledger import MOSCOW_TZ, LedgerRow, compute_state

WARN_DAYS_AHEAD = 5
NEVER_WARN_REASONS = frozenset({"lead_autocall"})


@dataclass(frozen=True)
class DueBurn:
    burn_date: date
    amount: int
    lot_ids: tuple[int, ...]


def warning_window(last_run_day: date | None, today: date) -> tuple[date, date] | None:
    """Даты сгорания (включительно), о которых пора писать сегодня."""
    hi = today + timedelta(days=WARN_DAYS_AHEAD)
    if last_run_day is None:
        return hi, hi
    lo = max(last_run_day + timedelta(days=WARN_DAYS_AHEAD + 1), today + timedelta(days=1))
    if lo > hi:
        return None
    return lo, hi


def due_burns(
    rows: Iterable[LedgerRow],
    as_of: datetime,
    *,
    window: tuple[date, date],
    has_birthday: bool,
) -> list[DueBurn]:
    """Живые порции со сроком в окне, по одной записи на дату сгорания."""
    lo, hi = window
    by_date: dict[date, list] = {}
    for lot in compute_state(rows, as_of).lots:
        if lot.expires_at is None:
            continue
        if lot.reason in NEVER_WARN_REASONS:
            continue
        if lot.reason == "birthday" and has_birthday:
            continue
        burn_date = lot.expires_at.astimezone(MOSCOW_TZ).date()
        if lo <= burn_date <= hi:
            by_date.setdefault(burn_date, []).append(lot)
    result = []
    for burn_date in sorted(by_date):
        lots = by_date[burn_date]
        amount = sum(lot.remaining for lot in lots)
        if amount > 0:
            ids = tuple(sorted(lot.source_id for lot in lots))
            result.append(DueBurn(burn_date, amount, ids))
    return result

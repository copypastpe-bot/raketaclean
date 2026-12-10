"""Разовое исправление бонусов прошлого по журналу.

Старый робот сжигал потраченное, дважды сжигал подарок и оставлял висящие
сгорания: журнал `bonus_transactions` разошёлся с расчётом «как должно быть»
(`loyalty/ledger.py`). Скрипт дописывает строки исправления, старые не трогает
(ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 4):

- `reset` — трата без покрытия или карточка не равна журналу: вся цифра карточки
  (минус — ноль) становится одним начислением на год, журнал подгоняется под неё;
- `return` — расчёт больше журнала: строка `correction`, клиенту ждёт письмо;
- `take` — расчёт меньше журнала: строка `correction`.

Запуск из корня репозитория:

    python scripts/bonus_correction.py [--apply] [--dsn DSN] > список.csv

Без `--apply` — репетиция, только чтение. CSV с именами и телефонами — в stdout,
итог по группам — в stderr. Исправление разовое: второй `--apply` откажет.
Пишет только `bonus_transactions` и `clients.bonus_balance`.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TextIO

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loyalty.ledger import MOSCOW_TZ, LedgerRow, compute_state, next_burn  # noqa: E402
from loyalty.store import load_all_ledgers  # noqa: E402

DEFAULT_DSN = "postgresql:///clients_db"
RESET_TTL = timedelta(days=365)
GROUPS = ("return", "take", "reset")
HEADER = [
    "client_id", "имя", "телефон", "группа", "было", "станет", "разница",
    "ближайшее_сгорание_сумма", "ближайшее_сгорание_дата",
]

# Клиенты с журналом или ненулевой карточкой. При `--apply` их строки
# блокируются по порядку номеров до чтения журнала.
_CLIENTS = """
    SELECT id, full_name, phone, COALESCE(bonus_balance, 0) AS card
    FROM clients
    WHERE COALESCE(bonus_balance, 0) <> 0
       OR EXISTS (SELECT 1 FROM bonus_transactions t WHERE t.client_id = clients.id)
    ORDER BY id
"""


class AlreadyApplied(RuntimeError):
    """В журнале уже есть строки исправления: второй запуск запрещён."""


@dataclass
class Fix:
    client_id: int
    name: str | None
    phone: str | None
    group: str
    card: int
    new_card: int
    delta: int
    expires_at: datetime | None
    meta: dict
    burn: tuple[int, datetime] | None


def plan_client(client, rows: list[LedgerRow], now: datetime, run_label: str) -> Fix | None:
    """Что сделать с одним клиентом; `None` — не трогать."""
    card = int(client["card"])
    journal = sum(row.delta for row in rows)
    state = compute_state(rows, now)
    if state.uncovered > 0 or card != journal:
        group = "reset"
        new_card = max(card, 0)
        delta = new_card - journal
        expires_at = now + RESET_TTL
        meta = {"balance": new_card, "run": run_label}
        reason = "reset"
    elif state.balance != journal:
        group = "return" if state.balance > journal else "take"
        new_card = state.balance
        delta = state.balance - journal
        expires_at = None
        meta = {"kind": group, "run": run_label}
        if group == "return":
            meta["notify"] = "pending"
        reason = "correction"
    else:
        return None
    # Остаток после исправления — тем же расчётом, с новой строкой в журнале.
    new_row = LedgerRow(
        id=max((row.id for row in rows), default=0) + 1,
        delta=delta,
        reason=reason,
        happened_at=now,
        expires_at=expires_at,
        order_id=None,
        meta=meta,
    )
    after = compute_state([*rows, new_row], now)
    return Fix(
        client_id=client["id"],
        name=client["full_name"],
        phone=client["phone"],
        group=group,
        card=card,
        new_card=new_card,
        delta=delta,
        expires_at=expires_at,
        meta=meta,
        burn=next_burn(after),
    )


async def _plan(conn, now: datetime, run_label: str, *, lock: bool) -> tuple[list[Fix], int]:
    """План по всем клиентам; второе значение — журналы без карточки (пропущены)."""
    clients = await conn.fetch(_CLIENTS + (" FOR UPDATE" if lock else ""))
    if lock:
        done = await conn.fetchval(
            "SELECT count(*) FROM bonus_transactions WHERE reason IN ('correction', 'reset')")
        if done:
            raise AlreadyApplied(
                f"в журнале уже есть строки correction/reset ({done}): исправление разовое, "
                "второй запуск отменён, ничего не записано")
    ledgers = await load_all_ledgers(conn)
    known = {client["id"] for client in clients}
    orphans = sum(1 for client_id in ledgers if client_id not in known)
    fixes = []
    for client in clients:
        fix = plan_client(client, ledgers.get(client["id"], []), now, run_label)
        if fix is not None:
            fixes.append(fix)
    return fixes, orphans


async def _write(conn, fixes: list[Fix], now: datetime) -> None:
    for fix in fixes:
        await conn.execute(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at, meta)
            VALUES ($1, $2, $3, $4, $4, $5, $6::jsonb)
            """,
            fix.client_id,
            fix.delta,
            "reset" if fix.group == "reset" else "correction",
            now,
            fix.expires_at,
            json.dumps(fix.meta, ensure_ascii=False),
        )
        await conn.execute(
            "UPDATE clients SET bonus_balance = $1, last_updated = NOW() WHERE id = $2",
            fix.new_card,
            fix.client_id,
        )


def _print_csv(fixes: list[Fix], out: TextIO) -> None:
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for fix in sorted(fixes, key=lambda f: (GROUPS.index(f.group), f.client_id)):
        burn_amount, burn_date = "", ""
        if fix.burn is not None:
            burn_amount = fix.burn[0]
            burn_date = fix.burn[1].astimezone(MOSCOW_TZ).strftime("%d.%m.%Y")
        writer.writerow([
            fix.client_id, fix.name or "", fix.phone or "", fix.group,
            fix.card, fix.new_card, fix.new_card - fix.card, burn_amount, burn_date,
        ])


def _print_summary(fixes: list[Fix], orphans: int, apply: bool, run_label: str, err: TextIO) -> None:
    mode = "ПРИМЕНЕНО" if apply else "репетиция, ничего не записано"
    print(f"Исправление бонусов: {mode}; момент {run_label}", file=err)
    for group in GROUPS:
        chosen = [fix for fix in fixes if fix.group == group]
        total = sum(fix.new_card - fix.card for fix in chosen)
        print(f"{group}: клиентов {len(chosen)}, сумма разниц {total}", file=err)
    if orphans:
        print(f"журнал без карточки клиента: {orphans} — пропущены", file=err)


async def run(conn, *, apply: bool, now: datetime, out: TextIO, err: TextIO) -> list[Fix]:
    """Репетиция (`apply=False`, только чтение) или исправление одной транзакцией."""
    run_label = now.isoformat(timespec="seconds")
    if apply:
        async with conn.transaction():
            fixes, orphans = await _plan(conn, now, run_label, lock=True)
            await _write(conn, fixes, now)
    else:
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            fixes, orphans = await _plan(conn, now, run_label, lock=False)
    _print_csv(fixes, out)
    _print_summary(fixes, orphans, apply, run_label, err)
    return fixes


async def _main(args) -> int:
    conn = await asyncpg.connect(dsn=args.dsn)
    try:
        await run(conn, apply=args.apply, now=datetime.now(timezone.utc),
                  out=sys.stdout, err=sys.stderr)
    except AlreadyApplied as exc:
        print(f"Отказ: {exc}", file=sys.stderr)
        return 1
    finally:
        await conn.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Разовое исправление бонусов прошлого по журналу.")
    parser.add_argument("--apply", action="store_true",
                        help="записать исправление; без флага — репетиция, только чтение")
    parser.add_argument("--dsn", help="строка подключения; по умолчанию DB_DSN, иначе " + DEFAULT_DSN)
    args = parser.parse_args()
    args.dsn = args.dsn or os.environ.get("DB_DSN") or DEFAULT_DSN
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())

"""Итоги автообзвона лидов в базе рабочего бота: карточка, бонусы кампании, «стоп» лида.

Админ-бот звонит и пишет итог звонка в `adminbot.leadcall_calls`; в схему `public`
ему писать нельзя. Рабочий бот делает остальное (ТЗ
`docs/plans/2026-12-12-автообзвон-лидов.md`, задача 4; Р-20 (1), (4)):

- нажал «1» — карточка клиента по телефону (нет — новая со статусом `lead`)
  и бонусы вида `lead_autocall`: число и срок — из кампании звонка
  (ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`, задача 6);
- нажал «2» — `promo_stop` лиду из таблицы `leads`; карточку клиента не метим.

Каждый звонок — одна транзакция вместе со строкой `leadcall_applied`: строку
заводим первой, и если она уже есть, звонок уже обработан — второго бонуса нет.
"""
from __future__ import annotations

import json
from datetime import datetime

from loyalty.store import settle_client

LEADCALL_SKIP_NOTE = "стоп — в списке обзвона"
# У части лидов в поле имени записан телефон: такое имя в карточку не несём.
_NAME_MAX_DIGITS = 6


def card_name(name: str | None) -> str | None:
    """Имя для новой карточки: пусто или 7 и больше цифр в имени — `None`."""
    name = (name or "").strip()
    if not name or sum(ch.isdigit() for ch in name) > _NAME_MAX_DIGITS:
        return None
    return name


async def _claim(conn, call_id: int, action: str, note: str | None = None) -> bool:
    """Заводит строку `leadcall_applied`; `False` — звонок уже обработан."""
    claimed = await conn.fetchval(
        """
        INSERT INTO leadcall_applied (call_id, action, note)
        VALUES ($1, $2, $3)
        ON CONFLICT (call_id) DO NOTHING
        RETURNING call_id
        """,
        call_id,
        action,
        note,
    )
    return claimed is not None


async def _find_card(conn, phone10: str) -> int | None:
    return await conn.fetchval(
        "SELECT id FROM clients WHERE right(phone_digits, 10) = $1 ORDER BY id LIMIT 1",
        phone10,
    )


async def apply_leadcall_bonus(
    conn,
    *,
    call_id: int,
    phone10: str,
    name: str | None,
    label: str,
    bonus: int,
    expires_at: datetime,
    now: datetime,
) -> int:
    """Нажал «1»: карточка по телефону и `bonus` бонусов до `expires_at`. Возвращает `client_id`.

    `label`, `bonus`, `expires_at` — название кампании звонка, её бонусы и срок.
    Карточки нет — новая со статусом `lead`; статус и имя существующей не трогаем.
    Бонус — в порядке `apply_manual_bonus`: дожечь истёкшее, взять карточку под
    блокировку, строка журнала, карточка + `bonus`. Звонок уже обработан — ничего
    не пишем, возвращаем карточку из прежней отметки.
    """
    async with conn.transaction():
        if not await _claim(conn, call_id, "bonus"):
            return await conn.fetchval(
                "SELECT client_id FROM leadcall_applied WHERE call_id = $1", call_id
            )
        client_id = await _find_card(conn, phone10)
        if client_id is None:
            await conn.execute(
                """
                INSERT INTO clients (full_name, phone, bonus_balance, status, created_at, last_updated)
                VALUES ($1, '+7' || $2::text, 0, 'lead', NOW(), NOW())
                ON CONFLICT (phone) DO NOTHING
                """,
                card_name(name),
                phone10,
            )
            client_id = await _find_card(conn, phone10)
        if client_id is None:
            raise RuntimeError(f"автообзвон: звонок {call_id} — карточка не заведена")
        await settle_client(conn, client_id, now)
        card = await conn.fetchval(
            "SELECT COALESCE(bonus_balance, 0) FROM clients WHERE id = $1 FOR UPDATE",
            client_id,
        )
        await conn.execute(
            """
            INSERT INTO bonus_transactions
                (client_id, delta, reason, created_at, happened_at, expires_at, meta)
            VALUES ($1, $2, 'lead_autocall', $3, $3, $4, $5::jsonb)
            """,
            client_id,
            bonus,
            now,
            expires_at,
            json.dumps({"source": "leadcall", "call_id": call_id, "label": label}),
        )
        await conn.execute(
            "UPDATE clients SET bonus_balance = $1, last_updated = NOW() WHERE id = $2",
            int(card) + bonus,
            client_id,
        )
        await conn.execute(
            "UPDATE leadcall_applied SET client_id = $2 WHERE call_id = $1",
            call_id,
            client_id,
        )
    return client_id


async def apply_leadcall_stop(conn, *, call_id: int, lead_id: int | None) -> str:
    """Нажал «2»: «стоп» лиду из `leads`, как STOP на промо. Возвращает `stop` или `skip`.

    Лида в таблице нет (карточка-лид или номер из заказа дня) — `skip`: номер и так
    больше не попадёт в обзвон. Карточку клиента не метим (Р-20 (4)). Звонок уже
    обработан — ничего не пишем, возвращаем прежнее действие.
    """
    action = "stop" if lead_id is not None else "skip"
    note = None if lead_id is not None else LEADCALL_SKIP_NOTE
    async with conn.transaction():
        if not await _claim(conn, call_id, action, note):
            return await conn.fetchval(
                "SELECT action FROM leadcall_applied WHERE call_id = $1", call_id
            )
        if lead_id is not None:
            await conn.execute(
                """
                UPDATE leads
                SET promo_stop = TRUE,
                    promo_stop_at = NOW(),
                    last_updated = NOW()
                WHERE id = $1
                """,
                lead_id,
            )
    return action

"""Postgres автообзвона: кандидаты из базы рабочего бота и своё состояние.

Кандидаты (`public.leads`, `public.clients`, `public.orders`, `public.staff`) —
только чтение, как всё в схеме `public` (хард-правило проекта), через `bot_pool`.
Своё состояние — `adminbot.leadcall_days` и `adminbot.leadcall_calls`
(миграция 023), через `own_pool`. SQL живёт здесь, а не в `db.py`, — тем же
приёмом, что `promo_callback/store.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

import asyncpg

from adminbot.leadcall.select import (
    FRESH_FROM, SOURCE_CARD, SOURCE_LEADS, Candidate, merge)

# Последние 10 цифр телефона из любого текста: 7/8 и 10 цифр или 9 и 9 цифр.
# Иначе — NULL: мусорный «номер» опаснее пустого (так же считает `phone.last10`).
_PHONE10_SQL = ("(SELECT CASE WHEN d ~ '^[78][0-9]{{10}}$' THEN right(d, 10) "
                "WHEN d ~ '^9[0-9]{{9}}$' THEN d END "
                "FROM (SELECT regexp_replace(coalesce({expr}, ''), '[^0-9]', '', 'g') AS d) AS p)")


def _phone10(expr: str) -> str:
    return _PHONE10_SQL.format(expr=expr)


# Один запрос с отсевом. Кандидаты — лиды из таблицы (телефон пустой — берём
# из «имени», так в `leads` бывает) и карточки со статусом «лид». Не звоним
# по телефону, если хоть где-то: «стоп» лида или отказ от промо в карточке,
# карточка клиента, заказ, сотрудник (все строки `staff`).
_CANDIDATES_SQL = f"""
WITH raw AS (
    SELECT '{SOURCE_LEADS}'::text AS source, l.id::bigint AS lead_id, NULL::bigint AS client_id,
           coalesce({_phone10('l.phone')}, {_phone10('l.name')}) AS phone10,
           l.name AS name, l.created_at AS created_at, l.created_at >= $1 AS fresh,
           coalesce(l.promo_stop, false) AS stopped
    FROM public.leads l
    UNION ALL
    SELECT '{SOURCE_CARD}', NULL, c.id::bigint, {_phone10('c.phone')}, c.full_name,
           coalesce(c.created_at, c.last_updated, 'epoch'::timestamptz), true,
           coalesce(c.promo_opt_out, false)
    FROM public.clients c
    WHERE c.status = 'lead'
),
blocked AS (
    SELECT phone10 FROM raw WHERE stopped
    UNION
    SELECT {_phone10('c.phone')} FROM public.clients c
    WHERE c.status = 'client' OR coalesce(c.promo_opt_out, false)
    UNION
    SELECT {_phone10('o.phone_digits')} FROM public.orders o
    UNION
    SELECT {_phone10('o.phone')} FROM public.orders o
    UNION
    SELECT {_phone10('s.phone')} FROM public.staff s
)
SELECT r.source, r.lead_id, r.client_id, r.phone10, r.name, r.created_at, r.fresh
FROM raw r
WHERE r.phone10 IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM blocked b WHERE b.phone10 = r.phone10)
"""

# Столько цифр в «имени» — уже телефон, а не имя (порог проекта).
_PHONE_LIKE_DIGITS = 7


def _clean_name(name: Optional[str]) -> Optional[str]:
    """Имя лида; телефон, записанный в поле «имя», именем не считается."""
    if not name or not name.strip():
        return None
    if sum(ch.isdigit() for ch in name) >= _PHONE_LIKE_DIGITS:
        return None
    return name.strip()


async def load_candidates(bot_pool: asyncpg.Pool) -> list[Candidate]:
    """Все, кому можно звонить, — склеенные по телефону (уже звонившим — тоже)."""
    async with bot_pool.acquire() as conn:
        rows = await conn.fetch(_CANDIDATES_SQL, FRESH_FROM)
    return merge(Candidate(phone10=row["phone10"], source=row["source"],
                           lead_id=row["lead_id"], client_id=row["client_id"],
                           name=_clean_name(row["name"]), created_at=row["created_at"],
                           fresh=row["fresh"])
                 for row in rows)


@dataclass(frozen=True)
class LeadcallDay:
    """Заказ дня — строка `adminbot.leadcall_days`."""

    id: int
    created_at: datetime
    kind: str
    count: int
    label: str
    phones: Optional[tuple[str, ...]]
    status: str


@dataclass(frozen=True)
class LeadcallCall:
    """Строка звонка `adminbot.leadcall_calls` — то, что нужно циклу звонков."""

    id: int
    day_id: int
    phone10: str
    status: str
    informer_id: Optional[str]
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


@dataclass(frozen=True)
class LeadcallCrmCall:
    """Законченный звонок, по которому надо что-то записать в amoCRM (задача 3)."""

    id: int
    phone10: str
    label: str                        # метка дня — название сделки
    outcome: Optional[str]
    deal_id: Optional[int]
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


_CALL_COLUMNS = "c.id, c.day_id, c.phone10, c.status, c.informer_id, c.started_at, c.finished_at"
_CRM_SELECT = ("SELECT c.id, c.phone10, d.label, c.outcome, c.deal_id, c.started_at, "
               "c.finished_at FROM adminbot.leadcall_calls c "
               "JOIN adminbot.leadcall_days d ON d.id = c.day_id ")


def _crm_call(row: asyncpg.Record) -> LeadcallCrmCall:
    return LeadcallCrmCall(id=row["id"], phone10=row["phone10"], label=row["label"],
                           outcome=row["outcome"], deal_id=row["deal_id"],
                           started_at=row["started_at"], finished_at=row["finished_at"])


def _call(row: Optional[asyncpg.Record]) -> Optional[LeadcallCall]:
    if row is None:
        return None
    return LeadcallCall(id=row["id"], day_id=row["day_id"], phone10=row["phone10"],
                        status=row["status"], informer_id=row["informer_id"],
                        started_at=row["started_at"], finished_at=row["finished_at"])


class PgLeadcallStore:
    """Своё состояние в схеме `adminbot`. Пишет через `own_pool`."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def new_days(self) -> list[LeadcallDay]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, created_at, kind, count, label, phones, status "
                "FROM adminbot.leadcall_days WHERE status = 'new' ORDER BY id")
        return [LeadcallDay(id=row["id"], created_at=row["created_at"], kind=row["kind"],
                            count=row["count"], label=row["label"],
                            phones=None if row["phones"] is None else tuple(row["phones"]),
                            status=row["status"])
                for row in rows]

    async def called_phones(self) -> set[str]:
        """Номера, которым уже звонили или позвонят: все, кроме `not_reached`."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT phone10 FROM adminbot.leadcall_calls WHERE status <> 'not_reached'")
        return {row["phone10"] for row in rows}

    async def plan_day(self, day_id: int, calls: Sequence[Candidate]) -> None:
        """Записать строки звонков и отметить заказ `planned` — одной транзакцией.

        Номер, которому уже звонили, роняет всю запись (уникальный индекс):
        заказ остаётся `new`, строк звонков нет.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if calls:
                    await conn.executemany(
                        """
                        INSERT INTO adminbot.leadcall_calls
                            (day_id, phone10, source, lead_id, client_id, lead_name)
                        VALUES ($1, $2, $3, $4, $5, $6)
                        """,
                        [(day_id, c.phone10, c.source, c.lead_id, c.client_id, c.name)
                         for c in calls])
                await conn.execute(
                    """
                    UPDATE adminbot.leadcall_days
                    SET status = 'planned', planned_count = $2, last_error = NULL,
                        processed_at = now()
                    WHERE id = $1
                    """, day_id, len(calls))

    async def mark_rehearsed(self, day_id: int, planned_count: int) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE adminbot.leadcall_days
                SET status = 'rehearsed', planned_count = $2, processed_at = now()
                WHERE id = $1
                """, day_id, planned_count)

    async def fail_day(self, day_id: int, error: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE adminbot.leadcall_days
                SET status = 'failed', last_error = $2, processed_at = now()
                WHERE id = $1
                """, day_id, error)

    # --- звонки (задача 2) ---

    async def active_call(self) -> Optional[LeadcallCall]:
        """Звонок, который ещё идёт: набор или ожидание истории."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_CALL_COLUMNS} FROM adminbot.leadcall_calls c "
                "WHERE c.status IN ('dialing', 'waiting_history') ORDER BY c.id LIMIT 1")
        return _call(row)

    async def next_planned(self) -> Optional[LeadcallCall]:
        """Следующий номер: старший заказ дня, затем порядок строк."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_CALL_COLUMNS} FROM adminbot.leadcall_calls c "
                "JOIN adminbot.leadcall_days d ON d.id = c.day_id "
                "WHERE c.status = 'planned' ORDER BY d.created_at, c.day_id, c.id LIMIT 1")
        return _call(row)

    async def last_started_at(self) -> Optional[datetime]:
        async with self.pool.acquire() as conn:
            return await conn.fetchval("SELECT max(started_at) FROM adminbot.leadcall_calls")

    async def autocall_busy(self) -> bool:
        """Автозвонок сейчас кому-то звонит (`adminbot.autocall_leads`, `calling`)."""
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM adminbot.autocall_leads WHERE status = 'calling')")

    async def start_dialing(self, call_id: int, started_at: datetime) -> bool:
        """Намерение позвонить — до команды АТС. False — строку уже кто-то взял."""
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                """
                UPDATE adminbot.leadcall_calls
                SET status = 'dialing', started_at = $2, updated_at = now()
                WHERE id = $1 AND status = 'planned'
                """, call_id, started_at)
        return done.endswith(" 1")

    async def set_informer(self, call_id: int, informer_id: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE adminbot.leadcall_calls SET informer_id = $2, updated_at = now() "
                "WHERE id = $1", call_id, informer_id)

    async def wait_history(self, call_id: int, finished_at: datetime) -> None:
        """Линия ответила — ждём в истории АТС, какую цифру нажали."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE adminbot.leadcall_calls
                SET status = 'waiting_history', answered = TRUE, finished_at = $2,
                    updated_at = now()
                WHERE id = $1
                """, call_id, finished_at)

    async def finish_call(self, call_id: int, *, outcome: str, digit: Optional[str] = None,
                          answered: Optional[bool] = None,
                          finished_at: Optional[datetime] = None) -> None:
        """Итог звонка; нажавшему «1» — сделка в очередь (её заводит задача 3)."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE adminbot.leadcall_calls
                SET status = 'done', outcome = $2, digit = $3,
                    answered = coalesce($4, answered),
                    finished_at = coalesce($5, finished_at),
                    deal_status = CASE WHEN $2 = 'pressed_1' THEN 'queued' ELSE deal_status END,
                    updated_at = now()
                WHERE id = $1
                """, call_id, outcome, digit, answered, finished_at)

    async def fail_call(self, call_id: int, error: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE adminbot.leadcall_calls SET status = 'failed', last_error = $2, "
                "updated_at = now() WHERE id = $1", call_id, error)

    async def failed_in_a_row(self, day_id: int, count: int) -> bool:
        """Последние `count` начатых звонков заказа — все `failed` (звонок не создан).

        `failed` у строки звонка бывает только от сбоя создания автоинформатора.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT status FROM adminbot.leadcall_calls "
                "WHERE day_id = $1 AND started_at IS NOT NULL "
                "ORDER BY started_at DESC, id DESC LIMIT $2", day_id, count)
        return len(rows) == count and all(row["status"] == "failed" for row in rows)

    async def unknown_in_a_row(self, day_id: int, count: int) -> bool:
        """Последние `count` завершённых звонков заказа — все с итогом `unknown` (Р-24 (2)).

        Завершённые — `done` и `failed`: сбой создания между ними обнуляет счёт,
        как и любой другой итог. Сбои создания считает `failed_in_a_row` — отдельно.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT outcome FROM adminbot.leadcall_calls "
                "WHERE day_id = $1 AND status IN ('done', 'failed') AND started_at IS NOT NULL "
                "ORDER BY started_at DESC, id DESC LIMIT $2", day_id, count)
        return len(rows) == count and all(row["outcome"] == "unknown" for row in rows)

    async def stop_day(self, day_id: int) -> int:
        """Стоп заказа: его `planned` → `not_reached`, заказ → `stopped` — одной транзакцией.

        По `stopped` итог дня показывает номера заказа отдельной строкой (Р-26 (1)).
        Возвращает, сколько номеров вернулось.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                done = await conn.execute(
                    "UPDATE adminbot.leadcall_calls SET status = 'not_reached', "
                    "updated_at = now() WHERE day_id = $1 AND status = 'planned'", day_id)
                await conn.execute(
                    "UPDATE adminbot.leadcall_days SET status = 'stopped' WHERE id = $1", day_id)
        return int(done.split()[-1])

    async def day_label(self, day_id: int) -> str:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT label FROM adminbot.leadcall_days WHERE id = $1", day_id)

    async def expire_planned(self, created_before: Optional[datetime]) -> int:
        """`planned` → `not_reached`: заказов дня старше `created_before`, None — все."""
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                """
                UPDATE adminbot.leadcall_calls c
                SET status = 'not_reached', updated_at = now()
                FROM adminbot.leadcall_days d
                WHERE d.id = c.day_id AND c.status = 'planned'
                  AND ($1::timestamptz IS NULL OR d.created_at < $1)
                """, created_before)
        return int(done.split()[-1])

    # --- amoCRM: сделки и метка (задача 3) ---

    async def deals_without_note(self) -> list[LeadcallCrmCall]:
        """Сделка заведена, примечания ещё нет: `queued` с номером сделки."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                _CRM_SELECT + "WHERE c.deal_status = 'queued' AND c.deal_id IS NOT NULL "
                "ORDER BY c.id")
        return [_crm_call(row) for row in rows]

    async def next_queued_deal(self) -> Optional[LeadcallCrmCall]:
        """Старшая строка очереди сделок, по которой сделки ещё нет."""
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                _CRM_SELECT + "WHERE c.deal_status = 'queued' AND c.deal_id IS NULL "
                "ORDER BY c.id LIMIT 1")
        return None if row is None else _crm_call(row)

    async def last_deal_created_at(self) -> Optional[datetime]:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT max(deal_created_at) FROM adminbot.leadcall_calls")

    async def save_deal(self, call_id: int, deal_id: int, created_at: datetime) -> None:
        """Номер сделки — сразу после создания; `deal_status` остаётся `queued`."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE adminbot.leadcall_calls SET deal_id = $2, deal_created_at = $3, "
                "updated_at = now() WHERE id = $1", call_id, deal_id, created_at)

    async def pending_metka(self) -> list[LeadcallCrmCall]:
        """Линия ответила без «1» (`answered`, `pressed_2`), метки ещё нет."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                _CRM_SELECT + "WHERE c.status = 'done' "
                "AND c.outcome IN ('answered', 'pressed_2') AND c.metka_status IS NULL "
                "ORDER BY c.id")
        return [_crm_call(row) for row in rows]

    async def set_crm_status(self, call_id: int, *, deal_status: Optional[str] = None,
                             metka_status: Optional[str] = None,
                             error: Optional[str] = None) -> None:
        """Отметка сделки или метки и текст последней ошибки (None — ошибки нет).

        Пустой статус не трогает поле: сбой без сдачи пишет только `last_error`.
        """
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE adminbot.leadcall_calls
                SET deal_status = coalesce($2, deal_status),
                    metka_status = coalesce($3, metka_status),
                    last_error = $4, updated_at = now()
                WHERE id = $1
                """, call_id, deal_status, metka_status, error)

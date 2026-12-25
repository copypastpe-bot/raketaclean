"""Postgres автообзвона: кандидаты из базы рабочего бота и своё состояние.

Кандидаты (`public.leads`, `public.clients`, `public.orders`, `public.staff`) и проверка
перед звонком (ещё `public.cleaning_orders`) — только чтение, как всё в схеме `public`
(хард-правило проекта), через `bot_pool`. Своё состояние — `adminbot.leadcall_campaigns`,
`adminbot.leadcall_days`, `adminbot.leadcall_calls`, `adminbot.leadcall_skip_days` и
`adminbot.leadcall_pauses` (миграции 023, 024), через `own_pool`; оттуда же только
читается память о календаре `adminbot.gcal_events` (`has_booking`). SQL живёт здесь,
а не в `db.py`, — тем же приёмом, что `promo_callback/store.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional, Sequence

import asyncpg

from adminbot.amo.new_leads import NOT_ORDER_KINDS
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

# Проверка перед звонком (ТЗ 2026-12-14, задача 3): первая совпавшая причина не звонить.
# Номер — те же 10 цифр, что у кандидатов; «стоп» лида — по телефону или «имени»,
# как в `_CANDIDATES_SQL`. Заказ — только созданный после постановки номера в очередь:
# старый заказ клиента звонку по кампании клиентов не мешает. Заказ — строка `public.orders`
# или проведённая уборка `public.cleaning_orders` (не удалённая; телефон — карточки клиента).
_PRECALL_SQL = f"""
SELECT CASE
    WHEN EXISTS (SELECT 1 FROM public.staff s WHERE {_phone10('s.phone')} = $1)
        THEN 'staff'
    WHEN EXISTS (SELECT 1 FROM public.clients c
                 WHERE coalesce(c.promo_opt_out, false) AND {_phone10('c.phone')} = $1)
        THEN 'opt_out'
    WHEN EXISTS (SELECT 1 FROM public.leads l
                 WHERE coalesce(l.promo_stop, false)
                   AND coalesce({_phone10('l.phone')}, {_phone10('l.name')}) = $1)
        THEN 'stop'
    WHEN EXISTS (SELECT 1 FROM public.orders o
                 WHERE o.created_at > $2
                   AND ({_phone10('o.phone')} = $1 OR {_phone10('o.phone_digits')} = $1))
      OR EXISTS (SELECT 1 FROM public.cleaning_orders co
                 JOIN public.clients c ON c.id = co.client_id
                 WHERE co.deleted_at IS NULL AND co.created_at > $2
                   AND {_phone10('c.phone')} = $1)
        THEN 'ordered'
END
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


async def precall_reason(bot_pool: asyncpg.Pool, phone10: str,
                         queued_at: datetime) -> Optional[str]:
    """Почему этому номеру сейчас не звоним: `staff`, `opt_out`, `stop`, `ordered` или None.

    Только чтение `public` через `bot_pool`; `queued_at` — когда номер встал в очередь.
    """
    async with bot_pool.acquire() as conn:
        return await conn.fetchval(_PRECALL_SQL, phone10, queued_at)


@dataclass(frozen=True)
class LeadcallCampaign:
    """Кампания — строка `adminbot.leadcall_campaigns`: предложение, по которому звоним."""

    id: int
    name: str                         # название сделки в amoCRM
    audio: str                        # имя файла в папке записей
    bonus: int
    bonus_expires_at: datetime
    call_until: date                  # «звоним до», включительно, по МСК
    probe: bool                       # пробная: только номер владельца, вне запрета
    status: str                       # active | stopped


@dataclass(frozen=True)
class LeadcallDay:
    """Порция номеров (бывший заказ дня) — строка `adminbot.leadcall_days`."""

    id: int
    created_at: datetime
    kind: str
    count: int
    label: str                        # метка старых заказов; у новых порций пустая
    phones: Optional[tuple[str, ...]]
    status: str
    campaign: LeadcallCampaign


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
    campaign_id: int
    probe: bool
    queued_at: datetime               # когда номер поставлен в очередь (`created_at` порции)


@dataclass(frozen=True)
class LeadcallCrmCall:
    """Законченный звонок, по которому надо что-то записать в amoCRM (задача 3)."""

    id: int
    phone10: str
    label: str                        # название кампании — название сделки
    outcome: Optional[str]
    deal_id: Optional[int]
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    bonus: int
    bonus_expires_at: datetime


# «Звонили» (Р-29): обычные строки в этих статусах — их номер второй раз не звоним.
# То же условие держит уникальный индекс `uq_leadcall_calls_phone_called` (миграция 024).
CALLED_STATUSES = ("planned", "dialing", "waiting_history", "done", "failed")

_CAMPAIGN_COLUMNS = ("k.id, k.name, k.audio, k.bonus, k.bonus_expires_at, k.call_until, "
                     "k.probe, k.status")
_CALL_FROM = ("SELECT c.id, c.day_id, c.phone10, c.status, c.informer_id, c.started_at, "
              "c.finished_at, d.campaign_id, c.probe, d.created_at AS queued_at "
              "FROM adminbot.leadcall_calls c "
              "JOIN adminbot.leadcall_days d ON d.id = c.day_id ")
_CRM_SELECT = ("SELECT c.id, c.phone10, k.name AS label, c.outcome, c.deal_id, c.started_at, "
               "c.finished_at, k.bonus, k.bonus_expires_at FROM adminbot.leadcall_calls c "
               "JOIN adminbot.leadcall_days d ON d.id = c.day_id "
               "JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id ")


def _campaign(row: asyncpg.Record) -> LeadcallCampaign:
    return LeadcallCampaign(id=row["id"], name=row["name"], audio=row["audio"],
                            bonus=row["bonus"], bonus_expires_at=row["bonus_expires_at"],
                            call_until=row["call_until"], probe=row["probe"],
                            status=row["status"])


def _crm_call(row: asyncpg.Record) -> LeadcallCrmCall:
    return LeadcallCrmCall(id=row["id"], phone10=row["phone10"], label=row["label"],
                           outcome=row["outcome"], deal_id=row["deal_id"],
                           started_at=row["started_at"], finished_at=row["finished_at"],
                           bonus=row["bonus"], bonus_expires_at=row["bonus_expires_at"])


def _call(row: Optional[asyncpg.Record]) -> Optional[LeadcallCall]:
    if row is None:
        return None
    return LeadcallCall(id=row["id"], day_id=row["day_id"], phone10=row["phone10"],
                        status=row["status"], informer_id=row["informer_id"],
                        started_at=row["started_at"], finished_at=row["finished_at"],
                        campaign_id=row["campaign_id"], probe=row["probe"],
                        queued_at=row["queued_at"])


class PgLeadcallStore:
    """Своё состояние в схеме `adminbot`. Пишет через `own_pool`."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def new_days(self) -> list[LeadcallDay]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT d.id AS day_id, d.created_at, d.kind, d.count, d.label, d.phones, "
                f"d.status AS day_status, {_CAMPAIGN_COLUMNS} "
                "FROM adminbot.leadcall_days d "
                "JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id "
                "WHERE d.status = 'new' ORDER BY d.id")
        return [LeadcallDay(id=row["day_id"], created_at=row["created_at"], kind=row["kind"],
                            count=row["count"], label=row["label"],
                            phones=None if row["phones"] is None else tuple(row["phones"]),
                            status=row["day_status"], campaign=_campaign(row))
                for row in rows]

    async def campaign(self, campaign_id: int) -> LeadcallCampaign:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_CAMPAIGN_COLUMNS} FROM adminbot.leadcall_campaigns k "
                "WHERE k.id = $1", campaign_id)
        if row is None:
            raise LookupError(f"кампании №{campaign_id} нет")
        return _campaign(row)

    async def called_phones(self) -> set[str]:
        """Номера, которым уже звонили или позвонят: обычные строки `CALLED_STATUSES`.

        Не держат номер: `not_reached` (старые), `skipped`, `removed`, `expired` и любые
        строки пробных кампаний.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT phone10 FROM adminbot.leadcall_calls "
                "WHERE status = ANY($1::text[]) AND NOT probe", list(CALLED_STATUSES))
        return {row["phone10"] for row in rows}

    async def plan_day(self, day_id: int, calls: Sequence[Candidate], *, skipped_count: int,
                       probe: bool) -> None:
        """Записать строки звонков и отметить порцию `planned` — одной транзакцией.

        `skipped_count` — сколько номеров порции не поставлено (уже звонили, дубли);
        `probe` — строки пробной кампании. Номер, которому уже звонили, роняет всю
        запись (уникальный индекс): порция остаётся `new`, строк звонков нет.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if calls:
                    await conn.executemany(
                        """
                        INSERT INTO adminbot.leadcall_calls
                            (day_id, phone10, source, lead_id, client_id, lead_name, probe)
                        VALUES ($1, $2, $3, $4, $5, $6, $7)
                        """,
                        [(day_id, c.phone10, c.source, c.lead_id, c.client_id, c.name, probe)
                         for c in calls])
                await conn.execute(
                    """
                    UPDATE adminbot.leadcall_days
                    SET status = 'planned', planned_count = $2, skipped_count = $3,
                        last_error = NULL, processed_at = now()
                    WHERE id = $1
                    """, day_id, len(calls), skipped_count)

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
                _CALL_FROM + "WHERE c.status IN ('dialing', 'waiting_history') "
                "ORDER BY c.id LIMIT 1")
        return _call(row)

    async def next_planned(self) -> Optional[LeadcallCall]:
        """Следующий номер: пробные строки первыми, затем старшая порция и порядок строк.

        Только кампании `active`: снятая в секунду прохода уже не звонит.
        """
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                _CALL_FROM + "JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id "
                "WHERE c.status = 'planned' AND k.status = 'active' "
                "ORDER BY c.probe DESC, d.created_at, c.day_id, c.id LIMIT 1")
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
        """Намерение позвонить — до команды АТС.

        False — строку уже кто-то взял или её кампанию сняли: между выбором строки
        и стартом идёт запрос шлюза АТС, кампания за это время могла стать не `active`.
        """
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                """
                UPDATE adminbot.leadcall_calls c
                SET status = 'dialing', started_at = $2, updated_at = now()
                FROM adminbot.leadcall_days d
                JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id
                WHERE c.id = $1 AND c.status = 'planned'
                  AND d.id = c.day_id AND k.status = 'active'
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

    # Звонки, начатые после снятия последней паузы робота (Р-29): старые сбои не в счёт.
    _SINCE_RESUME = ("started_at > coalesce((SELECT max(resumed_at) "
                     "FROM adminbot.leadcall_pauses), '-infinity'::timestamptz)")

    async def failed_in_a_row(self, count: int) -> bool:
        """Последние `count` начатых звонков всех кампаний — все `failed` (звонок не создан).

        `failed` у строки звонка бывает только от сбоя создания автоинформатора.
        Считаются только звонки после снятия последней паузы.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT status FROM adminbot.leadcall_calls "
                f"WHERE started_at IS NOT NULL AND {self._SINCE_RESUME} "
                "ORDER BY started_at DESC, id DESC LIMIT $1", count)
        return len(rows) == count and all(row["status"] == "failed" for row in rows)

    async def unknown_in_a_row(self, count: int) -> bool:
        """Последние `count` завершённых звонков всех кампаний — все с итогом `unknown` (Р-24 (2)).

        Завершённые — `done` и `failed`: сбой создания между ними обнуляет счёт,
        как и любой другой итог. Сбои создания считает `failed_in_a_row` — отдельно.
        Считаются только звонки после снятия последней паузы.
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT outcome FROM adminbot.leadcall_calls "
                "WHERE status IN ('done', 'failed') AND started_at IS NOT NULL "
                f"AND {self._SINCE_RESUME} "
                "ORDER BY started_at DESC, id DESC LIMIT $1", count)
        return len(rows) == count and all(row["outcome"] == "unknown" for row in rows)

    # --- очередь: «звоним до», снятие, дни «не звоним», пауза (ТЗ 2026-12-14, задача 3) ---

    async def has_booking(self, phone10: str, today_msk: date) -> bool:
        """В календаре есть запись клиента на `today_msk` или позже (Р-45).

        Память робота о календаре (`gcal_events`), по любому телефону записи. Отменённые
        и «не заказ» (`NOT_ORDER_KINDS`) не считаются. Перемыв эта проверка не видит:
        он лежит в памяти без телефона и даты.
        """
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM adminbot.gcal_events
                    WHERE order_date >= $2 AND status <> 'cancelled' AND kind <> ALL($3::text[])
                      AND (phone10 = $1 OR event_data->'phones' ? $1))
                """, phone10, today_msk, list(NOT_ORDER_KINDS))

    async def skip_call(self, call_id: int, reason: str) -> None:
        """Проверка перед звонком не пустила: `planned` → `skipped` с причиной."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE adminbot.leadcall_calls SET status = 'skipped', skip_reason = $2, "
                "updated_at = now() WHERE id = $1 AND status = 'planned'", call_id, reason)

    async def expire_campaigns(self, today_msk: date) -> int:
        """`planned` действующих кампаний, у которых «звоним до» раньше `today_msk`, → `expired`.

        Снятую кампанию не трогает — её строки уходят в `removed` (`remove_stopped`).
        """
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                """
                UPDATE adminbot.leadcall_calls c
                SET status = 'expired', updated_at = now()
                FROM adminbot.leadcall_days d
                JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id
                WHERE d.id = c.day_id AND c.status = 'planned'
                  AND k.status = 'active' AND k.call_until < $1
                """, today_msk)
        return int(done.split()[-1])

    async def remove_stopped(self) -> int:
        """`planned` снятых кампаний → `removed`. Идущий звонок не трогает."""
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                """
                UPDATE adminbot.leadcall_calls c
                SET status = 'removed', updated_at = now()
                FROM adminbot.leadcall_days d
                JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id
                WHERE d.id = c.day_id AND c.status = 'planned' AND k.status = 'stopped'
                """)
        return int(done.split()[-1])

    async def is_skip_day(self, day: date) -> bool:
        """День «не звоним» (`adminbot.leadcall_skip_days`, дата по МСК)."""
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM adminbot.leadcall_skip_days WHERE day = $1)", day)

    async def active_pause(self) -> Optional[datetime]:
        """Момент паузы робота, которую агент ещё не снял; None — паузы нет."""
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT paused_at FROM adminbot.leadcall_pauses WHERE resumed_at IS NULL")

    async def pause(self, reason: str) -> bool:
        """Поставить паузу всего робота. False — пауза уже стоит (активная — одна)."""
        async with self.pool.acquire() as conn:
            done = await conn.execute(
                "INSERT INTO adminbot.leadcall_pauses (reason) VALUES ($1) "
                "ON CONFLICT DO NOTHING", reason)
        return done.endswith(" 1")

    async def waiting_count(self) -> int:
        """Сколько номеров ждёт звонка: `planned` не снятых кампаний."""
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                """
                SELECT count(*) FROM adminbot.leadcall_calls c
                JOIN adminbot.leadcall_days d ON d.id = c.day_id
                JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id
                WHERE c.status = 'planned' AND k.status = 'active'
                """)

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

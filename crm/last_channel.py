"""Где клиент писал последним: вопрос роботу crm-agent и правила его ответа (Р-41, Р-42).

Робот знает собеседников Wahelp и карточки amoCRM: по номеру клиента он отвечает,
из каких мессенджеров тот писал, под каким кодом и когда. `LastChannelClient.fetch`
спрашивает, `apply_last_channels` сверяет ответ с тем, что бот знает сам, и делает
последний мессенджер основным. Робот не ответил — `None`, письмо идёт по прежним
правилам. Включено ли — `lookup_enabled()`.

В журнал не пишутся ни номера, ни коды собеседников, ни ключ, ни тело ответа.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Mapping, Sequence

import aiohttp
import asyncpg

from . import wahelp_dispatcher
from .wahelp_service import ChannelKind

logger = logging.getLogger(__name__)

LOOKUP_ENABLED = (os.getenv("LAST_CHANNEL_LOOKUP_ENABLED", "0") or "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

FAILURES_BEFORE_ALERT = 3
ALERT_TEXT = (
    "Не знаю, где клиенты писали последним: робот crm-agent не отвечает на вопросы. "
    "Письма клиентам уходят по старым правилам."
)
RECOVERED_TEXT = (
    "Связь с роботом crm-agent вернулась: письма снова уходят туда, где клиент писал последним."
)
BIGINT_MAX = 2**63 - 1


def lookup_enabled() -> bool:
    """Спрашивать ли робота: свой выключатель и правило основного канала (читаются в момент вызова)."""
    return LOOKUP_ENABLED and wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED


@dataclass(frozen=True)
class LastChannel:
    kind: ChannelKind
    user_id: int
    last_at: datetime


def _mobile_digits(phone: str | None) -> str | None:
    """Российский мобильный — 10 цифр с девяткой в начале; другой номер — None."""
    digits = re.sub(r"[^0-9]", "", phone or "")
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] == "9" else None


def _parse_record(raw: Any, number_to_kind: Mapping[str, ChannelKind]) -> LastChannel | None:
    """Одна запись ответа; чужой канал или кривая запись — None."""
    if not isinstance(raw, dict):
        return None
    number, user_id, last_at = raw.get("channel"), raw.get("user_id"), raw.get("last_at")
    kind = number_to_kind.get(number) if isinstance(number, str) else None
    if kind is None or not isinstance(last_at, str):
        return None
    if type(user_id) is not int or not 0 < user_id <= BIGINT_MAX:
        return None
    try:
        at = datetime.fromisoformat(last_at)
        if at.tzinfo is None:
            return None
        return LastChannel(kind, user_id, at.astimezone(timezone.utc))
    except (ValueError, OverflowError):
        return None


class LastChannelClient:
    """Вопросы роботу и счёт подряд идущих сбоев: о третьем и о возвращении связи узнаёт владелец."""

    def __init__(
        self,
        url: str,
        key: str,
        number_to_kind: Mapping[str, ChannelKind],
        *,
        notify: Callable[[str], Awaitable[None]],
        timeout: float = 3.0,
    ) -> None:
        self._url = url
        self._key = key
        self._number_to_kind = number_to_kind
        self._notify = notify
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._failures = 0
        self._alerted = False

    async def fetch(self, phone: str) -> list[LastChannel] | None:
        """Мессенджеры клиента по ответу робота; `None` — робот не ответил.

        Номер не российский мобильный — `[]` без запроса: это не ответ робота,
        на счёт сбоев он не влияет.
        """
        digits = _mobile_digits(phone)
        if digits is None:
            return []
        try:
            items = await self._ask(digits)
        except Exception as exc:
            logger.warning("Где клиент писал последним: робот не ответил (%s)", type(exc).__name__)
            items = None
        await self._count(answered=items is not None)
        return items

    async def _ask(self, digits: str) -> list[LastChannel] | None:
        async with aiohttp.ClientSession(timeout=self._timeout) as session:
            # Без перенаправлений: ключ не должен уйти по другому адресу.
            async with session.post(
                self._url,
                json={"phone": digits},
                headers={"X-Lookup-Key": self._key},
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    logger.warning("Где клиент писал последним: робот ответил %s", response.status)
                    return None
                data = await response.json(content_type=None)
        records = data.get("channels") if isinstance(data, dict) else None
        if not isinstance(records, list):
            logger.warning("Где клиент писал последним: ответ робота не разобран")
            return None
        parsed = (_parse_record(raw, self._number_to_kind) for raw in records)
        return [item for item in parsed if item is not None]

    async def _count(self, *, answered: bool) -> None:
        if answered:
            self._failures = 0
            if self._alerted:
                self._alerted = False
                await self._tell_owner(RECOVERED_TEXT)
            return
        self._failures += 1
        if self._failures >= FAILURES_BEFORE_ALERT and not self._alerted:
            self._alerted = True
            await self._tell_owner(ALERT_TEXT)

    async def _tell_owner(self, text: str) -> None:
        try:
            await self._notify(text)
        except Exception as exc:
            logger.warning("Где клиент писал последним: сообщение владельцу не ушло (%s)", type(exc).__name__)


async def apply_last_channels(
    conn: asyncpg.Connection,
    client_id: int,
    items: Sequence[LastChannel],
) -> bool:
    """Запомнить ответ робота и сделать основным мессенджер, где клиент писал последним.

    Решение — по более позднему из времени робота и времени бота, поэтому
    с пустым `items` работают те же правила. Возвращает `True`, если у клиента
    после вызова нет пометки «нет ни одного мессенджера».
    """
    enabled = [wahelp_dispatcher.CHANNEL_TO_KEY[kind] for kind in wahelp_dispatcher.client_channel_order()]
    known = [(wahelp_dispatcher.CHANNEL_TO_KEY.get(item.kind), item) for item in items]
    known = [(key, item) for key, item in known if key in enabled]
    async with conn.transaction():
        # Сообщение клиента может прийти в тот же миг. Порядок блокировок — как
        # у `mark_client_main_channel` (строка канала, прежняя основная, клиент), иначе
        # они встанут друг другу навстречу: недостающие строки — первыми, основная — последней.
        await conn.execute(
            """
            INSERT INTO client_channels (client_id, phone, channel, status)
            SELECT c.id, c.phone, k.channel, 'empty'
            FROM clients c CROSS JOIN unnest($2::text[]) AS k(channel)
            WHERE c.id = $1
            ORDER BY k.channel
            ON CONFLICT (client_id, channel) DO NOTHING
            """,
            client_id,
            [key for key, _ in known],
        )
        await conn.execute(
            """
            SELECT 1 FROM client_channels
            WHERE client_id = $1
            ORDER BY status = 'priority', channel
            FOR UPDATE
            """,
            client_id,
        )
        for key, item in known:
            await conn.execute(
                """
                UPDATE client_channels
                SET wahelp_user_id = COALESCE(wahelp_user_id, $3),
                    last_inbound_at = GREATEST(last_inbound_at, $4),
                    updated_at = NOW()
                WHERE client_id = $1 AND channel = $2
                """,
                client_id,
                key,
                item.user_id,
                item.last_at,
            )
        flagged = bool(await conn.fetchval(
            "SELECT wahelp_requires_connection FROM clients WHERE id = $1 FOR NO KEY UPDATE",
            client_id,
        ))
        # Время одинаковое — остаётся нынешний основной.
        last = await conn.fetchrow(
            """
            SELECT channel, status, last_inbound_at, closed_at
            FROM client_channels
            WHERE client_id = $1 AND channel = ANY($2::text[]) AND last_inbound_at IS NOT NULL
            ORDER BY last_inbound_at DESC, status = 'priority' DESC
            LIMIT 1
            """,
            client_id,
            enabled,
        )
        if last is None:
            return not flagged
        # Старое сообщение закрытый мессенджер не возвращает (Р-35).
        if last["closed_at"] is not None and last["closed_at"] > last["last_inbound_at"]:
            return not flagged
        if flagged:
            issue_at = await conn.fetchval(
                """
                SELECT max(created_at) FROM wahelp_delivery_issues
                WHERE entity_kind = 'client' AND entity_id = $1
                """,
                client_id,
            )
            if issue_at is None or issue_at > last["last_inbound_at"]:
                return False
        elif last["status"] == "priority":
            return True
        await wahelp_dispatcher.mark_client_main_channel(
            conn,
            client_id,
            wahelp_dispatcher.KEY_TO_CHANNEL[last["channel"]],
            None,
            inbound_at=last["last_inbound_at"],
        )
        return True

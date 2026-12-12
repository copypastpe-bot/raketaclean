"""Отбор списка автообзвона: склейка лидов по телефону и выбор на день.

ТЗ 2026-12-12, задача 1. Чистые функции, без базы: кандидатов из базы рабочего
бота читает `store.load_candidates`, здесь только склейка и выбор.

Один человек бывает и в таблице лидов, и в карточке клиента со статусом «лид»
(их с 08.2026 заводит обмен с amoCRM), а в таблице лидов — ещё и дублями.
Звоним человеку один раз, поэтому ключ — 10 цифр телефона.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional

from adminbot.amo.fields import MOSCOW_TZ

KIND_FRESH = "fresh"
KIND_OLD = "old"
KIND_PHONES = "phones"

SOURCE_LEADS = "leads"
SOURCE_CARD = "card"
SOURCE_BOTH = "both"
SOURCE_MANUAL = "manual"

# «Свежий» лид из таблицы — обратившийся после большой загрузки из amoCRM
# в октябре 2025: у него настоящая дата. Карточка-лид свежая всегда.
FRESH_FROM = datetime(2025, 11, 1, tzinfo=MOSCOW_TZ)


@dataclass(frozen=True)
class Candidate:
    phone10: str
    source: str                    # leads | card | both | manual
    lead_id: Optional[int]         # public.leads.id
    client_id: Optional[int]       # public.clients.id (карточка-лид)
    name: Optional[str]
    created_at: datetime
    fresh: bool


def merge(rows: Iterable[Candidate]) -> list[Candidate]:
    """Склеить кандидатов с одним телефоном в одного.

    Из таблицы и карточки — `source='both'` и оба номера записей; свежий, если
    свежий хоть один; дата — позднейшая. Номера записей и имя — от самой новой
    строки, где они есть.
    """
    groups: dict[str, list[Candidate]] = {}
    for row in rows:
        groups.setdefault(row.phone10, []).append(row)

    merged = []
    for phone10, group in groups.items():
        group.sort(key=lambda c: c.created_at, reverse=True)
        sources = {c.source for c in group}
        merged.append(Candidate(
            phone10=phone10,
            source=sources.pop() if len(sources) == 1 else SOURCE_BOTH,
            lead_id=next((c.lead_id for c in group if c.lead_id is not None), None),
            client_id=next((c.client_id for c in group if c.client_id is not None), None),
            name=next((c.name for c in group if c.name), None),
            created_at=group[0].created_at,
            fresh=any(c.fresh for c in group),
        ))
    return merged


def pick(cands: Iterable[Candidate], *, excluded: set[str], kind: str, count: int,
         rng: random.Random) -> list[Candidate]:
    """Выбрать на день: свежие — с самых новых, старые — случайно.

    `excluded` — телефоны, которым уже звонили. Просят больше, чем есть, —
    отдаём всё, что есть.
    """
    pool = [c for c in cands if c.phone10 not in excluded]
    count = max(count, 0)
    if kind == KIND_FRESH:
        fresh = sorted((c for c in pool if c.fresh),
                       key=lambda c: (c.created_at, c.phone10), reverse=True)
        return fresh[:count]
    if kind == KIND_OLD:
        # Порядок до выбора — по телефону: одно зерно даёт один выбор, в каком
        # бы порядке ни пришли строки из базы.
        old = sorted((c for c in pool if not c.fresh), key=lambda c: c.phone10)
        return rng.sample(old, min(count, len(old)))
    raise ValueError(f"Неизвестный вид заказа дня для отбора: {kind!r}")

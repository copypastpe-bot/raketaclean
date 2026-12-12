"""Отбор списка автообзвона: склейка по телефону и выбор на день (ТЗ 2026-12-12, задача 1).

Чистые тесты, без базы. Телефоны выдуманные (`999000000N`).
"""

import random
from datetime import datetime, timedelta, timezone

from adminbot.leadcall.select import Candidate, merge, pick

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _cand(phone10, *, source="leads", lead_id=None, client_id=None, name=None,
          days_ago=0, fresh=True):
    return Candidate(phone10=phone10, source=source, lead_id=lead_id, client_id=client_id,
                     name=name, created_at=BASE - timedelta(days=days_ago), fresh=fresh)


def test_merge_by_phone_one_candidate():
    """Один человек в таблице лидов и в карточке-лиде — один кандидат, оба номера записей."""
    lead = _cand("9990000001", source="leads", lead_id=11, name="Ирина", days_ago=400,
                 fresh=False)
    card = _cand("9990000001", source="card", client_id=22, days_ago=3, fresh=True)
    other = _cand("9990000002", source="leads", lead_id=12)

    merged = merge([lead, card, other])

    assert len(merged) == 2
    one = next(c for c in merged if c.phone10 == "9990000001")
    assert one.source == "both"
    assert (one.lead_id, one.client_id) == (11, 22)
    assert one.fresh is True                                   # свежий хоть один
    assert one.created_at == card.created_at                   # позднейший
    assert one.name == "Ирина"


def test_fresh_newest_first():
    cands = [_cand("9990000001", days_ago=5), _cand("9990000002", days_ago=1),
             _cand("9990000003", days_ago=3), _cand("9990000004", days_ago=0, fresh=False)]

    chosen = pick(cands, excluded=set(), kind="fresh", count=2, rng=random.Random(1))

    assert [c.phone10 for c in chosen] == ["9990000002", "9990000003"]


def test_old_random_but_seeded():
    cands = [_cand(f"99900000{n:02d}", fresh=False, days_ago=400) for n in range(1, 21)]
    cands += [_cand("9990000099", fresh=True)]

    first = pick(cands, excluded=set(), kind="old", count=5, rng=random.Random(1))
    second = pick(list(reversed(cands)), excluded=set(), kind="old", count=5,
                  rng=random.Random(1))

    assert [c.phone10 for c in first] == [c.phone10 for c in second]
    assert len(first) == 5
    assert all(not c.fresh for c in first)


def test_excluded_phone_dropped():
    cands = [_cand("9990000001", days_ago=0), _cand("9990000002", days_ago=1)]

    chosen = pick(cands, excluded={"9990000001"}, kind="fresh", count=5,
                  rng=random.Random(1))

    assert [c.phone10 for c in chosen] == ["9990000002"]


def test_count_larger_than_pool():
    cands = [_cand("9990000001", fresh=False), _cand("9990000002", fresh=False),
             _cand("9990000003", fresh=True)]

    old = pick(cands, excluded=set(), kind="old", count=100, rng=random.Random(1))
    fresh = pick(cands, excluded=set(), kind="fresh", count=100, rng=random.Random(1))

    assert sorted(c.phone10 for c in old) == ["9990000001", "9990000002"]
    assert [c.phone10 for c in fresh] == ["9990000003"]

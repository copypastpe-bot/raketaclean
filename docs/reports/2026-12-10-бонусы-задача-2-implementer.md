# Отчёт исполнителя: ТЗ сгорания бонусов, задача 2

Дата: 2026-12-10. Роль: implementer (Opus). Ветка `bonus-burn-fix`, старт с `b26c707` (сверено).
ТЗ: `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 2.

## Что сделано

- `loyalty/store.py` (новый):
  - `load_ledger(conn, client_id)`, `load_all_ledgers(conn)` — один запрос, строки без `client_id` пропускаются;
    `happened_at = COALESCE(happened_at, created_at)`, `reason` NULL → `''`, `meta` из строки разбирается в dict;
    `order_id`: столбец, если заполнен; иначе для `meta.source` ∈ {`cleaning`, `cleaning_cancel`} — минус номер
    из `meta.order_id` (решение R5 координатора); иначе `None`.
  - `settle_client(conn, client_id, now, rows=None)`: к сжиганию = сумма `delta` журнала − `compute_state(rows, now).balance`;
    больше нуля — одна строка `expire` (`delta=-сумма`, `happened_at=created_at=now`,
    `meta={'rule':'ledger','sources':[номера из burned]}`) и карточка `GREATEST(COALESCE(bonus_balance,0) - сумма, 0)`;
    иначе ничего не пишет и возвращает 0.
- `bot.py`:
  - импорт `compute_state`, `next_burn`, `load_all_ledgers`, `load_ledger`, `settle_client` после импорта `crm`;
  - `_get_next_bonus_expire_date` — та же подпись, дата из `next_burn` по журналу клиента на текущий момент;
  - `_accrue_birthday_bonuses` — убраны `_consume_expired_portion` и всё про `expire_needed`/`current_balance`;
    после записи подарка и карточки — `settle_client` этому клиенту, затем баланс с карточки идёт
    в `_enqueue_bonus_change` и `_schedule_birthday_congrats`; третье значение — сколько клиентов потеряли
    старый подарок (settle вернул > 0);
  - `_expire_old_bonuses` — `now` берётся до чтения журнала, обход `load_all_ledgers`, `settle_client` каждому;
    тип ответа `(int, list[str])` прежний; вызов `_enqueue_bonus_change` прежний (см. «Принял сам»);
  - `run_birthday_jobs` не тронут (порядок «сначала сгорание» сохранён).
- `bot.py.map.md` — номера пересчитаны скриптом по всему файлу (сдвиги: 0 у 13 строк, +2 у 15, −7 у 169, −66 у 1,
  −98 у 292), шапка: дата, строк 14923, запись «Обновлено 2026-12-10». Новых функций нет, объявлений 490.
- `tests/test_bonus_settle.py` (новый, живая база, схема `bonus_settle_test`): 8 тестов — четыре из ТЗ
  (`test_settle_burns_only_unspent`, `test_settle_is_idempotent`, `test_settle_never_makes_card_negative`,
  `test_birthday_congrats_balance_without_old_gift`) и четыре сверх списка ТЗ, на те же изменения:
  `test_cleaning_cancel_reversal_takes_same_cleaning_first` (R5 координатора),
  `test_load_all_ledgers_groups_by_client_and_skips_no_client`, `test_expire_old_bonuses_settles_every_client`,
  `test_next_expire_date_skips_spent_lot`.
- В ТЗ под задачей 2 — «Выполнено: 2026-12-10, implementer (Opus), коммит d6f46ea».

## Коммиты

- `0579535` Бонусы: журнал из базы и запись честного сгорания (задача 2 ТЗ сгорания)
- `d6f46ea` Бонусы: ежедневное сгорание и подарок ко дню рождения на расчёте по журналу (задача 2 ТЗ сгорания)
- `674d0a3` ТЗ сгорания бонусов: задача 2 выполнена

## Проверка

Команда точечного прогона — из ТЗ (`TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/raketaclean_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv-wahelp/bin/python -m pytest …`).

RED 1 — тесты написаны, модуля нет:

```
tests/test_bonus_settle.py:24: in <module>
    from loyalty.store import load_all_ledgers, load_ledger, settle_client
E   ModuleNotFoundError: No module named 'loyalty.store'
ERROR tests/test_bonus_settle.py
1 error in 1.67s
```

RED 2 — `loyalty/store.py` написан, `bot.py` ещё старый (тесты модуля зелёные, тесты бота падают на старом поведении):

```
E       AssertionError: {'reason': 'birthday_refresh', 'expires_source': '1'} != {'rule': 'ledger', 'sources': [1]}
E       AssertionError: 100 != 300
E       AssertionError: datetime.datetime(2026, 12, 20, 10, 59, 3, 590180, tzinfo=datetime.timezone.utc) != datetime.datetime(2027, 1, 19, 10, 59, 3, 590180, tzinfo=datetime.timezone.utc)
FAILED tests/test_bonus_settle.py::BonusSettleTests::test_birthday_congrats_balance_without_old_gift
FAILED tests/test_bonus_settle.py::BonusSettleTests::test_expire_old_bonuses_settles_every_client
FAILED tests/test_bonus_settle.py::BonusSettleTests::test_next_expire_date_skips_spent_lot
3 failed, 5 passed in 2.13s
```

(старый робот сжёг всё начисление 500 вместо несъеденных 300 → карточка 100; старая дата сгорания — у уже
потраченного начисления.)

GREEN — точечно, после правки `bot.py`:

```
tests/test_bonus_settle.py tests/test_birthday_jobs_order.py tests/test_bonus_ledger.py
24 passed in 2.67s
```

```
test_birthday_congrats_balance_without_old_gift PASSED
test_cleaning_cancel_reversal_takes_same_cleaning_first PASSED
test_expire_old_bonuses_settles_every_client PASSED
test_load_all_ledgers_groups_by_client_and_skips_no_client PASSED
test_next_expire_date_skips_spent_lot PASSED
test_settle_burns_only_unspent PASSED
test_settle_is_idempotent PASSED
test_settle_never_makes_card_negative PASSED
8 passed in 2.34s
```

Полный прогон один раз перед коммитом кода (на старте ветки 809, плюс 8 новых):

```
817 passed, 441 subtests passed in 47.57s
```

## Принял сам

- `settle_client` пишет строку сгорания и карточку в одной транзакции (`conn.transaction()`; внутри чужой
  транзакции это точка сохранения).
- `settle_client` вместе с балансом ставит карточке `last_updated = NOW()` — как делал старый робот.
- `meta` строки сгорания собирается в SQL (`jsonb_build_object(..., $4::bigint[])`), как в остальном коде, —
  не зависит от того, есть ли у пула кодек jsonb (его нет: `asyncpg.create_pool(dsn=DB_DSN, min_size=1, max_size=5)`).
- `_expire_old_bonuses`: вызов `_enqueue_bonus_change` оставлен «как есть» по смыслу — `delta=-min(карточка, сожжено)`,
  `balance_after=max(0, карточка − сожжено)`; карточку читаем перед `settle_client` (один запрос на клиента, как
  раньше на начисление). Если карточка уже 0, уведомление не уходит (`_enqueue_bonus_change` молчит на `delta == 0`),
  а строка сгорания в журнал всё равно пишется. Сейчас уведомления выключены (`BONUS_CHANGE_NOTIFICATIONS_ENABLED = False`).
- Счётчик `expired` теперь — число клиентов, у которых что-то сгорело (раньше — число сгоревших начислений);
  в отчёте владельцу он идёт в «Списано по сроку».
- В `_accrue_birthday_bonuses` момент для `settle_client` — `datetime.now(timezone.utc)` сразу после записи подарка;
  «потерял старый подарок» = `settle_client` вернул больше нуля (в этот момент гореть больше нечему: обычное
  сгорание прошло перед ним в `run_birthday_jobs`).
- В `run_birthday_jobs` имя переменной `refresh_expired` не менял — функцию не трогал.
- Четыре теста сверх списка ТЗ (перечислены выше): закрепляют решение R5 и проводку в `bot.py`.
- `test_birthday_congrats_balance_without_old_gift` проверяет и строку сгорания (`meta` с `rule: ledger` и номером
  старого подарка): по одним суммам старый код этот тест тоже проходил — его «обновление подарка» давало те же 300.

## Не сделано

- Ничего из задачи 2 не осталось. Задачи 3–6 не трогал.

## Заметил, но не трогал

- Образец координатора исключает строку `bonus_transactions` 776 (начисление 2147483647 «при загрузке базы»,
  `GARBAGE = {776}`); ТЗ и `loyalty/store.py` её не исключают. Если у этой строки есть клиент и прошедший срок,
  `settle_client` попробует сжечь ~2,1 млрд: строка с такой `delta` либо обнулит карточку, либо упадёт на
  переполнении `integer` (тогда ошибка в отчёте, карточка цела — транзакция откатится). Проверить на проде до
  выкатки (задача 6): клиент, срок и причина строки 776.
- Первый ежедневный запуск после выкатки сожжёт разом всё честно сгоревшее, что старый робот пропустил (например,
  он молчал, когда карточка была 0, — теперь строка сгорания пишется). Сколько таких клиентов и строк — стоит
  посмотреть на репетиции.
- `scripts/run_birthday_backfill.py` сам пишет сгорание по старому правилу (`expires_source`, строки 83 и 103).
  Если его запустить, он сожжёт по-старому.
- `compute_state` обрабатывает и строки позже `as_of` (не отсекает их) — свойство `loyalty/ledger.py` из задачи 1;
  в ежедневном запуске окно для этого — доли секунды между взятием `now` и чтением журнала.

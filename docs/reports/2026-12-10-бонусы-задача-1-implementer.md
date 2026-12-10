# Отчёт: задача 1 ТЗ «честное сгорание бонусов» — расчёт остатков по журналу

Исполнитель: implementer (Opus), 2026-12-10. ТЗ: `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 1.
Старт: ветка `bonus-burn-fix`, HEAD `8aa17e8` — совпал с промптом.

Статус: DONE_WITH_CONCERNS (код и тесты готовы, сомнения — в последнем разделе, к задаче 4).

## Что сделано

- `loyalty/__init__.py` — пакет (одна строка описания).
- `loyalty/ledger.py` (~130 строк, карта не нужна):
  - `LedgerRow` (frozen), `Lot`, `LedgerState` — поля ровно как в ТЗ, без значений по умолчанию;
  - `MOSCOW_TZ = ZoneInfo("Europe/Moscow")` — как в `bot.py:381` (сам `bot.py` не импортируется);
  - `compute_state(rows, as_of)` — правила образца `2026-12-10-бонусы-пересчёт-образец.py` плюс три уточнения:
    порядок `(happened_at, id)`; перед каждой строкой сгорает остаток с `expires_at <= happened_at`, в конце —
    с `expires_at <= as_of`; `expire`/`correction` пропускаются; `reset` — при любой delta, в том числе 0 (R1):
    все прежние пачки обнуляются без записи в `burned` (R4), `uncovered = 0`, одна пачка на `meta['balance']`
    со сроком строки; прочие строки с delta 0 ничего не делают; `birthday` сначала сжигает остаток прежних
    подарков (это сгорание попадает в `burned`, R4); трата — ближайший срок первым, без срока последними,
    при равенстве по номеру; `reversal` с `order_id` сначала берёт пачки того же заказа; нехватка копится
    в `uncovered`; строки позже `as_of` не отбрасываются (R3);
  - `next_burn(state)` — `(сумма остатков пачек, сгорающих в московский день самого раннего срока,
    самый ранний expires_at)` или `None` (R2).
- `tests/test_bonus_ledger.py` — 12 тестов без базы: все 11 из списка ТЗ плюс `test_next_burn_sums_one_moscow_day`.
- Отметка «Выполнено» под задачей 1 в ТЗ.

## Коммиты

- `11b2e42` Бонусы: расчёт остатков по журналу (задача 1 ТЗ сгорания)
- `fec6a5d` ТЗ сгорания бонусов: задача 1 выполнена

## Проверка (реальный вывод)

Команда точечного прогона из ТЗ:
`TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/raketaclean_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv-wahelp/bin/python -m pytest tests/test_bonus_ledger.py -q 2>&1 | tail -5`

RED (тесты написаны, модуля нет):

```
tests/test_bonus_ledger.py:15: in <module>
    from loyalty.ledger import LedgerRow, compute_state, next_burn
E   ModuleNotFoundError: No module named 'loyalty'
=========================== short test summary info ============================
ERROR tests/test_bonus_ledger.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.08s
```

GREEN (после кода и после усиления двух тестов):

```
............                                                             [100%]
12 passed in 0.02s
```

Проверка, что тесты ловят нарушения правил: копия модуля во временной папке с одной намеренной порчей,
прогон тестов против неё (рабочие файлы не трогались). Первый круг:

```
== трата после начисления при равном времени
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_same_order_spend_before_accrual
== без приоритета заказа при снятии
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_reversal_takes_same_order_first
== подарок копится
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_birthday_gift_does_not_stack
== строки expire учитываются
FAILED ...test_double_birthday_burn_not_repeated / test_expire_rows_ignored / test_spent_bonuses_do_not_burn
== трата по номеру, а не по сроку
12 passed in 0.01s
== день сгорания не по Москве
12 passed in 0.01s
== сброс не обнуляет историю
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_reset_replaces_history
== сброс не обнуляет недостачу
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_reset_replaces_history
```

Две порчи прошли незамеченными: в истории ТЗ для `test_spend_takes_nearest_expiry_first` порядок номеров
совпадает с порядком сроков, а в `test_next_burn_sums_one_moscow_day` сроки были заданы сразу московским
временем. Тесты усилены (см. «Принял сам»), повторный прогон этих двух порч:

```
== трата по номеру, а не по сроку
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_spend_takes_nearest_expiry_first
1 failed, 11 passed in 0.03s
== день сгорания не по Москве
FAILED tests/test_bonus_ledger.py::BonusLedgerTests::test_next_burn_sums_one_moscow_day
1 failed, 11 passed in 0.03s
```

Полный прогон `tests/ -q` перед последним коммитом (до работы было 795):

```
807 passed, 441 subtests passed in 47.00s
```

## Принял сам

- В `test_same_order_spend_before_accrual` к проверке из ТЗ (остаток 496 на 12.11.2025) добавлена вторая:
  та же история без подарка — трата 1465 не берёт 496 этого же заказа, недостача 300. В исходной истории
  трату полностью покрывают 300 + 1165 при любом порядке строк, и проверка ТЗ правило не держала.
  Строки в тест переданы в обратном порядке, чтобы держать сортировку по `(happened_at, id)`.
- В `test_spend_takes_nearest_expiry_first` добавлена проверка «позднее начисление с ранним сроком тратится
  первым» (+500 до 01.01.2027, затем +300 promo до 01.03.2026, трата 300 → остаток 500, ничего не сгорело).
- Добавлен тест сверх списка ТЗ: `test_next_burn_sums_one_moscow_day` — сумма за один московский день
  и граница дня (сроки заданы в UTC, 00:30 МСК следующего дня в сумму не входит).
- В нескольких тестах дополнительно сверяется `burned` и состав живых пачек (по R4).
- `burned` — только положительные суммы, в порядке сгорания; одна пачка сгорает не больше одного раза.
- Время строк в тестах — 12:00 МСК (точное время настоящих строк в ТЗ не дано).
- Имена внутри модуля: `IGNORED_REASONS`, `_spend_order`, `_take`.

## Что не сделано и почему

- Задачи 2–5 — не моя задача.
- Карта функций не заводилась: `loyalty/ledger.py` короче 500 строк; `bot.py` не менялся.

## Что заметил, но трогать не стал

- Пачка из строки `reset` имеет `reason='reset'`, а не `birthday`. Если в исправленный остаток клиента входит
  непотраченный подарок, следующий день рождения эту часть не сожжёт (правило «подарок не копится» её
  не видит), и у всего остатка после сброса один срок. Так требует ТЗ («одно начисление на meta['balance']
  со сроком строки»); последствие — к решению координатора при задаче 4.
- `reset` без `meta['balance']` падает с `KeyError` — намеренно громко; задаче 4 писать `balance` всегда.
- Расчёт сравнивает даты: смесь дат с поясом и без пояса даст `TypeError`. Строки из `timestamptz` приходят
  с поясом; `as_of` в задачах 2 и 5 тоже должен быть с поясом.
- Недостача (`uncovered`) не гасится последующими начислениями — так в образце; новое начисление после
  непокрытой траты целиком живое.

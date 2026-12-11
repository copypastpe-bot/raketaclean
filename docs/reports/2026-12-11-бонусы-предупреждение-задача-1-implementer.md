# 2026-12-11 — задача 1 ТЗ «предупреждение о сгорании»: отчёт исполнителя

Роль: `implementer` (Opus). ТЗ: `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 1.
Ветка `bonus-burn-warning`, старт с `616816e`. Отчёт — как сдан, без правок.

## Что сделано

- `loyalty/burn_warning.py` по интерфейсу ТЗ: `WARN_DAYS_AHEAD = 5`,
  `NEVER_WARN_REASONS = frozenset({"lead_autocall"})`, `DueBurn(burn_date, amount, lot_ids)`,
  `warning_window(last_run_day, today)` по формуле шага 4, `due_burns(rows, as_of, *, window, has_birthday)`
  поверх `compute_state`; дата сгорания — `expires_at.astimezone(MOSCOW_TZ).date()`; подарок ДР
  пропускается при `has_birthday=True`, `lead_autocall` — всегда; одна запись на дату, даты по
  возрастанию, нулевые суммы не возвращаются.
- `tests/test_bonus_burn_warning.py`: 5 тестов окна (шаг 1) и 8 тестов отбора (шаг 2) с именами из ТЗ,
  в том числе `test_burn_date_is_moscow_date` (слабое место №1).
- Шаги 1–5 задачи 1 отмечены в ТЗ.

## Коммит

- `c482dd0` «Бонусы: расчёт предупреждения о сгорании (задача 1 ТЗ 2026-12-11)» — модуль, тест, ТЗ.

## Проверка

- До модуля: `ModuleNotFoundError: No module named 'loyalty.burn_warning'`, `1 error`.
- Свои тесты вместе с `tests/test_bonus_ledger.py`: `27 passed`.
- Полный прогон рабочего бота: `866 passed, 441 subtests passed in 40.86s` (было 853, +13).

## Принял сам (внутреннее)

- `lot_ids` внутри даты отсортированы по возрастанию.
- В `test_manual_and_reset_lots_warned` строка `reset` раньше `manual_adjustment`: `reset` стирает историю
  до себя. Ожидаемая сумма 150 (50 + 100).
- Отдельной проверки «остаток порции > 0» нет: `compute_state` отдаёт только живые порции.

## Заметил, но не трогал

- Незакоммиченные в тот момент файлы параллельной задачи 4 в `raketa-admin-bot/`.

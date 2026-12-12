# Отчёт исполнителя: задача 4 ТЗ 2026-12-12 (автообзвон лидов, рабочий бот)

Дата: 2026-12-12. Исполнитель: `implementer` (Opus 5.5). Ветка `lead-autocall`, старт с `faeffb5`
(сверено `git rev-parse --short HEAD`).

Статус: DONE.

## Что сделано

Рабочий бот раз в минуту (при `LEADCALL_APPLY_ENABLED=1`) читает итоги звонков админ-бота
и делает то, что админ-боту нельзя: нажал «1» — карточка клиента (новая — со статусом `lead`)
и 1000 бонусов до 15.01; нажал «2» — «стоп» лиду из таблицы лидов, карточку клиента не метит.
Каждый звонок обрабатывается один раз: отметка «обработан» пишется в той же транзакции, что
и бонусы, поэтому повтор прохода или падение бота посередине второго бонуса не дают.

- `app/migrations/0021_leadcall_applied.sql` — таблица `leadcall_applied` (`call_id` PK,
  `action` bonus|stop|skip, `client_id`, `applied_at`, `note`), `GRANT SELECT … TO adminbot`
  в блоке `DO $$ … IF EXISTS role`.
- `loyalty/leadcall.py` — `LEADCALL_BONUS = 1000`,
  `LEADCALL_BONUS_EXPIRES_AT = 2027-01-15 23:59:59 МСК`, `apply_leadcall_bonus(...) -> client_id`,
  `apply_leadcall_stop(...) -> 'stop'|'skip'`, `card_name()` (7 и больше цифр в имени — `NULL`).
  Порядок начисления — как в `apply_manual_bonus`: `settle_client` → карточка `FOR UPDATE` →
  строка `bonus_transactions` вида `lead_autocall` с `meta {"source":"leadcall","call_id","label"}` →
  карточка + 1000. `loyalty/ledger.py` и `loyalty/store.py` не менялись.
- `bot.py` — импорт; выключатель `LEADCALL_APPLY_ENABLED` (по умолчанию 0) и
  `LEADCALL_APPLY_INTERVAL_SEC = 60` после `BONUS_BURN_WARNINGS_ENABLED`; глобальная
  `leadcall_apply_task`; после `run_address_backfill` — `LEADCALL_CALLS_SOURCE`,
  `LEADCALL_DAYS_SOURCE` и `run_leadcall_apply(now=None)`; запуск в `main` после
  `address_backfill`, только при включённом выключателе. В журнале телефон маской
  `mask_phone_last4`; сбой строки — `logger.warning`, следующая строка обрабатывается.
- `bot.py.map.md` — шапка, запись «Обновлено 2026-12-12», строка `run_leadcall_apply`,
  номера пересчитаны по всему файлу скриптом (498 объявлений = 498 строк таблицы).
- `docs/deploy.md` — строка о `LEADCALL_APPLY_ENABLED` рядом с `BONUS_BURN_WARNINGS_ENABLED`
  (по умолчанию 0, нужна миграция 0021 и миграция админ-бота 023, только число без комментария).
- Тесты: `tests/test_ledger_lead_autocall.py` (2, чистые), `tests/test_leadcall_apply.py`
  (6, живая тестовая база, своя схема `leadcall_apply_test`, `leadcall_applied` — файлом
  миграции 0021, таблицы админ-бота — свои с теми же колонками).
- ТЗ `docs/plans/2026-12-12-автообзвон-лидов.md`: шаги задачи 4 отмечены `- [x]`.

## Коммиты

- `9802823` Автообзвон лидов: тесты рабочего бота — карточка, 1000 бонусов, «стоп» лида (задача 4 ТЗ 2026-12-12)
- `c961711` Автообзвон лидов: рабочий бот применяет итоги звонков — карточка, 1000 бонусов, «стоп» лида (задача 4 ТЗ 2026-12-12)
- `c0739f8` ТЗ 2026-12-12: шаги задачи 4 отмечены выполненными
- отчёт — отдельным коммитом «Отчёт исполнителя: задача 4 ТЗ 2026-12-12»

## Проверка

Тестов рабочего бота до работы: `892 tests collected in 1.78s` (`pytest tests --collect-only`).

RED (тесты до кода):

```
E   ModuleNotFoundError: No module named 'loyalty.leadcall'
ERROR tests/test_ledger_lead_autocall.py
ERROR tests/test_leadcall_apply.py
!!!!!!!!!!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!!!!!!!!!!!
2 errors in 1.72s
```

GREEN (точечно, `TEST_DB_DSN=…/raketaclean_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv-wahelp/bin/python -m pytest tests/test_ledger_lead_autocall.py tests/test_leadcall_apply.py -q`):

```
........                                                                 [100%]
8 passed in 2.63s
```

Полный прогон рабочего бота перед коммитом кода (`… -m pytest tests -q`):

```
900 passed, 441 subtests passed in 55.00s
```

892 + 8 новых = 900, пропусков нет. Python 3.10 локально нет — совместимость проверена глазами:
новых конструкций 3.11+ нет (`X | None` только в аннотациях, `from __future__ import annotations`
в `loyalty/leadcall.py`).

Что держат тесты сверх названий из ТЗ (вложено в те же тесты): выключатель выключен — проход
ничего не пишет; итог `answered` проход не трогает; сбой первой строки (подделка `settle_client`
падает) — карточки и бонуса нет, вторая строка обработана, следующий проход доделывает первую,
третий ничего не удваивает; прямой повторный вызов `apply_leadcall_bonus` по тому же звонку
возвращает ту же карточку без второго бонуса; «2» без лида — карточка не тронута
(`promo_opt_out`, `status`, `last_updated`).

## Принял сам

1. Вторая константа `LEADCALL_DAYS_SOURCE = "adminbot.leadcall_days"` — метка дня берётся
   соединением с ней; в ТЗ названа только `LEADCALL_CALLS_SOURCE`, без второй тесты не подменят
   таблицу дней.
2. `LEADCALL_APPLY_INTERVAL_SEC = 60` — константа, не переменная окружения.
3. Отметка `leadcall_applied` заводится первой (`INSERT … ON CONFLICT (call_id) DO NOTHING`)
   в той же транзакции; уже есть — функция ничего не пишет и возвращает прежние `client_id` /
   `action`. Отметку пишут сами функции `loyalty/leadcall.py` (у них в подписи `call_id`), не цикл.
4. Несколько карточек с одинаковыми последними 10 цифрами телефона — берётся с меньшим `id`.
5. Пустое или из пробелов имя — `NULL`, как имя с цифрами.
6. В `INSERT INTO clients` — `'+7' || $2::text` (приведение типа к тексту для asyncpg).
7. `run_leadcall_apply(now=None)` — параметр времени для тестов, как у `run_order_close_reminders`.
8. `leadcall_applied.action` — `NOT NULL` с проверкой `bonus|stop|skip`.
9. Сбой строки — `logger.warning` с текстом ошибки, без трассировки (как в сторожe проведения).
10. Остановка задачи при выходе бота не добавлена — как у соседней `address_backfill_task`.

## Что не сделано

Всё по задаче 4 сделано. Миграция 0021 на сервере не накатывалась, выключатель не включался —
это задача 7 (координатор).

## Что заметил, но не трогал

- «2», а `lead_id` указывает на лида, которого уже нет в `leads`: `UPDATE` ничего не меняет,
  отметка всё равно `stop`. ТЗ этот случай не разбирает.
- При нажатии «1» карточка ищется только по телефону, `client_id` из строки звонка
  (`source='card'/'both'`) не используется — так в ТЗ.
- В проектном `CLAUDE.md` длина `bot.py` указана 14971 строка; сейчас 15471.
- Параллельный исполнитель держит незакоммиченные `raketa-admin-bot/adminbot/leadcall/crm.py`
  и `raketa-admin-bot/tests/test_leadcall_crm.py` — не трогал.

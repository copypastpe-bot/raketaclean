# Таблица обзвона, задача 1: хранилище кампаний и перенос декабря — отчёт исполнителя

Дата: 2026-12-14. Роль: implementer (Opus). Ветка `leadcall-table`, worktree
`.worktrees/leadcall-table`, старт с `a788ce5` (сверено `git rev-parse --short HEAD`).
ТЗ: `docs/plans/2026-12-14-таблица-обзвона.md`, задача 1. Статус: DONE_WITH_CONCERNS (сомнения ниже,
код и тесты готовы).

## Что сделано

- `raketa-admin-bot/migrations/024_leadcall_campaigns.sql`, повторный запуск безопасен:
  - `adminbot.leadcall_campaigns` с полями из ТЗ; `name` UNIQUE, `status` active|stopped.
  - `adminbot.leadcall_skip_days`, засеяны 9 дат с 31.12.2026 по 08.01.2027 (`ON CONFLICT DO NOTHING`,
    примечание «новогодние праздники»).
  - `adminbot.leadcall_pauses` и частичный уникальный индекс `uq_leadcall_pauses_active`
    (`((true)) WHERE resumed_at IS NULL`): активная пауза может быть только одна.
  - `leadcall_days`: `campaign_id` (FK на кампанию), `skipped_count int NOT NULL DEFAULT 0`,
    `label DEFAULT ''`.
  - `leadcall_calls`: `probe boolean NOT NULL DEFAULT false`, `skip_reason text`. Проверка статуса
    дополнена `skipped`, `removed`, `expired`. Имя ограничения взято из базы (`pg_constraint` тестовой
    базы: `leadcall_calls_status_check`). Ограничение меняется в DO-блоке, только если в нём ещё нет новых
    статусов. Drop и add идут одним `ALTER`. DROP без `IF EXISTS`: если на сервере имя другое, выкат
    остановится с ошибкой, а не оставит старую проверку молча.
  - Снят `uq_leadcall_calls_phone`, создан `uq_leadcall_calls_phone_called` с условием, дословно как в ТЗ.
  - Перенос. Создаётся пробная кампания `Проба владельца 13.12`, но только если есть заказ
    `id = 2 AND kind = 'phones' AND count = 1` без кампании. Строки заказа №2 получают `probe = true`.
    Остальным заказам без кампании заводится по кампании на каждую разную `label` (`ON CONFLICT (name) DO
    NOTHING`). Предложение у всех декабрьское: `raketa-1000_v3.wav`, 1000, `2027-01-15 23:59:59+03`,
    `2026-12-31`. Затем `campaign_id SET NOT NULL`. Перенос трогает только порции с `campaign_id IS NULL`
    и не зависит от числа заказов.
  - Представление `adminbot.leadcall_table`. Колонки: `call_id, phone10, campaign_id, campaign, audio,
    bonus, bonus_expires_at, call_until, probe` (у кампании), `day_id, queued_at` (у порции), `status,
    skip_reason, started_at, answered, digit, outcome, deal_id, metka_status`.
  - Права по ТЗ (если роли есть): `bot` — SELECT на кампании; `admin` — SELECT/INSERT на кампании
    и USAGE на их последовательность, UPDATE (status, stopped_at), SELECT/INSERT/DELETE на дни
    «не звоним», SELECT/UPDATE (resumed_at) на паузы, SELECT на `leadcall_table`.
  - Шапка: команды агента (новая кампания, порция `fresh`/`phones`, снять кампанию, снять паузу,
    добавить/убрать день «не звоним», посмотреть таблицу).
- `raketa-admin-bot/adminbot/leadcall/store.py`:
  - `LeadcallCampaign(id, name, audio, bonus, bonus_expires_at, call_until, probe, status)`;
  - `LeadcallDay.campaign`: `new_days` читает кампанию через JOIN. Поле `label` осталось, на нём
    держатся тексты `days.py` до задачи 2;
  - `LeadcallCall.campaign_id / probe / queued_at` (`queued_at` — `created_at` порции);
    `active_call` и `next_planned` читают их через JOIN с порцией;
  - `LeadcallCrmCall.label`: теперь это название кампании; добавлены `bonus` и `bonus_expires_at`
    (JOIN с кампанией);
  - `store.campaign(campaign_id) -> LeadcallCampaign`; если кампании нет — `LookupError`;
  - `called_phones()` по правилу «звонили»: `CALLED_STATUSES` и `NOT probe`.
- Тесты `raketa-admin-bot/tests/test_leadcall_store.py`: `test_migration_024_twice`,
  `test_backfill_december`, `test_probe_ignores_ban_index`, `test_called_phones_excludes_skipped`
  и мой дополнительный `test_store_reads_campaign`. Помощник `_day` теперь заводит кампанию,
  добавлены помощники `_campaign` и `_insert_call`.
- Чинил то, что неизбежно ломалось: после 024 порцию без `campaign_id` не вставить, поэтому в
  `tests/test_leadcall_engine.py`, `tests/test_leadcall_crm.py` и `tests/test_leadcall_report.py`
  помощник `_day` сначала заводит кампанию с именем метки (`_CAMPAIGN_SQL`). Сами тесты не менялись.
  До правки в этих трёх файлах падало 47 тестов из 48.

## Коммиты

- `0d1fd5a` Автообзвон: кампании, дни «не звоним», пауза и перенос декабря (миграция 024)
- `f13531d` ТЗ таблицы обзвона: задача 1 выполнена
- этот отчёт — следующий коммит

## Проверка (реальный вывод)

Число тестов до работы: `pytest --collect-only -q` → `1508 tests collected in 3.39s`; четыре файла
leadcall (store, engine, crm, report) → `58 passed in 5.25s`.

- Новые тесты до кода (красные, как и должно быть): `11 failed, 4 passed in 2.08s`.
- `tests/test_leadcall_store.py` после кода: `15 passed in 1.76s`.
- Три соседних файла сразу после миграции, до правки помощников: `47 failed, 1 passed in 7.07s`.
- После правки помощников, четыре файла leadcall: `63 passed in 6.13s`.
- Полный прогон админ-бота: `1504 passed, 9 skipped in 23.54s`. Пропуски — 9 тестов
  `tests/test_carpet_report.py` с причиной `CARPET_FIXTURES_DIR не задан`, к задаче отношения не имеют.
- Миграции через `psql -v ON_ERROR_STOP=1 -q -f`, как в `deploy/update.sh`: все файлы два прохода
  подряд на чистой схеме, вывод `pass 1 done`, `pass 2 done`. После них 9 дней «не звоним», индексы
  `uq_leadcall_calls_phone_called` и `uq_leadcall_pauses_active`, проверка статуса с `skipped`,
  `removed`, `expired`.
- Пауза: две активные в одной транзакции дают
  `ERROR: duplicate key value violates unique constraint "uq_leadcall_pauses_active"`. Одна активная
  и две снятые проходят (`count 3`).
- Команды агента из шапки проверены под ролью `admin`. Роли `admin` локально нет, поэтому её
  временно завели внутри транзакции с `ROLLBACK`: `CREATE ROLE admin`, `GRANT USAGE ON SCHEMA`,
  затем 023 и 024. Вставка кампании, порции `phones` и `fresh`, снятие кампании, снятие паузы,
  добавление и удаление дня, чтение `leadcall_table` — всё без ошибок. После отката роли нет
  (`count = 0`).

## Самопроверка по ТЗ

- Поля и имена из «Интерфейсов» совпадают дословно; статусы `skipped|removed|expired` в базе есть.
- Права `admin` на `leadcall_days` не менялись: 023 не тронута.
- Задачи 2–6 не начинал: `process_new_days`, `plan_day`, движок, crm, итог и рабочий бот без изменений.
  Исключение — помощники `_day` в тестах, см. выше.
- Совместимость с Python 3.10: новых конструкций нет.

## Принял сам

- Тест `test_store_reads_campaign` вне списка ТЗ: проверяет интерфейсы для следующих задач
  (`campaign()`, `new_days().campaign`, поля звонка и строки для amoCRM).
- Публичная константа `CALLED_STATUSES` в `store.py` — одно место для правила «звонили».
- `store.campaign()` на несуществующий номер бросает `LookupError`.
- `LeadcallDay.label` оставлен: колонка жива, на ней работает `days.py`.
- Имена колонок представления и примечание «новогодние праздники» у засеянных дней.
- Пробная кампания заводится, только если в базе есть заказ №2-проба. На пустой базе (в тестах)
  пустой пробной кампании нет.
- `_CAMPAIGN_SQL` повторён в трёх тестовых файлах, а не вынесен в общий модуль: правка минимальная,
  задачи 2–5 эти файлы всё равно перепишут.

## Сомнения

1. Удалённый день «не звоним» может вернуться. `deploy/update.sh` прогоняет все миграции на каждом
   выкате, а засев 31.12–08.01 сделан через `ON CONFLICT DO NOTHING`, как велит ТЗ. Если агент по
   слову владельца уберёт один из этих дней, следующий выкат до 08.01 вернёт его, и робот в этот день
   молча не будет звонить. После 08.01 вреда нет. Вопрос владельцу «страшно или переживём?»; лечится
   засевом только на первом прогоне.
2. Имя проверки статуса сверено с тестовой базой, на сервере я его не видел (доступа нет). Перед
   выкатом координатору стоит выполнить `SELECT conname FROM pg_constraint WHERE conrelid =
   'adminbot.leadcall_calls'::regclass AND contype = 'c'`. Если имя другое, 024 упадёт на выкате
   с ошибкой: это нарочно, чтобы не было тихого сбоя.
3. `psql -f` без `-1` выполняет каждую команду отдельно. Если 024 оборвётся посередине, повторный
   прогон доделает остальное: все шаги идемпотентны, перенос берёт только порции без кампании.
4. Для `admin` в миграциях нигде нет `USAGE ON SCHEMA adminbot`. Видимо, на сервере его выдали
   вручную: команды 023 у агента работают. Новые команды опираются на то же право.

## Что заметил, но не трогал

- `store.day_label()` читает `leadcall_days.label`, на ней строятся тексты стопа в `engine.py`.
  У новых порций метка пустая, и текст выйдет «Автообзвон «»». Это переделывает задача 3 (стоп заказа
  уходит) и задача 4.
- `report.day_labels()` тоже читает `leadcall_days.label` — это задача 5.
- `store.expire_planned()` и `stop_day()` по-прежнему переводят строки в `not_reached` — это задача 3.
- Длинные строки (больше 100 символов) были и раньше: `tests/test_leadcall_store.py:188`,
  `tests/test_leadcall_engine.py:462`.

## Круг правок 1

Решения координатора по сомнениям (14.12):

1. Засев дней «не звоним» изменён. Таблица `leadcall_skip_days` теперь создаётся и засевается 9 датами
   в одном блоке `DO $$ … $$`, и только если её ещё нет (`to_regclass(...) IS NULL`). Повторный прогон
   024 таблицу не трогает, и убранный агентом день не возвращается. Добавлен тест
   `test_removed_skip_day_stays_removed`: 024 накатана фикстурой, тест удаляет 02.01.2027, накатывает
   024 ещё раз и проверяет, что осталось 8 дней и 02.01 среди них нет.
2. Имя `leadcall_calls_status_check` координатор сверил на сервере: совпадает, ничего не менялось.
3. Пустая метка в текстах стопа до задач 3–4 принята, ничего не менялось.

Проверка (реальный вывод):

- `TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest tests/test_leadcall_store.py -q 2>&1 | tail -3`
  → `16 passed in 2.37s`.
- Сравнение старого и нового засева через `psql`. Удалить 02.01, накатить 024 из `0d1fd5a`: в таблице
  `9` дней, день вернулся. Удалить 02.01, накатить новую 024: `8` дней.
- Все миграции через `psql -v ON_ERROR_STOP=1 -q -f` два прохода подряд на чистой схеме: `pass 1 done`,
  `pass 2 done`, дней «не звоним» `9`.

## Круг правок 2

Ревью: `docs/reports/2026-12-14-таблица-обзвона-задача-1-review.md`, Critical 1. На каждом выкате
`deploy/update.sh` прогоняет все миграции, и 023 строила снова старый `uq_leadcall_calls_phone`.
Дубли номера, которые разрешает 024, роняли это построение, и выкат вставал. Решение координатора —
вариант 1.

Что поменял:

- `raketa-admin-bot/migrations/023_leadcall.sql`: создание `uq_leadcall_calls_phone` обёрнуто в блок
  `DO`. Индекс строится, только если `to_regclass('adminbot.uq_leadcall_calls_phone_called') IS NULL`.
  Новый индекс не переименован. На базе «до 024» поведение 023 прежнее.
- `test_migration_024_twice`: перед повторным прогоном всех миграций в базу кладутся дубли номера —
  `skipped` и обычная `planned` на 9990000001, пробные `done` и `planned` на 9990000002. Проверяется,
  что повтор проходит без ошибок, все четыре строки на месте, старого индекса нет, новый есть.
- `test_backfill_december`: проверяет, что после 001–023 старый индекс есть, а после 024 его нет.
- ТЗ: под задачей 1 `Круг правок: 2` (Minor ревью).

Проверка (реальный вывод):

- Тест до правки 023 был красным и воспроизвёл ошибку ревью:
  `E   asyncpg.exceptions.UniqueViolationError: could not create unique index "uq_leadcall_calls_phone"`,
  `1 failed, 15 passed in 1.91s`.
- После правки:
  `TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest tests/test_leadcall_store.py -q 2>&1 | tail -2`
  → `16 passed in 2.01s`.
  Четыре файла leadcall (store, engine, crm, report) → `64 passed in 6.61s`.
- Проверка через `psql` на локальной базе `127.0.0.1/adminbot_test`, сервер не трогал. Скрипт лежит
  в рабочей папке сессии, вне git. Каждая миграция идёт через `psql -v ON_ERROR_STOP=1 -q -f`, как в
  `update.sh`. Порядок проверки:
  1. Чистая схема, только 001–023: старый индекс строится.
  2. Чистая схема, все миграции.
  3. Дубли номера: пробные `done` и `planned` на один номер, `skipped` и обычная `planned` на другой,
     пробная `done` и обычная `planned` на третий.
  4. Все миграции ещё два раза.

  Вывод:
  ```
  == состояние «до 024»: только 001–023
  pre024 ok
  old index: adminbot.uq_leadcall_calls_phone
  == все миграции, затем дубли номера, затем все ещё раз
  pass1 ok
  pass2 ok
  pass3 ok
  old index: нет; new index: adminbot.uq_leadcall_calls_phone_called; calls: 6
  ```

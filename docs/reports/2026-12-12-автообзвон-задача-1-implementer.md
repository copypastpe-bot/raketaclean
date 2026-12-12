# Отчёт исполнителя: задача 1 ТЗ «автообзвон лидов» (2026-12-12)

ТЗ: `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 1 (хранилище, отбор списка, заказ дня,
репетиция). Ветка `lead-autocall`, начало с `87274c7` (сверено). Статус: **DONE_WITH_CONCERNS**:
всё сделано, тесты зелёные; сомнения ниже, в разделе «Заметил».

## Что сделано

- `raketa-admin-bot/migrations/023_leadcall.sql`: таблицы `adminbot.leadcall_days`, `adminbot.leadcall_calls`,
  `adminbot.leadcall_reports`; частичный уникальный индекс `uq_leadcall_calls_phone (phone10) WHERE status <> 'not_reached'`;
  индекс `(day_id, status)`; права в блоке `DO $$ … IF EXISTS role` (bot — `SELECT` на calls и days; admin —
  `SELECT, INSERT` на days и `USAGE` на `leadcall_days_id_seq`). Повторный запуск безопасен.
- `adminbot/leadcall/__init__.py`, `select.py`: `Candidate`, `merge` (склейка по `phone10`), `pick`
  (свежие с самых новых, старые случайно, детерминированно при одном зерне), `FRESH_FROM = 2025-11-01 МСК`.
- `adminbot/leadcall/store.py`: `load_candidates(bot_pool)` — один запрос к `public` с отсевом
  (карточка `client`, заказ, «стоп» лида, отказ от промо в карточке, сотрудник), телефон лида из `phone`,
  пустой → из `name`; результат уже склеен. `PgLeadcallStore`: `new_days`, `called_phones`, `plan_day`
  (строки звонков и `planned` одной транзакцией), `mark_rehearsed`, `fail_day`; `LeadcallDay`.
- `adminbot/leadcall/days.py`: `process_new_days(store, bot_pool, mail, settings, rng) -> int`, текст репетиции
  дословно по ТЗ (`MAIL_LEADCALL_REHEARSAL = "leadcall_rehearsal"`), `LeadcallLoop` — цикл раз в 30 с со списком шагов.
- `adminbot/config.py`: `leadcall_enabled` (False), `leadcall_dry_run` (True), `leadcall_audio_path`,
  `leadcall_trunk_number` (`79040437523`), `leadcall_gap_sec` (270), из `LEADCALL_*`.
- `adminbot/main.py`: `_build_leadcall` (выключено → `None` и строка в лог; включено → `LeadcallLoop(ticks)`),
  поле `App.leadcall`, запуск задачи `leadcall` в `App.run`, сборка в `build_app`. Карта `main.py.map.md` обновлена.
- В ТЗ шаги 1–6 задачи 1 отмечены `[x]`, под задачей строка «Выполнено».

Решения координатора исполнены так:
- сбой разбора любого рода → `failed`, текст в `last_error`, строк нет; следующие заказы разбираются
  (`test_failed_day_leaves_no_calls_and_next_day_goes_on`: номер, которому уже звонили, и номер не из 10 цифр);
- тесты шага 5 лежат в `tests/test_leadcall_store.py`;
- репетиция `phones`: «свежие» — номера среди свежих кандидатов `load_candidates`, «старые» — остальные
  (`test_phones_rehearsal_counts_fresh_and_old`);
- цикл: шаги — список `ticks` в `_build_leadcall`, задача 2 заменит `process_days` на `engine.tick`, задачи 3 и 6
  допишут по строке; сбой шага — в лог, другие шаги и следующий проход идут (`test_loop_survives_failing_tick`).

## Коммиты

- `c79cd81` Автообзвон лидов: склейка по телефону и выбор на день (задача 1 ТЗ 2026-12-12)
- `e3f1915` Автообзвон лидов: миграция 023, хранилище, заказ дня и репетиция (задача 1 ТЗ 2026-12-12)
- `0abb1e9` Автообзвон лидов: _build_leadcall и цикл в main.py, карта main.py (задача 1 ТЗ 2026-12-12)
- `6c7e76c` ТЗ автообзвона: шаги задачи 1 отмечены выполненными (задача 1 ТЗ 2026-12-12)
- этот отчёт — отдельным коммитом «Отчёт исполнителя: задача 1 ТЗ 2026-12-12»

## Проверка (реальный вывод)

Число тестов админ-бота до работы (`pytest --collect-only -q`):

```
1407 tests collected in 1.87s
```

RED, шаг 2 (`tests/test_leadcall_select.py` до `select.py`):

```
E   ModuleNotFoundError: No module named 'adminbot.leadcall'
1 error in 0.08s
```

GREEN после `select.py`:

```
5 passed in 0.02s
```

RED, шаги 4–5 (`tests/test_leadcall_store.py` до `store.py` и `days.py`):

```
E   ModuleNotFoundError: No module named 'adminbot.leadcall.days'
1 error in 0.22s
```

GREEN `tests/test_leadcall_store.py tests/test_leadcall_select.py`: `15 passed in 1.22s`;
`tests/test_config.py`: `27 passed in 0.14s`.

Миграция 023 повторно и права (роли `bot`/`admin` созданы в транзакции на тестовой базе и откачены):

```
повтор миграции: ок
('admin', 'leadcall_days', 'INSERT')
('admin', 'leadcall_days', 'SELECT')
('bot', 'leadcall_calls', 'SELECT')
('bot', 'leadcall_days', 'SELECT')
seq: True
```

Сборка `_build_leadcall` (разовый скрипт):

```
Автообзвон лидов: функция выключена настройкой LEADCALL_ENABLED
Автообзвон лидов: включён, режим репетиция
выключен: None
включён: LeadcallLoop 1 30
```

Карта `main.py.map.md` против файла (скрипт сверки строк): `строк карты: 56, расхождений: 0`.

Полный прогон админ-бота перед последним коммитом кода
(`TEST_DB_DSN=…/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv/bin/python -m pytest -q`):

```
1413 passed, 9 skipped in 14.58s
```

(1407 до работы + 15 новых = 1422 = 1413 + 9 пропусков.)

Python 3.10 локально нет; поиск признаков 3.11 (`ExceptionGroup|tomllib|Self|TaskGroup|except*`) в новом
и изменённом коде ничего не нашёл. `py_compile` серверным `.venv` не запускался, это шаг выкатки (задача 7).

## Принял сам

1. В миграции сверх ТЗ: `NOT NULL` на `kind`, `status` (обе таблицы) и `day_id`; `CHECK` на `status` обеих
   таблиц (в ТЗ `CHECK` только у `kind`). `source`, `outcome`, `deal_status`, `metka_status` — без `CHECK`,
   чтобы не связывать задачи 2–3.
2. Телефон в SQL: берутся только цифры; 11 цифр с 7/8 → последние 10; 10 цифр с 9 → как есть; иначе пусто, и такая
   строка в список не попадает. Для обычных номеров это совпадает с `phone.last10`; поле с двумя номерами
   отбрасывается (`last10` взял бы первый).
3. «Есть заказ» — номер есть в `public.orders` (`phone_digits` или `phone`). Уборки отдельно не смотрю: клининг
   ставит карточке `status='client'` (`cleaning/client.py:66-69`), это ловит отсев по карточке.
4. «Стоп» и отказ от промо снимают номер целиком: достаточно одной строки с отметкой (лид или карточка любого
   статуса), даже если у человека есть другая строка без отметки.
5. Имя лида: если в «имени» 7 цифр и больше (телефон в поле имени), имя пустое (порог проекта).
6. Дата карточки-лида без `created_at` → `last_updated`, иначе 1970 (такая встаёт в конец свежих).
7. `load_candidates` возвращает уже склеенный список (`merge` внутри).
8. Заказ `phones`: пустой список или номер не из 10 цифр → `failed`, номер в тексте ошибки замаскирован;
   `count` у `phones` не используется.
9. Репетиция: сначала отметка `rehearsed`, потом сообщение. Если отправка упала, заказ получает `failed`
   (`OwnerMail.send` сам не бросает: недоставленное копит долгом).
10. Цикл — класс `LeadcallLoop` в `days.py`, потому что отдельного файла под цикл в ТЗ нет. Интервал 30 с —
    константа, а не настройка.
11. Тесты сверх ТЗ (под решения координатора): `test_candidates_merge_lead_and_card`,
    `test_fresh_day_plans_without_already_called`, `test_failed_day_leaves_no_calls_and_next_day_goes_on`,
    `test_phones_rehearsal_counts_fresh_and_old`, `test_loop_survives_failing_tick`. Тест цикла базе не нужен,
    но лежит в `test_leadcall_store.py`, поэтому без `TEST_DB_DSN` пропускается.

## Не сделано

Всё из задачи 1 сделано.

## Заметил, но не трогал

- **Право роли `admin` на саму схему `adminbot`.** Миграция по ТЗ даёт права на таблицу и последовательность, но не
  `USAGE ON SCHEMA adminbot`. Если у `admin` его нет, `INSERT` заказа дня из `psql` упадёт. Перед задачей 7 стоит
  проверить: `SELECT has_schema_privilege('admin','adminbot','USAGE')`. У `bot` то же право, видимо, уже есть:
  он читает `adminbot.calendar_jobs` (миграция 015). Не проверял.
- `.env.example` админ-бота не дополнен переменными `LEADCALL_*`: файла нет в списке задачи.
- `CLAUDE.md` в корне и `raketa-admin-bot/CLAUDE.md` пишут, что в `main.py` 1568 строк; теперь их 1607.
- Если включить бой (`LEADCALL_ENABLED=1`, `LEADCALL_DRY_RUN=0`) до задачи 2, заказ дня создаст строки
  `planned`, но звонить по ним будет некому. До задачи 2 включать только репетицию.
- Заказ `phones`, в котором есть номер, которому уже звонили, целиком уходит в `failed`, а не пропускает этот
  номер. Так решил координатор.
- В заказе на 0 номеров текст репетиции кончается на «Первые 5: .», это дословный формат ТЗ.

## Круг правок 1

Замечание: полный телефон попадал в журнал и в `last_error` через текст ошибки asyncpg (`DETAIL: Key (phone10)=(...)`).

Изменено:
- `adminbot/phone.py`: `mask_in_text(text)` — последовательности из 10+ цифр (с `+` или без) заменяются на `mask()`; короткие числа не трогаются.
- `adminbot/leadcall/days.py`: в разборе заказа дня и в общем цикле `log.exception` заменён на `log.error` с трассировкой через `mask_in_text`; `last_error` — `mask_in_text(...)`.
- Тесты: `tests/test_phone.py::test_mask_in_text`; в `tests/test_leadcall_store.py` (заказ с уже обзвоненным номером) проверка, что полного номера нет ни в `last_error`, ни в `caplog`, а маска есть.

Команда: `cd raketa-admin-bot && TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv/bin/python -m pytest tests/test_leadcall_store.py tests/test_phone.py -q 2>&1 | tail -5`

Вывод:
```
.............                                                            [100%]
13 passed in 1.06s
```

## Круг правок 2 (проверка безопасности)

Что изменено: `adminbot/phone.py`, `mask_in_text` теперь находит и российский номер с пробелами, скобками и дефисами (`+7 960 186-10-67`, `8(960)186-10-67`, `+7 (960) 186 10 67`), плюс прежние длинные слитные числа; границы `(?<!\d)…(?!\d)`. Отличие от текста решения: пробелы и скобки допускаются только после префикса `+7/8/7`, чтобы не съедать пробел перед номером. Тесты: `tests/test_phone.py` (номера прячутся с `1067`; даты, `1407397`, `line 115`, `id 31751909` не тронуты).

Команда: `TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 120; exec @ARGV' .venv/bin/python -m pytest tests/test_phone.py tests/test_leadcall_store.py -q 2>&1 | tail -5`

Вывод: `15 passed in 1.24s`

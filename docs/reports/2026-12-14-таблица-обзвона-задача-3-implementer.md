# Таблица обзвона, задача 3: очередь звонков — без сгорания, дни, «звоним до», снятие, проверка, пауза — отчёт исполнителя

Дата: 2026-12-14. Роль: implementer (Opus). Ветка `leadcall-table`, worktree
`.worktrees/leadcall-table`, старт с `50ef01a` (сверено `git rev-parse --short HEAD`).
ТЗ: `docs/plans/2026-12-14-таблица-обзвона.md`, задача 3; требования — выжимка
`.superpowers/sdd/2026-12-14-таблица-обзвона/task-3-brief.md` (раздел задачи 3 сверен с ТЗ `diff` —
совпадает дословно). Статус: DONE_WITH_CONCERNS (код и тесты готовы, сомнения ниже).

## Что сделано

- `raketa-admin-bot/adminbot/leadcall/store.py`:
  - `_PRECALL_SQL` рядом с `_CANDIDATES_SQL` и `precall_reason(bot_pool, phone10, queued_at) -> Optional[str]`:
    первая совпавшая причина `staff` (`public.staff.phone`), `opt_out` (`public.clients.promo_opt_out`,
    любая карточка), `stop` (`public.leads.promo_stop`, телефон из `phone` или «имени» — тот же
    `coalesce`, что в `_CANDIDATES_SQL`), `ordered` (`public.orders`, `phone` или `phone_digits`,
    `created_at > queued_at`). Сравнение — тем же `_PHONE10_SQL`. Только `SELECT` через `bot_pool`.
  - Новые методы `PgLeadcallStore`: `skip_call(call_id, reason)` (`planned` → `skipped`, `skip_reason`),
    `expire_campaigns(today_msk) -> int`, `remove_stopped() -> int`, `is_skip_day(day) -> bool`,
    `active_pause() -> Optional[datetime]`, `pause(reason) -> bool` (`INSERT … ON CONFLICT DO NOTHING`
    на уникальный индекс активной паузы), `waiting_count() -> int` (`planned` кампаний `active`).
  - `failed_in_a_row(count)`, `unknown_in_a_row(count)` — без `day_id`: по всем кампаниям, только
    строки с `started_at` позже `max(resumed_at)` из `leadcall_pauses` (пауз не было — все).
  - Убраны `stop_day`, `day_label`, `expire_planned`. Шапка модуля — плюс `leadcall_skip_days`,
    `leadcall_pauses`.
- `raketa-admin-bot/adminbot/leadcall/engine.py`:
  - `tick`: `now = self.now()` первым, `process_new_days(..., now=now)` (решение координатора 1), затем
    `_tidy_queue(msk.date())` — `expire_campaigns`, `remove_stopped` (в лог — сколько строк), затем как
    раньше: идущий звонок или новый.
  - Убраны `CALL_UNTIL`, `_expire_planned`, `day_stopped_text`, `day_stopped_unknown_text`,
    `day_stopped_gateway_text`, `MAIL_LEADCALL_DAY_STOPPED*`, `_stop_after_unknown`.
  - `_maybe_start`: после окна 10:00–17:58 — день «не звоним» (`is_skip_day`) и активная пауза
    (`active_pause`) → новый звонок не начинается. Строку выбирает `_next_to_call`: `next_planned`,
    пробную — сразу, иначе `precall_reason`; причина → `skip_call` и следующая строка в том же проходе
    (до паузы между звонками и шлюза дело не доходит, `started_at` у пропуска пустой).
  - Стоп-краны → `_pause(reason, ref)`: обнуляет счёт шлюза, `store.pause(reason)`; `False` — молча;
    `True` — `waiting_count` и одно письмо `paused_text(reason, N)`, вид `MAIL_LEADCALL_PAUSED =
    "leadcall_paused"`. Причины — `not_created_reason(error)`, `UNKNOWN_REASON`, `gateway_reason(error)`,
    тексты дословно из ТЗ, ошибка через `mask_in_text`. В `leadcall_pauses.reason` пишется та же
    причина (уже с маской).
  - Сбои шлюза: один счётчик `self._gateway_failures: int` (был словарь по заказу дня); сбрасывается
    успехом шлюза и любой паузой (`_pause`).
  - Шапка модуля переписана под новую логику.
- `raketa-admin-bot/adminbot/leadcall/store.py.map.md` — новая карта: `store.py` перешёл 500 строк
  (467 → 544).
- Тесты: `tests/test_leadcall_engine.py` (свой набросок `public.leads/clients/orders/staff`, как в
  `test_leadcall_store.py`; помощники `_campaign`, `_sql`, `_skip_reason`, `_order`; `_call` с `probe`),
  `tests/test_leadcall_store.py` (у наброска `public.orders` добавлен `created_at`).
- ТЗ: под задачей 3 шаги отмечены `[x]`, строка «Выполнено».

## Коммиты

- `20593ae` — хранилище очереди: `precall_reason`, `skip_call`, `expire_campaigns`, `remove_stopped`,
  `is_skip_day`, `active_pause`, `pause`, `waiting_count` + тесты хранилища.
- `738f51a` — движок: очередь без сгорания, проверка перед звонком, пауза робота вместо стопа заказа;
  новые счётчики «подряд»; удалены старые функции; тесты движка.
- `3ffd014` — карта функций `store.py`.
- последний коммит — этот отчёт и отметка в ТЗ.

## Проверка

Интерпретатор основной копии, из `.worktrees/leadcall-table/raketa-admin-bot` (модуль берётся из
worktree — проверено: `adminbot.leadcall.store.__file__` → путь worktree).

Число тестов до работы (`pytest --collect-only -q`): `1531 tests collected in 1.99s`.
Зелёная база до работы: `test_leadcall_engine.py test_leadcall_store.py test_leadcall_report.py` —
`66 passed in 5.84s`.

RED, хранилище (новые тесты, код ещё прежний):

```
ERROR tests/test_leadcall_store.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
```
(нет `precall_reason`). GREEN после шага 1: `39 passed in 4.39s`.

RED, движок (в движок добавлена только константа `MAIL_LEADCALL_PAUSED`, логика прежняя):

```
FAILED tests/test_leadcall_engine.py::test_no_call_before_10_and_from_18 - As...
FAILED tests/test_leadcall_engine.py::test_pause_after_three_failures - Asser...
FAILED tests/test_leadcall_engine.py::test_failures_count_across_campaigns - ...
FAILED tests/test_leadcall_engine.py::test_pause_after_three_gateway_failures
FAILED tests/test_leadcall_engine.py::test_gateway_failure_waits_gap - Assert...
FAILED tests/test_leadcall_engine.py::test_pause_after_three_unknown - Assert...
FAILED tests/test_leadcall_engine.py::test_pause_counts_only_after_resume - A...
FAILED tests/test_leadcall_engine.py::test_planned_survive_end_of_day - Asser...
FAILED tests/test_leadcall_engine.py::test_campaign_expired_after_call_until
FAILED tests/test_leadcall_engine.py::test_stopped_campaign_rows_removed - As...
FAILED tests/test_leadcall_engine.py::test_skip_day_no_calls - AssertionError...
FAILED tests/test_leadcall_engine.py::test_precall_old_order_does_not_block
FAILED tests/test_leadcall_engine.py::test_precall_staff_optout_stop - Assert...
13 failed, 22 passed in 4.44s
```

`test_probe_skips_precall` на старом коде зелёный — проверки перед звонком тогда не было вовсе;
тест держит, чтобы проверка не задела пробу.

GREEN, движок и хранилище: `75 passed in 6.79s`. Все тесты автообзвона и `test_main_resilience.py`
(там собирается `LeadcallEngine`): `154 passed in 10.18s`.

Полный прогон админ-бота перед последним коммитом:

```
1535 passed, 9 skipped in 24.72s
```

9 пропусков — `tests/test_carpet_report.py` («CARPET_FIXTURES_DIR не задан»), не мои. 1544 = 1531 + 13
новых (движок: +8 новых, −2 удалённых про гашение в 18:00; хранилище: +7).

Тесты из «Как проверить» — все есть и зелёные: `test_planned_survive_end_of_day`,
`test_campaign_expired_after_call_until`, `test_stopped_campaign_rows_removed`, `test_skip_day_no_calls`,
`test_precall_old_order_does_not_block`, `test_precall_staff_optout_stop`, `test_probe_skips_precall`,
`test_pause_after_three_failures`, `test_pause_after_three_unknown`, `test_pause_after_three_gateway_failures`,
`test_pause_counts_only_after_resume`, `test_restart_mid_call_no_second_call`.

Что поменялось в старых тестах движка:
- `test_no_call_before_10_and_from_18`, `test_no_new_call_from_17_58` — строка в 18:00 остаётся `planned`.
- `test_three_create_failures_stop_day` → `test_pause_after_three_failures`,
  `test_three_gateway_failures_stop_day_no_burn` → `test_pause_after_three_gateway_failures` (плюс:
  после снятия паузы один сбой шлюза паузу не ставит — счёт обнулён паузой),
  `test_three_unknown_stop_day` → `test_pause_after_three_unknown`; `test_gateway_failure_waits_gap` —
  строки остаются `planned`, вид письма `leadcall_paused`.
- `test_failures_of_other_day_not_counted` → `test_failures_count_across_campaigns`: по Р-29 счёт идёт по
  всем кампаниям, поэтому старый тест проверял бы обратное.
- `test_planned_become_not_reached_at_18`, `test_planned_of_past_days_become_not_reached` — удалены
  (гашения больше нет), их место занял `test_planned_survive_end_of_day`.

## Самопроверка по ТЗ

- Гашение в 18:00 и прошлых дней — убрано везде: `grep` по `expire_planned|CALL_UNTIL|stop_day|day_label|
  leadcall_day_stopped|day_stopped` в коде и тестах админ-бота — пусто (остались только старые отчёты
  в `docs/reports/` и строка ТЗ).
- `expire_campaigns` / `remove_stopped` — каждый проход `tick`, до звонков. Да.
- День «не звоним» и активная пауза — новый звонок не начинается; идущий доводится (тест
  `test_stopped_campaign_rows_removed` доводит идущий звонок снятой кампании; на паузе `_advance_*`
  не тронуты). Да.
- Проверка перед звонком: не для проб, `bot_pool`, только чтение, четыре причины по порядку, 10 цифр через
  `_PHONE10_SQL`, `skip_call`, следующая строка в том же проходе, пауза между звонками не тратится. Да.
- Пауза: `pause -> bool`, `waiting_count`, письмо `leadcall_paused` с текстом дословно, счёт «подряд» по
  всем кампаниям после снятия паузы, шлюз — один счётчик, сброс успехом и паузой. Да.
- Хард-правила: в `public` только `SELECT`; телефоны в логах — `mask`; в тестах только `999000000N`.
- Python 3.10: новых конструкций 3.11 нет.

## Принял сам

1. `expire_campaigns` трогает только кампании `active`: у снятой кампании с прошедшей «звоним до» строки
   уходят в `removed`, а не `expired` (порядок вызовов тогда не важен; слово владельца «снять» важнее).
   Видно только в редком случае: снятие и окончание срока между двумя проходами (30 секунд) или при
   лежащей службе.
2. Имя метода дня «не звоним» — `is_skip_day(day)` (в ТЗ имени нет).
3. `ref` письма о паузе — номер строки звонка, на которой сработал стоп-кран (у шлюза — строка, которую
   собирались звонить); раньше был номер заказа дня. Вид `leadcall_paused` в почте не регистрируется,
   `ref` нужен только для следа в долгах почты.
4. `paused_at` паузы ставит база (`DEFAULT now()`), а не часы движка; движок проверяет только «есть
   ли активная пауза».
5. В `leadcall_pauses.reason` пишется та же причина, что в письме (с маской телефона).
6. Сбой чтения базы бота при проверке перед звонком роняет проход (`LeadcallLoop` пишет в лог), звонок
   не начинается; следующий проход пробует снова. Звонить без проверки не стал.
7. Карта `store.py.map.md` заведена (файл перешёл 500 строк); списки карт в `CLAUDE.md` (корень и
   `raketa-admin-bot/`) не правил — не мой файл.
8. Набросок `public.*` в тестах движка — копия наброска из `test_leadcall_store.py` (общий
   `fixtures/bot_schema_min.sql` не трогал, как и задача 1).

## Сомнения

- Пауза ставится и при сбоях пробной кампании (счёт — «по всем кампаниям», пробные строки не исключал).
  По Р-29 «пауза всего робота» и проба тоже идёт через АТС — считаю верным, но явно в ТЗ не сказано.
- Пауза блокирует и пробные звонки (пауза всего робота). Снять — только агентом.
- Итог 20:05 (`report.py`) не правил: удалённые функции он не использует, тесты зелёные. Но строки «Не
  успели до 18:00» и «Обзвон остановлен» для новых строк теперь всегда 0 (`not_reached` и заказы
  `stopped` больше не появляются) — это переделка задачи 5.

## Что заметил, но не трогал

- `adminbot/main.py:822` — комментарий у `engine.tick` «заказы дня, затем звонок и его итог (задача 2)»
  устарел (порции, очередь, пауза).
- `PgLeadcallStore.next_planned` — в описании «старший заказ дня»: теперь это старшая порция.
- `CLAUDE.md` (корень и `raketa-admin-bot/`) — в списке карт нет `raketa-admin-bot/adminbot/leadcall/store.py`
  (544 строки).
- Тестовые файлы `test_leadcall_engine.py` (1032) и `test_leadcall_store.py` (858) длиннее 500 строк без
  карт — как и до работы (тесты в проекте карт не имеют).

## Круг правок 1

По ревью `docs/reports/2026-12-14-таблица-обзвона-задача-3-review.md` и решениям координатора; старт
с `374973c` (сверено `git rev-parse --short HEAD`).

Что поменял:

1. (Important 1) `engine.py`: константа `PRECALL_SKIPS_PER_TICK = 10`; `_next_to_call` после 10
   пропусков за проход возвращает None — звонка в этом проходе нет, остальное проверит следующий
   проход (у пропуска `started_at` пустой, промежуток между звонками не тратится). «В этом же проходе
   берётся следующая строка» — теперь для первых 10 (решение координатора). Тест
   `test_precall_skips_limited_per_tick`: 11 строк сотрудников и чистая строка — первый проход
   пропускает 10 и не звонит (шлюз не спрашивается), второй пропускает 11-ю и звонит чистой.
2. (Minor 2) Тест `test_pause_finishes_active_call_without_precall`: пауза уже стоит, идущий звонок
   доводится до итога (`done`, `no_answer`), строка «на пропуск» остаётся `planned`, подменённая
   `precall_reason` не вызвана, звонков и запросов шлюза нет. На коде до правки тест зелёный — это
   страховка поведения, которое уже было верным.
3. Устаревшие описания: комментарий у `engine.tick` в `adminbot/main.py:822` («порции в очередь,
   «звоним до» и снятие, затем звонок и итог»); описание `PgLeadcallStore.next_planned` («старшая
   порция (любой кампании), затем порядок строк»). Строки `store.py` не сдвинулись (544, `next_planned`
   на 320) — карта `store.py.map.md` верна, не менял.

Проверка (интерпретатор основной копии, из `.worktrees/leadcall-table/raketa-admin-bot`):

RED — новые тесты при прежнем движке: сначала без константы

```
ERROR tests/test_leadcall_engine.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
```

затем с одной константой, без предела в цикле:

```
FAILED tests/test_leadcall_engine.py::test_precall_skips_limited_per_tick - A...
1 failed, 36 passed in 5.06s
```

GREEN:

```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest \
  tests/test_leadcall_engine.py tests/test_leadcall_store.py -q 2>&1 | tail -3
77 passed in 7.12s
```

Полный прогон админ-бота в этом круге не запускал (координатор просил два файла); правка `main.py` —
только комментарий.

Не трогал: списки карт в `CLAUDE.md` (сделает координатор); вопросы 3 и 4 ревью — у владельца.

## Круг правок 2

По ответам владельца 14.12 на вопросы 3 и 4 ревью (оба — вариант 1), решения координатора; старт
с `0bbcd35` (сверено `git rev-parse --short HEAD`). Коммит кода — `c4c7ca4`.

Что поменял:

1. Четвёртый стоп-кран (`engine.py`). `_next_to_call`: исключение `precall_reason` (любое) —
   счётчик `self._precall_failures` +1, в лог с маской, проход возвращает None (строка остаётся
   `planned`, `started_at` пустой, шлюз не спрашивается, звонка нет); третий проход подряд —
   `_pause(precall_error_reason(...), call.id)`: та же пауза и письмо `leadcall_paused`, причина
   `не читается база бота для проверки перед звонком. Ошибка: {тип: текст}` (через `mask_in_text`).
   Счётчик в памяти, сбрасывается успешной проверкой (с причиной или без) и любой паузой (`_pause`).
   Порог — тот же `STOP_AFTER_FAILURES = 3`, комментарий у него и шапка модуля дополнены.
   Тесты: `test_pause_after_three_precall_failures` (три прохода со сбоем → пауза и письмо с этой
   причиной, строка `planned`, телефон в логе под маской; на паузе проверка не зовётся; после снятия
   паузы один сбой паузу не ставит), `test_precall_failures_reset_by_success` (сбой, сбой, успех —
   звонок; затем ещё два сбоя — паузы нет). Подмена `precall_reason` — `FlakyPrecall` через
   `monkeypatch`.
2. Проба первой (`store.py`): `next_planned` — `ORDER BY c.probe DESC, d.created_at, c.day_id, c.id`
   (пробные строки раньше всех, дальше прежний порядок). Пауза и дни «не звоним» проверяются в
   `_maybe_start` до выбора строки — для пробы как раньше. Тест `test_probe_called_first`: строки
   обычной порции (8:00), затем пробная порция (9:00) → звонок пробному номеру, обычные `planned`.
3. `store.py` — строки не сдвинулись (544, `next_planned` на 320); в карте `store.py.map.md`
   поправлено описание `next_planned` (пробные первыми).

Проверка (интерпретатор основной копии, из `.worktrees/leadcall-table/raketa-admin-bot`):

RED — новые тесты при коде круга 1:

```
FAILED tests/test_leadcall_engine.py::test_probe_called_first - AssertionErro...
FAILED tests/test_leadcall_engine.py::test_pause_after_three_precall_failures
FAILED tests/test_leadcall_engine.py::test_precall_failures_reset_by_success
3 failed, 37 passed in 5.07s
```

GREEN:

```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest \
  tests/test_leadcall_engine.py tests/test_leadcall_store.py -q 2>&1 | tail -3
80 passed in 7.12s
```

Полный прогон админ-бота (последний круг задачи):

```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest -q 2>&1 | tail -2
1540 passed, 9 skipped in 27.27s
```

1549 = 1544 после первой сдачи + 2 теста круга 1 + 3 теста круга 2; 9 пропусков — прежние
(`test_carpet_report.py`, «CARPET_FIXTURES_DIR не задан»).

Принял сам: в причине паузы ошибка записана как «тип: текст» — так же, как у шлюза и сбоя создания.

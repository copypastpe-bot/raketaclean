# Отчёт исполнителя: задача 2 ТЗ «автообзвон лидов» (2026-12-12)

ТЗ: `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 2: звонок автоинформатором АТС и итог звонка
(админ-бот). Ветка `lead-autocall`, начало с `bc84b10` (сверено). Статус: **DONE_WITH_CONCERNS**.
Всё сделано, тесты зелёные. Сомнения в разделе «Заметил»: в основном это места, где ТЗ молчит
или где факты АТС не проверены вживую.

## Что сделано

- `raketa-admin-bot/adminbot/autocall/pbx.py`: публичный `OnlinePbx.call_api(method, path, *, form, params) -> dict`.
  Ключ, один повтор при протухшем ключе и разбор ошибки сделаны как в `_request`, сам `_request` не менялся.
  `PbxError` получил необязательный `error_code` (`errorCode` ответа АТС). Карта `pbx.py.map.md` пересчитана.
- `raketa-admin-bot/adminbot/leadcall/informer.py`:
  - `InformerApi`: `gateway_for`, `create` (multipart со всеми полями из «Фактов АТС», файл в поле `audio`),
    `get` → `InformerState(status, finished, awaiting)`, `delete`, `find_by_name` (`AUTO_INFORMERS_NOT_FOUND` → `None`),
    `history` (`mongo_history/search.json`, `per_page=200`);
  - чистые функции `digit_from_history` и `outcome_for`.
- `raketa-admin-bot/adminbot/leadcall/engine.py`: `LeadcallEngine(store, informer, own_pool, mail, settings, *, bot_pool, rng=None, now=...)`,
  `tick()`. Порядок прохода такой:
  1. `process_new_days`;
  2. погасить `planned` → `not_reached` (с 18:00 МСК все строки, раньше 18:00 — строки заказов прошлых дней по МСК);
  3. довести активную строку (`dialing`/`waiting_history`) и на этом проходе новую не начинать;
  4. новый звонок, если выполнены все условия ТЗ: выключатель и не репетиция, окно 10–18, пауза `leadcall_gap_sec`,
     автозвонок никому не звонит, есть `planned`. Сначала шлюз, затем намерение `dialing`, затем `create`,
     id автоинформатора сразу пишется в базу.
- `raketa-admin-bot/adminbot/leadcall/store.py`: класс `LeadcallCall` и методы `PgLeadcallStore`: `active_call`, `next_planned`,
  `last_started_at`, `autocall_busy` (решение координатора), `start_dialing`, `set_informer`, `wait_history`,
  `finish_call` (`pressed_1` → `deal_status='queued'`), `fail_call`, `expire_planned`.
- `raketa-admin-bot/adminbot/main.py`: в `_build_leadcall` прямой вызов `process_new_days` заменён на `engine.tick`
  (разбор заказов он зовёт сам). Функция поднимает свой `OnlinePbx`, без `PBX_BASE_URL`/`PBX_API_KEY` выдаёт `None`
  и пишет строку в лог. Поправлены импорты: убран `process_new_days`, добавлены `LeadcallEngine` и `InformerApi`.
  Карта `main.py.map.md` пересчитана.
- Тесты: `raketa-admin-bot/tests/test_leadcall_informer.py` (11), `raketa-admin-bot/tests/test_leadcall_engine.py` (11).
- В ТЗ шаги 1–6 задачи 2 отмечены `[x]`, под задачей стоит строка «Выполнено».

## Коммиты

- `9574239` Автообзвон лидов: call_api АТС и автоинформатор, разбор истории (задача 2 ТЗ 2026-12-12)
- `e505c6b` Автообзвон лидов: цикл звонков LeadcallEngine, итог звонка, сборка в main.py (задача 2 ТЗ 2026-12-12)
- `c7d3323` ТЗ автообзвона: шаги задачи 2 отмечены выполненными (задача 2 ТЗ 2026-12-12)
- этот отчёт — отдельным коммитом «Отчёт исполнителя: задача 2 ТЗ 2026-12-12»

## Проверка (реальный вывод)

Число тестов админ-бота до работы (`pytest --collect-only -q`):

```
1422 tests collected in 1.62s
```

RED, шаг 2 (`tests/test_leadcall_informer.py` до `informer.py`):

```
E   ModuleNotFoundError: No module named 'adminbot.leadcall.informer'
1 error in 0.20s
```

GREEN после `call_api` и `informer.py`: `11 passed in 0.16s`. Старые тесты АТС и автозвонка
(`tests/test_autocall_pbx.py tests/test_autocall_engine.py`): `111 passed in 1.47s`.

RED, шаг 5 (`tests/test_leadcall_engine.py` до `engine.py`):

```
E   ModuleNotFoundError: No module named 'adminbot.leadcall.engine'
1 error in 0.21s
```

GREEN (`tests/test_leadcall_engine.py tests/test_leadcall_store.py tests/test_leadcall_informer.py`): `32 passed in 2.46s`.

Проверка, что тесты цикла ловят поломки. Во временной копии `engine.py` испорчены три правила:
окно с 9:00 вместо 10:00, ожидание истории 9 минут вместо 10, проверка автозвонка выключена. Результат:

```
FAILED tests/test_leadcall_engine.py::test_no_call_before_10_and_from_18 - As...
FAILED tests/test_leadcall_engine.py::test_waits_while_autocall_calling - Ass...
FAILED tests/test_leadcall_engine.py::test_unknown_after_10_minutes - Asserti...
FAILED tests/test_leadcall_engine.py::test_planned_of_past_days_become_not_reached
4 failed, 7 passed in 1.27s
```

После этого файл восстановлен из копии, правила сверены `grep`.

Повторная отправка формы с файлом. aiohttp 3.12.15 закреплён в `requirements.txt`. Разовый скрипт дважды
отправил одну и ту же `FormData` с байтами файла, оба раза сервер получил форму целиком:

```
[{'name': 'Автообзвон 1', 'audio': b'RIFFxxxxWAVE'}, {'name': 'Автообзвон 1', 'audio': b'RIFFxxxxWAVE'}]
```

Тест `test_call_api_multipart_retried_after_expired_key` держит это поведение.

Сборка `_build_leadcall` (разовый скрипт):

```
Автообзвон лидов: функция выключена настройкой LEADCALL_ENABLED
Автообзвон лидов не поднят: не заданы PBX_BASE_URL/PBX_API_KEY
Автообзвон лидов: включён, режим репетиция
выключен: None
без ключей: None
включён: LeadcallLoop 1 LeadcallEngine.tick OnlinePbx
```

Карта `main.py.map.md` сверена с файлом скриптом: `строк карты: 56 расхождений: 0`.

Полный прогон админ-бота перед последним коммитом кода
(`TEST_DB_DSN=…/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv/bin/python -m pytest -q`):

```
1435 passed, 9 skipped in 17.39s
```

Сверка: 1422 теста до работы + 22 новых = 1444 = 1435 прошедших + 9 пропущенных.

Python 3.10 локально нет. Поиск признаков 3.11 (`ExceptionGroup|tomllib|Self|TaskGroup|except*`) в новом
и изменённом коде ничего не нашёл.

## Принял сам

1. `PbxError(comment, *, error_code=None)`: необязательный `errorCode` из ответа. Без него `find_by_name` не отличит
   «нет ни одного автоинформатора» (`AUTO_INFORMERS_NOT_FOUND`) от настоящей ошибки. Старые вызовы не меняются.
2. `call_api`: путь принимается с `/` в начале и без него. Словарь превращается в форму заново на каждой попытке.
   `FormData` при повторе после протухшего ключа отправляется та же: на aiohttp 3.12.15 это работает, проверено тестом.
3. `InformerState` получил поле `awaiting: int = 0`: правилу 3 нужны «пустые awaiting», а в интерфейсе ТЗ такого
   поля нет. Звонок считается законченным, если в `finished` есть запись и при этом `FINISH` или `awaiting == 0`.
   Если `finished` пуст, движок ждёт до 15-минутного предела, потом ставит `unknown`.
4. `digit_from_history` получил необязательный `trunk=` (по умолчанию `79040437523` из `config`), движок передаёт
   `settings.leadcall_trunk_number`. В интерфейсе ТЗ номера обзвона нет, а правило «gateway оканчивается на номер
   обзвона» без него не проверить. Сравниваются последние 10 цифр.
5. `create`: `contacts_list[title]` равен имени автоинформатора (`Автообзвон {id}`), в ТЗ значение не задано.
   Запись читается в байты при каждом создании, имя файла — как на диске, тип `audio/wav`, дни недели — все семь.
6. `gateway_for`: `POST trunks/get.json` с телом `{"_": "1"}`, потому что пустое тело даёт `Internal error`.
   Вызывается перед каждым звонком до записи намерения, без кэша: сбой шлюза не сжигает номер, звонок просто
   повторяется на следующем проходе. Если транк не найден, бросается `PbxError`.
7. `find_by_name` читает `GET auto-informers` как список `data[]` с полями `id` и `name`. В «Фактах АТС» форма
   непустого списка не описана. **Это предположение, проверить в задаче 7.**
8. `get` берёт `awaiting_contacts` из `data.contacts_list`, рядом с `finished_contacts`. **Это предположение.**
   При одном номере на автоинформатор от этого ничего не зависит. `success` понимается и как булево, и как строка
   `"true"`/`"1"`.
9. Сбой АТС при доведении звонка (`get`, `history`) идёт в лог, но проход не роняет: решают пределы 15 и 10 минут.
   Иначе зависшая АТС навсегда держала бы строку активной и стопорила очередь. Сбой `find_by_name` в первые
   15 минут — повтор на следующем проходе, позже — `failed` «звонок не создан».
10. Если состояние звонка изменилось, история на этом же проходе не читается, а читается через 30 с.
11. Новые методы хранилища лежат в `store.py`, хотя это файл задачи 1, а не задачи 2: без них цикл не написать.
    `next_planned` сортирует по дате заказа дня, затем по номеру заказа, затем по номеру строки. `last_started_at`
    считается по всем строкам, включая `failed`, поэтому после сбоя создания пауза тоже держится.
12. `_build_leadcall`: без ключей АТС функция не поднимается в обоих режимах, как автозвонок, поэтому и репетиция
    без ключей не работает. На проде ключи есть, ими пользуется автозвонок. Клиент АТС у автообзвона свой:
    клиент автозвонка живёт внутри `_build_autocall`, а её трогать не велено.
13. Цифра пишется в `digit` и при итоге `answered`, если нажата не 1 и не 2. При `no_answer` и `unknown` она пустая.
14. `own_pool` движок принимает по интерфейсу ТЗ, но не использует: весь SQL идёт через хранилище.
15. Тесты сверх списка ТЗ:
    - в `test_leadcall_informer.py`: `test_get_reads_finished_and_awaiting`, `test_gateway_and_find_by_name`,
      `test_call_api_multipart_retried_after_expired_key`, `test_call_api_get_params_and_error_code`,
      `test_history_window_like_call_outcome`;
    - в `test_leadcall_engine.py`: `test_dialing_without_informer_not_found_fails`, `test_create_failure_marks_failed`,
      `test_planned_of_past_days_become_not_reached` (это правило координатора).
    `test_pressed_1_queues_deal` начинает с заказа дня `new`: так он заодно проверяет, что проход сначала разбирает заказы.
16. В докстроке `OnlinePbx` строка «используются только три пути» дополнена упоминанием `call_api`.
17. `informer.py` берёт из `pbx.py` готовые закрытые помощники (`_as_stamp`, `_is_true`, `_last10_digits`),
    чтобы не дублировать их.

## Не сделано

Из задачи 2 сделано всё. Вживую АТС не трогал: это задача 7.

## Заметил, но не трогал

- **Сессия клиента АТС автообзвона не закрывается при остановке.** `App.close` закрывает только клиент автозвонка,
  поэтому на каждом перезапуске в журнале будет «Unclosed client session». Чтобы закрыть, нужно поправить `App.close`,
  а в `main.py` мне разрешена только `_build_leadcall`.
- **Два клиента АТС с ключом `new=true`.** Если новый ключ отменяет старый (не проверено), автозвонок и автообзвон
  будут по очереди сбрасывать ключи друг другу. Каждый раз это стоит одного лишнего запроса: оба клиента один раз
  повторяют запрос после протухшего ключа.
- **Таймаут при создании автоинформатора.** Если АТС создала автоинформатор, а ответ не дошёл (таймаут 15 с,
  в запросе едет файл записи), строка по ТЗ уходит в `failed`. Звонок при этом может состояться без учёта:
  ни итога, ни сделки по «1». Можно перед `failed` поискать автоинформатор по имени, но это решение
  координатора или владельца.
- **Звонок, созданный в 17:59.** АТС набирает номер в течение минуты, то есть уже после 18:00, вне рабочих часов
  автоинформатора, и он может ждать до 10:00 следующего дня. У нас строка через 15 минут получит `unknown`,
  а автоинформатор будет удалён.
- **Заказ дня, вставленный после 18:00 МСК, сразу гаснет** (`not_reached`) по правилу координатора. В инструкцию
  запуска (задача 6) стоит записать: заказ вставляется в день обзвона до 18:00.
- **Входящий звонок лида на …7523.** `digit_from_history` по правилу ТЗ не смотрит `accountcode`, поэтому входящий
  звонок от лида в окне поиска (`gateway` = …7523, `caller_id_number` = лид) тоже сочтётся записью робота.
  Если он попадёт в историю раньше записи робота, итог будет `answered`, а если на входящем есть меню, то и цифра
  с этого звонка. Условие `accountcode == 'outbound'` закрыло бы дыру: у обеих форм записи робота в пробе
  12.12 оно было. Решать координатору.
- `CLAUDE.md` в корне и `raketa-admin-bot/CLAUDE.md`: в них `pbx.py` указан в 584 строки (теперь 631),
  `main.py` — в 1568 (теперь 1614).
- `.env.example` админ-бота по-прежнему без `LEADCALL_*` (отмечено ещё в задаче 1).

## Круг 0 (решения координатора по сомнениям 1–3)

HEAD перед кругом: `4ed1f82` (сверено).

### Что изменено

1. **Сбой создания автоинформатора теперь бывает двух видов** (`adminbot/leadcall/engine.py`, `adminbot/autocall/pbx.py`).
   - АТС ответила ошибкой (`PbxError`) или сбой у нас (например, нет файла записи): строка `failed`, как в ТЗ.
   - Ответа нет (`asyncio.TimeoutError`, `TimeoutError`, любая `aiohttp.ClientError`): строка остаётся `dialing`
     без `informer_id`, в журнале предупреждение. На следующем проходе работает правило 3: `find_by_name`;
     автоинформатор нашёлся — звонок доводится, не нашёлся — `failed` «звонок не создан».
   - Чтобы 5xx шёл в «ответа нет», `call_api` при ответе 5xx бросает `aiohttp.ClientResponseError`
     (`raise_for_status`), а не пытается читать тело. Остальные ответы разбираются как раньше.
   - Карта `pbx.py.map.md` пересчитана: файл стал на 5 строк длиннее.
2. **Запись робота в истории** (`adminbot/leadcall/informer.py`, `digit_from_history`). Засчитываются только две формы,
   обе с `accountcode == "outbound"` и `gateway`, оканчивающимся на номер обзвона:
   - (а) `caller_id_number == "0000"` и последние 10 цифр `destination_number` равны телефону;
   - (б) последние 10 цифр `caller_id_number` равны телефону и `destination_number` пуст.

   Звонок автозвонка (`caller_id_number=100`) и входящий от лида больше не засчитываются.
3. **`App.close`** (`adminbot/main.py`, 6 строк) закрывает клиент АТС автообзвона. Он берётся у движка звонков,
   шага цикла: `self.leadcall.ticks[i].__self__.informer.pbx`, по тому же образцу, что строка про клиент автозвонка
   выше. Выбрал этот путь, потому что он меньше. Взять клиент автозвонка не получится: его может не быть
   (автозвонок выключен) или он может оказаться `MemoryPbx` (репетиция), а вынести его наружу значит править
   `_build_autocall`, `build_app` и `App`. Карта `main.py.map.md` пересчитана, все 56 строк сверены с файлом.

Новые тесты:
- `tests/test_leadcall_informer.py`: `test_autocall_and_incoming_on_trunk_ignored`. В нём запись автозвонка
  нарочно с `accountcode=outbound`, чтобы проверить именно условие на `caller_id_number`; входящий звонок
  с пустым `destination_number`, чтобы проверить именно условие на `accountcode`.
- `tests/test_leadcall_informer.py`: `test_call_api_5xx_is_network_failure_not_pbx_error`.
- `tests/test_leadcall_engine.py`: `test_create_timeout_keeps_dialing_and_finds_by_name` с двумя вариантами,
  таймаут и `ServerDisconnectedError`. Сценарий: строка `dialing` без id → поиск по имени находит → доведена
  до `no_answer`, второго `create` нет, автоинформатор удалён.
- `tests/test_main_resilience.py`: `test_close_closes_leadcall_pbx_session`.

### Коммиты круга 0

- `4978e0d` Автообзвон лидов: запись робота в истории — только две формы с accountcode=outbound (задача 2 ТЗ 2026-12-12, круг 0)
- `0d0e7b7` Автообзвон лидов: АТС не ответила на создание — строка ждёт поиска по имени, 5xx как обрыв (задача 2 ТЗ 2026-12-12, круг 0)
- `8170dd0` Автообзвон лидов: App.close закрывает клиент АТС автообзвона (задача 2 ТЗ 2026-12-12, круг 0)

### Проверка (реальный вывод)

Команда для точечных прогонов, из `raketa-admin-bot/`:
`TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv/bin/python -m pytest <файлы> -q 2>&1 | tail`

Пункт 2, тест до правки (RED):

```
FAILED tests/test_leadcall_informer.py::test_autocall_and_incoming_on_trunk_ignored
1 failed, 11 passed in 0.18s
```

После правки (`test_leadcall_informer.py test_leadcall_engine.py`): `23 passed in 1.56s`.

Пункт 1, тесты до правки (RED):

```
FAILED tests/test_leadcall_informer.py::test_call_api_5xx_is_network_failure_not_pbx_error
FAILED tests/test_leadcall_engine.py::test_create_timeout_keeps_dialing_and_finds_by_name[no_answer0]
FAILED tests/test_leadcall_engine.py::test_create_timeout_keeps_dialing_and_finds_by_name[no_answer1]
3 failed, 23 passed in 1.51s
```

После правки (`test_leadcall_informer.py test_leadcall_engine.py test_autocall_pbx.py`): `80 passed in 1.73s`.
Карта `pbx.py.map.md`: `строк карты: 36 не найдено: 0 строк в файле: 636`.

Пункт 3, тест до правки (RED):

```
FAILED tests/test_main_resilience.py::test_close_closes_leadcall_pbx_session
1 failed, 41 passed in 1.53s
```

После правки: `42 passed in 1.18s`. Карта `main.py.map.md` сверена с файлом: `расхождений: 0` (56 строк, в файле 1620).

Полный прогон админ-бота перед последним коммитом кода круга (`… .venv/bin/python -m pytest -q`):

```
1440 passed, 9 skipped in 17.45s
```

Сверка: 1444 после первого круга + 5 новых (1 + 1 + 2 варианта + 1) = 1449 = 1440 прошедших + 9 пропущенных.
Признаков Python 3.11 в изменённом коде `grep` не нашёл (exit=1).

### Принял сам в круге 0

1. «Ответа нет» — это `asyncio.TimeoutError`, встроенный `TimeoutError` (в 3.10 это разные классы) и любая
   `aiohttp.ClientError`, включая разрыв соединения и 5xx. Всё остальное, включая ответ 200 не в формате JSON
   и отсутствующий файл записи, считается «звонка нет» → `failed`.
2. 5xx в `call_api` превращается в `aiohttp.ClientResponseError` для всех вызовов, не только для создания.
   Для `get` и `history` в движке это ничего не меняет: их сбои и раньше уходили в журнал, а решали
   15-минутный и 10-минутный пределы. Ответы 4xx разбираются как раньше.
3. В тесте движка вариант 5xx не повторяется: что 5xx превращается в `ClientResponseError`, проверяет тест
   транспорта, а движок ловит всю `aiohttp.ClientError`.

### Сомнения после круга 0

Сомнения 1–3 из первого круга закрыты. Сомнения 4 и 5 координатор взял себе (задачи 7 и 6). Остальное
из «Заметил» в силе.

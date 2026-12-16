# Отчёт: итоговая волна правок FW (Р-32, Р-35)

Статус: DONE. Коммит `a98a602` «Wahelp: итоговые правки — гонка, два зависания подряд, пометка
«нет мессенджера» (Р-32, Р-35)» на ветке `max2-main-channel` (HEAD до работы — `d08f166`, сверено).
Не пушил, не сливал.

## П1 — гонка «прочитал, потом записал» (замечание №1)

Найдено по «найди все» (`grep _keeps_main_channel|_resolve_dead_channel|_mark_rate_limited|_mark_hung_channel|MAIN_CHANNEL_RULE_ENABLED`):
чтение статуса перед записью было в трёх местах: `_keeps_main_channel` (её потребители —
`_resolve_dead_channel` и `_mark_rate_limited`, других нет; каждая зовётся из `send_with_rules` и
`send_via_channel`) и `bot.py:_mark_hung_channel` (запасной `UPDATE` после неудачного «оставить»).
`bot.py:_note_client_channel` только проверяет флаг, в базу ради решения не ходит — не трогал.

Сделано:
- `crm/wahelp_dispatcher.py:_keeps_main_channel` удалена (это и было отдельное чтение).
- `crm/wahelp_dispatcher.py:_set_channel_status` — новый ключ `keep_main`: в ветках `empty` и
  `unavailable` к `WHERE` добавляется `AND status <> 'priority'`. Без ключа текст команд прежний.
- `crm/wahelp_dispatcher.py:_touch_channel_error` — новый ключ `only_main`: `AND status = 'priority'`.
- `_resolve_dead_channel` — `_set_channel_status(..., "empty", keep_main=MAIN_CHANNEL_RULE_ENABLED)`.
- `_mark_rate_limited` — правило выключено: прежний вызов `unavailable`; включено: две команды,
  каждая решает по статусу строки в момент записи: `_touch_channel_error(only_main=True)` (основная —
  только ошибка), затем `_set_channel_status("unavailable", keep_main=True)` (прочие — `unavailable`).
- `bot.py:_mark_hung_channel` — см. П2, там же условие в командах.

Правило выключено: путь и число запросов прежние (раньше `_keeps_main_channel` при выключенном
правиле в базу не ходила; теперь её нет, команды те же).

Тесты гонки (`tests/test_wahelp_retry_main.py`): соединение-обёртка `RaceConn` перед первой записью в
`client_channels` с другого соединения делает новый MAX основным (`mark_client_main_channel`) — ровно
окно между старым чтением и записью.
- `test_success_race_keeps_new_main` (удачная отправка, `_resolve_dead_channel`): RED `'empty' != 'priority'`, GREEN.
- `test_rate_limit_race_keeps_new_main` (`_mark_rate_limited`): RED (`unavailable` вместо `priority`), GREEN.

## П2 — два зависания основного подряд (Р-35 п. 2)

Где: `bot.py:_mark_hung_channel`.
- Правило выключено — одна прежняя команда `unavailable` (текст тот же).
- Правило включено — сначала команда `unavailable` с условием в `WHERE`:
  `status <> 'priority' OR (last_error_code = 'sent_timeout' AND (last_success_at IS NULL OR
  last_error_at > last_success_at) AND (priority_set_at IS NULL OR last_error_at > priority_set_at))`,
  `RETURNING 1`. Сняла строку — всё. Нет — вторая команда: `last_error_at=NOW()`,
  `last_error_code='sent_timeout'` с условием `status = 'priority'`. Отдельного чтения нет.

Проверка «что обнуляет счёт» по коду:
- «доставлено»/«прочитано» по этому каналу — `notifications/outbox.py:apply_provider_status_update`:
  если основного нет или он этот же канал — `priority_set_at = NOW()`, `last_success_at = NOW()`.
  Совпадает с ТЗ.
- сообщение клиента — `mark_client_main_channel`: `priority_set_at = NOW()`. Совпадает.
- Сверх ТЗ, по коду: при правиле «слишком много попыток» (`_mark_rate_limited`) и любая другая ошибка
  отправки (`_touch_channel_error` в `send_with_rules`/`send_via_channel`) переписывают
  `last_error_code` на свой текст — значит, такая ошибка между двумя зависаниями тоже обнуляет счёт
  (следующее зависание снова считается первым). Не правил — отмечаю для владельца.
- Удачная отправка (без «доставлено») при правиле строку основного не меняет — счёт не обнуляет,
  как и сказано в Р-35.
- Наблюдение: если у клиента в одном проходе повтора зависли два письма по основному каналу
  (ушли оба до первого «доставлено»), второй вызов `_mark_hung_channel` в том же проходе снимет
  основной. По формулировке Р-35 («второе подряд без «доставлено» между ними») это то же самое;
  отмечаю, чтобы владелец знал.

Тесты (`tests/test_wahelp_retry_main.py`, на базе):
- `test_second_hang_drops_main` — RED (`'priority' != 'unavailable'`), GREEN: после первого `priority`,
  после второго `unavailable`, `priority_set_at IS NULL`, `unavailable_set_at` есть.
- `test_delivery_between_hangs_keeps_main` — «доставлено» через `apply_provider_status_update` по
  письму `clients_max2`; до правки проходил (основной тогда не снимался никогда), после — GREEN.
- `test_client_message_between_hangs_keeps_main` — `mark_client_main_channel(..., "clients_max2", None)`
  между зависаниями; так же: до правки проходил, после — GREEN.
- `test_hung_main_reset_when_rule_off`, `test_hung_main_kept`, `test_hung_other_channel` — прошли без правок.

## П3 — сообщение клиента снимает «нет ни одного мессенджера» (Р-35 п. 1)

Где: `crm/wahelp_dispatcher.py:mark_client_main_channel`, в той же транзакции третьей командой:
`UPDATE clients SET wahelp_requires_connection=false, last_updated = NOW() WHERE id=$1 AND
wahelp_requires_connection` — пишет только если пометка стоит. Вызывается только из
`bot.py:_note_client_channel`, то есть только при включённом правиле и включённом канале.

Найдено по «найди все» (что идёт парой с пометкой): `_mark_requires_connection` ставит
`clients.wahelp_requires_connection=true` и заводит/обновляет строку `wahelp_delivery_issues`
(`resolved_at=NULL`); обработчик `_missing_logger` (в боте `_log_missing_messenger`) — пустой.
Удачная отправка (`_persist_user_id`) снимает только `clients.wahelp_requires_connection` и ставит
`last_updated`; `wahelp_delivery_issues.resolved_at` в коде бота не пишет никто (grep по `resolved_at`).
Поэтому снял ровно эту пометку с `last_updated`, `wahelp_delivery_issues` не трогал.

Тесты (`tests/test_wahelp_main_channel.py`, на базе):
- `test_message_clears_requires_connection` — у клиента все каналы `dead`, пометка стоит; входящее из
  WhatsApp с его номером → пометки нет, `wa` — `priority`. RED (`[(1, True)] != [(1, False)]`), GREEN.
- `test_rule_off_keeps_requires_connection` — правило выключено → пометка стоит (проходит и до, и после).
- `test_unknown_sender_untouched` — дополнен: у клиента ставится пометка, снимок
  `clients.wahelp_requires_connection` до и после — равны.

## П4 — тест повтора (замечание №3)

`tests/test_wahelp_retry_main.py:test_retry_skips_main`: подмена `asyncio.sleep` убрана из общего
списка подмен (жила до очистки) и стоит только вокруг `await bot.retry_pending_sent_messages()`
(`with mock.patch.object(bot.asyncio, "sleep", ...), self.assertRaises(_StopRetryLoop):`). Проходит.

## П5 — карты функций (замечание №6)

- `bot.py.map.md`: строка `_inbound_phone_digits` — вместо «без изменения поведения»: номер-число
  разбирается как строка цифр, логическое значение и прочие не-строки — «номера нет»; строка
  `_mark_hung_channel` — новое поведение; шапка (дата, 15677 строк), запись «Обновлено 2026-12-17»;
  номера после `_mark_hung_channel` сдвинуты на +15. Сверка скриптом: у каждой строки таблицы по
  указанному номеру в `bot.py` стоит объявление этой функции — 0 расхождений.
- `crm/wahelp_dispatcher.py.map.md`: строка `_keeps_main_channel` убрана; описания
  `_touch_channel_error`, `_set_channel_status`, `mark_client_main_channel`, `_resolve_dead_channel`,
  `_mark_rate_limited` обновлены; номера пересчитаны по файлу; шапка — 1307 строк, 48 объявлений.
  Сверка тем же скриптом — 0 расхождений.

## Проверка

- `py_compile` `bot.py`, `crm/wahelp_dispatcher.py`, оба теста — без ошибок (Python 3.11 из
  `.venv-wahelp`; Python 3.10 локально нет; новых конструкций только из 3.11 нет).
- RED до правки кода (`test_wahelp_retry_main.py` + `test_wahelp_main_channel.py`):
  `4 failed, 29 passed` — `test_rate_limit_race_keeps_new_main`, `test_second_hang_drops_main`,
  `test_success_race_keeps_new_main`, `test_message_clears_requires_connection`.
- GREEN те же два файла: `33 passed in 3.99s`.
- Точечно: `test_wahelp_retry_main.py`, `test_wahelp_main_channel.py`, `test_wahelp_max2_channel.py`,
  `test_wahelp_inbound_shape.py`, все `tests/test_*inbound*.py`: `96 passed, 29 subtests passed in 7.35s`.
- Полный `tests/` один раз перед коммитом: `954 passed, 441 subtests passed in 46.07s`
  (было 947, +7 новых тестов).

## Не сделано / заметил, но не трогал

- `CLAUDE.md` проекта называет `crm/wahelp_dispatcher.py (1223 lines)`, на деле 1307 — вне задачи.
- Замечания ревью №2, №4, №5 — по фильтру координатора «на потом», не трогал.
- Обнуление счёта зависаний любой другой ошибкой отправки по основному (см. П2) — решение владельца,
  если это нежелательно.

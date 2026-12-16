# Задача 3 «основной канал — где клиент написал» — отчёт исполнителя

Статус: DONE_WITH_CONCERNS. Опасений по поведению нет; одно отступление в тесте `test_reply_goes_to_new_main` описано ниже.

Стартовый SHA проверен: `git rev-parse --short HEAD` → `66a0d6c`.

## Что сделано

- `crm/wahelp_dispatcher.py`: новая `async def mark_client_main_channel(conn, client_id, channel, wahelp_user_id) -> None`.
  Всё в одной транзакции (`conn.transaction()`):
  - `INSERT … ON CONFLICT (client_id, channel) DO UPDATE`: строка канала заводится, если её нет
    (`phone` берётся из `clients.phone`). Строка получает `status='priority'`, `priority_set_at=NOW()`,
    `unavailable_set_at=NULL`, `wahelp_user_id=COALESCE(новый, прежний)` из любого статуса,
    в том числе из `dead` и `unavailable`;
  - прочие строки клиента со статусом `priority` переводятся в `empty`.
  - `clients.wahelp_preferred_channel` не трогается.
- `bot.py`:
  - `_inbound_phone_digits(data) -> str | None` — прежний разбор номера (`user.phone`/`uid2`/`uid`,
    затем `contact.phone`, `normalize_phone_for_db`), вынесенный без изменения поведения. Обработчик
    теперь вызывает его (`digits = _inbound_phone_digits(data); if not digits: return False`), исход
    тот же, что у прежних двух выходов `return False`.
  - `_note_client_channel(data) -> None` — правило целиком. Первая проверка —
    `wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED` (флаг читается через модуль); выключено или нет
    `pool` — сразу выход, без обращения к базе. Дальше:
    - вид канала по `_resolve_channel_kind(alias, "", uuid)`; не из `CHANNEL_TO_KEY` (`leads`, чужой
      uuid, без канала) или `is_channel_enabled` = False — выход;
    - клиент ищется по `clients.phone_digits`; если номера нет или клиент не найден — по коду
      собеседника `user.id` в `client_channels` (`channel = ключ`, `wahelp_user_id = код`);
    - клиент найден — `wahelp_dispatcher.mark_client_main_channel(conn, client_id, kind, код)`.
    - Код собеседника принимается только целым: `int` (кроме `bool`) или строка из цифр. Всё
      остальное считается отсутствующим, без исключения (решение координатора).
    - Ошибки ловятся. В журнал идёт `WAHelp: основной канал по входящему не записан (канал %s): %s`,
      где только вид канала и имя класса ошибки: в тексте ошибки может оказаться номер.
  - В `handle_wahelp_inbound` — один вызов `await _note_client_channel(data)`, сразу после
    `logger.info("WAHelp входящее: …")` задачи 2 и до проверок текста.
- Карты функций: в `bot.py.map.md` добавлены строки двух новых функций, обновлена строка
  `handle_wahelp_inbound`, добавлена запись «Обновлено», шапка (15625 строк, 502 объявления), номера
  пересчитаны. В `crm/wahelp_dispatcher.py.map.md` добавлена строка `mark_client_main_channel`, номера
  ниже сдвинуты на +42, шапка: 1265 строк, 47 объявлений. Обе карты сверены скриптом: строка N из
  карты должна объявлять названную функцию. Результат: `bot.py` — `rows=502 mismatches=0`,
  `wahelp_dispatcher.py` — `rows=47 mismatches=0`; до правки обе карты против HEAD тоже давали 0.
- В ТЗ шаги задачи 3 отмечены `- [x]`, добавлена строка «Выполнено: bd1b6b9».

## Коммиты

- `bd1b6b9` Wahelp: основной канал — где клиент написал (Р-32, задача 3) — `bot.py`, `bot.py.map.md`,
  `crm/wahelp_dispatcher.py`, `crm/wahelp_dispatcher.py.map.md`, `tests/test_wahelp_main_channel.py`
- `43de0bf` ТЗ Р-32: задача 3 — отметка «Выполнено» — `docs/plans/2026-12-16-второй-max-и-основной-канал.md`

## TDD

RED — тесты написаны до кода:

```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/raketaclean_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/.venv-wahelp/bin/python -m pytest tests/test_wahelp_main_channel.py -q
FAILED …::test_dead_channel_revived
FAILED …::test_message_makes_max2_main
FAILED …::test_message_switches_back
FAILED …::test_phone_formats
FAILED …::test_recognized_by_account
FAILED …::test_reply_goes_to_new_main
FAILED …::test_rule_error_does_not_break_handler
FAILED …::test_unavailable_channel_revived
8 failed, 5 passed in 3.25s
```

Падения по делу: `KeyError: 'max2'` (строки нет), `{'tg': 'dead', 'wa': 'priority'…} != {'tg': 'priority'…}`,
`'unavailable' != 'priority'`, `None != 'priority'`, `AttributeError: … does not have the attribute
'mark_client_main_channel'`. Пять «без изменений» проходили и до кода, так и должно быть: правила ещё
нет, строки не меняются. Ломаться они должны на неверной реализации, а не на её отсутствии.

GREEN:

```
same command → .............   13 passed in 3.04s
```

## Прогоны (каждый файл отдельно, после реализации)

```
tests/test_wahelp_main_channel.py: 13 passed in 3.19s
tests/test_wahelp_max2_channel.py: 13 passed in 1.84s
tests/test_wahelp_inbound_shape.py: 3 passed in 1.31s
tests/test_wahelp_inbound_author.py: 5 passed, 12 subtests passed in 1.57s
tests/test_bonus_burn_warning_inbound.py: 17 passed in 3.86s
tests/test_cleaning_rating_inbound.py: 7 passed in 2.18s
tests/test_promo_inbound.py: 15 passed, 17 subtests passed in 2.78s
```

Общим прогоном тех же файлов: `73 passed, 29 subtests passed in 8.83s`. Обработчик вызывают только эти
файлы (`grep -l handle_wahelp_inbound tests/*.py`); все существующие прошли без правок. Полный `tests/`
не запускал: по брифу это делает задача 4.

## Тесты в новом файле (`tests/test_wahelp_main_channel.py`)

Тест работает на базе, в своей схеме `wahelp_main_channel_test`. `client_channels` создаётся
`bot.ensure_client_channels_schema`, поля оценки — `bot.ensure_orders_rating_schema`, уборки —
миграциями 0006/0010/0016. Подменены: `bot.CHANNEL_UUID_TO_KIND` (пять uuid), флаги в
`wahelp_dispatcher` (правило, новый и старый MAX включены), `CLIENT_MESSAGING_ENABLED=False`,
`_try_enqueue_notification`.

Все 12 тестов из брифа на месте; дополнительно:
- `test_unavailable_channel_revived` — строка `unavailable` становится `priority`,
  `unavailable_set_at` сброшен. Это требование интерфейса «в том числе из `dead` и `unavailable`», в
  списке тестов брифа его не было.
- В `test_recognized_by_account` есть приманка: другой клиент с тем же кодом 4242, но в `tg`. Он не
  трогается, так проверяется фильтр `channel = ключ`.
- В `test_unknown_sender_untouched` ещё два письма: `user.id="abc-4242"` без номера (решение
  координатора: не число — кода нет; если бы цифры выдёргивались из строки, тест упал бы на строке
  `max2` с 4242) и письмо без номера и без кода.
- `test_rule_error_does_not_break_handler` дополнительно проверяет журнал: в нём есть «основной
  канал» и нет цифр номера из текста исключения (`RuntimeError("сбой 79161112233")`).

## Отступление от брифа

`test_reply_goes_to_new_main`: бриф велит проверять статус внутри подменённой `send_with_rules`. В коде
ответ на оценку идёт иначе: `_process_rating_response` → `_try_enqueue_notification` (очередь писем) →
отправщик `notifications/worker.py` → `send_with_rules`. Сам обработчик `send_with_rules` на ветке
оценки не зовёт, поэтому подменённая `send_with_rules` не вызвалась бы вовсе. Проверка перенесена
в подменённую постановку в очередь, то есть в точку отправки этой ветки. В момент постановки:
- строка `max2` уже `priority`;
- `wd._build_channel_sequence_v2` (её берёт `send_with_rules`) первой попыткой даёт
  `("clients_max2", 4242)`;
- событие `order_rating_response_high_client`, `order_id` верный.

Смысл теста («ответ бота уходит в новый основной») сохранён.

## Самопроверка

- При выключенном правиле `_note_client_channel` выходит до любого обращения к `pool` и к разбору
  данных, поэтому старые тесты с поддельным `pool` не задеты.
- Флаги и `mark_client_main_channel` читаются через модуль `wahelp_dispatcher` в момент вызова, тесты
  подменяют их через `mock.patch.object`.
- Не трогал `_resolve_dead_channel`, `_set_channel_status`, повтор и ветки «слишком много попыток»
  (это задача 4), а также лиды и `clients.wahelp_preferred_channel`.
- В журнал не попадают ни номер, ни текст, ни имя: только вид канала и имя класса ошибки.
- `bot.py` на модули не делился. Кодировка и переводы строк сохранены: карта заканчивается тем же `\n`.

## Принял сам

- Код собеседника ≤ 0 считается отсутствующим, чтобы не искать и не записывать `wahelp_user_id = 0`.
- `phone` у новой строки канала берётся подзапросом из `clients.phone`: в сигнатуре из ТЗ телефона нет,
  а остальные вставки в `client_channels` номер пишут.
- Поиск по коду собеседника — `LIMIT 1` без сортировки, как у прежнего поиска клиента по номеру в
  обработчике. Если один код окажется у двух клиентов, выбор между ними случаен.
- `dead_set_at` при оживлении `dead` → `priority` не очищается, его нет в ТЗ. Это безвредно:
  `clear_dead_channels_weekly` выбирает только `status = 'dead'`, а при новой поломке
  `_set_channel_status('dead')` перезаписывает поле.

## Опасения и что заметил, но не трогал

1. Если `user.phone` (или `uid2`, `uid`) придёт числом, а не строкой, `_inbound_phone_digits` бросит
   `TypeError` на `re.sub`. Так было и раньше: тогда падал весь обработчик. Поведение сохранено, как
   требует «вынесено без изменения поведения». В правиле ошибку ловит `_note_client_channel`, но
   поиск по коду собеседника для такого письма уже не выполнится. Строка журнала задачи 2 покажет
   «число из N цифр», если MAX шлёт номер числом.
2. Если в `user.uid` лежит не номер, а код мессенджера, его цифры разбираются как телефон. Так было
   и раньше. Теперь от этого зависит ещё и смена основного: код из 11 цифр, начинающийся на 7 или 8,
   теоретически может совпасть с чужим `phone_digits`. Вероятность низкая; решать, нужно ли сужать
   поля, координатору и владельцу.
3. Код собеседника `data["user"]["id"]` — по-прежнему предположение ТЗ, проверить его можно только
   записью задачи 2 на проде.
4. В `CLAUDE.md` в списке длинных файлов указано старое число строк: `crm/wahelp_dispatcher.py
   (1223 lines)`, сейчас 1265. У `bot.py` число устарело ещё раньше (14971). Не правил, это
   за рамками задачи.
5. В рабочем дереве лежит чужой неотслеживаемый файл
   `docs/reports/2026-12-16-второй-max-задачи-1-2-review.md` (ревьюер или координатор). Не трогал.

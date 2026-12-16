# Задача 4 «повтор без снятия основного» — отчёт исполнителя

Статус: DONE. Ветка `max2-main-channel`, исходный HEAD `375bc14` (сверен первым шагом).

## Коммиты

- `6169f00` — «Wahelp: повтор не снимает основной канал (Р-32, задача 4)»: `bot.py`, `bot.py.map.md`,
  `crm/wahelp_dispatcher.py`, `crm/wahelp_dispatcher.py.map.md`, `tests/test_wahelp_retry_main.py` (новый).
- `22cf341` — «ТЗ Р-32: задача 4 — отметка «Выполнено»»: `docs/plans/2026-12-16-второй-max-и-основной-канал.md`
  (шаги задачи 4 — `[x]`, «Выполнено: 6169f00»). Этот отчёт в git не входит: папка `.superpowers/`
  в `.gitignore`.

## Что сделано

Выжимка (задача 4):

- `bot.py`: новая `async def _mark_hung_channel(conn, client_id: int, channel_key: str) -> None`
  перед `retry_pending_sent_messages`. Правило выключено — прежний SQL без изменений (`unavailable`,
  `unavailable_set_at=NOW()`, `last_error_code='sent_timeout'`, `priority_set_at=NULL`). Правило
  включено (`wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED`, читается через модуль в момент вызова) —
  одним `UPDATE … WHERE status = 'priority' RETURNING 1` строке основного пишутся только
  `last_error_at`, `last_error_code='sent_timeout'`, `updated_at`; не основная строка — прежний SQL.
- `bot.py`, `retry_pending_sent_messages`: прежний встроенный `UPDATE` заменён вызовом
  `_mark_hung_channel(conn, row["client_id"], channel_key)`; комментарий дополнен. Перебор повтора
  не менялся: он и раньше берёт только `empty`, поэтому основной при правиле в повтор не попадает.
- `crm/wahelp_dispatcher.py`: новая `_mark_rate_limited(conn, client_id, channel, error_code)` —
  «слишком много попыток»: при правиле и `priority` у канала — только `_touch_channel_error`,
  иначе прежний `_set_channel_status(..., "unavailable", error_code=...)`. Вызывается в обеих
  ветках: `send_with_rules` и `send_via_channel` (были прямые `_set_channel_status`).

Добавка R2:

- `crm/wahelp_dispatcher.py`: новая `_keeps_main_channel(conn, client_id, channel) -> bool` —
  правило включено и статус строки канала `priority`. При выключенном правиле возвращает `False`
  без запроса в базу, то есть поведение и число запросов ровно прежние.
- `_resolve_dead_channel` при `_keeps_main_channel` ничего не делает; иначе — прежний `empty`.
- Поиск всех мест «после удачной отправки канал → `empty`» (`grep` по `_resolve_dead_channel`,
  `_set_channel_status`, `'empty'` по всем `.py` кроме тестов и админ-бота):
  - `send_with_rules` (вызов `_resolve_dead_channel` после `send_text_message`) — правило действует;
  - `send_via_channel` (то же) — правило действует;
  - больше после отправки `empty` никто не ставит: `_persist_user_id` при конфликте статус не трогает;
    `_fetch_client_channel_rows` (снятие истёкшего `unavailable` и заведение строк),
    `mark_client_main_channel` (входящее), `clear_dead_channels_weekly` (автовозврат) — не про
    отправку; `apply_provider_status_update` (`notifications/outbox.py`) ставит `empty` каналу
    с «доставлено», только когда основной уже другой, — основной не трогает.

## TDD

RED (до правки кода, `tests/test_wahelp_retry_main.py`): `9 failed, 3 passed in 3.18s`. Причины:

```
E           AttributeError: module 'bot' has no attribute '_mark_hung_channel'   (3 теста _mark_hung_channel)
E       AssertionError: 'unavailable' != 'priority'   test_retry_skips_main:246 (повтор ушёл в clients_wa, max2 снят)
E       AssertionError: 'unavailable' != 'priority'   test_rate_limit_keeps_main, test_rate_limit_via_channel_keeps_main
E       AssertionError: 'empty' != 'priority'         test_success_keeps_main, test_success_via_channel_keeps_main,
                                                     test_main_survives_send_then_retry_delivery
```

Прошли сразу (страхуют прежнее поведение): `test_delivered_retry_keeps_main`,
`test_rate_limit_resets_main_when_rule_off`, `test_success_resets_main_when_rule_off`.

GREEN: `12 passed in 3.17s`.

## Проверки

- Точечно: `tests/test_wahelp_retry_main.py tests/test_wahelp_main_channel.py
  tests/test_wahelp_max2_channel.py tests/test_wahelp_inbound_author.py tests/test_wahelp_inbound_shape.py
  tests/test_wahelp_webhook_log.py tests/test_client_messaging.py tests/test_notification_worker.py` —
  `178 passed, 43 subtests passed in 4.54s`.
- Полный прогон `tests/` (один раз, перед коммитом):

```
....................                                                     [100%]
947 passed, 441 subtests passed in 54.77s
```

  Падений нет, пропусков нет. Прежние тесты не правились.
- `py_compile` (`.venv-wahelp`, 3.11) для `bot.py`, `crm/wahelp_dispatcher.py`, нового теста — ок.
  Python 3.10 на машине нет; синтаксис проверен `ast.parse(..., feature_version=(3, 10))` — ок
  для всех трёх файлов. Новых возможностей 3.11 нет.
- Карты: скрипт сверки «строка из карты = объявление функции» — `bot.py.map.md`: 503 строки,
  расхождений 0; `crm/wahelp_dispatcher.py.map.md`: 49 строк, расхождений 0. В `bot.py.map.md`
  кроме новой строки и строки повтора менялись только номера (сверено по диффу).

## Тесты (`tests/test_wahelp_retry_main.py`, своя схема `wahelp_retry_main_test`)

Из выжимки: `test_hung_main_kept`, `test_hung_main_reset_when_rule_off`, `test_hung_other_channel`,
`test_retry_skips_main`, `test_delivered_retry_keeps_main`, `test_rate_limit_keeps_main`.
Из добавки R2: `test_success_keeps_main`, `test_success_resets_main_when_rule_off`,
`test_main_survives_send_then_retry_delivery`.

## Файлы

- `bot.py` (+40 −15)
- `bot.py.map.md` (новая строка `_mark_hung_channel`, строка повтора, запись «Обновлено … задача 4»,
  шапка 15662 строк / 503 объявления, номера ниже 7017 сдвинуты на +25)
- `crm/wahelp_dispatcher.py` (+32 −2)
- `crm/wahelp_dispatcher.py.map.md` (строки `_keeps_main_channel`, `_resolve_dead_channel`,
  `_mark_rate_limited`, шапка 1297 строк / 49 объявлений, номера ниже пересчитаны)
- `tests/test_wahelp_retry_main.py` (новый, 12 тестов)
- `docs/plans/2026-12-16-второй-max-и-основной-канал.md` (отметки задачи 4)

## Принял сам

- `test_rate_limit_keeps_main` из выжимки разделён на два теста: правило включено
  (`test_rate_limit_keeps_main`) и выключено (`test_rate_limit_resets_main_when_rule_off`).
- Добавил два коротких теста на второе место вызова (`send_via_channel`), раз добавка требует
  «правило одно для всех»: `test_success_via_channel_keeps_main`, `test_rate_limit_via_channel_keeps_main`.
- Общая проверка «правило включено и канал основной» вынесена в `_keeps_main_channel`
  (её зовут и удачная отправка, и «слишком много попыток»).
- `_mark_hung_channel` при правиле — одним `UPDATE … RETURNING`, без отдельного чтения статуса.
- Цикл повтора бесконечный; в тесте он прерывается подменой `asyncio.sleep` (паузы от 1 секунды
  бросают исключение-наследник `BaseException`, чтобы цикл его не проглотил), а `bot.MOSCOW_TZ`
  подменён поясом, где сейчас около полудня: иначе с 00:00 до 00:10 по Москве окно повтора пустое
  и тест падал бы в это время суток.

## Самопроверка

- Оба выключателя выключены — путь кода прежний: `_keeps_main_channel` сразу `False` без запроса,
  `_mark_hung_channel` выполняет прежний SQL; полный набор прошёл без правок.
- Флаг правила в `bot.py` читается только через модуль (`wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED`).
- Ошибка «не подключён» (`dead`) не тронута — основной снимается только ей, как в брифе.
- В журнал новых строк не добавлено (ни телефонов, ни текстов).
- Лиды не затронуты: обе новые проверки — только в ветках `recipient_kind == "client"`.

## Замечания и что не трогал

- По замыслу брифа при включённом правиле основной, который молча не доставляет (каждый раз висит
  10 минут), основным остаётся навсегда: каждое письмо сначала идёт туда, а через 10 минут — повтором
  в следующий мессенджер. Снимает его только явная ошибка «не подключён». Это решение брифа, кодом
  не менял; координатору — на заметку для пробы.
- Шапка корневого `CLAUDE.md` в ветке называет устаревшее число строк `bot.py` (14971) и
  `crm/wahelp_dispatcher.py` (1223) — не моя задача, не трогал.

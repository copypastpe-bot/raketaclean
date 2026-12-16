# Отчёт исполнителя: задача 1 «новый MAX как канал» (Р-32)

Статус: DONE_WITH_CONCERNS. Замечания ниже, ни одно не блокирует задачи 2–4.

ТЗ: `docs/plans/2026-12-16-второй-max-и-основной-канал.md`, задача 1. Рабочая копия `.worktrees/max2-main-channel`,
ветка `max2-main-channel`, исходный HEAD `a099e2e` (сверен первым шагом).

## Коммиты

- `068ab1f` Wahelp: второй MAX как канал (Р-32, задача 1): код, тест, карты, строка в `CLAUDE.md`, флажки шагов в ТЗ.
- `741fabf` ТЗ Р-32: задача 1 — отметка «Выполнено». Строка `Выполнено: 068ab1f` под задачей 1. Отдельным
  коммитом, потому что коммит не может содержать собственный SHA.

## Что сделано

`crm/wahelp_service.py`:
- `"clients_max2"` добавлен в `ChannelKind`;
- в `CHANNEL_ENV_KEYS` добавлена пара `("WAHELP_CLIENTS_MAX2_PROJECT_ID", "WAHELP_CLIENTS_MAX2_CHANNEL_UUID")`.

`crm/wahelp_dispatcher.py`:
- новые имена из раздела «Интерфейсы»:
  - `MAX2_CHANNEL = "clients_max2"`;
  - `MAX2_CHANNEL_ENABLED`: `WAHELP_CLIENTS_MAX2_ENABLED`, по умолчанию `"0"`;
  - `MAIN_CHANNEL_RULE_ENABLED`: `WAHELP_MAIN_CHANNEL_RULE_ENABLED`, по умолчанию `"0"`;
  - `CHANNEL_TO_KEY[MAX2_CHANNEL] = "max2"`, всегда;
  - `KEY_TO_CHANNEL` — обратная карта;
  - `is_channel_enabled(channel)`;
  - `client_channel_order()`: WA → TG → MAX2 → MAX по текущим флагам;
- модульный `CHANNEL_ORDER` удалён и заменён на `client_channel_order()`. Снаружи файла его никто не читал (проверено grep);
- `is_channel_allowed_for_event`: выключенный выключателем канал → `False`. Правило промо старого MAX
  (`MAX_PROMO_ENABLED`) теперь действует и на новый MAX. Для wa/tg/max поведение не изменилось;
- `send_via_channel`: для `clients_max2` у клиента адрес берётся из новой
  `_client_channel_user_id(conn, client_id, channel) -> int | None` (`client_channels.wahelp_user_id` строки `max2`);
- `_persist_user_id`: для `clients_max2` пишутся только `clients.wahelp_requires_connection=false`
  (и `last_updated`) и `client_channels.wahelp_user_id`. `ValueError` нет, колонки `wahelp_user_id_wa/tg/max`
  не трогаются;
- `_fetch_client_channel_rows`: недостающие строки. По решению R1 строка `max2` заводится только при
  `MAX2_CHANNEL_ENABLED`, а wa/tg/max заводятся как раньше;
- `_available_empty_channels` идёт по `client_channel_order()`;
- в шапку модуля добавлены две строки о новом MAX.

`notifications/outbox.py`: `_map_channel_to_key("clients_max2") == "max2"`.

`bot.py`:
- `from crm import wahelp_dispatcher`: флаги читаются через модуль в момент вызова;
- `CHANNEL_ALIAS_TO_KIND`: добавлены `clients_max`, `clients_max2`;
- `CHANNEL_UUID_TO_KIND`: добавлены `WAHELP_CLIENTS_MAX_CHANNEL_UUID → clients_max` и
  `WAHELP_CLIENTS_MAX2_CHANNEL_UUID → clients_max2`;
- `retry_pending_sent_messages`:
  - `clients_max2` попадает в список каналов повтора при `wahelp_dispatcher.MAX2_CHANNEL_ENABLED`;
  - в порядке перебора `("max2", "clients_max2")` стоит перед старым MAX при включённом выключателе и
    разрешённом событии;
  - ключ строки канала берётся из `wahelp_dispatcher.CHANNEL_TO_KEY`.

Карты:
- новая `crm/wahelp_dispatcher.py.map.md`, 46 объявлений, все номера сверены скриптом;
- строка о ней в списке карт `CLAUDE.md`;
- `bot.py.map.md`: запись «Обновлено 2026-12-16», строк 15495, строка `retry_pending_sent_messages`; номера
  пересчитаны по всему файлу скриптом (499 строк, расхождений 0);
- `notifications/outbox.py.map.md`: строк 805, строка `_map_channel_to_key`, номер `apply_provider_status_update` 616 → 618.

## Где ветки `if/elif` «ключ ↔ вид канала» заменены картами

- `crm/wahelp_dispatcher.py:_fetch_client_channel_rows`: первый разбор строк (wa/tg/max → вид) заменён на `KEY_TO_CHANNEL`;
- `crm/wahelp_dispatcher.py:_fetch_client_channel_rows`: повторный разбор после добавления недостающих тоже на `KEY_TO_CHANNEL`;
- `crm/wahelp_dispatcher.py:_get_dead_channels`: на `KEY_TO_CHANNEL`;
- `bot.py:retry_pending_sent_messages`: перевод в обратную сторону, вид канала → ключ (`clients_wa` → `wa` и т. д.),
  заменён на `wahelp_dispatcher.CHANNEL_TO_KEY.get(row["channel"])`.

Остальные ветки по виду канала не трогал:
- `send_via_channel` и `_persist_user_id`: там вид канала → поле `ClientContact` или колонка `clients`, а у нового
  MAX ни того, ни другого нет, поэтому добавлена отдельная ветка;
- `_build_channel_sequence` и `_build_client_phone_attempts`: это путь лидов и не-клиентов, по ТЗ его не трогаем.

## TDD

RED (тест написан до кода):
```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/raketaclean_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/.venv-wahelp/bin/python -m pytest tests/test_wahelp_max2_channel.py -q
...
E           AttributeError: <module 'crm.wahelp_dispatcher' ...> does not have the attribute 'MAX2_CHANNEL_ENABLED'
FAILED tests/test_wahelp_max2_channel.py::Max2ChannelFlagsTests::test_bonus_letters_in_max2
FAILED ...::Max2ChannelFlagsTests::test_is_channel_enabled
FAILED ...::Max2ChannelFlagsTests::test_keys_max2_regardless_of_switch
FAILED ...::Max2ChannelFlagsTests::test_max2_disabled_not_allowed
FAILED ...::Max2ChannelFlagsTests::test_order_max2_before_max
FAILED ...::Max2ChannelFlagsTests::test_order_max2_off
FAILED ...::Max2ChannelFlagsTests::test_outbox_key_max2
FAILED ...::Max2ChannelFlagsTests::test_promo_not_in_max2
FAILED ...::Max2ChannelRealDbTests::test_backfill_max2_only_when_enabled
FAILED ...::Max2ChannelRealDbTests::test_persist_user_id_max2
FAILED ...::Max2ChannelRealDbTests::test_priority_max2_first
FAILED ...::Max2ChannelRealDbTests::test_promo_skips_max2_main
FAILED ...::Max2ChannelRealDbTests::test_send_via_channel_max2_uses_stored_id
13 failed in 2.42s
```
Причины падения тестов без флагов (`-k 'persist or outbox'`):
```
E       AssertionError: None != 'max2'
E           ValueError: Unknown channel for clients: clients_max2
```

GREEN (та же команда после реализации):
```
.............                                                            [100%]
13 passed in 1.97s
```

Тесты в `tests/test_wahelp_max2_channel.py`, всего 13:
- 8 без базы: шесть из списка ТЗ, плюс `test_is_channel_enabled` и `test_keys_max2_regardless_of_switch`;
- 5 на базе: четыре из ТЗ, плюс `test_backfill_max2_only_when_enabled` по решению R1. Выключено: строк
  `max/tg/wa`, цепочка `wa, tg, max`. Включено: строка `max2` появилась, цепочка `wa, tg, max2, max`.

## Прогон тестов (по файлу, `rtk proxy` + `perl alarm 540`, база `raketaclean_test`)

Взяты все файлы в `tests/`, где упоминаются `wahelp_dispatcher`, `client_channels` или `outbox`, плюс файлы из ТЗ.
Правок в них нет.

```
test_wahelp_max2_channel: 13 passed in 1.93s
test_promo_inbound: 15 passed, 17 subtests passed in 2.71s
test_bonus_burn_warning_inbound: 17 passed in 3.77s
test_cleaning_rating_inbound: 7 passed in 1.84s
test_wahelp_inbound_author: 5 passed, 12 subtests passed in 1.33s
test_bonus_burn_warnings_job: 9 passed in 2.16s
test_bonus_correction_letters: 9 passed in 2.14s
test_confirmation_reschedule: 42 passed, 2 subtests passed in 9.25s
test_notification_worker: 19 passed, 2 subtests passed in 1.43s
test_notify_bus: 3 passed in 1.26s
test_quiet_hours: 14 passed, 7 subtests passed in 1.43s
test_rating_texts: 6 passed in 1.04s
```
Последний прогон, все 12 файлов одним запуском перед коммитом: `159 passed, 40 subtests passed in 18.33s`.
Полный `tests/` не запускал: по ТЗ это делается в задаче 4.

## Изменённые файлы

- `crm/wahelp_service.py`
- `crm/wahelp_dispatcher.py`
- `crm/wahelp_dispatcher.py.map.md` (новый)
- `notifications/outbox.py`
- `notifications/outbox.py.map.md`
- `bot.py`
- `bot.py.map.md`
- `CLAUDE.md`
- `tests/test_wahelp_max2_channel.py` (новый)
- `docs/plans/2026-12-16-второй-max-и-основной-канал.md` (флажки и строка «Выполнено»)

## Самопроверка

- Оба выключателя выключены: цепочка wa → tg → max, правило промо для старого MAX и добавление недостающих
  строк wa/tg/max такие же, как раньше. Строка `max2` не заводится. Все 12 файлов тестов проходят без правок.
- Строка `max2`, оставшаяся со времени, когда выключатель был включён, при выключенном выключателе в цепочку
  не попадает: основной `max2` отсекает проверка `is_channel_allowed_for_event` в `_build_channel_sequence_v2`,
  а свободные каналы берутся по `client_channel_order()`.
- Новые адреса во входящих (`CHANNEL_UUID_TO_KIND`/`CHANNEL_ALIAS_TO_KIND`) меняют только `preferred_channel`
  у `ClientContact`. Клиентская цепочка `_build_channel_sequence_v2` его не читает, цепочка лидов
  `_build_lead_sequence` тоже. Поведение отправки от этого не меняется.
- В журнал ничего нового не пишется: ни телефонов, ни текстов, ни имён.
- Путь лидов (`_build_channel_sequence`, `_build_lead_sequence`, `_build_client_phone_attempts`) не тронут.
  `ensure_client_channels_schema` тоже не тронута.

## Замечания (не правил, выходит за задачу 1)

1. Это поведение было и до задачи, но оно важно для задач 3 и 4. После удачной отправки `send_with_rules` и
   `send_via_channel` вызывают `_resolve_dead_channel`, а та делает `_set_channel_status(..., "empty")`. Это
   безусловный `SET status='empty'`: основной канал (`priority`) сбрасывается в `empty` после каждой удачной
   отправки, а восстанавливает его только отчёт «доставлено» из `outbox.apply_provider_status_update`. Если
   правило основного по сообщению клиента должно держаться, это место надо учесть.
2. Особый случай: выключатель нового MAX включили, `max2` успел стать основным, потом выключатель выключили.
   Строка `max2` остаётся `priority`. Цепочка её пропускает, но `outbox.apply_provider_status_update` не даст
   другому каналу стать основным, потому что «основной уже есть». Клиенту письма доходят через свободные
   каналы, просто основного у него не будет, пока выключатель снова не включат. По ТЗ это допустимо:
   выключенный канал не участвует в правиле основного. Отмечаю для владельца.
3. В `retry_pending_sent_messages` для старого MAX оставлена копия флага `WAHELP_CLIENTS_MAX_ENABLED` из `bot.py`.
   Она читает ту же переменную окружения, что и `wahelp_dispatcher.MAX_CHANNEL_ENABLED`, с тем же значением по
   умолчанию. Менять это задача не требовала. Новый флаг читается через модуль.
4. В списке карт `CLAUDE.md` устарело число строк `bot.py` (написано 14971, на деле 15495). Не правил: это не моя строка.

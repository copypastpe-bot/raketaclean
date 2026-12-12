# Отчёт исполнителя: задача 3 ТЗ 2026-12-12 (автообзвон лидов): amoCRM, очередь сделок и метка 1000

Исполнитель: `implementer` (Opus). Ветка `lead-autocall`, старт с `314fd68` (сверено `git rev-parse --short HEAD`).
ТЗ: `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 3; требования взяты из
`.superpowers/sdd/2026-12-12-автообзвон-лидов/task-3-brief.md`.

## Что сделано

- `adminbot/amo/client.py`: метод `set_contact_number_field(contact_id, *, field_id, value) -> Intent`.
  Шлёт `PATCH /api/v4/contacts/{id}` с телом `{"custom_fields_values": [{"field_id": …, "values": [{"value": …}]}]}`
  через `_perform`, поэтому в репетиции в сеть ничего не уходит. Карта `client.py.map.md` обновлена.
- `adminbot/amo/ids.py`: `SOURCE_ENUM_ACTIVE_SALE = 892307`, `FIELD_CONTACT_BONUS = 1407397`
  (второе в новом разделе «Кастомные поля контакта»).
- `adminbot/autocall/leads.py`: `LEADCALL_TAG = "автообзвон"`. В `AUTOCALL_TAGS` тег не добавлен.
- `adminbot/leadcall/crm.py` (новый файл): `LeadcallCrm(store, amo, own_pool, mail, settings, *, now)`, `tick()`,
  `note_text(pressed_at)`, `deal_failed_text(phone10, error)`.
  - Сделки. Сначала дописываются строки `queued`, у которых уже есть `deal_id`: им нужно только примечание.
    Затем, если сейчас от 10:00 до 20:00 МСК, с последнего `deal_created_at` прошло не меньше 600 с и
    `autocall_busy()` ложно, берётся старшая строка `queued` без сделки. Порядок: контакт по телефону
    (10 цифр, проверка как в `_find_contact`); если не найден, `create_contact(FALLBACK_NAME, "+7"+phone10)`;
    потом `create_lead(...)`. Сразу после этого в базу пишутся `deal_id` и `deal_created_at`, `deal_status`
    остаётся `queued`. Затем `add_note`, и только после него `deal_status='created'`.
  - Метка. Берутся строки с итогом `answered`/`pressed_2` и пустым `metka_status`. Каждому контакту с этим
    номером пишется `set_contact_number_field(…, FIELD_CONTACT_BONUS, 1000)`, после чего `done`. Если
    контактов нет, `no_contact`.
  - Сбои. Строка повторяется следующим проходом. После трёх сбоев подряд ставится `failed`, по сделке ещё уходит
    сообщение владельцу `Автообзвон: не завёл сделку по {for_owner(телефон)} — позвоните сами. Ошибка: {текст}`.
    Счётчики сбоев хранятся в памяти процесса по id строки, новых столбцов нет. Текст ошибки в журнале и в
    `last_error` проходит через `mask_in_text`.
- `adminbot/leadcall/store.py`: класс `LeadcallCrmCall` и методы хранилища `deals_without_note`,
  `next_queued_deal`, `last_deal_created_at`, `save_deal`, `pending_metka`, `set_crm_status`.
  `autocall_busy()` взят готовый, из задачи 2.
- `adminbot/main.py`: `_build_leadcall` получает `live_amo`/`rehearsal_amo` и одной строкой вешает `crm.tick`
  в `ticks` после `engine.tick`. Клиент амо выбирается по `LEADCALL_DRY_RUN`. Карта `main.py.map.md` обновлена:
  номера пересчитаны и сверены скриптом по факту.
- Тесты:
  - `tests/test_leadcall_crm.py`: все 8 тестов из ТЗ и 3 сверх списка (см. «Принял сам», п. 14);
  - `tests/test_amo_write.py`: `test_set_contact_number_field_payload` и новый случай `contact_number_field`
    в параметрах `test_dry_run_sends_nothing`.
- В ТЗ шаги задачи 3 отмечены `- [x]`.

## Коммиты

- `9a29623` Автообзвон лидов: запись числового поля контакта в amoCRM, id поля «Бонусные баллы» и «Активной продажи», тег «автообзвон» (задача 3 ТЗ 2026-12-12)
- `d50db44` Автообзвон лидов: очередь сделок для нажавших «1» и метка 1000 в контактах amoCRM (задача 3 ТЗ 2026-12-12)
- `2c2d430` Автообзвон лидов: шаг amoCRM в цикле автообзвона, клиент амо по LEADCALL_DRY_RUN (задача 3 ТЗ 2026-12-12)
- `7f094c6` ТЗ 2026-12-12: шаги задачи 3 отмечены выполненными

## Чем проверял

Все прогоны запускались из `raketa-admin-bot/` командой
`TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' .venv/bin/python -m pytest <…> -q 2>&1 | tail -N`.

До работы, полный прогон `tests`:

```
1441 passed, 9 skipped in 17.38s
```

RED, тесты написаны, кода ещё нет:

```
tests/test_leadcall_crm.py:19: in <module>
    from adminbot.autocall.leads import AUTOCALL_TAGS, LEADCALL_TAG, PROMO_TAG
E   ImportError: cannot import name 'LEADCALL_TAG' from 'adminbot.autocall.leads' (...)
ERROR tests/test_leadcall_crm.py
1 error in 0.26s
```

```
FAILED tests/test_amo_write.py::test_set_contact_number_field_payload - Attri...
FAILED tests/test_amo_write.py::test_dry_run_sends_nothing[contact_number_field]
2 failed, 22 passed in 0.14s
```

GREEN, после кода (`tests/test_leadcall_crm.py tests/test_amo_write.py`):

```
35 passed in 1.55s
```

Соседние тесты (`test_leadcall_crm`, `test_amo_write`, `test_leadcall_engine`, `test_leadcall_store`, `test_promo_callback`):

```
86 passed in 4.81s
```

Полный прогон админ-бота перед последним коммитом кода:

```
1456 passed, 9 skipped in 17.33s
```

Прирост 15 тестов: 13 мои (11 в `test_leadcall_crm.py`, 2 в `test_amo_write.py`) и 2 из параллельного коммита
координатора `316f5a2` (`tests/test_phone.py`). Импорт сборки проверен командой
`.venv/bin/python -c "import adminbot.main"`, вывод `import-ok`. Номера в картах `main.py.map.md` и
`client.py.map.md` сверены скриптом с определениями в файлах, расхождений 0.

## Принял сам

1. Подпись `LeadcallCrm(store, amo, own_pool, mail, settings, *, now=…)` повторяет `LeadcallEngine`. `own_pool` взят
   по интерфейсу ТЗ, но не используется: SQL идёт через хранилище.
2. SQL лежит в `store.py`, а не в `crm.py`, хотя `store.py` нет в списке файлов задачи 3. Так устроен модуль
   («SQL живёт здесь»), и так же поступила задача 2.
3. Репетиция: `tick` ничего не делает, не трогает ни amoCRM, ни базу. Строк звонков в репетиции нет, делать нечего.
   При этом клиент в репетиции всё равно `rehearsal_amo`. Если переключиться из боя в репетицию, оставшиеся
   `queued` и строки без метки ждут возврата в бой.
4. Строка «сделка есть, примечания нет» дописывается без окна 10–20, без 10-минутной паузы и без проверки
   автозвонка. Координатор снял для неё только паузу, остальное я снял сам: примечание автозвонок не запускает.
5. Время в примечании берётся из `finished_at`: робот видит конец звонка не позже чем через 30 с. Если его нет,
   берётся `started_at`. Точное время нажатия в базе не хранится.
6. «Старшая строка» понята как строка с наименьшим `id`.
7. Контакт сделки (найденный или заведённый) запоминается в памяти по id строки. Если `create_lead` упал, повтор
   не заводит второй контакт: свежий контакт амо по поиску может отдать не сразу. После перезапуска память пустая.
8. Текст ошибки: `str(exc)`, если он пуст — имя класса, затем `mask_in_text`. Этот же замаскированный текст идёт
   в сообщение владельцу. Телефон в начале сообщения полный (`for_owner`).
9. Сообщение владельцу уходит, только если отметка `failed` записалась в базу. Если база недоступна, счётчик
   сбрасывается, и строка получает ещё попытки. Так владелец не звонит человеку, которому робот потом всё же
   заведёт сделку.
10. При успехе `last_error` очищается: сделка `created`, метка `done` или `no_contact`.
11. Действие в `Intent`: `set_contact_number_field`. Вид сообщения владельцу: `leadcall_deal_failed`.
12. В `main.py` кроме тела `_build_leadcall` изменены строка импорта `LeadcallCrm` и место вызова в `build_app`:
    туда добавлены `live_amo, rehearsal_amo`. Без этого клиент амо не передать.
13. Метка обрабатывает за проход все ждущие строки, без предела на пачку (в день их не больше ~100).
14. Тесты сверх списка ТЗ:
    - `test_deal_three_failures_owner_message`: три сбоя, `failed`, точный текст владельцу, маска в `last_error`;
    - `test_metka_no_contact_and_failed_after_three`;
    - `test_rehearsal_touches_nothing`;
    - случай `contact_number_field` в `test_dry_run_sends_nothing`.
    Подделка amo расширена прямо в тесте (`CrmAmo(FakeAmo)`), `tests/fakes.py` не тронут.

## Не сделано

Всё из задачи 3 сделано.

## Сомнения

- Если трижды подряд не удалось дописать примечание к уже заведённой сделке, строка получает `failed`, а владелец
  сообщение «не завёл сделку — позвоните сами». Так буквально требует ТЗ. Но сделка в amoCRM есть, и автозвонок
  её поведёт, так что человеку могут позвонить двое. Нужен ли для этого случая другой текст или вообще
  без сообщения, решает координатор или владелец.
- Защита от второго контакта живёт только в памяти процесса (п. 7). Если служба перезапустится между
  `create_contact` и `create_lead`, контакт может завестись дважды. Столбца под `contact_id` нет, по решению
  координатора новые столбцы не заводились.

## Заметил, но не трогал

- В корневом `CLAUDE.md` и в `raketa-admin-bot/CLAUDE.md` устарели числа строк. Там `main.py` указан с 1568 строками,
  сейчас их 1626. `client.py` в корневом указан с 503 строками, сейчас 514; в `raketa-admin-bot/CLAUDE.md` его
  нет в списке карт, хотя карта есть.
- `tests/fakes.py`: `FakeAmo.create_contact` не сохраняет телефон, поэтому заведённый контакт двойник по номеру
  не находит.

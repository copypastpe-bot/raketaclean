# Задача 3 ТЗ сгорания бонусов: ручные команды пишут в журнал — отчёт исполнителя

Дата: 2026-12-10. Исполнитель: implementer (Opus). Ветка `bonus-burn-fix`, старт с `8e9b2ba` (сверено).
ТЗ: `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 3.

Статус: DONE_WITH_CONCERNS (сомнения ниже, в коде и тестах всё зелёное).

## Что сделано

- `loyalty/store.py`: функция `apply_manual_bonus(conn, client_id, *, new_balance, actor_id, source, now) -> int`
  и константа `MANUAL_LOT_TTL = 365 дней`.
  - `new_balance` ниже нуля становится 0;
  - в одной транзакции: сначала `SELECT COALESCE(bonus_balance,0) … FROM clients WHERE id=$1 FOR UPDATE`
    (решение координатора R6: блокировка и чтение карточки одним запросом), потом строка журнала, потом карточка;
  - разница с карточкой — строка `reason='manual_adjustment'`, `created_at = happened_at = now`;
    плюс — `expires_at = now + 365 дней`, минус — без срока; `meta = {"source": source, "by": actor_id}`;
  - разница 0 — ничего не пишет, возвращает `new_balance`;
  - карточка — `bonus_balance = new_balance`, `last_updated = NOW()`.
- `bot.py`: все четыре места ручной правки карточки зовут `apply_manual_bonus`, `now = datetime.now(timezone.utc)`,
  `actor_id = msg.from_user.id`. Ответы админу не менялись.
- `tests/test_bonus_manual.py`: четыре теста из ТЗ и пятый — на R6.
- `bot.py.map.md`: шапка (строк 14937, запись об изменении), номера пересчитаны по всему файлу скриптом
  (490 объявлений, 490 строк карты, сдвинулось 205, пропавших нет).

## Найденные места ручной правки `bonus_balance` (все переведены)

Поиск: `grep -n "bonus_balance" bot.py cleaning/*.py` плюс по всему репозиторию вне соседних служб.

| Где (строка после правки) | Что | `source` в `meta` |
|---|---|---|
| `bot.py:9061` `client_edit_apply`, поле «Бонусы установить» | ставит цифру | `client_edit_set` |
| `bot.py:9079` `client_edit_apply`, поле «Бонусы добавить/убавить» | текущий остаток + дельта | `client_edit_add` |
| `bot.py:9287` `client_set_bonus` (`/client_set_bonus`) | ставит цифру | `client_set_bonus` |
| `bot.py:9314` `client_add_bonus` (`/client_add_bonus`) | остаток из найденной карточки + дельта | `client_add_bonus` |

Номера в ТЗ (~9155–9180, ~9367, ~9387) не совпали с кодом: на `8e9b2ba` эти места были на 9056–9083, 9284 и 9304–9307.
Мест ручной правки сверх известных четырёх не нашлось.

## Карточка меняется мимо журнала не вручную — не трогал

- `bot.py:11630–11655` — удаление заказа: удаляет строки журнала заказа (`11639`) и уменьшает карточку
  `GREATEST(… - (earned - spent), 0)` (`11649`). В ТЗ — «~11722–11739», «на потом».
- `bot.py:14309–14311` — заказ по счёту: при `is_wire_payment` не зовётся `post_order_bonus_delta`, а трата уже
  записана в журнал (`bot.py:14156–14166`) — карточка не уменьшается. В ТЗ — «~14240–14257, ~14393–14397», «на потом».
- `bot.py:6040`, `6061` `post_order_bonus_delta` — карточка += начислено − потрачено при обычном заказе; строки журнала
  пишутся рядом, при создании заказа (`bot.py:14156–14192`). Не ручное, журнал есть.
- `bot.py:6004–6037` `bonus_baseline_init` — ставит карточку из суммы по заказам без журнала; вызовов в репозитории нет
  (`grep -rn bonus_baseline_init` — только определение). Мёртвый код.
- `cleaning/handlers.py:985–987` — проведение уборки: журнал пишется (`spend`/`accrual`), карточка ставится целой цифрой
  из прочитанного ранее остатка без блокировки строки (тот же риск, что R6, но не ручное).
- `cleaning/admin_ops.py:177` — отмена уборки: журнал пишется (`refund`, `reversal`), карточка меняется добавлением.
- Для полноты, с журналом: `bot.py:4318` (промо-минимум), `bot.py:6418` (подарок ко дню рождения),
  `loyalty/store.py:99` (сгорание), `scripts/run_birthday_backfill.py:63, 111` (разовый скрипт).

## Проверка

TDD. RED — тесты до функции:

```
E   ImportError: cannot import name 'apply_manual_bonus' from 'loyalty.store' (/Users/evgenijpastusenko/Projects/raketaclean/loyalty/store.py)
ERROR tests/test_bonus_manual.py
1 error in 0.11s
```

RED по R6 — функция без `FOR UPDATE` (тест `test_waits_for_concurrent_settle`: незакоммиченное сгорание −200 на
карточке 500, ручная команда «поставить 400»):

```
E       AssertionError: 200 != 400
FAILED tests/test_bonus_manual.py::BonusManualTests::test_waits_for_concurrent_settle
1 failed, 4 passed in 0.81s
```

(журнал 200, карточка 400: без блокировки правка прочла старые 500 и записала −100 вместо +100.)

GREEN после `FOR UPDATE` (точечно, вместе с тестами задачи 2):

```
.............                                                            [100%]
13 passed in 3.34s
```

После правки `bot.py` — `test_bonus_manual`, `test_bonus_settle`, `test_birthday_jobs_order`: `15 passed in 3.39s`;
`test_blue_menu_help` (упоминает команды): `6 passed, 115 subtests passed in 1.21s`.

Разовая проверка проводки обработчиков (скрипт в scratchpad, не коммитился): `bot.client_set_bonus`,
`bot.client_add_bonus`, `bot.client_edit_apply` с подменой `pool` и `has_permission` на тестовой базе:

```
client_set_bonus 1000: card=1000 journal=1000 last=(1000, manual_adjustment, срок=да, {'by': 42, 'source': 'client_set_bonus'})
client_add_bonus -300: card=700 journal=700 last=(-300, manual_adjustment, срок=нет, {'by': 42, 'source': 'client_add_bonus'})
edit set 500: card=500 journal=500 last=(-200, manual_adjustment, срок=нет, {'by': 42, 'source': 'client_edit_set'})
edit add +250: card=750 journal=750 last=(250, manual_adjustment, срок=да, {'by': 42, 'source': 'client_edit_add'})
edit add -9999: card=0 journal=0 last=(-750, manual_adjustment, срок=нет, {'by': 42, 'source': 'client_edit_add'})
```

Полный прогон один раз перед коммитом `bot.py` (последний коммит после него — только отметка в ТЗ):

```
822 passed, 441 subtests passed in 48.11s
```

(817 на старте + 5 новых.)

## Коммиты

- `c90b8c1` Бонусы: ручная правка пишет строку журнала manual_adjustment (задача 3 ТЗ сгорания)
- `84488a9` Бонусы: ручные команды админа меняют карточку через журнал (задача 3 ТЗ сгорания)
- `7cbc488` ТЗ сгорания бонусов: задача 3 выполнена

## Принял сам

- Значения `source`: `client_set_bonus`, `client_add_bonus`, `client_edit_set`, `client_edit_add` (в ТЗ не заданы).
- Клиента с таким `id` нет — функция ничего не пишет и возвращает 0 (в ТЗ не сказано; прежний код в этом случае
  тоже ничего не менял, `UPDATE` на 0 строк).
- Пятый тест `test_waits_for_concurrent_settle` сверх четырёх из ТЗ — держит решение R6.

## Сомнения

- Изменение поведения, которое задаёт ТЗ: `/client_set_bonus` и поле «Бонусы установить» раньше принимали
  отрицательное число и ставили карточку ниже нуля; теперь ставят 0.
- «Добавить/убавить»: текущий остаток читается вызывающим кодом до блокировки (так требует сигнатура ТЗ:
  `new_balance = остаток + дельта`). Если сгорание пройдёт между чтением и вызовом, карточка и журнал останутся
  равны, но сгоревшее вернётся клиенту как ручная прибавка. Окно — доли секунды между двумя запросами.

## Не сделано

Всё из задачи 3 сделано.

## Заметил, но не трогал

- Номера строк в ТЗ для задачи 3 и мест «на потом» сдвинуты относительно кода (на ~90–100 строк вверх); актуальные — выше.
- `cleaning/handlers.py:987` ставит карточку целой цифрой без блокировки строки — тот же класс гонки, что R6.
- `cleaning/admin_ops.py` пишет `refund` без срока: возврат при отмене уборки для расчёта не сгорает никогда.
- `bonus_baseline_init` (`bot.py:6004`) — мёртвый код, ставит карточку мимо журнала.

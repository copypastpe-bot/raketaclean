# 2026-12-10 — бонусы: круг правок 2 (G1–G5), отчёт исполнителя

Список правок: `docs/reports/2026-12-10-бонусы-круг-правок-2.md`. Решение: `DECISIONS.md`, Р-12 (п. 1, 2, 3, 6).
Ветка `bonus-burn-fix`, старт с `27a182f` (сверено `git rev-parse --short HEAD` → `27a182f`).

## Итог

Статус: DONE. Все пять пунктов сделаны по TDD, каждый своим коммитом. Полный прогон перед последним коммитом:
`850 passed, 441 subtests passed in 42.34s` (на старте 836; новых тестов 14).

| Пункт | Коммит | Тема |
|---|---|---|
| G2 | `5005df4` | сгорание читает журнал клиента само, под блокировкой |
| G1 | `e513109` | ручная правка сначала дожигает истёкшее |
| G3 | `99c3c48` | письмо «Корректировка бонусов» сначала дожигает истёкшее |
| G4 | `1e7f2cf` | проведение уборки прибавляет и вычитает, а не ставит цифру |
| G5 | `e25b411` | нечитаемая строка журнала не останавливает бота |

Точечные прогоны — командой из ТЗ (`TEST_DB_DSN=… rtk proxy perl -e 'alarm 540; exec @ARGV' .venv-wahelp/bin/python -m pytest …`).

## G2. Сгорание под блокировкой клиента

Сделано:
- `loyalty/store.py`, `settle_client(conn, client_id, now)`: параметр `rows` убран; первой командой транзакции
  `SELECT id FROM clients WHERE id = $1 FOR UPDATE`, затем журнал клиента читается всегда сам (`load_ledger`).
- `bot.py`, `_expire_old_bonuses`: вместо снимка `load_all_ledgers` — список номеров
  `SELECT DISTINCT client_id FROM bonus_transactions WHERE client_id IS NOT NULL ORDER BY client_id`,
  `settle_client` каждому; импорт `load_all_ledgers` из `bot.py` убран (в `loyalty/store.py` функция осталась —
  ей пользуется `scripts/bonus_correction.py`, скрипт не менялся).
- Тесты `tests/test_bonus_settle.py`:
  `test_expire_old_bonuses_does_not_repeat_burn_from_elsewhere` (тест из списка: между «снимком» и обходом клиента
  сжигает другой путь — обход не сжигает второй раз, строка `expire` одна) и
  `test_settle_waits_for_client_and_reads_ledger_after` (два сгорания одновременно: второе ждёт строку клиента
  и видит сожжённое первым).

RED (до правки):
```
E       AssertionError: Tuples differ: (1, []) != (0, [])
E       AssertionError: Tuples differ: (500, 500) != (500, 0)
FAILED tests/test_bonus_settle.py::BonusSettleTests::test_expire_old_bonuses_does_not_repeat_burn_from_elsewhere
FAILED tests/test_bonus_settle.py::BonusSettleTests::test_settle_waits_for_client_and_reads_ledger_after
2 failed, 8 deselected in 1.92s
```
GREEN (settle, manual, correction, letters, birthday_jobs_order): `31 passed in 5.95s`.

### Взаимные блокировки (что выяснил)

Источник фактов: код и дамп схемы `recon/data/bot_db_schema.sql`. На проде у журнала два внешних ключа:
`bt_client_fk` (client_id → clients, ON DELETE CASCADE) и `bt_order_fk` (order_id → orders); у `cleaning_orders`
ключ на `clients` (миграция `0006_cleaning.sql`). Значит, любая вставка в журнал или в уборки берёт на строку клиента
лёгкую блокировку «ключ не трогать» (KEY SHARE).

- `settle_client` берёт ровно одну строку — клиента — первой командой своей транзакции. Дальше: чтение журнала,
  вставка своей строки `expire` (её внешний ключ — та же строка клиента, уже взятая сильнее; `order_id` пустой,
  заказы не трогаются), обновление той же строки клиента. Держа блокировку, он ничего другого не ждёт, поэтому
  замкнуть круг сам не может. Внешние транзакции вокруг него: ежедневный обход и подарок — без внешней транзакции;
  ручная правка — транзакция начинается с `settle_client`, дальше та же строка; письмо — транзакция начинается
  с `settle_client`, дальше вставка в очередь писем и правка своей строки `correction` (её держит только разовый скрипт).
- Проведение заказа (`bot.py` ~14209): транзакция начинается с `INSERT INTO clients … ON CONFLICT DO UPDATE` — строка
  клиента берётся первой; карточку потом меняет `post_order_bonus_delta` отдельной транзакцией (клиент, затем заказ).
  Кто бы ни взял клиента первым, второй ждёт, ничего не держа, — круга нет.
- Проведение уборки (`do_provesti`) и отмена уборки (`cleaning/admin_ops.py` ~145–180): вставка в уборки/журнал
  (KEY SHARE на клиента), потом обновление карточки. Если сгорание уже ждёт эту строку, уборка обновляет карточку,
  не вставая за ним в очередь: единственный держатель строки — она сама (так Postgres повышает свою же блокировку).
  Если сгорание взяло клиента раньше, уборка ждёт на своей первой вставке и ничего нужного сгоранию не держит.
- Проверено опытом на тестовой базе со схемой с внешним ключом как на проде (скрипт в рабочей папке сессии,
  в репозиторий не добавлен): уборка вставила трату, сгорание встало ждать, уборка обновила карточку и закоммитила,
  сгорание прочитало журнал уже с тратой:
  ```
  settle ждёт уборку: True
  уборка записала 800, сгорело 300, карточка 500, журнал 500
  ```

## G1. Ручная правка сначала дожигает истёкшее

Сделано:
- `apply_manual_bonus(conn, client_id, *, new_balance=None, add=None, actor_id, source, now)`: ровно одно из двух,
  иначе `ValueError`. В транзакции: `settle_client(conn, client_id, now)` → карточка (`FOR UPDATE`) →
  цель = `new_balance` или `карточка + add`, ниже нуля — 0 → разница строкой `manual_adjustment`, как раньше.
- `bot.py`: поле «Бонусы добавить/убавить» в `client_edit_apply` и `/client_add_bonus` передают `add=delta`;
  чтение остатка до блокировки в `client_edit_apply` убрано. «Поставить» (`client_set_bonus`, «Бонусы установить»)
  не менялись. Ответы админу прежние.
- Тесты `tests/test_bonus_manual.py`: `test_set_burns_expired_first` (поставить 500 при 800, из них 500 истекли →
  500 после правки и после сгорания), `test_add_burns_expired_first` (добавить 100 → 400 и 400), карточка = сумма
  журнала в обоих; `test_needs_exactly_one_of_set_and_add`; без базы — `test_client_add_bonus_passes_add`,
  `test_client_edit_add_passes_add`.

RED:
```
E           TypeError: apply_manual_bonus() got an unexpected keyword argument 'add'
E                   TypeError: apply_manual_bonus() missing 1 required keyword-only argument: 'new_balance'
E       AssertionError: 500 != 0
E       KeyError: 'add'
E       KeyError: 'add'
5 failed, 5 passed in 2.79s
```
(`500 != 0` — после «поставить 500» ежедневное сгорание сжигало ещё 500.)
GREEN (manual, settle, correction, letters): `34 passed in 6.11s`.

## G3. Письмо сначала дожигает истёкшее

Сделано: `_send_bonus_correction_letters` — в транзакции клиента сначала `settle_client(conn, client_id, now_utc)`,
потом карточка (`SELECT COALESCE(bonus_balance, 0)`, не ниже 0) — «На счёте» и порог `skipped`. Карточка больше
не берётся в выборке строк `pending` (там был `LEFT JOIN clients`). Строка ближайшего сгорания — как раньше.
Тест `tests/test_bonus_correction_letters.py::test_letter_burns_expired_before_sending`.

RED:
```
E       AssertionError: 'Корр[16 chars]в\n+900\nНа счёте: 1 229\nБлижайшее сгорание: 929 — 01.06.2027' != 'Корр[16 chars]в\n+900\nНа счёте: 929\nБлижайшее сгорание: 929 — 01.06.2027'
1 failed, 7 deselected in 1.79s
```
GREEN (letters, settle, manual): `28 passed in 5.10s`.

## G4. Уборка прибавляет и вычитает

Сделано: `cleaning/handlers.py`, `do_provesti` — `UPDATE clients SET bonus_balance = COALESCE(bonus_balance, 0) - $1 + $2
WHERE id = $3 RETURNING bonus_balance` через `fetchval`; это значение идёт в уведомление вместо прежнего `new_balance`.
Больше в уборке ничего не менялось. Новый тест `tests/test_bonus_cleaning.py` (живая база): между чтением клиента
и записью карточки другое соединение сжигает 300 настоящим `settle_client` → карточка = 1000 − 300 − 200 + начислено,
карточка = сумма журнала, в уведомление ушла та же цифра.

RED:
```
E       AssertionError: 1040 != 740
FAILED tests/test_bonus_cleaning.py::CleaningBonusBalanceTests::test_burn_between_read_and_write_stays_in_card
1 failed in 1.46s
```
После правки упали 5 старых тестов на подменных соединениях (`AttributeError: '_ProvestiConn' object has no attribute
'fetchval'`) — их фейкам в `tests/test_cleaning_olya_messages.py` и `tests/test_cleaning_pending_reports.py` добавлен
`fetchval`, отвечающий только на этот запрос.
GREEN: `26 passed in 1.48s` (bonus_cleaning + два файла с фейками); соседние тесты уборки и меню админа:
`99 passed, 164 subtests passed in 14.24s`.

## G5. Нечитаемая строка журнала

Сделано:
- `loyalty/store.py`: `LedgerLoadError(ValueError)` с `row_id`, `client_id`; текст
  «строка журнала бонусов N (клиент M) не читается: пометка не объект | номер уборки не число» — без телефона
  и без содержимого пометки. `_meta` отказывает, если пометка не объект; `_row` превращает ошибки разбора в `LedgerLoadError`.
- `_expire_old_bonuses`: после G2 журнал читается внутри `settle_client` под прежним `except` на клиента — клиент
  пропускается, в `errors` и журнал работы идёт текст с номером строки; кода добавлять не понадобилось.
- `_accrue_birthday_bonuses`: до записи подарка — `load_ledger` клиента; не читается → подарка нет, клиент в `errors`
  и в журнале работы (прежний `except`), остальные обрабатываются.
- `_send_bonus_correction_letters`: при сборе очереди `LedgerLoadError` → предупреждение
  «bonus_correction_letters: клиент X пропущен, строка Y осталась pending: …», клиент не в очереди, строка `pending`.
- `_get_next_bonus_expire_date`: `LedgerLoadError` → предупреждение в журнал работы и `None`.
- `scripts/bonus_correction.py` не менялся: `load_all_ledgers` теперь падает с `LedgerLoadError` (громко, с номером строки).
- Тесты: `test_unreadable_row_load_error_names_row`, `test_expire_skips_client_with_unreadable_row`,
  `test_birthday_skips_client_with_unreadable_row`, `test_next_expire_date_none_for_unreadable_row`
  (`tests/test_bonus_settle.py`), `test_unreadable_row_keeps_letter_pending` (`tests/test_bonus_correction_letters.py`).
  В каждом: клиент с битой строкой и нормальный; нормальный обработан, битый пропущен; в журнале работы номер
  клиента и строки, телефона нет.

RED:
```
E       AssertionError: Lists differ: [501, 502] != [502]
E       AssertionError: 'строка журнала бонусов 2 (клиент 501)' not found in "client 501: 'list' object has no attribute 'get'"
E       AttributeError: 'list' object has no attribute 'get'
E               AttributeError: module 'loyalty.store' has no attribute 'LedgerLoadError'
E       AttributeError: 'list' object has no attribute 'get'
5 failed, 18 deselected in 2.43s
```
(подарок записывался клиенту с битой строкой; ошибка без номера строки; дата сгорания и письма падали целиком.)
GREEN (все `tests/test_bonus_*.py` + `test_birthday_jobs_order.py`): `57 passed in 6.51s`.
Полный прогон: `850 passed, 441 subtests passed in 42.34s`.

## Карты функций

- `bot.py.map.md`: номера пересчитаны после каждого пункта, описания `_expire_old_bonuses`,
  `_get_next_bonus_expire_date`, `_accrue_birthday_bonuses`, `_send_bonus_correction_letters` дополнены, четыре строки
  «Обновлено» (G2, G1, G3, G5), «строк: 15081». Сверка всех 493 строк карты с файлом скриптом: `rows 493, mismatched 0`.
- `cleaning/handlers.py.map.md`: номера после `do_provesti` +3, внутренние ссылки 991/1007/1024 → 994/1010/1027,
  «2086 строк». Сверка: `rows 81, mismatched 0`.

## Принял сам

1. Второй тест на G2 (`test_settle_waits_for_client_and_reads_ledger_after`) сверх теста из списка — без него
   блокировку в `settle_client` не проверяет ничто.
2. В старом `test_waits_for_concurrent_settle` (G1) история сделана согласованной: вместо «500 истекли, параллельно
   сожжено 200» — «200 истекли и сожжены параллельно, 300 живые». Со старой историей правка после G1 сама дожгла бы
   остаток 300, и ожидаемая строка `[100]` стала бы `[400]` (рассуждение, прогоном на старой истории не проверял).
   Смысл теста (правка ждёт строку клиента и берёт свежую карточку) сохранён.
3. «Ровно одно из двух» в `apply_manual_bonus` — `ValueError`, с тестом.
4. Тесты обработчиков «добавить/убавить» — без базы, на подменном пуле, в `tests/test_bonus_manual.py`.
5. Тест G4 — новый файл `tests/test_bonus_cleaning.py`; фейкам двух старых тестов уборки добавлен `fetchval`.
6. G4: `int(await conn.fetchval(...))` без запасного значения — строка клиента существует до конца транзакции
   (её держит внешний ключ вставки уборки).
7. G5, подарок: проверка журнала `load_ledger` до записи подарка, а не обёртка всего клиента в транзакцию — меньше
   меняет поведение при других ошибках (раньше подарок при сбое письма оставался — так и осталось).
8. G5: тексты причин фиксированные («пометка не объект», «номер уборки не число»), а не текст исключения — значение
   из пометки в журнал работы не попадает.
9. G2: момент сгорания `now_utc` по-прежнему берётся один раз до обхода; `settle_client` при отсутствии строки клиента
   работает как раньше (на проде таких строк нет: каскадное удаление по внешнему ключу).

## Не сделано

Всё из G1–G5 сделано. `SESSION_LOG.md`, ТЗ и список правок не трогал (файлы координатора). Этот отчёт не закоммичен.

## Заметил, не трогал

- После G1 ручная правка читает журнал клиента (через `settle_client`): при битой строке правка этого клиента упадёт
  исключением в обработчике, админ ответа не получит. В G5 ручная правка не названа — решение за владельцем.
- Другие виды «нечитаемости» не входят в G5 и не ловятся как ошибка загрузки: строка `reset` без `meta.balance`
  (`KeyError` в `compute_state`; при сборе очереди писем уронит всё задание) и строка, у которой пусты и
  `happened_at`, и `created_at` (ошибка сортировки). Строки `reset` пишет только разовый скрипт и всегда с `balance`.
- `_expire_old_bonuses` берёт `balance` для уведомления до `settle_client`, вне блокировки (оставлено как в задаче 2).
- Ежедневный обход теперь ждёт любую открытую транзакцию, держащую строку клиента, даже когда сжигать нечего
  (раньше ждал только при записи). Транзакции заказа и уборки короткие — заметной задержки не жду.

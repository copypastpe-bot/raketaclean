# Отчёт исполнителя: задача 5 ТЗ 2026-12-12 (автозвонок не путает звонок робота со своим)

Исполнитель: `implementer` (Opus). ТЗ: `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 5.
Ветка `lead-autocall`, старт с `7455dfb` (сверено).

**Статус: DONE.**

## Суть

Автозвонок перестал принимать звонок робота автообзвона лидов за свой. Раньше он брал первую
попавшуюся запись истории АТС с телефоном клиента. Теперь записи робота отсеиваются в обоих
местах, где автозвонок ищет по телефону. Если подошло несколько своих записей, берётся ближайшая
по времени начала к моменту попытки.

## Что сделано

- `adminbot/autocall/pbx.py`:
  - новая `is_leadcall_record(record) -> bool` с определением из ТЗ дословно. Запись робота —
    это `caller_id_number == "0000"`, или событие `transfer` на `5010`/`5011`, или
    `accountcode == "outbound"` при непустых последних 10 цифрах `caller_id_number`
    и пустом `destination_number`;
  - константы `LEADCALL_CALLER_ID = "0000"`, `LEADCALL_TRANSFER_NUMBERS = ("5010", "5011")`;
  - `outcome_from_history`: записи робота пропускаются; новый необязательный
    `called_at: Optional[datetime] = None`. Если совпало больше одной записи и `called_at` дан,
    берётся ближайшая по `start_stamp`. Без `called_at` берётся первая, как раньше;
  - `OnlinePbx.call_outcome` передаёт `called_at` в `outcome_from_history`;
  - `contact_from_history`: записи робота пропускаются;
  - докстрины трёх функций дополнены.
- `adminbot/autocall/pbx.py.map.md`: новые строки, номера пересчитаны (636 → 686 строк),
  сверка скриптом: каждая строка карты указывает на своё определение, расхождений 0.
- `tests/test_autocall_pbx.py`: прежние тесты не менялись, добавлены новые в конец файла
  (подробно ниже).
- В ТЗ шаги 1–5 задачи 5 отмечены `- [x]`.

## Шаг 1: места автозвонка, где запись истории выбирается по телефону клиента

Поиск по всем `adminbot/autocall/*.py` и вызовам из `adminbot/`, `tests/`. Шаблоны:
`mongo_history|outcome_from_history|contact_from_history|_matches_phone|caller_id_number|destination_number|_last10_digits|call_outcome|contact_since|history`,
отдельно `start_stamp|_request(|call_api|records` вне `pbx.py`.

| Место | Что делает | Что сделано |
|---|---|---|
| `pbx.py` `outcome_from_history` (через `_matches_phone`) | итог попытки: запись по хвосту `destination_number` = клиент, бралась первая | записи робота отсеиваются; при `called_at` берётся ближайшая по `start_stamp` |
| `pbx.py` `OnlinePbx.call_outcome` | запрос истории в окне [called_at−60; +900], разбор в `outcome_from_history` | передаёт `called_at` |
| `pbx.py` `contact_from_history` | «клиент перезвонил»: самая ранняя запись, где caller или destination = клиент | записи робота отсеиваются |
| `pbx.py` `OnlinePbx.contact_since` | запрос истории, разбор в `contact_from_history` | не менялось: выбор записи сидит в `contact_from_history` |
| `pbx.py` `_matches_phone` | сравнение хвоста `destination_number` | не менялось: вызывается только из `outcome_from_history`, отсев стоит раньше |
| `pbx.py` `_client_was_dialled` | разбирает уже выбранную запись, а не выбирает её | не менялось |
| `pbx.py` `OnlinePbx.call_now` | при таймауте выдаёт синтетический id `search:{телефон}:{время}`; по нему `call_outcome` ищет по телефону | не менялось: сам записи не выбирает |
| `pbx.py` `MemoryPbx.call_outcome` / `contact_since` | подделка, историю не разбирает | не менялось |
| `engine.py:343`, `engine.py:488` | вызовы `pbx.call_outcome` / `pbx.contact_since` | не менялось: сигнатуры протокола `Pbx` прежние |
| `chain.py`, `leads.py`, `notes.py`, `store.py`, `watcher.py`, `window.py` | к истории АТС не обращаются (поиск пуст) | — |

## Коммиты

- `90da58a` — Автозвонок не путает звонок робота автообзвона со своим: is_leadcall_record,
  ближайшая запись к called_at (задача 5 ТЗ 2026-12-12). В коммите `pbx.py`, `pbx.py.map.md`,
  `tests/test_autocall_pbx.py` и отметки шагов в ТЗ.
- Коммит с этим отчётом: «Отчёт исполнителя: задача 5 ТЗ 2026-12-12».

## Проверка

До работы: в админ-боте 1475 тестов (`pytest tests/ --collect-only -q` → `1475 tests collected`),
`tests/test_autocall_pbx.py` → `54 passed`.

RED (тесты написаны, кода ещё нет):

```
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[pressed-1]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[pressed-2]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[silent]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[caller-0000-only]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[transfer-5010-only]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record[transfer-5011-only]
FAILED tests/test_autocall_pbx.py::test_outcome_ignores_leadcall_record_only_robot_in_window
FAILED tests/test_autocall_pbx.py::test_outcome_picks_nearest_to_called_at[far-first]
FAILED tests/test_autocall_pbx.py::test_outcome_picks_nearest_to_called_at[near-first]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[pressed-1]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[pressed-2]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[silent]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[caller-0000-only]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[transfer-5010-only]
FAILED tests/test_autocall_pbx.py::test_contact_ignores_leadcall_record[transfer-5011-only]
15 failed, 54 passed in 0.36s
```

Почему падали: записи робота с нажатием старый код принимал за свою попытку
(`assert <Outcome.CONNECTED> is <Outcome.MANAGER_NO_ANSWER>`); у формы «без нажатия» и у теста
ближайшей записи не было параметра `called_at`
(`TypeError: outcome_from_history() got an unexpected keyword argument 'called_at'`); каждая
запись робота считалась «клиент перезвонил» (`assert datetime(2026, 10, 20, 12, 25, 49, …) is None`).

GREEN:

```
tests/test_autocall_pbx.py            → 69 passed in 0.24s
tests/test_autocall_engine.py tests/test_leadcall_informer.py → 70 passed in 1.52s
tests/ (полный прогон админ-бота)     → 1481 passed, 9 skipped in 18.71s
```

1481 + 9 = 1490 = 1475 до работы + 15 новых.

## Новые тесты

- `test_outcome_ignores_leadcall_record[форма]`: в окне запись робота с тем же номером (первая
  в списке и ближе к попытке) и своя запись. Итог «менеджер не взял» по своей записи,
  и без `called_at`, и с ним.
- `test_outcome_ignores_leadcall_record_only_robot_in_window`: в окне только запись робота.
  Итог `None`: своей записи ещё нет, движок подождёт.
- `test_outcome_picks_nearest_to_called_at[far-first|near-first]`: две свои записи, +2 с
  (разговор) и +46 с (отклонена, как в инциденте 05.12). Берётся ближняя при любом порядке.
- `test_contact_ignores_leadcall_record[форма]`: запись робота после `since` не считается
  «клиент перезвонил» (`None`). Настоящий входящий после неё считается.

Формы записи робота: три настоящие по пробе 12.12 («нажал 1», «нажал 2», «без нажатия»)
и три, где сработает только один признак из определения («только caller 0000»,
«только перевод на 5010», «только перевод на 5011»). Телефоны вымышленные: `79990000001`,
`79990000002`.

## Принял сам

1. Отсев записей робота в `outcome_from_history` стоит до выбора между поиском по uuid
   и по телефону, то есть работает и при поиске по uuid. Там он ничего не меняет:
   uuid записи робота не совпадает с id звонка автозвонка.
2. Выбор ближайшей записи: запись без разбираемого `start_stamp` считается самой дальней,
   при равенстве берётся первая по списку. Одна совпавшая запись выбирается как раньше,
   `start_stamp` ей не нужен.
3. Аннотация `Optional[datetime]` вместо `datetime | None` из ТЗ: так написан весь файл,
   смысл тот же (в файле есть `from __future__ import annotations`, на Python 3.10 работает).
4. Константы `0000` и `5010`/`5011` заведены в `pbx.py`, а не взяты из
   `adminbot/leadcall/informer.py`: тот сам импортирует из `pbx.py`, получился бы круговой импорт.
5. Как читается определение: «`destination_number` пуст» — поле отсутствует, `None` или строка
   из пробелов. Значения `"0000"`, `"outbound"`, `"5010"`/`"5011"` сравниваются точно.
6. Тестов больше, чем три названных в ТЗ: формы параметризованы, и добавлен
   `test_outcome_ignores_leadcall_record_only_robot_in_window` (форма инцидента «своей записи
   в истории ещё нет»). Прежние тесты не тронуты.
7. В подделанных записях робота стоит `contacted: true` и ненулевое время разговора. Это
   предположение, вживую не видели. Нужно оно для того, чтобы старый код давал отличимый
   итог и тест падал.

## Что не сделано

- Нет отдельного теста, что `OnlinePbx.call_outcome` передаёт `called_at` в разбор: ТЗ называет
  только тесты чистых функций. Передача проверена чтением кода (одна строка в `call_outcome`).

## Заметил, но не трогал

1. Выбор ближайшей записи не закрывает инцидент 05.12 полностью. Если своей записи в истории
   ещё нет, а отклонённая попытка автозвонка по второй сделке на тот же номер уже лежит, она
   останется единственной совпавшей и будет выбрана. Это защита от двойной заявки
   (`TODO.md`, «В планах»).
2. Третий признак (`outbound`, телефон в caller, destination пуст) основан на одной пробе
   12.12. Если настоящий входящий от клиента когда-нибудь придёт в такой форме, автозвонок
   перестанет видеть его как «клиент перезвонил». По разведке 23.10 у записей автозвонка
   и входящих `accountcode = inbound`, поэтому риск низкий. Форма записи робота, когда линия
   не ответила вовсе, вживую не видена (ТЗ, «Факты АТС»). Сверить в задаче 7.
3. В корневом `CLAUDE.md` и `raketa-admin-bot/CLAUDE.md` для `pbx.py` указано 584 строки,
   на деле 686 (было 636 ещё до этой задачи).
4. Пока шла работа, в ветке появились чужие коммиты (`865c90e`, `cd40eba`, `f8820e9`, круг
   правок механика и ревью задачи 4). Их файлы не трогал.

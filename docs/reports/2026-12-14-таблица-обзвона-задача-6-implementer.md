# Отчёт исполнителя: таблица обзвона, задача 6 (рабочий бот — бонусы и срок из кампании)

Дата: 2026-12-15. Исполнитель: implementer (Opus). Ветка `leadcall-table`, worktree `.worktrees/leadcall-table`.
ТЗ: `docs/plans/2026-12-14-таблица-обзвона.md`, задача 6. Старт с `123602c` (сверено `git rev-parse --short HEAD`).

## Итог

Статус: DONE. Начисление за «1» теперь берёт число бонусов, срок и метку (название кампании) из кампании
порции звонка; константы 1000 и 15.01.2027 из кода убраны.

## Коммиты

- `89649b9` — Автообзвон: рабочий бот берёт бонусы и срок из кампании (код + тесты)
- `9f2270b` — Карта bot.py: кампания в run_leadcall_apply, номера пересчитаны
- `44aa58c` — ТЗ таблицы обзвона: задача 6 выполнена
- последний коммит — этот отчёт

## Что сделано по пунктам задачи

1. `LEADCALL_CAMPAIGNS_SOURCE = "adminbot.leadcall_campaigns"` — `bot.py:7737`, сразу после
   `LEADCALL_CALLS_SOURCE` / `LEADCALL_DAYS_SOURCE`. Запрос `run_leadcall_apply` (`bot.py:7753–7762`) берёт
   `k.name, k.bonus, k.bonus_expires_at` через порцию: `JOIN {LEADCALL_CAMPAIGNS_SOURCE} k ON k.id = d.campaign_id`
   (`bot.py:7758`); `d.label` больше не читается. Соединение внутреннее: после миграции 024 у порции
   `campaign_id NOT NULL`.
2. `apply_leadcall_bonus(conn, *, call_id, phone10, name, label, bonus: int, expires_at: datetime, now)` —
   `loyalty/leadcall.py:58–68`; `delta` — `bonus` (`:108`), `expires_at` — из аргумента (`:110`), прибавка
   к балансу — `int(card) + bonus` (`:115`); вид бонуса `lead_autocall` не менялся. `meta.label` — название
   кампании: `run_leadcall_apply` передаёт `label=row["name"]`, `bonus=row["bonus"]`,
   `expires_at=row["bonus_expires_at"]` (`bot.py:7773–7775`).
3. Запись в журнал — `+%s бонусов` с числом кампании (`bot.py:7779–7780`).
4. Докстроки модуля `loyalty/leadcall.py`, функции `apply_leadcall_bonus`, `run_leadcall_apply` и комментарий
   у констант приведены к новому смыслу (без «1000» и «15.01»).
5. Карта `bot.py.map.md`: строк 15488 (+6), запись «Обновлено 2026-12-15», описание `run_leadcall_apply`,
   номера всех 499 объявлений сверены скриптом с `bot.py` — расхождений 0 (до правки тоже было 0).
6. В ТЗ под задачей 6 оба шага отмечены `[x]`, строка «Выполнено: 2026-12-15, implementer (Opus), коммит 89649b9».

## Где были `LEADCALL_BONUS` / `LEADCALL_BONUS_EXPIRES_AT` и что с ними стало

Поиск `grep -rln LEADCALL_BONUS` по рабочей копии (без `.git` и окружений) до правки:

| Место | Что стало |
|---|---|
| `loyalty/leadcall.py:22`, `:24` — объявления (+ комментарий `:23`, импорт `MOSCOW_TZ` `:19`) | удалены; импорт `MOSCOW_TZ` больше не нужен — удалён |
| `loyalty/leadcall.py:108`, `:110`, `:115` — строка журнала и баланс | заменены параметрами `bonus`, `expires_at` |
| `tests/test_leadcall_apply.py:29` (импорт), `:178` (проверка срока) | местные `BONUS = 1000`, `EXPIRES_AT = 2027-01-15 23:59:59+03` — значения декабрьской кампании, которую тесты заводят в подделке схемы |
| `tests/test_ledger_lead_autocall.py:11`, `:21`, `:24` | местные `BONUS`, `EXPIRES_AT` с теми же значениями; тест о расчёте журнала, смысл не менялся |
| `docs/plans/2026-12-12-автообзвон-лидов.md`, `docs/reports/2026-12-12-автообзвон-задача-4-implementer.md`, `docs/plans/2026-12-14-таблица-обзвона.md`, `.superpowers/.../task-6-brief.md` | история и ТЗ — не трогал |

После правки в коде и тестах ссылок нет: тот же поиск вне `docs/` и `.superpowers/` даёт 0 строк.

## Тесты

Число тестов до работы: `pytest tests/ --collect-only -q` → `901 tests collected`.
Точечно до правки: `tests/test_leadcall_apply.py tests/test_ledger_lead_autocall.py` → `9 passed`.

Подделка схемы в `tests/test_leadcall_apply.py`: таблица `leadcall_campaigns` (`id`, `name text NOT NULL UNIQUE`,
`bonus int NOT NULL`, `bonus_expires_at timestamptz NOT NULL` — как в `024_leadcall_campaigns.sql`), у
`leadcall_days` — `campaign_id bigint NOT NULL REFERENCES leadcall_campaigns`, `label` с умолчанием `''`
(как после 024: метку у новых порций не пишут — тест доказывает, что метка берётся из кампании). Помощник
`_day(...)` заводит кампанию и порцию; подменяется и `bot.LEADCALL_CAMPAIGNS_SOURCE`.

Новый `test_bonus_from_campaign`: кампания «Автообзвон — 3 — январь», 700 бонусов до `2027-02-01 23:59:59+03`,
и в том же проходе звонок декабрьской кампании. Проверки: `delta = 700`, `expires_at` — тот, `meta.label` —
название кампании, баланс и сумма журнала 700; у звонка декабрьской кампании — 1000 и свой срок; в журнале
бота строка звонка с `+700 бонусов`.

Красный до правки — да, по сути (после добавления одной константы, чтобы подмена в тесте не падала):

```
E           TypeError: apply_leadcall_bonus() got an unexpected keyword argument 'bonus'
E       AssertionError: 1000 != 700
E       AssertionError: {'label': '', 'source': 'leadcall', 'call_id': 1} != {'source': 'leadcall', 'call_id': 1, 'label': 'Автообзвон — 1 — лиды'}
FAILED tests/test_leadcall_apply.py::LeadcallApplyTests::test_bonus_applied_once
FAILED tests/test_leadcall_apply.py::LeadcallApplyTests::test_bonus_from_campaign
FAILED tests/test_leadcall_apply.py::LeadcallApplyTests::test_new_card_status_lead_with_bonus
3 failed, 5 passed in 2.05s
```

После правки точечно: `tests/test_leadcall_apply.py tests/test_ledger_lead_autocall.py` → `10 passed in 2.04s`
(`test_bonus_applied_once` зелёный).

Полный прогон `tests/` (из корня worktree, интерпретатор `.venv-wahelp` основной копии):

```
902 passed, 441 subtests passed in 52.05s
```

Тесты админ-бота не запускал (по условию).

## Сомнения

- Порядок выкатки обязателен: соединение с `adminbot.leadcall_campaigns` внутреннее. Если рабочий бот
  поедет раньше миграции 024 (или у роли `bot` не будет `SELECT` на кампании), проход раз в минуту будет
  падать целиком с ошибкой «нет таблицы / нет прав» — ни одного начисления, пока не выкатят админ-бот.
  ТЗ это и задаёт (задача 7), но стоит держать в голове.
- Пробные кампании: рабочий бот начисляет бонус и по строке пробной кампании (как и раньше по пробе 13.12) —
  на номер владельца упадут бонусы пробной кампании. ТЗ про это ничего не говорит; поведение не менял.

## Заметил, но не трогал

- Корневой `CLAUDE.md` пишет `bot.py (14971 lines)`, на деле 15488.
- В worktree лежит чужой незакоммиченный файл `docs/reports/2026-12-14-таблица-обзвона-круг-правок-review.md` —
  не трогал.
- Ловушка среды: `cat` и `grep` через обёртку `rtk` прячут комментарии и ломают шаблоны с `\|`; для точного
  текста — `Read` или `rtk proxy grep`.

# 2026-12-11 — задача 2 ТЗ «предупреждение о сгорании»: отчёт исполнителя

Роль: `implementer` (Opus). ТЗ: `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 2.
Старт с `809816f`. Отчёт — сжато, по сути без правок; в конце — разбор координатора.

## Что сделано

- `app/migrations/0020_bonus_burn_warnings.sql`: таблица `bonus_burn_warnings` по ТЗ; в `promo_callbacks` —
  `kind` (по умолчанию `'promo'`, проверка двух значений), `burn_amount`, `burn_date`; шапка по образцу
  0015/0019; повторный накат без ошибок.
- `docs/notification_rules.json`: событие `bonus_burn_warning` (после `bonus_correction`), клиент, задержка 0,
  текст брифа дословно, переменные `burn_date`, `burn_amount`, `total_bonus`.
- `bot.py`: выключатель `BONUS_BURN_WARNINGS_ENABLED` (0), константы `BONUS_BURN_WARNING_EVENT`/`_JOB`,
  `_send_bonus_burn_warnings` и `run_bonus_burn_warnings` после `run_bonus_correction_letters` (порядок шагов
  1–7 ТЗ), запуск `schedule_daily_job(15, 0, run_bonus_burn_warnings, "bonus_burn_warnings")`.
- `bot.py.map.md` пересчитана; `docs/deploy.md` — строки `BONUS_BURN_WARNINGS_ENABLED` и `DAILY_SEND_LIMIT`.
- `tests/test_bonus_burn_warnings_job.py`: 9 тестов шага 1; таблицы — файлами миграций 0015 и 0020.

## Коммиты

- `2c12eec` — миграция 0020; `8a45427` — код, правила, карта, deploy, тест, отметки ТЗ.

## Проверка

- До реализации 9 failed по ожидаемым причинам (`AttributeError … _send_bonus_burn_warnings`,
  `KeyError … 'bonus_burn_warning' is not defined`, `UndefinedTableError … bonus_burn_warnings`).
- После: `9 passed`; `py_compile` OK (3.11); JSON правил читается, событий 25.
- Полный прогон рабочего бота: `875 passed, 441 subtests passed in 49.06s` (853 + 13 + 9).
- Миграция накатана дважды подряд во временной схеме, `ON_ERROR_STOP=1` — без ошибок.

## Принял сам

1. В `bonus_burn_warnings.amount` — сумма из письма («сгорит, но не больше карточки»): задача 3 переносит её
   в сделку, менеджер видит то же, что клиент.
2. Счёт «без письма» — по клиентам.
3. Клиент с порцией в окне, но без предупреждения (подарок ДР при дате рождения, всё потрачено) не попадает
   ни в один счёт.
4. Выключатель — в конце блока выключателей, после `AUTOCALL_CALLED_CB_PREFIX`.
5. Шаги 3 и 4 ТЗ сведены в одну проверку (`window = … if enabled else None`), поведение то же.
6. Тест ищет миграцию по `*_bonus_burn_warnings.sql`.

## Заметил, но не трогал

- В `docs/notification_rules.json` — старая запись `bonus_expiration_flow` (шаг `-5d`, свой текст).
- Отказ от рассылок проверяется только в запросе кандидатов; отказ в секунды прогона — письмо успеет встать.

## Разбор координатора

- «Принял сам» 1 совпадает с брифом («передаёт админ-боту … с цифрами из письма»); 2–6 — внутреннее.
- `bonus_expiration_flow` кодом не читается (`grep` по `*.py` пуст) — заготовка 11.2025, бриф о ней знает.
- Гонка отказа в секунды прогона — «на потом».
- Тест админ-бота `test_promo_callback_store.py` держит копию столбцов (`BURN_COLUMNS`) — перевести на файл
  `0020` (поручено `mechanic`).

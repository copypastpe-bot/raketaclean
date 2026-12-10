# Отчёт исполнителя: задача 5 ТЗ сгорания бонусов — письма «Корректировка бонусов»

Дата: 2026-12-10. Исполнитель: implementer (Opus). ТЗ: `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 5.
Ветка `bonus-burn-fix`, старт с `24cb7e1` (сверено).

Статус: DONE_WITH_CONCERNS (сомнение по R9 — ниже).

## Что сделано

- `docs/notification_rules.json`: событие `bonus_correction` (получатель `client`, задержка 0), шаблон ровно
  `Корректировка бонусов\n+{{bonus}}\nНа счёте: {{total_bonus}}{{burn_line}}`, переменные `bonus`, `total_bonus`, `burn_line`.
  Вставлено после `promo_reengage_second`.
- `bot.py`, после `run_birthday_jobs`:
  - константы `BONUS_CORRECTION_LETTERS_PER_DAY = 10`, `BONUS_CORRECTION_EVENT = "bonus_correction"`,
    `BONUS_CORRECTION_JOB = "bonus_correction_letters"`;
  - `_bonus_correction_payload(bonus, balance, burn)` — числа через `_format_bonus_amount` (пробел между тысячами),
    дата через `_format_expire_label` (`ДД.ММ.ГГГГ` по Москве); `burn_line` = `\nБлижайшее сгорание: <min(сумма, остаток)> — <дата>`
    или пусто (R9);
  - `_send_bonus_correction_letters(conn, now_utc)` — раз в день (`_should_run_daily_job`/`_mark_daily_job_run`):
    строки `correction` с `meta.kind='return'` и `meta.notify='pending'`; по каждому клиенту свежий расчёт
    `compute_state(load_ledger(...), now_utc)` + `next_burn`; сортировка: дата ближайшего сгорания, без сгорания — в конце,
    при равенстве — номер клиента; первые 10: остаток 0 → `notify='skipped'`, письма нет; иначе в одной транзакции
    `_try_enqueue_notification` (`bonus` — сумма строки исправления, `total_bonus` — остаток сейчас, `burn_line`) и
    `meta = meta || {'notify': 'sent'}` у самой строки исправления. Возвращает `(писем, пропущено)` или `None`;
  - `run_bonus_correction_letters()` — обёртка над пулом, итог в лог (без телефонов);
  - переменная `bonus_correction_task`, добавлена в `global` у `main`, запуск
    `schedule_daily_job(11, 0, run_bonus_correction_letters, "bonus_correction_letters")` сразу после дней рождения.
- `tests/test_bonus_correction_letters.py` — 5 тестов из ТЗ на живой тестовой базе (своя схема `bonus_letters_test`,
  урезанные `clients`, `bonus_transactions`, `notification_outbox`; `daily_job_runs` — через `bot.ensure_daily_job_schema`).
  Текст письма проверяется по строке очереди: шаблон и `payload` из `notification_outbox` (jsonb туда и обратно) →
  `render_template` — тот же путь, что у работника рассылки (`pick_ready_batch` делает `json.loads`, `_build_message_text`
  для этого события зовёт только `render_template`).
- `bot.py.map.md`: 3 новые строки, номера пересчитаны по всему файлу (проверка скриптом: 493 строки таблицы = 493 объявления,
  несовпадений 0), шапка (15042 строки, 493 объявления), запись «Обновлено».
- Под задачей 5 в ТЗ: «Выполнено: 2026-12-10, implementer (Opus), коммит 65083af».

Перевод строки в `burn_line` доходит до письма как есть: `serialize_payload` строку не трогает, `json.dumps` → jsonb →
`json.loads` возвращает `\n`, `render_template` подставляет `str(value)`. Подвал с контактами к этому событию не клеится
(`_with_contact_footer` — только для `SERVICE_FOOTER_KEYS`). 11:00 — вне ночной тишины.

## Коммиты

- `65083af` Бонусы: письма «Корректировка бонусов», 10 в день (задача 5 ТЗ сгорания)
- `5e7c233` Карта bot.py: письма «Корректировка бонусов» (задача 5 ТЗ сгорания)
- `a2fd84f` ТЗ сгорания бонусов: задача 5 выполнена

## Проверка

RED (тесты написаны до кода):

```
E           AttributeError: module 'bot' has no attribute '_send_bonus_correction_letters'
E           KeyError: "Notification event 'bonus_correction' is not defined"
FAILED tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_letter_skipped_when_balance_zero
FAILED tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_no_burn_line_when_nothing_expires
FAILED tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_second_run_same_day_sends_nothing
FAILED tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_takes_ten_nearest_first
FAILED tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_template_renders_like_brief
5 failed in 1.76s
```

GREEN (`-v`):

```
tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_letter_skipped_when_balance_zero PASSED [ 20%]
tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_no_burn_line_when_nothing_expires PASSED [ 40%]
tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_second_run_same_day_sends_nothing PASSED [ 60%]
tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_takes_ten_nearest_first PASSED [ 80%]
tests/test_bonus_correction_letters.py::BonusCorrectionLettersTests::test_template_renders_like_brief PASSED [100%]
============================== 5 passed in 1.74s ===============================
```

Соседние файлы (сгорание, тишина, правила уборок, работник рассылки) вместе с новым:
`68 passed, 9 subtests passed in 3.43s`.

Полный прогон `tests/ -q` перед последним коммитом кода:

```
831 passed, 441 subtests passed in 45.79s
```

(было 826 зелёных + 5 новых.)

Текст письма на тестовых данных (шаблон из `docs/notification_rules.json`, `payload` через JSON туда и обратно,
`render_template`):

```
Корректировка бонусов
+900
На счёте: 1 229
Ближайшее сгорание: 300 — 01.03.2027
```

без сгорания:

```
Корректировка бонусов
+200
На счёте: 500
```

Что держат тесты: `test_takes_ten_nearest_first` — 12 клиентов, сегодня письма клиентам 11…2 по порядку сгорания,
завтра — клиенту 1 (самая поздняя дата) и 12 (без сгорания), `pending` не остаётся;
`test_second_run_same_day_sends_nothing` — второй запуск через 2 часа возвращает `None`, писем 10, `pending` 2;
`test_letter_skipped_when_balance_zero` — `(0, 1)`, очередь пуста, `notify='skipped'`.

## Принял сам

1. Правил писем нет (`notification_rules is None`) — задача ничего не делает и день не отмечает; события
   `bonus_correction` нет в правилах — задача падает до любых отметок. Иначе `_try_enqueue_notification` молча
   не поставил бы письмо, а строка получила бы `sent`.
2. Отметка дня ставится и тогда, когда строк `pending` нет (как у `run_birthday_jobs`). Поэтому перезапуск бота
   после 11:00 в день выкатки (до `--apply`) закрывает день, первая десятка — на следующий день в 11:00.
3. При одинаковой дате сгорания порядок — по номеру клиента.
4. Сбой постановки письма в очередь на уровне базы: `_try_enqueue_notification` глотает ошибку, но транзакция Postgres
   уже сломана — отметка `sent` падает, у этого клиента всё откатывается, задача падает (лог планировщика
   «Daily job … failed»), день не отмечен; остальные из десятки в этот день не обрабатываются, повтор — на следующий день.
   Отдельной обработки ошибок по клиенту не добавлял.
5. Имена: `_bonus_correction_payload`, `_send_bonus_correction_letters`, `run_bonus_correction_letters`,
   `bonus_correction_task`, схема тестов `bonus_letters_test`; название события в правилах
   «Корректировка бонусов (исправление прошлого, 10 писем в день)».

## Что не сделано

- Тест на R9 (`min(сумма сгорания, остаток)`) не написан: при остатке по расчёту ограничение не срабатывает никогда
  (см. сомнение 1), воспроизвести его данными нельзя.
- `AGENT_STATE.md` и `SESSION_LOG.md` из «Критерия готовности» не трогал — это закрытие работы координатором.

## Сомнения

1. **R9 при остатке «по расчёту» — пустая защита.** `next_burn` складывает остатки части тех же пачек, из которых
   складывается `state.balance`, поэтому сумма сгорания всегда ≤ расчётного остатка, и `min` ничего не меняет.
   Трата без покрытия делает не «сгорание больше остатка», а **расчётный остаток больше карточки**: тогда «На счёте»
   в письме будет больше, чем у клиента на карточке, и `min` этого не лечит. У клиентов группы `return` недостачи
   на момент исправления нет (иначе они в `reset`); появиться она может только через дыры «на потом» (удаление заказа,
   заказ по счёту). Сделано буквально по решениям координатора (остаток = `compute_state`, сгорание = `min`). Если
   имелась в виду цифра карточки — это решение координатора/владельца, править одну строку.
2. Если `--apply` пройдёт **до** перезапуска бота после 11:00, первая десятка уйдёт сразу при старте: планировщик
   догоняет пропущенное расписание. По порядку задачи 6 (выкатка, затем `--apply`) первые письма — на следующий день.
3. Письма идут через общий дневной лимит; при упоре в лимит работник переносит письмо на сутки (существующее
   поведение, не трогал).

## Заметил, но не трогал

- `rtk` при обычном `cat`/`sed` прячет строки вида `ИМЯ = """` (видно на `loyalty/store.py`, `_SELECT`) — для точного
  чтения нужен `rtk proxy` или Read.
- В «Глобальных ограничениях» ТЗ сказано «до работы зелёных 795», фактически до задачи 5 было 826 (831 − 5).

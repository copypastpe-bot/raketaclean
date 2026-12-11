# 2026-12-11 — круг правок 2 (Р-18 п. 1 и 4): отчёт исполнителя

Роль: свежий `implementer` (Opus). Задание: `docs/reports/2026-12-11-бонусы-предупреждение-круг-правок-2.md`.
Старт с `f7cf217`. Отчёт — сжато, по сути без правок; в конце — разбор координатора.

## Что сделано (коммит `c953a51`: `bot.py`, `bot.py.map.md`, `tests/test_bonus_burn_warning_inbound.py`)

1. Оценка: для «1» — самое позднее `sent_at` ушедших писем-просьб по всем работам клиента, ждущим оценки (условия
   из запроса `_select_pending_rating_order`, она не менялась); ключи — `_RATING_REMINDER_EVENTS`, связь
   `payload->>'order_id'`; параметр `rating_order` → `compare_rating: bool` (`compare_rating=is_interest`).
2. Промо: самое позднее `sent_at` ушедших писем клиента с ключом `promo_reengage_*`; `promo_reengagements` в функции
   больше не читается; ветка промо не менялась. Промо уходит через очередь писем (`_process_promo_stage` →
   `_schedule_promo_notification` → `_try_enqueue_notification` → `enqueue_notification`); действует один ключ
   `promo_reengage_first`.
3. Тесты: 4 новых по заданию; `_promo(queued_at, sent_at)` кладёт и письмо промо — 4 прежних теста получили ушедшие
   письма, проверки не тронуты; для уборки в урезанную `cleaning_orders` — `rating_comment`, `rating_replied_at`.
4. Карта: 15 404 строки, сверка `ok 497 bad 0`.

## Проверка

- До правки: `3 failed, 14 passed` (`test_promo_enqueued_not_sent_warning_wins`,
  `test_promo_sent_after_warning_wins_despite_earlier_enqueue`, `test_rating_sent_for_older_work_wins`).
- `test_cleaning_rating_letter_after_warning_wins` — охранный (уборку держал круг 1); порча ключа уборки в
  `_RATING_REMINDER_EVENTS` — падает только он.
- После: четыре файла — `44 passed, 29 subtests passed`; `py_compile` OK; полный прогон рабочего бота —
  `892 passed, 441 subtests passed in 44.66s`.

## Принял сам

- `compare_rating: bool` — поведение то же (нет ждущих работ — запрос пуст).
- Ключи промо — по началу имени (`starts_with`, Postgres 11+), как в `crm/wahelp_dispatcher.py`.
- Условия `last_variant_sent > 0` больше нет — участие промо определяет ушедшее письмо.
- Письма-просьбы — без отбора по клиенту (как в круге 1).
- `test_rating_sent_for_older_work_wins` проверяет, что оценку получила одна из двух работ.

## Заметил, но не трогал

- Прежняя ветка оценки ставит «1» самой свежей работе (B), а не той, о которой спрашивали (A) — старая особенность
  `_select_pending_rating_order`.
- Нет индекса `notification_outbox` по клиенту и ключу — полный проход на «1»/«стоп» клиента с ушедшим
  предупреждением.

## Разбор координатора

- Postgres на проде — 14.25 (`show server_version`, 11.12); `starts_with` доступна.
- Оценка «не той» работе — прежнее поведение ветки оценки, вне задачи; «на потом».
- Полный проход очереди: 12 901 строка, 10 МБ на проде — миллисекунды; «на потом».

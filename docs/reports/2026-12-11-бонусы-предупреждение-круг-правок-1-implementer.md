# 2026-12-11 — круг правок 1 (Р-18): отчёт исполнителя

Роль: свежий `implementer` (Opus). Задание: `docs/reports/2026-12-11-бонусы-предупреждение-круг-правок-1.md`.
Старт с `483a2a4`. Отчёт — сжато, по сути без правок; в конце — разбор координатора.

## Что сделано

1. `bot.py`, `_burn_warning_owner` и вызов в `handle_wahelp_inbound`: участвуют только ушедшие предупреждения
   (`notification_outbox` по `outbox_id`, `status='sent'`), порядок `sent_at DESC, burn_date DESC, id DESC`; для «1»
   просьба об оценке — `MAX(sent_at)` её писем (`_RATING_REMINDER_EVENTS`: `order` → `order_rating_reminder`,
   `cleaning` → `cleaning_order_rating_reminder`; `payload->>'order_id' = str(id)`), не ушло — сравнения нет. Промо,
   «стоп», отметка «отвечено» — как раньше; `_select_pending_rating_order` и запись оценки не менялись.
   Факты: `sent`/`sent_at` ставит только `mark_outbox_sent` (`notifications/outbox.py:365`) после передачи в Wahelp
   (`notifications/worker.py:260`); лимит дня возвращает письмо в `pending`; `payload={"order_id": …}` числом.
2. `tests/test_bonus_burn_warning_inbound.py`: 4 теста задания; прежним тестам — ушедшие письма предупреждений, двум
   тестам с оценкой — ушедшая просьба; проверки не ослаблены.
3. `docs/deploy.md`: оговорка «только число, без комментария» у `BONUS_BURN_WARNINGS_ENABLED`.
4. `bot.py.map.md`: строка `_burn_warning_owner`, 15 383 строки, номера пересчитаны (497 = 497).

## Коммиты

- `b63a638` — правка 1 (`bot.py`, карта, `tests/test_bonus_burn_warning_inbound.py`, `tests/test_promo_inbound.py`);
  `363777f` — правка 2 (`docs/deploy.md`).

## Проверка

- До правки, новые тесты: `3 failed, 10 passed` (`test_rating_letter_after_warning_wins`,
  `test_unsent_warning_does_not_take_rating`, `test_unsent_warning_stop_goes_to_promo`);
  `test_rating_not_sent_yet_warning_wins` — охранный, проходил и до.
- После: в `tests/test_promo_inbound.py` 3 падения `UndefinedTableError: notification_outbox` — в настройку добавлен
  `ensure_notification_schema`; четыре файла — `40 passed, 29 subtests passed`.
- `py_compile bot.py` — OK; полный прогон рабочего бота: `888 passed, 441 subtests passed in 45.81s`.

## Принял сам

- Параметр `rating_asked_at` заменён на `rating_order` (запись `kind`+`id`, только для «1»).
- Письмо-просьба ищется без `client_id`, по ключу события и номеру работы; несколько — самое позднее ушедшее.
- Защиты от «`sent` без `sent_at`» нет: единственное место ставит оба.
- Очередь писем в тестах — настоящей `ensure_notification_schema` (в обоих файлах).
- В тестах «предупреждение проигрывает» письма тоже ушедшие — иначе тесты проходили бы впустую.

## Заметил, но не трогал

- «Ушло» = «Wahelp принял»; недоставка после этого очередь не меняет (совпадает с Р-18).
- Вид `cleaning` тестом не покрыт.
- `asked_at` снаружи больше не читается.
- Поиск письма-просьбы без подходящего индекса — полный проход очереди писем на каждую «1» клиента с ушедшим
  предупреждением.
- «1»/«стоп» отмечают отвеченными и не ушедшие предупреждения; ушло позже — повторная «1» молча пропущена (заявка уже есть).

## Разбор координатора

- Срок хранения очереди писем: `RETENTION_DAYS` — только резервные копии (`scripts/backup_telegram_bot.sh`), очередь
  не чистится — старые отметки «ушло» не пропадают.
- `cleaning_order_rating_reminder` и `payload={"order_id": order_id}` у уборки — сверено чтением
  `cleaning/handlers.py` и правил писем.
- Полный проход очереди — размер на проде ниже; «на потом», если мал.
- Отметка не ушедших при «1» — по заданию (одна заявка на клиента), «на потом».

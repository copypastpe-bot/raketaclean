# Круг правок по качеству блока задач 1–3 — таблица обзвона (implementer, Opus), 14.12

Основа: `5f68cc1` (сверено `git rev-parse --short HEAD`), ветка `leadcall-table`, worktree.
Список правок — решение координатора в `2026-12-14-таблица-обзвона-задачи-1-3-quality-review.md`.
Тестов до работы: `1554 tests collected`; leadcall store + engine + config — `108 passed`.

## Что сделано, по пунктам

1. **Important 1 — уборки в проверке «заказал после постановки»** (`bee24bc`).
   `store.py`, `_PRECALL_SQL`, ветка `ordered`: к `public.orders` добавлено
   `OR EXISTS (… public.cleaning_orders co JOIN public.clients c ON c.id = co.client_id
   WHERE co.deleted_at IS NULL AND co.created_at > $2 AND _phone10(c.phone) = $1)`.
   Шапка модуля и комментарий к запросу называют `cleaning_orders`. Тестовые наброски `public`
   в `test_leadcall_store.py` и `test_leadcall_engine.py` дополнены минимальной
   `public.cleaning_orders` (`id`, `client_id`, `created_at`, `deleted_at`); в `_BOT_TABLES` она
   первой, чтобы сноситься до `clients`. Тесты: хранилище — уборка после постановки → `ordered`,
   до постановки, удалённая, ровно в момент постановки → None; цикл — после постановки →
   `skipped` / `ordered`, у второго номера уборка до постановки плюс удалённая после → звонок.
   Карта `store.py.map.md` пересчитана, строка `_PRECALL_SQL` дополнена.
2. **Minor 2 — `_pause`** (`e34cd0e`). `waiting_count()` перенесён до `store.pause()`; текст
   письма, лог и «пауза уже есть — молча» прежние. Тест: `waiting_count` падает → паузы в базе
   нет, писем нет; со вторым вызовом пауза ставится и письмо уходит тем же текстом.
3. **Minor 3 — `next_planned`** (`5b24d81`). `JOIN adminbot.leadcall_campaigns k` и
   `k.status = 'active'`. `start_dialing` не трогал: в списке координатора только `next_planned`.
   Тест: старшая порция снятой кампании с `planned` (ещё не `removed`) в очередь не идёт.
4. **Minor 4 — предохранитель** (`27fcffd`). `days.py`: отказ, если
   `bonus_expires_at <= datetime.combine(call_until, 17:58, MOSCOW_TZ)`; текст причины прежний.
   Тесты: срок `15.01.2027 00:00 МСК`, «звоним до» `15.01.2027` → `«звоним до» 15.01.2027 позже
   срока бонусов 15.01.2027`; срок `15.01.2027 23:59:59` → проходит.
5. **Minor 5 — шапка миграции 024** (`5ff483a`). Только комментарий: `skipped` — пропуск
   проверкой перед звонком (`skip_reason`: staff, opt_out, stop, ordered); уже звонённые и дубли
   строк не получают, только `leadcall_days.skipped_count`. SQL не менялся.
6. **`LEADCALL_PROBE_PHONE`** (`abcbe4b`). `config._phone10`: `(?:\+7|[78])?([0-9]{10})` целиком,
   иначе пусто. Тест: 10 цифр, `7…`/`8…`/`+7…` (и с пробелами по краям) → 10 цифр;
   `+8…`, `6…`, 9 и 12 цифр, номер с пробелами/дефисами внутри, пусто → пусто.
7. **Комментарии про «1000»** (`3df7bd9`). `leadcall/__init__.py:1`, `main.py:823`,
   `amo/client.py:465` — под кампанию. Строк не прибавилось в `main.py`/`client.py` — карты не
   сдвинулись.

Плюс `28c2ea6` — только текст: перенос строк в шапке `store.py` (после правки 1 строка вышла за
100 знаков) и двух описаниях новых тестов. Карта пересчитана скриптом — сдвигов 0.

## Тесты (реальный вывод)

RED, до правок кода:

- п.1: `assert [None, None, None, None] == ['ordered', None, None, None]` (store) и
  `assert ['dialing', 'planned'] == ['skipped', 'dialing']` (engine) — `2 failed`.
- п.2: `assert (datetime.datetime(2026, 12, 14, 22, 26, 50, …) is None)` — пауза записана при
  упавшем подсчёте, `1 failed`.
- п.3: `AssertionError: assert 1 == 2` — очередь отдала строку снятой кампании, `1 failed`.
- п.4: `assert None == '«звоним до» 15.01.2027 позже срока бонусов 15.01.2027'` —
  `1 failed, 13 passed`.
- п.6: `{'89990000001': ''} != {'89990000001': '9990000001'}` (и др.) — `1 failed`.

GREEN, точечно: store + engine `83 passed` (п.1), engine `43 passed` (п.2), store + engine
`85 passed` (п.3), store + engine + crm + informer `117 passed` (п.4), миграция 024 дважды
`1 passed` (п.5), config `28 passed` (п.6).

Полный прогон админ-бота (`TEST_DB_DSN=… rtk proxy perl -e 'alarm 540; …' …/.venv/bin/python -m
pytest -q`):

```
1552 passed, 9 skipped in 25.55s
```

9 пропусков — `test_carpet_report.py`, «CARPET_FIXTURES_DIR не задан», к кругу не относятся.
1552 + 9 = 1561 = 1554 до работы + 7 новых тестов (store 3 + один случай в параметрах, engine 2,
config 1).

## Самопроверка

- Админ-бот в `public` только читает: новый запрос — `SELECT … EXISTS`, через `bot_pool`.
- Телефоны в тестах выдуманные (`999000000N`), в логи ничего нового не пишется.
- Python 3.10: новых конструкций нет (`datetime.combine(…, tzinfo=…)` есть с 3.6).
- `report.py` и его тесты, `mark_rehearsed`, `skipped_count` в репетиции, `is_file()`, рабочий бот —
  не тронуты. Чужой неотслеженный файл `docs/reports/…-задача-5-review.md` (ревьюер задачи 5)
  в коммиты не попал.
- Полный прогон шёл дважды: после п.7 (уже закоммиченного, комментарии) и перед `28c2ea6` —
  одна и та же цифра; первый прогон по правилу надо было делать до коммита п.7, сделал после.

## Принял сам

- Конец окна звонков в `days.py` — своя константа `CALL_WINDOW_END = time(17, 58)`, а не импорт
  `engine.CALL_LAST_START`: `engine.py` сам импортирует `days.py`, прямой импорт дал бы круг.
  Расхождение держит тест `test_validate_window_end_matches_engine` (равенство двух констант).
- Сравнение строгое: срок ровно 17:58 последнего дня — отказ («позже конца окна»).
- `+8…` в `LEADCALL_PROBE_PHONE` — пусто (в задаче названы `7…`, `8…` и `+7…`); разделители
  внутри номера — пусто, как раньше.

## Сомнения и что заметил, но не трогал

- `start_dialing` по-прежнему без условия на статус кампании (ревьюер называл и его). Окно —
  миллисекунды между `next_planned` и `start_dialing`; в список координатора не входило.
- Отсев кандидатов `_CANDIDATES_SQL` по-прежнему не смотрит `cleaning_orders` — там блокирует
  статус карточки `client`; задача касалась только проверки перед звонком.
- Комментарий поля `leadcall_probe_phone` в `config.py` («10 цифр») верен для сохранённого
  значения, про приём 11 цифр не говорит; в `.env.example` переменной нет.

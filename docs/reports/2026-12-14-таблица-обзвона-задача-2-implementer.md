# Таблица обзвона, задача 2: порция в очередь — предохранитель, уже звонённые, проба — отчёт исполнителя

Дата: 2026-12-14. Роль: implementer (Opus). Ветка `leadcall-table`, worktree
`.worktrees/leadcall-table`, старт с `d272291` (сверено `git rev-parse --short HEAD`).
ТЗ: `docs/plans/2026-12-14-таблица-обзвона.md`, задача 2; требования — выжимка
`.superpowers/sdd/2026-12-14-таблица-обзвона/task-2-brief.md`. Статус: DONE_WITH_CONCERNS (код и тесты
готовы, сомнения ниже).

## Что сделано

- `raketa-admin-bot/adminbot/config.py`: `leadcall_probe_phone: str = ""` из `LEADCALL_PROBE_PHONE`
  (ровно 10 цифр после обрезки пробелов, иначе пусто; разбор — новая `_phone10`);
  `leadcall_audio_dir: str = "/opt/raketa-admin-bot/audio"` из `LEADCALL_AUDIO_DIR`
  (константа `DEFAULT_LEADCALL_AUDIO_DIR`). `leadcall_audio_path` не тронут (его уберёт задача 4).
- `raketa-admin-bot/adminbot/leadcall/days.py`:
  - `MAX_BONUS = 1000`, `MAX_EXPIRY_DAYS = 92`;
  - `validate_campaign(campaign, *, kind, phones, now, audio_dir, probe_phone) -> Optional[str]`,
    проверки по порядку ТЗ: снята → бонусы (больше 1000, меньше 1) → срок бонусов (прошёл; дальше
    92 дней) → «звоним до» (прошла; позже срока) → файл записи → проба (пустая настройка — своя
    причина; вид не `phones` или в списке есть номер, отличный от `probe_phone`). Тексты причин —
    дословно из ТЗ, даты `ДД.ММ.ГГГГ` по МСК (`MOSCOW_TZ` из `adminbot.amo.fields`);
  - `day_failed_text` берёт название кампании (`day.campaign.name`) вместо метки;
  - `_manual_plan(day, excluded)` — номера в порядке порции, дубль — один раз, номер из `excluded` —
    пропуск; возвращает план и число пропущенных (`len(phones) - len(plan)`); проверки «нет номеров»
    и «не 10 цифр» прежние;
  - `process_new_days(..., *, now=None)`: сначала `validate_campaign` (и в репетиции); причина →
    `fail_day(day.id, причина)` и одно сообщение `day_failed_text`, в лог — `warning`. Порция `phones`:
    `excluded` = `called_phones()`, у пробной кампании — пустое множество. `plan_day(...,
    skipped_count=…, probe=campaign.probe)`. Порция, где пропущены все, — `planned`, `planned_count = 0`.
    Сбой разбора по-прежнему: `failed` + замаскированный текст + одно сообщение.
- `raketa-admin-bot/adminbot/leadcall/store.py`: `plan_day(day_id, calls, *, skipped_count, probe)` —
  пишет `probe` в строки и `skipped_count` в порцию, одной транзакцией, как раньше.
- Тесты `raketa-admin-bot/tests/test_leadcall_store.py`:
  - новые: `test_validate_december_offer_passes` (декабрьское предложение, 1000 бонусов; пробная на
    номер владельца с дублем; граница 92 дней — 16.03.2027 проходит), `test_validate_rejects` —
    11 случаев по каждой причине (`bonus_over` — ровно «бонусов 1001 — больше предела 1000»; случай
    `stopped` ещё и с 1001 бонусом — проверка порядка), `test_phones_batch_skips_called`,
    `test_probe_ignores_ban_batch`, `test_invalid_campaign_fails_batch[live|rehearsal]`;
  - прежние подогнаны под новую подпись: `plan_day(..., skipped_count=0, probe=False)`,
    `process_new_days(..., now=NOW)`, `_settings(audio_dir, ...)` с папкой записей (фикстура
    `audio_dir`), хелперы `_campaign(expires=, call_until=)`, `_day(status=)`, `_day_row` читает
    `skipped_count`, `_calls` — `probe`;
  - `test_failed_day_leaves_no_calls_and_next_day_goes_on`: заказ «broken» (номер, которому уже
    звонили) теперь по ТЗ не падает, а пропускает номер. Чтобы не потерять проверку «уникальный
    индекс — последняя защита, текст ошибки базы маскируется в `last_error`, письме и логе», тест
    работает через `_StaleCalledStore` (подкласс хранилища, у которого `called_phones()` пуст —
    устаревший снимок). Остальные утверждения теста прежние.
- `raketa-admin-bot/tests/test_leadcall_engine.py` (вне списка файлов задачи — вынужденно):
  `test_pressed_1_queues_deal` разбирает новую порцию через `engine.tick`; предохранитель не находил
  записи в `/opt/raketa-admin-bot/audio` на машине разработки, и тест падал. Добавлены папка
  `tmp_path` с `raketa-1000_v3.wav` и `dataclasses.replace(engine.settings, leadcall_audio_dir=…)`,
  три строки и импорт `dataclasses`.
- ТЗ: шаги задачи 2 отмечены `[x]`, строка «Выполнено».

## Коммиты

- `e5adb76` — настройки номера владельца для пробы и папки записей.
- `6900412` — предохранитель кампании `validate_campaign` и его тесты.
- `cfe9ed5` — порция в очередь: предохранитель в `process_new_days`, пропуск уже звонённых и дублей,
  проба, `plan_day` с `skipped_count`/`probe`, тесты.
- последний коммит — этот отчёт и отметка в ТЗ.

## Проверка

Запуск — интерпретатором основной копии из папки worktree (импорт идёт из worktree, проверено:
`adminbot.leadcall.days.__file__` → `.worktrees/leadcall-table/raketa-admin-bot/adminbot/leadcall/days.py`).

До работы:

```
pytest --collect-only -q          → 1514 tests collected in 1.82s
pytest test_leadcall_store.py test_leadcall_engine.py -q → 45 passed in 4.64s
```

RED → GREEN, предохранитель (тесты написаны до кода):

```
-k validate (до кода)  → ImportError: cannot import name 'validate_campaign' from 'adminbot.leadcall.days'
-k validate (после)    → 12 passed, 16 deselected in 0.28s
```

RED → GREEN, порция (тесты написаны до кода):

```
test_leadcall_store.py (до кода) → 10 failed, 22 passed in 2.48s   (TypeError: новые now= и plan_day(...))
test_leadcall_store.py + test_leadcall_engine.py (после) → 1 failed, 60 passed
  FAILED test_leadcall_engine.py::test_pressed_1_queues_deal
  WARNING ... заказ дня №1 не запущен: нет файла записи raketa-1000_v3.wav
после папки записей в тесте движка → 61 passed in 4.83s
```

Настройки (разовый запуск `Settings.from_env()` с разными `LEADCALL_PROBE_PHONE`):

```
''               → ''           /opt/raketa-admin-bot/audio
'9990000001'     → '9990000001'
'+79990000001'   → ''
'79990000001'    → ''
' 9990000001 '   → '9990000001'
```

Полный прогон админ-бота перед последним коммитом:

```
1521 passed, 9 skipped in 22.22s
```

1514 → 1530 тестов: +16 (1 + 11 + 1 + 1 + 2).

## Самопроверка по ТЗ

- Порядок проверок и тексты — дословно; предел 1000 — константа `MAX_BONUS`.
- Дубли внутри порции — один раз; уже звонённые — пропуск, у пробной — нет; `skipped_count` = дубли +
  уже звонённые; порция из одних пропусков — `planned`, 0; порядок номеров сохранён.
- Предохранитель работает и в репетиции (`test_invalid_campaign_fails_batch[rehearsal]`).
- Телефоны в тестах — только выдуманные `999000000N`; в причинах предохранителя телефонов нет.
- Python 3.10: новых конструкций 3.11 нет.
- Карт функций у `days.py`, `store.py`, `config.py` нет (файлы короче 500 строк) — обновлять нечего.

## Принял сам

- `process_new_days` получила необязательный `now` (по умолчанию — текущее время UTC): иначе тесты
  с декабрьским предложением сломались бы после 31.12.2026.
- Срок «не дальше 92 дней» сравнивается по датам МСК: дата срока ≤ сегодня + 92 дня (14.12.2026 →
  16.03.2027 23:59:59 проходит, 17.03.2027 — нет).
- «Срок прошёл» — `bonus_expires_at <= now` (момент, не дата); «звоним до» прошла — дата меньше
  сегодняшней по МСК.
- «Снята» — любой статус, кроме `active` (база сейчас допускает только `active|stopped`).
- Пропуск уже звонённых и дублей действует и в репетиции порции `phones` — как у `fresh/old`, где
  `pick` и раньше исключал звонивших; `mark_rehearsed` число пропусков не пишет (не просили).
- Проба: все номера порции должны быть номером владельца (дубль номера владельца допустим, пустой
  список — «номер не владельца»).

## Сомнения

1. Время в движке. `LeadcallEngine.tick` зовёт `process_new_days` без своих часов, поэтому разбор
   в движке идёт по настоящему времени. `test_pressed_1_queues_deal` упадёт после 31.12.2026: «звоним
   до» декабрьской кампании пройдёт. Лечится одной строкой в `engine.py`: передать `now=self.now()`.
   Движок не мой файл, оставил задаче 3.
2. Текст репетиции `rehearsal_text` по-прежнему берёт `day.label`. У новых порций метка пустая, и
   владелец получит «🧪 Репетиция автообзвона «»: …». В задаче 2 про это ничего нет, не трогал.

## Что заметил, но не трогал

- `campaign.audio` склеивается с папкой без проверки имени: абсолютный путь или `../` уводит из папки
  записей. Кампании вводит агент, но задача 4 будет звонить с этим путём.
- `LEADCALL_PROBE_PHONE` и `LEADCALL_AUDIO_DIR` не описаны ни в `raketa-admin-bot/docs/deploy.md`
  (там есть только `LEADCALL_AUDIO_PATH`, стр. ~638), ни в `raketa-admin-bot/.env.example`.

## Круг правок 1

Старт с `b10996b` (ревью `docs/reports/2026-12-14-таблица-обзвона-задача-2-review.md`, решения
координатора). Коммит `2e4d258`.

- `rehearsal_text` (`days.py`): вместо `day.label` — `day.campaign.name`. Тест
  `test_phones_rehearsal_counts_fresh_and_old`: порция с пустой меткой в кампании
  «Автообзвон — 3 — клиенты», ожидается это название в тексте.
- `validate_campaign`: запись принимается, только если имя простое (`_plain_file_name`: не пустое,
  без `/` и `\`, не начинается с точки, значит, не `..` и не скрытое, `Path(name).name == name`).
  Иначе причина та же: `нет файла записи {файл}`. Новый тест
  `test_validate_rejects_audio_outside_folder`: файл `x.wav` лежит рядом с папкой записей; `../x.wav`
  и `/etc/passwd` (файл существует) дают эту причину.
- `test_probe_ignores_ban_batch`: убрана строка `assert await store.called_phones() == {OWNER}`.
  Номер в множестве держит обычная `done`, поэтому строка ничего не проверяла. «Пробная строка номер
  не держит» по-прежнему проверяет `test_called_phones_excludes_skipped`.
- `now=` в движке не трогал (задача 3).

Проверка (из `raketa-admin-bot/`):

```
TEST_DB_DSN=postgresql://postgres@127.0.0.1:5432/adminbot_test rtk proxy perl -e 'alarm 540; exec @ARGV' \
  /Users/evgenijpastusenko/Projects/raketaclean/raketa-admin-bot/.venv/bin/python -m pytest tests/test_leadcall_store.py -q

до кода (RED):
- 🧪 Репетиция автообзвона «Автообзвон — 3 — клиенты»: в списке 3 номеров ...
+ 🧪 Репетиция автообзвона «»: в списке 3 номеров ...
FAILED tests/test_leadcall_store.py::test_validate_rejects_audio_outside_folder
FAILED tests/test_leadcall_store.py::test_phones_rehearsal_counts_fresh_and_old
2 failed, 31 passed in 2.66s

после кода (GREEN):
33 passed in 2.26s
```

Дополнительно `tests/test_leadcall_engine.py`: `29 passed in 3.20s`. Полный прогон в этом круге
не запускал.

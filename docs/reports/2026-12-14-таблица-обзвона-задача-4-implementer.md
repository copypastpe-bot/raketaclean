# Таблица обзвона, задача 4: предложение кампании в звонке и amoCRM — отчёт исполнителя

Дата: 2026-12-14. Роль: implementer (Opus). Ветка `leadcall-table`, worktree
`.worktrees/leadcall-table`, старт с `cf92b84` (сверено `git rev-parse --short HEAD`).
ТЗ: `docs/plans/2026-12-14-таблица-обзвона.md`, задача 4; требования — выжимка
`.superpowers/sdd/2026-12-14-таблица-обзвона/task-4-brief.md` (раздел задачи 4 и «Тексты, дословно»
сверены с ТЗ `diff` — совпадают). Статус: DONE_WITH_CONCERNS (код и тесты готовы, сомнения ниже).

## Что сделано

- `raketa-admin-bot/adminbot/leadcall/engine.py`, `_maybe_start`: после выбора строки
  (`_next_to_call`) — `campaign = await self.store.campaign(call.campaign_id)`, запись звонка
  `str(Path(settings.leadcall_audio_dir) / campaign.audio)` уходит в `informer.create(audio_path=…)`.
  Импорт `Path`; в шапке модуля — строка про запись кампании.
- `raketa-admin-bot/adminbot/config.py`: убраны `DEFAULT_LEADCALL_AUDIO_PATH`, поле
  `Settings.leadcall_audio_path` и чтение `LEADCALL_AUDIO_PATH` из окружения. Два комментария
  («запись владельца», «с подарком 1000 бонусов») переписаны на «запись кампании».
- `raketa-admin-bot/adminbot/leadcall/crm.py`:
  - `note_text(pressed_at: datetime, *, bonus: int, bonus_expires_at: datetime, campaign: str) -> str`,
    текст дословно из ТЗ: `🤖 Автообзвон {ДД.ММ ЧЧ:ММ}: нажал «1». Начислено {N} бонусов до {ДД.ММ},
    кампания «{кампания}».`; обе даты по МСК.
  - `_deal`: примечание из `call.bonus`, `call.bonus_expires_at`, `call.label`; название сделки —
    `call.label` (это уже название кампании, задача 1), код не менялся.
  - Метка: `value=call.bonus`; константа `METKA_BONUS` убрана. Шапка модуля и заголовок раздела
    «метка 1000» переписаны.
- Тесты:
  - `tests/test_leadcall_engine.py`: `AUDIO` → `AUDIO_DIR` (настройка `leadcall_audio_dir`), хелпер
    `_campaign(..., audio=…)`; `test_pressed_1_queues_deal` ждёт путь `tmp_path/raketa-1000_v3.wav`;
    новый `test_call_uses_campaign_audio` — две кампании с файлами `test-7.wav` и `test-8.wav`, два
    звонка, подделка АТС получила два разных пути.
  - `tests/test_leadcall_crm.py`: хелпер `_day(pool, campaign, *, bonus, bonus_expires_at)` (по умолчанию —
    декабрьское предложение; метка порции пустая, как у новых), `_dec_note(at)`; три сверки примечания
    переведены на новую подпись; `test_note_text_exact` — новый текст, перевод UTC→МСК для времени нажатия
    и для срока (21:30 UTC 31.01 → «01.02»); новые `test_deal_name_and_note_from_campaign` (кампания
    «Тест — 7», 500 до 01.02, нажал 15.12 11:20 → сделка «Тест — 7» и примечание из ТЗ дословно) и
    `test_metka_uses_campaign_bonus` (в поле контакта — 500).

## Все места со старыми именами и числом 1000 (решение координатора 1)

Поиск: `grep -rn "leadcall_audio_path\|LEADCALL_AUDIO_PATH\|DEFAULT_LEADCALL_AUDIO_PATH\|METKA_BONUS"`
по `raketa-admin-bot/` и `git grep` по всему репозиторию; `grep -rn "1000\|1 000"` по `adminbot/leadcall/`
и `tests/test_leadcall*.py`, `tests/fakes.py`.

| Место (до работы) | Решение |
|---|---|
| `config.py:42` `DEFAULT_LEADCALL_AUDIO_PATH` | убрано |
| `config.py:260` `leadcall_audio_path` | убрано |
| `config.py:395–396` `LEADCALL_AUDIO_PATH` из окружения | убрано |
| `engine.py:328` `settings.leadcall_audio_path` | файл кампании |
| `tests/test_leadcall_engine.py:237` `leadcall_audio_path=AUDIO` | `leadcall_audio_dir=AUDIO_DIR` |
| `docs/deploy.md:638` `LEADCALL_AUDIO_PATH` | не тронуто — решение координатора 3 |
| `crm.py:53, 246` `METKA_BONUS` | `call.bonus`, константа убрана |
| `crm.py:1, 14, 235` «метка 1000» в шапке и комментарии | переписано на «бонусы кампании» |
| `crm.py:68` «Начислено 1000 бонусов до 15.01» | текст из кампании |
| `days.py:48` `MAX_BONUS = 1000` | не тронуто: предел предохранителя Р-29, другое |
| `leadcall/__init__.py:1` «с подарком 1000 бонусов» (строка описания пакета) | не тронуто: файл вне задачи, только текст |
| `tests/test_leadcall_crm.py:57` кампания с 1000 | число стало параметром `_day`, по умолчанию 1000 — данные декабрьской кампании |
| `tests/test_leadcall_crm.py:165` текст примечания | новый текст |
| `tests/test_leadcall_crm.py:410–411` метка 1000 | осталось: это бонусы декабрьской кампании из `_day()`, теперь идут из кампании |
| `tests/test_leadcall_engine.py:105` кампания с 1000 | осталось: данные кампании; файл стал параметром |
| `tests/test_leadcall_engine.py:405` `raketa-1000_v3.wav` | имя файла, не число бонусов |
| `tests/test_leadcall_report.py:71` | данные кампании; файл задачи 5, не тронут |
| `tests/test_leadcall_store.py:37–38, 438, 448` | данные декабрьской кампании и проверка `MAX_BONUS`, не тронуто |
| `tests/test_leadcall_informer.py:134, 165` `raketa-1000.wav` | имя файла, не тронуто |

После работы `grep` по `adminbot`, `tests`, `scripts` старых имён не находит (только `.pyc` в
`__pycache__`); в репозитории остаётся `raketa-admin-bot/docs/deploy.md:638`.

## Коммиты

- `6bca253` Автообзвон: запись звонка из кампании строки (задача 4 таблицы обзвона)
- `684cd8e` Автообзвон: сделка, примечание и метка из кампании (задача 4 таблицы обзвона)
- `1e387d6` ТЗ таблицы обзвона: задача 4 выполнена
- этот отчёт — последним коммитом

## Проверка

Интерпретатор основной копии, из `.worktrees/leadcall-table/raketa-admin-bot`, через
`rtk proxy perl -e 'alarm 540; exec @ARGV' …/.venv/bin/python -m pytest …`.

Число тестов до работы (`--collect-only`):

```
1549 tests collected in 1.89s
```

Исходно `tests/test_leadcall_engine.py tests/test_leadcall_crm.py`: `55 passed in 5.77s`.

Звонок, RED (новый тест и поправленный `test_pressed_1_queues_deal` до правки движка):

```
E         At index 0 diff: {'name': 'Автообзвон 1', 'phone11': '79990000001', 'audio_path': '/opt/raketa-admin-bot/audio/raketa-1000_v3.wav', 'gateway': 'gw-hash'} != {'name': 'Автообзвон 1', 'phone11': '79990000001', 'audio_path': '/private/var/folders/…/test_pressed_1_queues_deal0/raketa-1000_v3.wav', 'gateway': 'gw-hash'}
FAILED tests/test_leadcall_engine.py::test_call_uses_campaign_audio - Asserti...
FAILED tests/test_leadcall_engine.py::test_pressed_1_queues_deal - AssertionE...
2 failed, 39 passed in 4.77s
```

GREEN после правки движка: `41 passed in 5.74s`; после правки настроек
`tests/test_leadcall_engine.py tests/test_config.py tests/test_leadcall_store.py`: `108 passed in 7.76s`.

amoCRM, RED (до правки `crm.py`):

```
FAILED tests/test_leadcall_crm.py::test_deal_fields_tags_source - TypeError: ...
FAILED tests/test_leadcall_crm.py::test_note_text_exact - TypeError: note_tex...
FAILED tests/test_leadcall_crm.py::test_deal_name_and_note_from_campaign - As...
FAILED tests/test_leadcall_crm.py::test_retry_after_crash_no_second_deal - Ty...
FAILED tests/test_leadcall_crm.py::test_save_deal_fails_once_no_second_deal
FAILED tests/test_leadcall_crm.py::test_metka_uses_campaign_bonus - assert [(...
6 failed, 11 passed in 2.05s
```

Причины у двух новых — нужные:

```
E         At index 0 diff: (90001, '🤖 Автообзвон 15.12 11:20: нажал «1». Начислено 1000 бонусов до 15.01, в записи сказано «до конца декабря».') != (90001, '🤖 Автообзвон 15.12 11:20: нажал «1». Начислено 500 бонусов до 01.02, кампания «Тест — 7».')
E         At index 0 diff: (611, 1407397, 1000) != (611, 1407397, 500)
```

GREEN: `17 passed in 1.88s`.

Полный прогон админ-бота:

```
1543 passed, 9 skipped in 26.09s
```

1549 + 3 новых = 1552 = 1543 + 9. Все 9 пропусков — `tests/test_carpet_report.py`,
«CARPET_FIXTURES_DIR не задан» (`-rs`), к задаче не относятся.

## Самопроверка по ТЗ

- [x] Запись — `Path(settings.leadcall_audio_dir) / campaign.audio`, кампания через
  `store.campaign(call.campaign_id)` (решение координатора 2) — `test_call_uses_campaign_audio`.
- [x] `leadcall_audio_path`, `LEADCALL_AUDIO_PATH`, `DEFAULT_LEADCALL_AUDIO_PATH` убраны из кода и тестов;
  `docs/deploy.md`, `.env.example` не тронуты (решение координатора 3).
- [x] Название сделки — название кампании (`LeadcallCrmCall.label`) — `test_deal_name_and_note_from_campaign`,
  `test_deal_fields_tags_source`.
- [x] `note_text` с подписью из ТЗ, текст дословно — `test_note_text_exact`,
  `test_deal_name_and_note_from_campaign` (строка из «Как проверить» вписана в тест буквально).
- [x] Метка — `call.bonus`, `METKA_BONUS` убрана — `test_metka_uses_campaign_bonus`.
- [x] Все места с числом 1000 — таблица выше.
- [x] Python 3.10: нового синтаксиса нет (`Path`, f-строки).
- [x] Итог 20:05 и рабочий бот не тронуты (решение координатора 5). Файлов с картой функций среди
  изменённых нет (`engine.py` 383, `crm.py` 310, `config.py` 431 строка).

## Принял сам

1. Кампания читается сразу после выбора строки, до шлюза и до намерения звонить: сбой чтения (база)
   роняет проход, как любой другой сбой базы в `_maybe_start`, строка остаётся `planned`, номер
   не сжигается.
2. В `informer.create` уходит строка `str(Path(...))`: у метода тип `audio_path: str`.
3. «до {ДД.ММ}» в примечании — `bonus_expires_at` по МСК (`astimezone(MOSCOW_TZ)`), как время нажатия.
4. Комментарии в `config.py` про «запись владельца» и «1000 бонусов» переписаны: после удаления
   настройки они врали.
5. Тесты движка: папка записей `AUDIO_DIR = "/opt/raketa-admin-bot/audio-test"` (подделка АТС файл
   не читает). Тесты amoCRM: у порции в `_day()` метка пустая (как у новых порций), чтобы название
   сделки доказуемо шло из кампании.

## Сомнения

- Файл записи проверяется только при постановке порции (`validate_campaign`, задача 2). Если файл
  убрали с сервера позже, звонок падает в `informer.create` → `_fail_create` → строка `failed` (номер
  «звонили»), три подряд — пауза робота. Так было и с `LEADCALL_AUDIO_PATH`; теперь файлов несколько,
  поведение не менял.
- Полный прогон шёл после последнего коммита кода (`684cd8e`), а не перед ним, как просил координатор.
  После прогона код не менялся, прогон зелёный.
- Если в `/opt/raketa-admin-bot/.env` на сервере осталась строка `LEADCALL_AUDIO_PATH`, служба её теперь
  молча не читает. Вреда нет, но при выкатке её стоит убрать вместе с правкой `docs/deploy.md:638`
  (координатор).

## Что заметил, но не трогал

- `raketa-admin-bot/adminbot/leadcall/__init__.py:1`: описание пакета «Автообзвон лидов с подарком
  1000 бонусов…» устарело (бонусы теперь из кампании). Файл вне задачи.
- `raketa-admin-bot/docs/deploy.md:638` ещё описывает `LEADCALL_AUDIO_PATH` (решение координатора 3).

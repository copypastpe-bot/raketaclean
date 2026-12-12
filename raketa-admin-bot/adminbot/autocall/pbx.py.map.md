# Карта функций: adminbot/autocall/pbx.py

Заведена 2026-10-23 (задача 3 ТЗ `docs/plans/2026-10-23-autocall-manager-button.md`:
проверка истории АТС перед повтором довела файл до 584 строк). Обновлена 2026-12-02 (Р-10: докстрина `call_outcome`, +1 строка). Обновлена 2026-12-12 (задача 2 ТЗ `docs/plans/2026-12-12-автообзвон-лидов.md`: `OnlinePbx.call_api`, `PbxError.error_code`; номера пересчитаны; круг 0 — 5xx в `call_api`, номера пересчитаны). Обновлена 2026-12-12 (задача 5 того же ТЗ: `is_leadcall_record` — отсев записей робота автообзвона в `outcome_from_history` и `contact_from_history`, `called_at` в `outcome_from_history`; номера пересчитаны). Обновлена 2026-12-12 (круг правок 3: фильтр робота только по телефону, признаки робота — при `outbound`; номера пересчитаны). Номера — по факту
`grep -nE '^(async )?def |^class |^    (async )?def '`.

Строк в файле: 690.

Телефония автозвонка: протокол `Pbx` (что движку нужно от АТС), фейк `MemoryPbx` для
тестов и репетиции, боевой клиент `OnlinePbx` (api2.onlinepbx.ru: `auth.json`,
`call/now.json`, `mongo_history/search.json`; с ТЗ 2026-12-12 — общий `call_api` для
автообзвона лидов) и чистые функции разбора истории звонков —
без сети, тестируются напрямую (`tests/test_autocall_pbx.py`).

| Строка | Функция | Назначение |
|---|---|---|
| 37 | `Pbx` | протокол: `call_now`, `call_outcome`, `contact_since` |
| 40 | `Pbx.call_now` | запустить звонок «менеджер, затем клиент», вернуть id в АТС |
| 44 | `Pbx.call_outcome` | чем закончился звонок; None — ещё идёт или истории пока нет |
| 52 | `Pbx.contact_since` | самый ранний звонок с номером клиента в окне, кроме своей попытки робота (ТЗ 2026-10-23) |
| 65 | `MemoryPbx` | фейковая АТС в памяти: в сеть не ходит, исходы и ответы задаёт тест |
| 76 | `MemoryPbx.__init__` | запрограммированные исходы; ответ проверки истории и журнал её запросов |
| 84 | `MemoryPbx.call_now` | запомнить вызов, выдать `fake-N` |
| 90 | `MemoryPbx.call_outcome` | запрограммированный исход по id |
| 96 | `MemoryPbx.set_outcome` | задать исход звонка (можно после `call_now`) |
| 100 | `MemoryPbx.contact_since` | запомнить запрос, вернуть заданный ответ |
| 107 | `MemoryPbx.set_contact` | задать ответ проверки истории: когда был звонок с клиентом |
| 112 | `PbxError` | протокольная ошибка АТС (`status: "0"`); наследник `OSError` — для движка это транзиентный сбой; `error_code` — `errorCode` ответа (`call_api`) |
| 135 | `OnlinePbx` | боевой клиент АТС; факты API — в докстрине |
| 159 | `OnlinePbx.__init__` | адрес, ключ, сессия, таймаут |
| 183 | `OnlinePbx._ensure_session` | одна сессия aiohttp на экземпляр |
| 189 | `OnlinePbx.close` | закрыть сессию, если создавали сами |
| 193 | `OnlinePbx.__aenter__` | контекстный менеджер: открыть сессию |
| 197 | `OnlinePbx.__aexit__` | контекстный менеджер: закрыть |
| 202 | `OnlinePbx._auth` | обменять ключ API на пару `key_id:key` |
| 226 | `OnlinePbx._request` | POST с заголовком аутентификации; протухший ключ — один повтор; ошибка в теле → `PbxError` |
| 264 | `OnlinePbx.call_api` | любой метод API (GET/POST/DELETE, форма или FormData, параметры) — ключ, повтор при протухшем ключе и разбор ошибки как в `_request`, `errorCode` → `PbxError.error_code`; ответ 5xx → `aiohttp.ClientResponseError` (автообзвон лидов, ТЗ 2026-12-12) |
| 313 | `OnlinePbx.call_now` | команда звонка; таймаут или нет id — синтетический `search:{телефон}:{время}` |
| 370 | `OnlinePbx.call_outcome` | исход попытки по истории в окне [called_at−60 с; +900 с]; `called_at` передаёт в разбор (задача 5 ТЗ 2026-12-12) |
| 403 | `OnlinePbx.contact_since` | история в окне [прошлая попытка; сейчас] → `contact_from_history`; ошибки не глотает |
| 431 | `parse_search_id` | разобрать синтетический id → (телефон, время) |
| 450 | `LEADCALL_CALLER_ID`, `LEADCALL_TRANSFER_NUMBERS` | признаки записи робота автообзвона: caller "0000", кнопки 5010/5011 (свои копии — `leadcall.informer` импортирует из `pbx`) |
| 454 | `is_leadcall_record` | запись робота автообзвона лидов: только при `accountcode=outbound` и затем любой из признаков: caller "0000", перевод на 5010/5011, телефон в caller и пустой destination (задача 5; круг 3 ТЗ 2026-12-12) |
| 482 | `outcome_from_history` | исход попытки по записям истории (по uuid — без фильтра робота, или по хвосту телефона — записи робота мимо); с `called_at` из нескольких — ближайшая по `start_stamp` |
| 556 | `OWN_ATTEMPT_WINDOW_SEC` | 60 с: запись робота не дальше этого от времени попытки — своя |
| 559 | `contact_from_history` | самый ранний звонок с клиентом (caller или destination по 10 цифрам), кроме своей записи робота (destination — клиент, caller — телефон менеджера, ±60 с) и записей робота автообзвона; раньше `since` и без `start_stamp` — пропуск |
| 615 | `_as_stamp` | `start_stamp` строкой или числом → unix-время; не разобрать — None |
| 626 | `_client_was_dialled` | есть ли в событиях перевод на телефон клиента |
| 647 | `_is_true` | `contacted` булевым или строкой |
| 654 | `_matches_phone` | хвост `destination_number` совпадает с телефоном клиента |
| 661 | `_last10_digits` | последние 10 цифр строки |
| 666 | `_extract_call_id` | id попытки из ответа `call/now.json` |
| 679 | `_as_int` | число или 0 |
| 686 | `_is_auth_expired` | протухший ключ: `isNotAuth` или `WRONG_AUTH_DATA` |

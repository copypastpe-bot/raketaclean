# Карта функций `crm/wahelp_dispatcher.py`

Дата: 2026-12-23
Файл: `crm/wahelp_dispatcher.py`, строк: 1323
Объявлений верхнего уровня (`grep -cE "^(async def|def|class) " crm/wahelp_dispatcher.py`): 48.

Маршрутизация писем клиентам и лидам через Wahelp: выбор канала (WhatsApp → Telegram → новый MAX →
старый MAX), статусы каналов клиента в `client_channels` (`priority` / `empty` / `unavailable` /
`dead`), дневной лимит отправок, адреса клиента в каналах. Константы каналов и выключатели —
в начале файла: `MAX2_CHANNEL` (`clients_max2`, ключ строки `max2`), `MAX2_CHANNEL_ENABLED`
(`WAHELP_CLIENTS_MAX2_ENABLED`), `MAIN_CHANNEL_RULE_ENABLED` (`WAHELP_MAIN_CHANNEL_RULE_ENABLED`),
`CHANNEL_TO_KEY` и обратная `KEY_TO_CHANNEL` (вид канала ↔ ключ строки `client_channels`).
Флаги читаются в момент вызова: тесты подменяют их в модуле.

| Строка | Функция | Назначение |
|---|---|---|
| 129 | `ClientContact` | Получатель письма: клиент или лид, телефон, адреса в каналах (`wa/tg/max`), флаги подключения |
| 146 | `SendResult` | Итог отправки: канал и ответ Wahelp |
| 151 | `DailySendLimitReached` | Исключение: дневной лимит отправок исчерпан |
| 159 | `ChannelAttempt` | Одна попытка цепочки: канал и адрес (по `user_id` или по телефону) |
| 165 | `is_promo_event` | Письмо — промо или поздравление (`promo_reengage_*`, `birthday_congrats_*`) |
| 171 | `is_channel_enabled` | Канал включён своим выключателем: новый MAX — `MAX2_CHANNEL_ENABLED`, старый — `MAX_CHANNEL_ENABLED`, остальные всегда |
| 180 | `client_channel_order` | Цепочка клиента по текущим флагам: WhatsApp → Telegram → новый MAX → старый MAX |
| 189 | `is_channel_allowed_for_event` | Можно ли слать письмо в канал: выключенный канал — нет; промо в оба MAX — по `MAX_PROMO_ENABLED` |
| 202 | `set_missing_messenger_logger` | Зарегистрировать обработчик «у контакта нет мессенджера» |
| 208 | `_parse_telegram_api_ips` | Список запасных адресов Telegram API из окружения, без повторов |
| 226 | `_TelegramIPFallbackResolver` | Разрешение имени Telegram API на доступный адрес из запасного списка |
| 307 | `_build_telegram_session` | Сессия aiogram с прокси или запасными адресами Telegram |
| 315 | `_make_telegram_bot` | Бот aiogram с этой сессией |
| 319 | `_today_window_utc` | Начало и конец сегодняшнего дня по Москве в UTC |
| 326 | `_count_daily_sends` | Сколько писем ушло сегодня клиентам и лидам |
| 351 | `_should_send_limit_alert` | Пора ли слать админам предупреждение о лимите (раз в день) |
| 363 | `_mark_limit_alert` | Отметить, что предупреждение о лимите сегодня ушло |
| 376 | `_send_limit_alert` | Предупредить админов, что дневной лимит исчерпан |
| 399 | `_enforce_daily_limit` | Проверка лимита перед отправкой: исчерпан — предупреждение и исключение |
| 408 | `send_to_client_bot` | Отправка напрямую через клиентский Telegram-бот |
| 487 | `send_with_rules` | Отправка по цепочке: клиент — `_build_channel_sequence_v2`, лид — `_build_channel_sequence`; статусы каналов по итогу |
| 549 | `send_via_channel` | Отправка в заданный канал (повтор зависших); код собеседника клиента — сначала из строки `client_channels`, потом из `ClientContact`, нет нигде — по телефону; у лида — только из `ClientContact` (Р-42) |
| 606 | `_build_channel_sequence` | Цепочка для не-клиента (лиды) по сохранённым адресам и телефону |
| 635 | `_build_lead_sequence` | Цепочка лида: только канал `leads` |
| 643 | `_build_client_phone_attempts` | Попытки по телефону для старой цепочки: WA → TG → старый MAX |
| 674 | `_deduplicate_attempts` | Убрать повторы попыток (канал + вид адреса) |
| 686 | `_set_preferred_channel` | Записать предпочтительный канал клиента в `clients` |
| 699 | `_is_not_connected_error` | Ошибка Wahelp «мессенджер не подключён» |
| 710 | `_is_rate_limit_error` | Ошибка Wahelp «слишком много попыток» |
| 715 | `_with_contact_footer` | Подпись с контактами для сервисных писем |
| 724 | `_fetch_client_channel_rows` | Строки `client_channels` клиента: снять истёкший `unavailable` по лимиту, завести недостающие (`max2` — только при включённом новом MAX) |
| 817 | `_pick_priority_channel` | Основной канал клиента (`priority`, самый поздний) |
| 828 | `_available_empty_channels` | Свободные (`empty`) каналы по `client_channel_order`, разрешённые для письма |
| 847 | `_build_channel_sequence_v2` | Цепочка клиента: сначала основной, потом свободные каналы по порядку |
| 878 | `_touch_channel_attempt` | Отметить попытку отправки в канале |
| 894 | `_touch_channel_error` | Отметить ошибку отправки в канале; `only_main` — только если строка основная (`priority`), условием в той же команде (Р-32) |
| 921 | `_set_channel_status` | Сменить статус канала клиента (`priority` / `dead` / `unavailable` / `empty`); `keep_main` — `empty` и `unavailable` не трогают строку `priority`, условием в той же команде, без отдельного чтения (Р-32); `dead` пишет время закрытия `closed_at`, `unavailable` (сюда — только «слишком много попыток») — нет (Р-42) |
| 1032 | `mark_client_main_channel` | Клиент написал из канала — канал основной (Р-32, задача 3): одной транзакцией строка заводится при отсутствии и становится `priority` из любого статуса (`unavailable_set_at` сброшен, код собеседника — новый или прежний), прочие `priority` клиента — в `empty`, пометка «нет ни одного мессенджера» `clients.wahelp_requires_connection` снимается, если стоит, как в `_persist_user_id` (Р-35 п. 1); `clients.wahelp_preferred_channel` не трогает; `last_inbound_at` — более позднее из прежнего и `inbound_at` (не передан — сейчас), `closed_at` не очищает (Р-42) |
| 1095 | `_is_channel_dead` | Канал клиента помечен `dead` |
| 1111 | `_client_channel_user_id` | Адрес клиента в канале из его строки `client_channels` |
| 1128 | `_get_dead_channels` | Мёртвые каналы контакта (для не-клиентов — пусто) |
| 1148 | `_mark_channel_dead` | Пометить канал клиента `dead` |
| 1159 | `_resolve_dead_channel` | Вернуть канал в `empty` после удачной отправки (`send_with_rules`, `send_via_channel`); основной при правиле Р-32 — без изменений (`keep_main`, условием в команде) |
| 1165 | `_mark_rate_limited` | «Слишком много попыток» (`send_with_rules`, `send_via_channel`): канал в `unavailable`; при правиле Р-32 основной — только ошибка (`_touch_channel_error(only_main)`), прочие — `unavailable` (`keep_main`), каждая команда решает по статусу строки в момент записи; правило «два зависания подряд» (Р-35 п. 2) сюда не относится |
| 1178 | `_handle_messenger_missing` | «Мессенджер не подключён» — канал клиента в `dead` |
| 1189 | `_ensure_user_id` | Завести или найти контакт в канале Wahelp по телефону |
| 1204 | `_persist_user_id` | Сохранить адрес контакта: колонка `clients` (у нового MAX её нет) и `client_channels`, снять «требует подключения» |
| 1284 | `_mark_requires_connection` | Пометить контакт «требует подключения» и записать в `wahelp_delivery_issues` |

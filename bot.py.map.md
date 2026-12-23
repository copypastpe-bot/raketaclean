# Карта функций `bot.py` (tgbot-v1)

Дата: 2026-12-23
Файл: `bot.py`, строк: 15919
Объявлений верхнего уровня (`grep -c "^def \|^class \|^async def " bot.py`): 510.

Обновлено 2026-12-23 (Р-43): `handle_wahelp_inbound` на `channel.message.updated` выходит сразу — повтор старого сообщения не ответ и мессенджер не меняет; число строк прежнее.

Обновлено 2026-12-23 (где писал клиент, общая проверка): в `handle_wahelp_inbound` `_note_client_channel` не вызывается для события `channel.message.updated`, а «номер» короче 10 цифр при поиске по коду считается кодом аккаунта; +9 строк, номера ниже `handle_wahelp_inbound` сдвинуты.
Обновлено 2026-12-23 (где писал клиент, ТЗ `docs/plans/2026-12-23-где-писал-клиент.md`, задача 5, Р-42): перед `handle_wahelp_inbound` — новые `_clients_by_sender`, `_reply_client_digits` и константа `_RATING_REQUEST_EVENTS` (круг правок 1: письмо выбирается по виду ответа); `handle_wahelp_inbound` при `last_channel.lookup_enabled()` без номера узнаёт клиентов по коду собеседника; `_confirmation_pending_for` принимает и несколько номеров; +107 строк, номера ниже пересчитаны.

Обновлено 2026-12-23 (где писал клиент, ТЗ `docs/plans/2026-12-23-где-писал-клиент.md`, задача 4, Р-41, Р-42): импорт модуля `last_channel`; после `CHANNEL_NUMBER_TO_KIND` — `CRM_AGENT_LOOKUP_URL`, `CRM_AGENT_LOOKUP_KEY`; глобальная `last_channel_client` после `notification_worker`; перед `handle_wahelp_inbound` — новые `_make_last_channel_client`, `_refresh_client_channel`; в `main` — создание клиента и `refresh_channel=_refresh_client_channel` у `NotificationWorker`; +51 строк, номера ниже пересчитаны.

Обновлено 2026-12-23 (где писал клиент, ТЗ `docs/plans/2026-12-23-где-писал-клиент.md`, задача 2, Р-42): `ensure_client_channels_schema` добавляет колонки `last_inbound_at`, `closed_at` (зеркало миграции 0022); перед `_note_client_channel` — новая `_sender_code`; `_note_client_channel` по коду ставит основной у всех клиентов с этим кодом; `_mark_hung_channel` вместе с `unavailable` пишет `closed_at`; +15 строк, номера ниже пересчитаны.

Обновлено 2026-12-17 (канал входящего по номеру, Р-36): после `CHANNEL_UUID_TO_KIND` — `CHANNEL_NUMBER_TO_KIND` (номера каналов из `WAHELP_CLIENTS_*_CHANNEL_NUMBER`); перед `_inbound_shape` — новые `_inbound_channel_number` и `_inbound_channel_kind`; `_inbound_shape`, `_note_client_channel` узнают канал по номеру; `_note_client_channel` пишет сверку кода собеседника и ищет клиента без `uid` (`_inbound_phone_digits(use_uid=False)`); номера строк пересчитаны по объявлениям.

Обновлено 2026-12-17 (второй MAX, итоговые правки, Р-32, Р-35): `_mark_hung_channel` — решение «трогать ли строку» условием в командах `UPDATE` (гонка с сообщением клиента), второе зависание основного подряд снимает основной (Р-35 п. 2); строка `_inbound_phone_digits` исправлена (номер-число разбирается); +15 строк, номера ниже пересчитаны.

Обновлено 2026-12-16 (второй MAX, ТЗ `docs/plans/2026-12-16-второй-max-и-основной-канал.md`, задача 4, Р-32): перед `retry_pending_sent_messages` — новая `_mark_hung_channel` (пометка зависшего канала вынесена из повтора; при правиле основного канала строка `priority` статус и `priority_set_at` сохраняет); в повторе пометка — её вызовом; +25 строк, номера ниже пересчитаны.

Обновлено 2026-12-16 (второй MAX, ТЗ `docs/plans/2026-12-16-второй-max-и-основной-канал.md`, задача 3, Р-32): после `_inbound_shape` — новые `_inbound_phone_digits` (разбор номера входящего, вынесен из `handle_wahelp_inbound` без изменения поведения) и `_note_client_channel` (мессенджер, из которого клиент написал, — основной; через `wahelp_dispatcher.mark_client_main_channel`); в `handle_wahelp_inbound` сразу после строки журнала `_inbound_shape` — `await _note_client_channel(data)`, разбор номера — `_inbound_phone_digits`; +72 строки, номера ниже пересчитаны.

Обновлено 2026-12-16 (второй MAX, ТЗ `docs/plans/2026-12-16-второй-max-и-основной-канал.md`, задача 2, Р-32): новая `_inbound_shape` перед `handle_wahelp_inbound` (строка журнала «устройство входящего»: вид канала, имена ключей, вид значений `user`/`contact` — без цифр номера, текста и имён; uuid — последние 4 знака); в `handle_wahelp_inbound` после фильтра меток клиента — `logger.info("WAHelp входящее: %s", _inbound_shape(data))`; +58 строк, номера ниже пересчитаны.

Обновлено 2026-12-16 (второй MAX, ТЗ `docs/plans/2026-12-16-второй-max-и-основной-канал.md`, задача 1, Р-32): импорт модуля `wahelp_dispatcher` (флаги каналов — через модуль в момент вызова); в `CHANNEL_ALIAS_TO_KIND` — `clients_max`, `clients_max2`, в `CHANNEL_UUID_TO_KIND` — `WAHELP_CLIENTS_MAX_CHANNEL_UUID` → `clients_max`, `WAHELP_CLIENTS_MAX2_CHANNEL_UUID` → `clients_max2`; `retry_pending_sent_messages` — новый MAX в списке каналов повтора и перед старым в порядке перебора, ключ строки канала — `wahelp_dispatcher.CHANNEL_TO_KEY`. +7 строк, номера пересчитаны по всему файлу.

Обновлено 2026-12-15 (таблица обзвона, ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`, задача 6): константа `LEADCALL_CAMPAIGNS_SOURCE` после `LEADCALL_DAYS_SOURCE`; `run_leadcall_apply` берёт через порцию кампанию — название, бонусы и срок — и передаёт их в `apply_leadcall_bonus`; +6 строк, номера ниже пересчитаны.

Обновлено 2026-12-12 (круг правок 2 автообзвона): новая `mask_phones_in_text` после `mask_phone_last4` (+ константа `_PHONE_IN_TEXT`), в `run_leadcall_apply` текст ошибки идёт через неё; +11 строк, номера ниже пересчитаны.

Обновлено 2026-12-12 (автообзвон лидов, ТЗ `docs/plans/2026-12-12-автообзвон-лидов.md`, задача 4): импорт `apply_leadcall_bonus`, `apply_leadcall_stop` из `loyalty/leadcall.py`; выключатель `LEADCALL_APPLY_ENABLED` и `LEADCALL_APPLY_INTERVAL_SEC` после `BONUS_BURN_WARNINGS_ENABLED`; глобальная `leadcall_apply_task`; после `run_address_backfill` — константы `LEADCALL_CALLS_SOURCE`, `LEADCALL_DAYS_SOURCE` и новая `run_leadcall_apply`; в `main` — запуск `schedule_periodic_job(LEADCALL_APPLY_INTERVAL_SEC, run_leadcall_apply, "leadcall_apply")` после `address_backfill` (только при включённом выключателе). Номера пересчитаны по всему файлу.

Обновлено 2026-12-11 (круг правок 2 по ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, Р-18 п. 1 и 4): `_burn_warning_owner` принимает `compare_rating` вместо `rating_order`; просьба об оценке — самое позднее ушедшее письмо по всем работам клиента, ждущим оценки (условия `_select_pending_rating_order`); промо — самое позднее ушедшее письмо `promo_reengage_*` клиента вместо `promo_reengagements.last_sent_at`; +21 строка, номера ниже пересчитаны.

Обновлено 2026-12-11 (круг правок 1 по ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, Р-18 п. 1): `_burn_warning_owner` сравнивает письма по факту отправки — предупреждение и просьба об оценке участвуют, только если их письмо в `notification_outbox` со статусом `sent`, время — `sent_at`; принимает `rating_order` вместо `rating_asked_at`; перед ней константа `_RATING_REMINDER_EVENTS` (вид работы → ключ письма-просьбы об оценке). Номера пересчитаны по всему файлу.

Обновлено 2026-12-11 (предупреждение о сгорании бонусов, ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 3): `_record_promo_callback` пишет вид отклика (`kind`, `burn_amount`, `burn_date`); в `handle_wahelp_inbound` перед оценкой — ветка «1»/«стоп» на предупреждение; `_select_pending_rating_order` возвращает и `asked_at`; после него новая `_burn_warning_owner`. Номера пересчитаны по всему файлу.

Обновлено 2026-12-11 (предупреждение о сгорании бонусов, ТЗ `docs/plans/2026-12-11-бонусы-предупреждение.md`, задача 2): импорт `due_burns`, `warning_window` из `loyalty/burn_warning.py`; выключатель `BONUS_BURN_WARNINGS_ENABLED` после `AUTOCALL_CALLED_CB_PREFIX`; переменная `bonus_burn_warning_task`; константы `BONUS_BURN_WARNING_EVENT`, `BONUS_BURN_WARNING_JOB` после `BONUS_CORRECTION_JOB`; после `run_bonus_correction_letters` новые `_send_bonus_burn_warnings`, `run_bonus_burn_warnings`; в `main` — запуск `schedule_daily_job(15, 0, run_bonus_burn_warnings, "bonus_burn_warnings")` после писем коррекции. Номера пересчитаны по всему файлу.

Обновлено 2026-12-10 (решение Р-13 п. 1): новая `_manual_bonus_or_refuse` — четыре места ручной правки бонусов (`client_edit_apply` — два поля, `client_set_bonus`, `client_add_bonus`) зовут её; при повреждённом журнале клиента — отказ админу; номера пересчитаны по всему файлу.

Обновлено 2026-12-10 (круг правок 2 ТЗ сгорания бонусов, G5, решение Р-12): импорт `LedgerLoadError`; нечитаемая строка журнала — `_get_next_bonus_expire_date` возвращает «нет даты» (+5), `_accrue_birthday_bonuses` проверяет журнал до подарка и пропускает клиента (+3), `_send_bonus_correction_letters` пропускает клиента при сборе очереди, строка остаётся `pending` (+11); `_expire_old_bonuses` пропускает клиента прежним `except`; номера ниже пересчитаны.

Обновлено 2026-12-10 (круг правок 2 ТЗ сгорания бонусов, G3, решение Р-12): в `_send_bonus_correction_letters` транзакция клиента начинается с `settle_client` на `now_utc`, «На счёте» и порог `skipped` — по карточке после него (карточка больше не берётся в выборке строк `pending`); +4 строки, номера ниже пересчитаны.

Обновлено 2026-12-10 (круг правок 2 ТЗ сгорания бонусов, G1, решение Р-12): поле «Бонусы добавить/убавить» в `client_edit_apply` и `client_add_bonus` передают в `apply_manual_bonus` прибавку `add`, а не остаток, прочитанный до блокировки; `apply_manual_bonus` сначала дожигает истёкшее; −5 строк, номера ниже пересчитаны.

Обновлено 2026-12-10 (круг правок 2 ТЗ сгорания бонусов, G2, решение Р-12): `_expire_old_bonuses` обходит номера клиентов с журналом без снимка `load_all_ledgers` (импорт убран), `settle_client` читает журнал сам под блокировкой клиента; +5 строк, номера ниже пересчитаны.

Обновлено 2026-12-10 (круг правок 1 ТЗ сгорания бонусов, F3): в `_send_bonus_correction_letters` письмо ставится прямым `enqueue_notification` внутри транзакции с отметкой `sent`; ошибка постановки откатывает обе, строка остаётся `pending`, ошибка — в журнал работы; +12 строк, номера ниже пересчитаны.

Обновлено 2026-12-10 (круг правок 1 ТЗ сгорания бонусов, F2): в `_send_bonus_correction_letters` «На счёте» и порог `skipped` — по карточке клиента (не ниже 0), очередь и сгорание — по расчёту; +4 строки, номера ниже пересчитаны.

Обновлено 2026-12-10 (письма «Корректировка бонусов», ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 5): переменная `bonus_correction_task`; после `run_birthday_jobs` — константы `BONUS_CORRECTION_LETTERS_PER_DAY`, `BONUS_CORRECTION_EVENT`, `BONUS_CORRECTION_JOB` и новые `_bonus_correction_payload`, `_send_bonus_correction_letters`, `run_bonus_correction_letters`; в `main` — запуск `schedule_daily_job(11, 0, run_bonus_correction_letters, "bonus_correction_letters")` после дней рождения. Номера пересчитаны по всему файлу.

Обновлено 2026-12-10 (ручные команды пишут в журнал, ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 3): импорт `apply_manual_bonus` из `loyalty/store.py`; поля «Бонусы установить» и «Бонусы добавить/убавить» в `client_edit_apply`, команды `client_set_bonus` и `client_add_bonus` меняют карточку через `apply_manual_bonus` (строка журнала `manual_adjustment`). Новых функций в `bot.py` нет; номера пересчитаны по всему файлу.

Обновлено 2026-12-10 (честное сгорание бонусов, ТЗ `docs/plans/2026-12-10-бонусы-сгорание.md`, задача 2): импорт расчёта из `loyalty/ledger.py` и `loyalty/store.py` после импорта `crm` (+2 строки); `_get_next_bonus_expire_date` — дата из `next_burn` по журналу клиента; `_accrue_birthday_bonuses` — без вложенной `_consume_expired_portion`, после подарка `settle_client`; `_expire_old_bonuses` — обход `load_all_ledgers` и `settle_client` каждому клиенту. Новых функций в `bot.py` нет; номера пересчитаны по всему файлу.

Обновлено 2026-11-30 (решение владельца: карточки «Неразобранного» на сообщения не нужны): выключатель `AMOCRM_UNSORTED_MESSAGES` после `AMOCRM_UNSORTED_CARDS`, импорт `KIND_MESSAGE` как `UNSORTED_KIND_MESSAGE`; в `_amocrm_poll_unsorted_once` — пропуск сообщения «сообщения выключены»; перед `run_unsorted_cards_dispatch` новая `_unsorted_close_message_cards`. Номера пересчитаны по всему файлу.

Обновлено 2026-10-30: «Провести уборку» в подменю «Клининг» (`admin_cleaning_kb`, `admin_cleaning_order`) — админ проводит уборку (ТЗ `docs/plans/2026-10-30-admin-cleaning-order.md`); номера пересчитаны по всему файлу.

Обновлено 2026-10-23 (итоговая волна правок, `.superpowers/sdd/2026-10-23-autocall-manager-button/final-fixes.md`, Ф1): в `autocall_called_cb` чтение статуса цепочки и запись нажатия обёрнуты в `try/except Exception` — при сбое базы `logger.exception(...)` и `query.answer` тем же текстом, что при `pool is None`, кнопку не трогаем (+8 строк). Новых функций нет; номера после неё пересчитаны по всему файлу.

Обновлено 2026-10-23 (механическая правка М1, ТЗ `docs/plans/2026-10-23-autocall-manager-button.md`, фильтр ревью): в `autocall_called_cb` пустой текст нажатого сообщения не затирается — только убирается кнопка (+15 строк). Новых функций нет; номера после неё пересчитаны по всему файлу.

Обновлено 2026-10-23 (автозвонок, кнопка «Я уже перезвонил», ТЗ `docs/plans/2026-10-23-autocall-manager-button.md`, задача 1): константа `AUTOCALL_CALLED_CB_PREFIX` после `ORDER_CLOSE_SNOOZE_CB_PREFIX` (+5 строк); после `order_close_snooze_cb` — константы `AUTOCALL_LEADS_SOURCE`, `AUTOCALL_LIVE_STATUSES`, `AUTOCALL_CALLED_ACCEPTED_LINE` и новый `autocall_called_cb` (таблица нажатий — миграция `0019_autocall_manager_callbacks.sql`). Номера пересчитаны по всему файлу.

Обновлено 2026-10-23 (ложное «да» менеджера 21.10): перед `handle_wahelp_inbound` — константа `WAHELP_CLIENT_DESTINATIONS` (клиентом считаются только метки `from_client` и `from`, чужая метка — в журнал без текста и телефона); `decide_on_answer` получает время работы. Номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (сторож проведения заказов, ТЗ `docs/plans/2026-10-13-order-close-reminder.md`, задача 2): импорт из `notifications/order_close_reminder.py` расширен (под другими именами, +11 строк); выключатели `ORDER_CLOSE_REMINDER_ENABLED`, `STAFF_CHAT_ID`, `ORDER_CLOSE_REMINDER_INTERVAL_SEC`, `ORDER_CLOSE_SNOOZE_CB_PREFIX` после `UNSORTED_DONE_CB_PREFIX`; в `IgnoreNonPrivateMiddleware` — пропуск кнопки «Напомнить завтра» из групп; глобальная `order_close_task`; после `_order_close_candidates` — `_order_close_now`, `_order_close_chats`, `_order_close_fields`, `_order_close_delete`, `_order_close_edit`, `_order_close_refresh`, `_order_close_send_due`, `run_order_close_reminders`, `order_close_snooze_cb`; запуск и остановка задачи `order_close_reminders` в `main`. Номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (сторож проведения заказов, ТЗ `docs/plans/2026-10-13-order-close-reminder.md`, задача 1): импорт `LOOKBACK_DAYS` из `notifications/order_close_reminder.py` (+1 строка после импорта `amocrm_unsorted`); после `unsorted_card_done_cb` — константа `ORDER_CLOSE_JOBS_SOURCE` и новая `_order_close_candidates`. Номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (правки по ревью, `docs/plans/2026-10-13-reschedule-review-fixes.md`): правка 1 — `_confirmation_reschedule` берёт блокировки как работник и возвращает `busy` по письму в отправке; `_confirmation_check_moved` на `busy` — `retry`; `_confirmation_before_send` отменяет письмо-вопрос без ожидания. Правка 2 — первый проход обхода переносов засчитывается только чистым (константа `RESCHEDULE_UNFINISHED`). Правка 3 — `rescheduled_at` ставит только `reask`. Правка 4 — колонка `order_confirmations.reschedule_dropped_at` в `ensure_client_messaging_schema` (закрыто пересчётом), обход берёт такие `dropped` и смотрит на 7 дней назад (`RESCHEDULE_DEPTH`). Правка 5 — исход `drop` в `_confirmation_reschedule`, `_confirmation_check_moved`, `_confirmation_watch_deal`; правило получает статус ожидания. Новых функций нет; номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (ночная тишина, ТЗ `docs/plans/2026-10-13-quiet-hours.md`, задача 1): выключатель `CLIENT_QUIET_HOURS_ENABLED` (после `CLIENT_MESSAGING_INTERVAL_SEC`, +4 строки) и его передача в `NotificationWorker` внутри `main` (+1 строка). Новых функций нет; номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (перенос заказа, ТЗ `docs/plans/2026-10-13-reschedule-confirmation.md`, задача 2): новые `_confirmation_watch_deal`, `run_confirmation_reschedule_watch` (обход переносов раз в 10 минут; константы `RESCHEDULE_FIRST_PASS_DEPTH`, `RESCHEDULE_WATCH_LIMIT` и признак первого прохода `_reschedule_watch_first_pass_done` — перед ними); глобальная `reschedule_watch_task` и её запуск в `on_startup` задачей `confirmation_reschedule`. Номера пересчитаны по всему файлу.

Обновлено 2026-10-13 (перенос заказа, ТЗ `docs/plans/2026-10-13-reschedule-confirmation.md`, задача 1): колонка `order_confirmations.rescheduled_at` в `ensure_client_messaging_schema`; новые `_confirmation_moved_to`, `_confirmation_iso`, `_confirmation_reschedule`, `_confirmation_check_moved`; `_confirmation_before_send` — `may_ask_question` с признаком переноса и последней проверкой даты. Номера пересчитаны по всему файлу.

Обновлено 2026-10-05: удалена сломанная с 02.12.2025 `/my_daily` (`my_daily_report`, решение владельца), `/help` админов — без `/mysalary`, `/myincome`, Диме — отмены уборки и выплаты; номера пересчитаны.

Обновлено 2026-10-05 (меню админа, задача 5): `set_commands` — синее меню по ролям (решение владельца 3): у всех `/start` «Открыть меню» и `/help` «Помощь», у `admin` и `superadmin` свои списки, «Кто я» убрана, у клинера и мастера — как без роли. `help_cmd` — админам команды, которых нет ни на кнопках, ни в синем меню, группами «Химчистка» и «Клининг»; клинеру, мастеру и без роли — одна строка с контактом. Номера пересчитаны по всему файлу.

Обновлено 2026-10-05 (меню админа, задача 4): удалены команды `/import_amocrm`, `/upload_clients`, `/import_leads_dryrun`, `/import_leads`, `/db_apply_cash_trigger` и код, нужный только им: их обработчики, группы `UploadFSM` и `AmoImportFSM`, разбор CSV `process_amocrm_csv` с помощниками `_amo_get_cell`, `_amo_parse_decimal`, `_amo_parse_datetime`, `_ensure_dt_aware`, `_amo_split_services`, `_amo_merge_services`, `_format_amocrm_counters`; пункт `/import_amocrm` в `set_commands` и `/help`, `UploadFSM` в `cancel_any`. `_amo_normalize_phone` (обмен с amoCRM) и `_last_birthday_date` (бонусы ко дню рождения) оставлены. Номера пересчитаны по всему файлу.

Обновлено 2026-10-05 (меню админа, задача 3): главное меню админа `[Операции, Отчёты]`, `[Клиенты, Клининг]`; подменю «Операции» и «Клининг» (`admin_operations_kb`, `admin_cleaning_kb`, состояния `AdminMenuFSM.operations`/`cleaning`), их кнопки и «Выберите раздел:» (`admin_pick_section`); `admin_menu_return` для возврата админа в главное меню после клининговых операций; удалены кнопка «Мастера» и всё, что достижимо только через неё (`AdminMastersFSM`, `admin_masters_*`). Номера пересчитаны по всему файлу.

Обновлено 2026-10-05 (меню админа, задача 2): удалена команда `/cleaning_cash_expense` (расход кассы клининга у всех один — `/cleaning_expense` в `cleaning/handlers.py`): её пункт из синего меню админов (`set_commands`) и группа `CleaningCashExpenseFSM` из `cleaning_prefixes` в `cancel_any`. Номера после `set_commands` сдвинуты на 3, после `cancel_any` — ещё на 1.

Обновлено 2026-10-05 (меню админа, задача 1): фильтр `admin_menu_idle` — кнопки главного меню админа (Приход, Расход, Изъятие, Привязать, Мастера, Клиенты, Рассчитать ЗП) срабатывают без `/start`; `cancel_any` и `unknown` ставят админу `AdminMenuFSM.root`. Номера после `admin_root_kb` сдвинуты на 15, после `cancel_any` — ещё на 1, после `unknown` — ещё на 1.

Обновлено 2026-10-05: удалена команда `/wipe_test_data` (`wipe_test_data`, стирала базу химчистки без подтверждения — решение владельца), номера после неё сдвинуты на 24.

Обновлено 2026-10-05 (перемещение денег клининга, задача 4): в `cancel_any` в `cleaning_prefixes` добавлена группа `CleaningCashMoveDeleteFSM` (`/cleaning_move_delete` в `cleaning/handlers.py`), номера после `cancel_any` сдвинуты на 1.

Обновлено 2026-10-05 (перемещение денег клининга, задача 3): в `cancel_any` в `cleaning_prefixes` добавлена группа `CleaningCashMoveFSM` (`/cleaning_move` в `cleaning/handlers.py`), номера после `cancel_any` сдвинуты на 1.

Обновлено 2026-10-05 (реестр денег Оли, задача 4): в синее меню админов (`set_commands`) — `/cleaning_olya` «Клининг: деньги Оли» (сам обработчик в `cleaning/handlers.py`), номера после `set_commands` сдвинуты на 2.

Обновлено 2026-10-05 (реестр денег Оли, задача 2): `_dispatch_cleaning_order_report` передаёт остаток денег Оли из payload очереди в сообщение об уборке, номера после него сдвинуты на 1.

Обновлено 2026-10-05: `_unlink_wire_entry` — удаление привязанного перевода откатывает заказ (решение владельца), номера пересчитаны по всему файлу. Тогда же у клинера убрана «💸 Выплата» (мост и `ROLE_MATRIX`), админам в синее меню — «Клининг: расход».

Обновлено 2026-09-30: ответ-цифра клиента относится к уборке или к химчистке (задача 2 ТЗ `docs/plans/2026-09-30-cleaning-ratings.md`), номера после `_select_pending_rating_order` сдвинуты.

Обновлено 2026-09-28: удалено старое сообщение админам «откликнулся на промо» (`_notify_admins_about_promo_interest`, решение владельца), номера пересчитаны заново по всему файлу.

| Строка | Функция/класс | Назначение |
|---|---|---|
| 33 | `AdminMenuFSM` | Состояния FSM меню админа: главное меню (`root`), подменю «Операции» (`operations`) и «Клининг» (`cleaning`), `clients` |
| 40 | `AdminClientsFSM` | Состояния FSM раздела «Клиенты» в админке |
| 48 | `AdminPayrollFSM` | Состояния FSM расчёта зарплаты мастера |
| 54 | `IncomeFSM` | Состояния FSM ввода дохода |
| 62 | `WireLinkFSM` | Состояния FSM привязки банковского перевода к заказу |
| 70 | `ExpenseFSM` | Состояния FSM ввода расхода |
| 78 | `WithdrawFSM` | Состояния FSM вывода средств |
| 84 | `TxDeleteFSM` | Состояния FSM удаления транзакции |
| 89 | `DividendFSM` | Состояния FSM выплаты дивидендов |
| 95 | `InvestmentFSM` | Состояния FSM ввода инвестиции |
| 102 | `OrderDeleteFSM` | Состояния FSM удаления заказа |
| 108 | `AddMasterFSM` | Состояния FSM добавления мастера |
| 114 | `ReportsFSM` | Состояния FSM раздела отчётов |
| 248 | `is_valid_phone_format` | Проверка формата телефона |
| 254 | `_env_int` | Чтение целочисленной переменной окружения |
| 468 | `_parse_telegram_api_ips` | Разбор списка IP Telegram API из настроек |
| 486 | `_build_telegram_session` | Сборка aiohttp-сессии для Telegram с нужными IP |
| 498 | `_make_telegram_bot` | Создание объекта бота по токену |
| 510 | `_google_access_token` | Получение токена доступа Google (для Sheets) |
| 522 | `_fetch_sheet_rows` | Чтение строк из Google Sheets |
| 538 | `_parse_sheet_texts` | Разбор строк таблицы в тексты рассылок |
| 559 | `get_promo_texts` | Получение текстов промо-рассылки |
| 571 | `get_birthday_texts` | Получение текстов поздравлений с днём рождения |
| 583 | `_log_missing_messenger` | Лог отсутствия мессенджера у контакта |
| 620 | `IgnoreNonPrivateMiddleware` | Middleware, игнорирующее не-приватные чаты |
| 648 | `_try_enqueue_notification` | Постановка уведомления в очередь отправки |
| 676 | `_format_expire_label` | Форматирование даты сгорания бонусов для текста |
| 688 | `_get_next_bonus_expire_date` | Получение ближайшей даты сгорания бонусов клиента; журнал не читается (`LedgerLoadError`) — «нет даты» и строка в журнал работы |
| 700 | `ensure_promo_schema` | Создание/проверка таблиц схемы промо-рассылок |
| 791 | `ensure_daily_job_schema` | Создание/проверка таблицы учёта суточных джобов |
| 802 | `ensure_service_heartbeat_schema` | Создание/проверка таблицы heartbeat сервисов |
| 893 | `ensure_jenya_card_schema` | Создание/проверка таблицы карты «Женя» |
| 939 | `ensure_client_channels_schema` | Создание/проверка таблицы каналов связи с клиентом, в том числе колонок `last_inbound_at` (когда клиент писал) и `closed_at` (когда мессенджер закрылся) — зеркало миграции 0022 |
| 1015 | `ensure_amocrm_api_schema` | Создание/проверка таблиц API-обмена с amoCRM |
| 1056 | `ensure_client_messaging_schema` | Создание/проверка таблиц переписки с клиентами |
| 1177 | `_amocrm_get_cursor` | Чтение курсора последней обработки потока amoCRM |
| 1196 | `_amocrm_set_cursor` | Сохранение курсора обработки потока amoCRM |
| 1210 | `_to_int` | Безопасное приведение значения к int |
| 1219 | `_amocrm_api_enabled` | Проверка, включена ли интеграция API amoCRM |
| 1223 | `_amocrm_default_cursor` | Значение курсора amoCRM по умолчанию |
| 1228 | `_amocrm_created_at` | Извлечение даты создания из payload amoCRM |
| 1234 | `_amocrm_payload_json` | Сериализация payload amoCRM в JSON-строку |
| 1238 | `_amocrm_payload_from_db` | Десериализация payload amoCRM из БД |
| 1251 | `_amocrm_mark_event_action` | Отметка выполненного действия по событию amoCRM |
| 1274 | `_amocrm_fetch_first_contact` | Получение первого контакта сделки amoCRM |
| 1291 | `_exchange_fetch_deal` | Получение сделки amoCRM для модуля «Обмен» |
| 1305 | `_exchange_handle_lead` | Обработка сделки в рамках сценария «Обмен» |
| 1340 | `_amocrm_poll_exchange_once` | Один цикл опроса сделок «Обмен» |
| 1453 | `run_exchange_cycle` | Запуск цикла обработки «Обмен» с обработкой ошибок |
| 1470 | `run_weekly_leads_exchange` | Еженедельный прогон обмена/рассылки по лидам |
| 1552 | `_confirmation_find_deal` | Поиск сделки amoCRM для подтверждения заказа |
| 1590 | `_confirmation_apply` | Применение результата подтверждения к заказу в БД |
| 1667 | `_confirmation_handle_lead` | Обработка сделки в сценарии подтверждения заказа |
| 1720 | `_amocrm_poll_confirmations_once` | Один цикл опроса сделок на подтверждение |
| 1814 | `_confirmation_poll_cancellations` | Опрос сделок на предмет отмены подтверждения |
| 1900 | `_confirmation_enqueue_cancel` | Постановка в очередь уведомления об отмене |
| 1962 | `run_client_messaging_cycle` | Цикл обработки очереди переписки с клиентами |
| 1985 | `_confirmation_moved_to` | Причина отмены старого вопроса «заказ перенесён на ДД.ММ.ГГГГ ЧЧ:ММ» (по Москве) (ТЗ 2026-10-13 перенос заказа, задача 1) |
| 1993 | `_confirmation_iso` | Дата в ISO-строку для журнала, `None` — как есть |
| 1997 | `_confirmation_reschedule` | Пересчёт вопроса после переноса заказа: блокировки как у работника (письмо, потом ожидание), под ними решает `decide_on_reschedule`; старое письмо в отправке не в руках зовущего — `busy`, ничего не трогает; `replan`/`reask` — отмена старого письма (кроме письма в руках работника), новое за сутки до новой даты, сброс ответа, `rescheduled_at` — только при `reask`; `update_time` — только `order_at`; `drop` (новая дата прошла) — снять ждущий вопрос, закрыть ожидание с `reschedule_dropped_at`, без ждущего письма — `none`; журнал `confirmation_reschedule` |
| 2174 | `_confirmation_check_moved` | Последняя проверка перед вопросом: дата в сделке другая (`replan`) или уже прошла (`drop`) → пересчёт и вердикт `cancel` «заказ перенесён на …»; репетиция — только лог; сбой пересчёта или `busy` — `retry` |
| 2228 | `_confirmation_before_send` | Проверка перед отправкой уведомления подтверждения (PreSendVerdict); письмо-вопрос без ожидания — `cancel` «вопрос больше не связан с заказом»; `may_ask_question` с признаком переноса, последней — дата сделки (`_confirmation_check_moved`) |
| 2340 | `_confirmation_after_send` | Действия после отправки уведомления подтверждения |
| 2363 | `run_unasked_question_watch` | Слежение за незаданными вопросами клиентов |
| 2436 | `run_confirmation_deferred_retry` | Повторная попытка отложенного подтверждения |
| 2493 | `run_confirmation_silence_watch` | Слежение за молчанием клиента после подтверждения |
| 2578 | `_confirmation_watch_deal` | Один заказ обхода переносов: читает сделку; нет / не воронка реализации / «ведёт владелец» — `skip`; сбой CRM — `crm_silent`; правило `decide_on_reschedule` (со статусом ожидания), репетиция — только лог; адрес из лида, если в сделке пусто (кроме `drop`); исход `none` пересчёта в лог не пишется; пересчёт `_confirmation_reschedule` (ТЗ 2026-10-13 перенос заказа, задача 2) |
| 2649 | `run_confirmation_reschedule_watch` | Обход переносов раз в 10 минут: живые ожидания со сделкой (`planned`/`confirmed`/`refused`/`owner_notified`) и закрытые пересчётом (`dropped` с `reschedule_dropped_at`), сохранённая дата не старше 7 дней (`RESCHEDULE_DEPTH`); первый проход после старта — на 30 дней назад (`RESCHEDULE_FIRST_PASS_DEPTH`), засчитывается только чистый (без исходов `RESCHEDULE_UNFINISHED` и без упора в лимит), лимит `RESCHEDULE_WATCH_LIMIT` = 200; один клиент amoCRM на проход |
| 2713 | `_amocrm_mark_unsorted_action` | Отметка действия и причины по записи в `amocrm_unsorted_seen` (ТЗ 2026-09-23 карточки «Неразобранного», задача 3) |
| 2727 | `_amocrm_poll_unsorted_once` | Один цикл опроса «Неразобранного»: заводит дело в `amocrm_unsorted_cards` (или отмечает пропуск, в том числе «сообщения выключены»), в Telegram не пишет; курсор `unsorted` — на каждом проходе |
| 2829 | `_unsorted_card_from_row` | Карточка «Неразобранного» (`UnsortedCard`) из строки `amocrm_unsorted_cards`, ссылка — `build_lead_link` |
| 2841 | `_unsorted_card_messages` | Сообщения карточки из колонки `messages` парами (чат, сообщение) |
| 2851 | `_unsorted_card_keyboard` | Кнопки карточки: «Перейти в сделку» (если есть сделка) и «Я перезвонил»/«Ответил» (`unsorted_done:<id>`) |
| 2864 | `_unsorted_card_deliver` | Единственная точка доставки карточки админам: отправка (удалить прежнюю, прислать заново) или закрытый вид; при переезде на шину меняется только она |
| 2932 | `_unsorted_card_send_due` | Отправка одного наступившего дела под блокировкой строки (`FOR UPDATE`) — гонка с нажатием кнопки |
| 2971 | `_unsorted_close_message_cards` | Сообщения выключены (`AMOCRM_UNSORTED_MESSAGES`): закрывает открытые дела по сообщениям (`done_by` пустой — бот), у админов закрытый вид «✅ Ответил» |
| 3003 | `run_unsorted_cards_dispatch` | Проход рассылки карточек «Неразобранного» (раз в минуту, выключатель `AMOCRM_UNSORTED_CARDS`): первая отправка и напоминания раз в час; сообщения выключены — сначала `_unsorted_close_message_cards` |
| 3046 | `unsorted_card_done_cb` | Хендлер «Я перезвонил»/«Ответил» (`unsorted_done:<id>`): только `ADMIN_TG_IDS`, закрывает дело «только если открыто», у обоих админов закрытый вид; уже закрыто — «Уже отмечено». Зарегистрирован раньше хендлеров по состоянию сценария |
| 3107 | `_order_close_candidates` | Сторож проведения заказов: записи календаря (`ORDER_CLOSE_JOBS_SOURCE` = `adminbot.calendar_jobs`) за «сегодня − 14 … вчера» без проведённого заказа плюс все с открытым напоминанием (`order_close_reminders`); признаки `conducted` (заказ по `calendar_event_id` или по номеру записи, не удалённая уборка клининга — с дня накануне записи) и `gone` (запись пропала из календаря) |
| 3186 | `_order_close_now` | Текущее время для кнопки «Напомнить завтра» (тесты подменяют часы) |
| 3191 | `_order_close_chats` | Чаты напоминаний сторожа проведения: `ORDERS_CONFIRM_CHAT_ID` и `STAFF_CHAT_ID`, нулевые пропускаются |
| 3200 | `_order_close_fields` | Поля текста напоминания из записи календаря; записи нет — только дата |
| 3212 | `_order_close_delete` | Удалить сообщения напоминания, ошибки Telegram — в журнал и дальше |
| 3224 | `_order_close_edit` | Переписать сообщения напоминания текстом без кнопки (`parse_mode=None`), ошибки — в журнал и дальше |
| 3246 | `_order_close_refresh` | Строка напоминания по свежему кандидату: завести; переоткрыть `closed`/`gone`; открытую — закрыть «✅ Заказ проведён», удалить при пропаже записи (`gone`), при переносе на сегодня и позже — удалить сообщения и ждать новой даты |
| 3344 | `_order_close_send_due` | Отправка одного наступившего напоминания под `FOR UPDATE`: удалить прежние сообщения, в каждый чат — новое с кнопкой, `next_send_at` +30 минут в окне даже при сбое |
| 3406 | `run_order_close_reminders` | Проход сторожа проведения заказов (раз в 5 минут, выключатель `ORDER_CLOSE_REMINDER_ENABLED`): обновить кандидатов, в окне 10–20 МСК разослать наступившие |
| 3465 | `order_close_snooze_cb` | Хендлер «Напомнить завтра» (`order_close_snooze:<id>`): любой в чате; «только если открыто» — тишина до 10:00 завтра, в обоих чатах «Отложено до завтра — <кто>»; закрыто — короткий ответ и кнопку убрать. Зарегистрирован раньше хендлеров по состоянию; из групп его пропускает `IgnoreNonPrivateMiddleware` |
| 3561 | `autocall_called_cb` | Хендлер «Я уже перезвонил» робота автозвонка (`autocall_called:<lead_id>`, сообщение шлёт админ-бот ключом рабочего бота): статус цепочки из `AUTOCALL_LEADS_SOURCE` (= `adminbot.autocall_leads`); живая (`queued`/`calling`/`error`) — строка в `autocall_manager_callbacks` (`ON CONFLICT DO NOTHING`), к сообщению «✅ Принято…», кнопку убрать; цепочки нет или финал — без записи, «Робот по этой заявке уже не звонит», кнопку убрать. Зарегистрирован раньше хендлеров по состоянию |
| 3660 | `amocrm_api_polling_loop` | Основной фоновый цикл опроса amoCRM API |
| 3719 | `_compact_text_for_matching` | Нормализация текста для сравнения/поиска |
| 3723 | `_resolve_channel_kind` | Определение канала связи (whatsapp/telegram и т.п.) |
| 3737 | `_extract_wahelp_message_id` | Извлечение id сообщения из payload WAHelp |
| 3760 | `_log_lead_send` | Лог отправки сообщения по лиду |
| 3784 | `_update_lead_log_status` | Обновление статуса записи лога по лиду |
| 3823 | `_log_lead_response` | Лог ответа клиента по лиду |
| 3843 | `_lead_promo_awaiting_answer` | Было ли лиду промо из `LEADS_PROMO_CAMPAIGNS` без ответа interest/stop после самой поздней рассылки (ТЗ 2026-09-23 «автозвонок по промо», задача 1) |
| 3879 | `_record_promo_callback` | Строка заявки на звонок в `promo_callbacks` по засчитанному отклику; сбой — в журнал, не роняет автоответ (то же ТЗ, задача 3); `kind='burn_warning'` с суммой и датой — «1» на предупреждение о сгорании (задача 3 ТЗ 2026-12-11-бонусы-предупреждение) |
| 3928 | `_send_lead_auto_reply` | Отправка автоответа по лиду |
| 3968 | `_get_leads_campaign_text` | Получение текста рассылки по лидам (кампания/вариант) |
| 3974 | `_random_leads_interval` | Случайный интервал между отправками рассылки лидам |
| 3978 | `_sleep_between_leads` | Пауза между отправками в рассылке лидам |
| 3984 | `_select_leads_for_campaign` | Выборка лидов для рассылочной кампании |
| 4003 | `_send_leads_campaign_batch` | Рассылка очередной пачки сообщений лидам |
| 4189 | `ensure_order_masters_schema` | Создание/проверка таблицы мастеров заказа |
| 4210 | `ensure_orders_wire_schema` | Создание/проверка полей привязки перевода к заказу |
| 4225 | `ensure_orders_address_schema` | Создание/проверка поля адреса заказа |
| 4234 | `ensure_pending_order_reports_schema` | Создание/проверка таблицы очереди отложенного отчёта и сообщения о деньгах |
| 4269 | `ensure_cashbook_wire_schema` | Создание/проверка полей перевода в кассовой книге |
| 4298 | `ensure_order_payments_schema` | Создание/проверка таблицы способов оплаты заказа |
| 4328 | `ensure_orders_rating_schema` | Создание/проверка поля оценки заказа |
| 4340 | `_add_months` | Прибавление месяцев к дате |
| 4350 | `_format_bonus_amount` | Форматирование суммы бонусов для текста |
| 4358 | `_ensure_min_bonus_for_promo` | Проверка минимального бонуса для промо-условия |
| 4391 | `_schedule_promo_notification` | Планирование промо-уведомления клиенту |
| 4414 | `_split_amount` | Разбиение суммы на равные части |
| 4432 | `_format_staff_name` | Форматирование имени сотрудника для текста |
| 4440 | `_schedule_birthday_congrats` | Планирование поздравления с днём рождения |
| 4476 | `_enqueue_wire_payment_received` | Постановка в очередь уведомления о получении перевода |
| 4490 | `_process_promo_stage` | Обработка очередного этапа промо-рассылки |
| 4541 | `_confirmation_notify_owner` | Уведомление владельца о подтверждении заказа |
| 4551 | `_confirmation_owner_phone` | Получение телефона владельца для звонка подтверждения |
| 4561 | `_confirmation_link` | Формирование ссылки подтверждения заказа |
| 4568 | `_confirmation_order_at_msk` | Время заказа в московской зоне для подтверждения |
| 4575 | `_confirmation_pending_for` | Поиск ожидающего подтверждения по цифрам телефона; номеров может быть несколько (один собеседник у двух клиентов) — тогда последний заданный вопрос (`asked_sent_at`), номер один — последнее заведённое ожидание (Р-42) |
| 4615 | `_confirmation_accept` | Принятие подтверждения заказа |
| 4697 | `_confirmation_call_owner` | Звонок/уведомление владельцу по подтверждению |
| 4735 | `_inbound_channel_number` | Номер канала Wahelp во входящем: `channel_id`, иначе `user.channel_id`; только цифры (до 12), иначе None (Р-36) |
| 4751 | `_inbound_channel_kind` | Вид канала входящего: по номеру канала через `CHANNEL_NUMBER_TO_KIND` (Р-36; номер WhatsApp — клиентский, не «лиды»), иначе по uuid/имени из `data.channel` через `_resolve_channel_kind`; не узнали — пустая строка |
| 4766 | `_inbound_shape` | Строка журнала «устройство входящего» WAHelp: вид канала по `_inbound_channel_kind` и номер канала (Р-36; не узнали — «неизвестный, номер …, uuid …последние 4»), имена ключей `data` и `data["channel"]`, у `user`/`contact` — ключ=вид значения («есть номер (N цифр)», «число из N цифр», «текст», «пусто»…); ни цифр номера, ни текста, ни имён (задача 2 ТЗ 2026-12-16-второй-max, Р-32) |
| 4830 | `_inbound_phone_digits` | Номер собеседника во входящем WAHelp цифрами, как `clients.phone_digits` (`user.phone`/`uid2`/`uid`, затем `contact.phone`, `normalize_phone_for_db`); нет — None. `use_uid=False` — без `uid2`/`uid` (правило основного канала, Р-36). Вынесен из `handle_wahelp_inbound` (задача 3 ТЗ 2026-12-16-второй-max, Р-32); номер-число разбирается как строка цифр, логическое значение и прочие не-строки — «номера нет» (None) |
| 4861 | `_sender_code` | Код собеседника во входящем WAHelp (`data.user.id`): целое больше нуля (число или строка из цифр), иначе None; вынесен из `_note_client_channel` (Р-42) |
| 4873 | `_note_client_channel` | Правило «основной — где клиент написал» (Р-32, задача 3): канал — `_inbound_channel_kind` (по номеру канала, Р-36); на каждое входящее из клиентского канала — строка журнала «WAHelp сверка кода» (клиент по телефону найден ли, код собеседника совпал / другой / запомненного нет — без номеров; и при выключенном правиле, Р-36); при `MAIN_CHANNEL_RULE_ENABLED` и включённом канале находит клиента по номеру (без `uid`), иначе по коду собеседника (`_sender_code`) в строке канала `client_channels` — всех, у кого этот код записан (Р-42), — и для каждого зовёт `wahelp_dispatcher.mark_client_main_channel`; ошибки ловит, в журнал — только вид ошибки |
| 4948 | `_make_last_channel_client` | Клиент вопросов роботу crm-agent (`last_channel.LastChannelClient`), один на процесс; адрес или ключ пусты — `None` и, если выключатель включён, одно предупреждение в журнал (Р-42) |
| 4967 | `_refresh_client_channel` | Перед письмом из очереди: спрашивает робота, где клиент писал последним, и применяет ответ (`last_channel.apply_last_channels`); `True` — пометки «нет ни одного мессенджера» нет; выключено, лид, робот не ответил или ошибка — ответ по пометке из письма (Р-41, Р-42) |
| 4992 | `_clients_by_sender` | Клиенты (`id`, `phone_digits`) с кодом собеседника из входящего в строке этого мессенджера `client_channels`; без номера в базе не возвращаются; канал не клиентский, кода нет или ошибка (в журнал — только её вид) — пусто (Р-42) |
| 5033 | `_reply_client_digits` | Чей ответ из мессенджера без номера: один клиент — его номер, несколько — кому ушло последнее письмо (`notification_messages.sent_at`), которое просит такой ответ (`reply`): `rating` — `_RATING_REQUEST_EVENTS`, `stop` — `bonus_burn_warning`, `promo_reengage_*`, `birthday_congrats_*`, `interest` (чистая «1») — любое из них; таких писем нет или ошибка — None (Р-42) |
| 5076 | `handle_wahelp_inbound` | Обработка входящего сообщения WAHelp: только метки клиента (`WAHELP_CLIENT_DESTINATIONS`), сразу после фильтра — строка журнала `_inbound_shape` и правило основного канала `_note_client_channel`, номер — `_inbound_phone_digits`; при `last_channel.lookup_enabled()` без номера — клиенты по коду собеседника (`_clients_by_sender`; оценка, «стоп», «1» — `_reply_client_digits`), не нашли — номер и из `uid`, как раньше (Р-42); дальше подтверждение заказа, «1»/«стоп» на предупреждение о сгорании (если оно последнее письмо с вопросом), оценка, отписка, промо |
| 5437 | `_select_pending_rating_order` | Выбор работы клиента, ожидающей оценки: заказ химчистки или уборка с отметкой «попросили» (самая свежая просьба), возвращает `kind`, `id` и `asked_at` (задача 2 ТЗ 2026-09-30-cleaning-ratings) |
| 5482 | `_burn_warning_owner` | Предупреждение о сгорании, к которому относится «1»/«стоп»: самое позднее ушедшее предупреждение клиента (письмо `sent`, по `sent_at`), если оно ушло позже самой поздней ушедшей просьбы об оценке по всем работам клиента, ждущим оценки (только для «1» — `compare_rating`; ни одна не ушла — не сравниваем), и позже самого позднего ушедшего письма промо `promo_reengage_*` (ни одно не ушло — не сравниваем); иначе `None` (задача 3 ТЗ 2026-12-11-бонусы-предупреждение; Р-18 п. 1 и 4) |
| 5562 | `_process_rating_response` | Обработка ответа клиента с оценкой: пишет в таблицу своего вида (`orders`/`cleaning_orders`), в `payload` — `kind` |
| 5613 | `_notify_rating_admins` | Уведомление админов об оценке: «по заказу #id» или «по уборке №id» |
| 5644 | `_enqueue_bonus_change` | Постановка в очередь уведомления об изменении бонусов |
| 5678 | `_enqueue_order_completed_notification` | Постановка в очередь уведомления о завершении заказа |
| 5733 | `_load_notification_rules` | Загрузка правил уведомлений из конфига |
| 5743 | `ensure_staff_role_schema` | Создание/проверка таблицы ролей сотрудников |
| 5759 | `get_user_role` | Получение роли пользователя по id |
| 5766 | `has_permission` | Проверка права доступа пользователя |
| 5865 | `init_permissions` | Инициализация справочника прав доступа (вставка канона PERMISSIONS_CANON) |
| 5888 | `only_digits` | Извлечение только цифр из строки |
| 5891 | `normalize_phone_for_db` | Нормализация телефона для хранения в БД |
| 5939 | `_escape_html` | Экранирование HTML-спецсимволов |
| 5943 | `_bold_html` | Обёртка текста в HTML bold |
| 5947 | `_format_money_signed` | Форматирование суммы со знаком |
| 5953 | `mask_phone_last4` | Маскирование телефона (видны последние 4 цифры) |
| 5965 | `mask_phones_in_text` | Маскирование всех телефонов внутри текста (журнал, текст ошибки) |
| 5969 | `extract_street` | Извлечение улицы из адреса |
| 5989 | `is_bad_name` | Проверка «плохого»/подозрительного имени клиента |
| 6002 | `qround_ruble` | Округление суммы до рубля |
| 6007 | `parse_birthday_str` | Разбор строки даты рождения |
| 6035 | `_find_client_by_phone` | Поиск клиента по телефону |
| 6063 | `_fmt_client_row` | Форматирование строки клиента для вывода |
| 6078 | `payment_method_kb` | Клавиатура выбора способа оплаты |
| 6089 | `admin_payment_method_kb` | Клавиатура выбора способа оплаты (админ) |
| 6099 | `reports_root_kb` | Клавиатура корневого меню отчётов |
| 6110 | `reports_period_kb` | Клавиатура выбора периода отчёта |
| 6118 | `period_input_kb` | Клавиатура ввода произвольного периода |
| 6125 | `_parse_user_date` | Разбор даты, введённой пользователем |
| 6156 | `_parse_range_tokens` | Разбор диапазона дат из введённых токенов |
| 6171 | `_format_period_label` | Форматирование подписи периода отчёта |
| 6181 | `_dates_to_utc_bounds` | Преобразование дат периода в границы UTC |
| 6187 | `_resolve_period_dates` | Определение дат периода по ключевому слову (сегодня/месяц и т.п.) |
| 6206 | `_build_report_text` | Сборка текста отчёта по типу и периоду |
| 6222 | `_build_interval_report_text` | Сборка текста отчёта за произвольный интервал |
| 6252 | `build_report_masters_kb` | Клавиатура выбора мастера для отчёта |
| 6282 | `admin_root_kb` | Клавиатура главного меню админа: `[Операции, Отчёты]`, `[Клиенты, Клининг]` |
| 6290 | `admin_operations_kb` | Клавиатура подменю «Операции»: `[Приход, Расход, Изъятие]`, `[Привязать, Рассчитать ЗП]`, `[Назад]` |
| 6300 | `admin_cleaning_kb` | Клавиатура подменю «Клининг»: `[Провести уборку]`, `[Приход, Расход, Баланс]`, `[Перемещение, Выплата прибыли]`, `[Назад]` |
| 6311 | `admin_menu_idle` | Фильтр кнопок меню админа: пропускает в состоянии `AdminMenuFSM` или без состояния у админа (право `view_orders_reports`) |
| 6326 | `admin_menu_return` | Админ закончил клининговую операцию: состояние `AdminMenuFSM.root` и главное меню; роутер клининга получает её через `dp["admin_menu_return"]` |
| 6339 | `build_salary_master_kb` | Клавиатура выбора мастера для расчёта зарплаты |
| 6371 | `build_salary_summary_text` | Сборка текста сводки по зарплате мастера |
| 6466 | `admin_clients_kb` | Клавиатура раздела «Клиенты» в админке |
| 6474 | `admin_cancel_kb` | Клавиатура отмены в админке |
| 6481 | `client_edit_fields_kb` | Клавиатура выбора поля клиента для редактирования |
| 6491 | `client_view_kb` | Клавиатура просмотра карточки клиента |
| 6499 | `client_find_phone_kb` | Клавиатура поиска клиента по телефону |
| 6504 | `tx_last_kb` | Клавиатура последних транзакций |
| 6512 | `_send_tx_last` | Отправка списка последних транзакций |
| 6561 | `get_master_cash_on_orders` | Сумма наличных мастера по заказам |
| 6579 | `_ensure_bonus_posted_column` | Проверка/добавление колонки признака начисления бонуса |
| 6599 | `bonus_baseline_init` | Инициализация базового значения бонусов |
| 6635 | `post_order_bonus_delta` | Начисление изменения бонусов по заказу |
| 6678 | `format_money` | Форматирование денежной суммы |
| 6694 | `_format_payment_label` | Подпись способа оплаты |
| 6700 | `_format_payment_parts` | Форматирование частей разбитого платежа |
| 6719 | `_format_payment_summary` | Сводка по способам оплаты для текста |
| 6747 | `_format_dividend_comment` | Форматирование комментария к дивиденду |
| 6754 | `_withdrawal_filter_sql` | SQL-условие фильтра выводов средств |
| 6763 | `_non_profit_expense_filter` | SQL-условие фильтра непрофильных расходов |
| 6772 | `_cashbook_active_filter` | SQL-условие активных записей кассовой книги |
| 6781 | `_cashbook_daily_aggregates_sql` | SQL для суточных агрегатов кассовой книги |
| 6795 | `get_cash_balance_excluding_withdrawals` | Остаток кассы без учёта выводов |
| 6815 | `build_masters_kb` | Клавиатура списка мастеров |
| 6852 | `_amo_normalize_phone` | Нормализация телефона из amoCRM (обмен с amoCRM, `incoming_from_amo`) |
| 6870 | `_last_birthday_date` | Последняя дата дня рождения относительно сегодня |
| 6888 | `_exchange_find_existing` | Поиск существующей записи «Обмен» в БД |
| 6917 | `_exchange_apply` | Применение решения по сделке «Обмен» в БД |
| 6960 | `_accrue_birthday_bonuses` | Начисление бонусов ко дню рождения; журнал клиента не читается — подарка нет, клиент в ошибках и журнале работы |
| 7048 | `_expire_old_bonuses` | Сгорание просроченных бонусов: обход номеров клиентов с журналом, `settle_client` каждому (журнал читается под блокировкой клиента, без утреннего снимка) |
| 7083 | `_should_run_daily_job` | Проверка, нужно ли запускать суточный джоб |
| 7092 | `_mark_daily_job_run` | Отметка о выполнении суточного джоба |
| 7120 | `build_exchange_daily_summary_text` | Сводка за сутки по модулю «Обмен» |
| 7179 | `build_client_messaging_daily_summary_text` | Сводка за сутки по переписке с клиентами |
| 7225 | `send_daily_reports` | Отправка суточных отчётов админам |
| 7264 | `_mark_hung_channel` | Канал с письмом без «доставлено» 10 минут: `unavailable` со сбросом `priority_set_at` и временем закрытия `closed_at` (Р-42); при правиле основного (`wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED`, Р-32) строка `priority` при первом зависании остаётся основной (только ошибка `sent_timeout`), второе подряд — прошлое `sent_timeout` позже `last_success_at` и `priority_set_at` — снимает её, как раньше (Р-35 п. 2); решение «трогать ли строку» — условием в самих командах `UPDATE`, без отдельного чтения |
| 7319 | `retry_pending_sent_messages` | Повторная отправка зависших сообщений: каналы WA → TG → новый MAX (`wahelp_dispatcher.MAX2_CHANNEL_ENABLED`) → старый MAX; ключ строки канала — `wahelp_dispatcher.CHANNEL_TO_KEY`; зависший канал — `_mark_hung_channel`, повтор только в свободные (`empty`) |
| 7510 | `wire_pending_reminder_job` | Напоминание о непривязанных переводах |
| 7570 | `run_birthday_jobs` | Джоб обработки дней рождения (бонусы + поздравления) |
| 7760 | `_bonus_correction_payload` | Переменные письма «Корректировка бонусов»: сумма возврата, остаток, строка ближайшего сгорания (не больше остатка) или пусто |
| 7778 | `_send_bonus_correction_letters` | Раз в день: возвраты исправления с `meta.notify='pending'` — 10 ближайших к сгоранию по расчёту журнала; в транзакции клиента сначала `settle_client` на `now_utc`, потом карточка: 0 — `skipped`, иначе письмо `bonus_correction` (остаток — карточка) в очередь и `sent` одной транзакцией; постановка упала — `pending`, остальные дальше; журнал клиента не читается — клиент пропущен, `pending`, строка в журнал работы |
| 7875 | `run_bonus_correction_letters` | Джоб писем «Корректировка бонусов» (11:00 МСК, `bonus_correction_letters`) |
| 7886 | `_send_bonus_burn_warnings` | Раз в день: письма «🔥 Бонусы сгорают» за 5 дней до сгорания (Р-15); окно дат — `warning_window` от последнего запуска (догон после простоя), выключено — только отметка запуска; кандидаты без отказа от рассылок с порцией в окне; по клиенту транзакция: `settle_client`, `due_burns`, карточка 0 — без письма, иначе строка `bonus_burn_warnings` (одна на дату) и письмо `bonus_burn_warning` вместе; журнал не читается — клиент пропущен |
| 8006 | `run_bonus_burn_warnings` | Джоб предупреждений о сгорании бонусов (15:00 МСК, `bonus_burn_warnings`, выключатель `BONUS_BURN_WARNINGS_ENABLED`) |
| 8021 | `run_promo_reminders` | Джоб промо-напоминаний |
| 8035 | `check_rewash_master_counter` | Проверка счётчика перемывов мастера, уведомление при 5 в месяц |
| 8101 | `_backfill_address_for_table` | Один проход дозаполнения адреса для пары заказы+связки (химчистка или уборки) |
| 8143 | `run_address_backfill` | Фоновый цикл: дозаполняет адрес заказа и клиента из связки админ-бота с CRM |
| 8178 | `run_leadcall_apply` | Проход по итогам автообзвона лидов (раз в минуту, выключатель `LEADCALL_APPLY_ENABLED`; источник `LEADCALL_CALLS_SOURCE` = `adminbot.leadcall_calls`, через порцию `LEADCALL_DAYS_SOURCE` — кампания `LEADCALL_CAMPAIGNS_SOURCE` = `adminbot.leadcall_campaigns`): «1» — карточка, бонусы и срок кампании, её название — метка в журнале бонусов, «2» — «стоп» лиду (`loyalty/leadcall.py`), отметка в `leadcall_applied` |
| 8231 | `_order_report_payload_from_db` | Разбор payload очереди отчётов из БД (jsonb/строка) в словарь |
| 8244 | `_dispatch_order_report` | Отправка отчёта в чат и сообщения о деньгах по одному заказу из очереди |
| 8270 | `_dispatch_cleaning_order_report` | Отправка сообщения о проведённой уборке в кассу клининга (kind='cleaning' очереди) с адресом, прочитанным заново перед отправкой; строка «Деньги Оли», если в payload есть `olya_balance` |
| 8299 | `_alert_deal_created_without_address` | Сигнал в LOGS_CHAT_ID: сделка создана с нуля и без адреса (возможно, неверный телефон) |
| 8325 | `_alert_admin_bot_silent` | Сигнал в LOGS_CHAT_ID: связка с CRM не появилась за 30 минут (авария) |
| 8344 | `run_pending_order_reports` | Фоновый цикл: досылает отчёт и сообщение о деньгах по связке с CRM, шлёт сигналы задачи 6 |
| 8413 | `schedule_daily_job` | Планировщик ежедневного запуска джоба в заданное время (МСК) |
| 8441 | `schedule_periodic_job` | Планировщик периодического запуска джоба |
| 8451 | `_format_health_dt` | Форматирование времени для отчёта о здоровье сервиса |
| 8459 | `_send_client_bot_health_alert` | Отправка алерта о состоянии клиентского бота |
| 8470 | `check_client_bot_health` | Проверка heartbeat клиентского бота |
| 8581 | `write_own_heartbeat` | Пульс рабочего бота в service_heartbeats (оповещения, задача 6) |
| 8614 | `clear_dead_channels_weekly` | Еженедельная очистка неактивных каналов связи; `closed_at` не трогает (Р-42) |
| 8641 | `withdraw_nav_kb` | Клавиатура навигации вывода средств |
| 8649 | `withdraw_confirm_kb` | Клавиатура подтверждения вывода средств |
| 8657 | `confirm_inline_kb` | Универсальная инлайн-клавиатура подтверждения |
| 8665 | `expense_category_suggestion_kb` | Клавиатура подсказки категории расхода |
| 8674 | `expense_category_pick_kb` | Клавиатура выбора категории расхода |
| 8683 | `_is_withdraw_entry` | Проверка, является ли запись выводом средств |
| 8696 | `_tx_type_label` | Подпись типа транзакции |
| 8705 | `reports_root` | Хендлер открытия корневого меню отчётов |
| 8715 | `reports_shortcut_cash` | Хендлер быстрого отчёта по кассе |
| 8729 | `reports_shortcut_profit` | Хендлер быстрого отчёта по прибыли |
| 8743 | `reports_shortcut_payment_types` | Хендлер быстрого отчёта по способам оплаты |
| 8755 | `reports_run_period_day` | Хендлер отчёта за день |
| 8762 | `reports_run_period_month` | Хендлер отчёта за месяц |
| 8769 | `reports_run_period_year` | Хендлер отчёта за год |
| 8776 | `reports_period_cancel` | Хендлер отмены выбора периода отчёта |
| 8783 | `reports_period_back` | Хендлер возврата на шаг назад в выборе периода |
| 8802 | `reports_period_start_input` | Хендлер ввода начала произвольного периода |
| 8812 | `reports_period_end_cancel` | Хендлер отмены на шаге ввода конца периода |
| 8819 | `reports_period_end_back` | Хендлер возврата на шаге ввода конца периода |
| 8825 | `reports_period_end_input` | Хендлер ввода конца произвольного периода |
| 8856 | `_record_income` | Запись дохода в кассовую книгу |
| 8898 | `_record_expense` | Запись расхода в кассовую книгу |
| 8927 | `_notify_order_income` | Уведомление о доходе по заказу |
| 8946 | `_record_order_income` | Запись дохода по заказу в кассу |
| 8987 | `_build_order_report_lines` | Сборка текста отчёта о заказе (адрес подставляется в момент отправки) |
| 9035 | `_enqueue_order_report` | Постановка заказа в очередь pending_order_reports (отчёт и сообщение о деньгах) |
| 9088 | `_record_withdrawal` | Запись вывода средств в кассу |
| 9117 | `_get_jenya_card_balance` | Остаток на карте «Женя» |
| 9132 | `_record_jenya_card_entry` | Запись операции по карте «Женя» |
| 9197 | `_remove_jenya_card_entry` | Удаление операции по карте «Женя» |
| 9234 | `norm_pay_method_py` | Приведение способа оплаты к канону (PAYMENT_METHODS/подарочный сертификат) |
| 9259 | `set_commands` | Регистрация списка команд бота в Telegram |
| 9320 | `list_masters` | Хендлер списка мастеров |
| 9347 | `masters_all` | Хендлер полного списка мастеров |
| 9375 | `add_master` | Хендлер начала добавления мастера |
| 9395 | `add_master_tg` | Хендлер ввода Telegram-данных нового мастера |
| 9413 | `add_master_phone` | Хендлер ввода телефона нового мастера |
| 9428 | `add_master_name` | Хендлер ввода имени нового мастера |
| 9468 | `add_master_cancel` | Хендлер отмены добавления мастера |
| 9475 | `remove_master` | Хендлер запроса на удаление мастера |
| 9491 | `admin_menu_start` | Хендлер входа в админ-меню |
| 9500 | `admin_withdraw_entry` | Хендлер входа в раздел вывода средств |
| 9526 | `admin_clients_root` | Хендлер входа в раздел «Клиенты» |
| 9535 | `client_find_start` | Хендлер начала поиска клиента |
| 9541 | `client_edit_start` | Хендлер начала редактирования клиента |
| 9547 | `admin_clients_back` | Хендлер «назад» в разделе «Клиенты» |
| 9553 | `admin_clients_cancel` | Хендлер отмены в разделе «Клиенты» |
| 9558 | `get_master_wallet` | Остатки кошелька мастера (нал/безнал) |
| 9580 | `parse_amount_ru` | Разбор денежной суммы, введённой в русском формате |
| 9616 | `withdraw_amount_cancel` | Хендлер отмены на шаге ввода суммы вывода |
| 9624 | `withdraw_amount_back` | Хендлер «назад» на шаге ввода суммы вывода |
| 9644 | `withdraw_amount_got` | Хендлер получения суммы вывода |
| 9714 | `withdraw_master_cancel` | Хендлер отмены на шаге выбора мастера для вывода |
| 9722 | `withdraw_master_pick` | Хендлер выбора мастера для вывода средств |
| 9793 | `withdraw_confirm_handler` | Хендлер подтверждения вывода средств |
| 9888 | `admin_clients_states_back` | Хендлер «назад» в состояниях раздела «Клиенты» |
| 9939 | `admin_clients_states_cancel` | Хендлер отмены в состояниях раздела «Клиенты» |
| 9946 | `client_find_got_phone` | Хендлер получения телефона при поиске клиента |
| 9957 | `client_view_edit` | Хендлер перехода к редактированию из просмотра клиента |
| 9972 | `client_edit_got_phone` | Хендлер получения телефона клиента для редактирования |
| 9985 | `client_edit_pick_field` | Хендлер выбора поля клиента для редактирования |
| 9999 | `client_edit_apply` | Хендлер применения изменений карточки клиента |
| 10066 | `admin_panel_alias` | Хендлер алиаса входа в админ-панель |
| 10071 | `help_cmd` | Хендлер команды /help |
| 10119 | `order_open_master_flow` | Хендлер открытия сценария заказа для мастера |
| 10128 | `whoami` | Хендлер команды «кто я» (роль/права) |
| 10165 | `client_info` | Хендлер вывода информации о клиенте |
| 10179 | `client_set_name` | Хендлер установки имени клиента |
| 10196 | `client_set_birthday` | Хендлер установки даты рождения клиента |
| 10237 | `_manual_bonus_or_refuse` | Ручная правка бонусов админом через `apply_manual_bonus`; журнал клиента не читается — отказ админу (Р-13) |
| 10257 | `client_set_bonus` | Хендлер установки бонусов клиента |
| 10280 | `client_add_bonus` | Хендлер добавления бонусов клиенту |
| 10303 | `client_set_phone` | Хендлер установки телефона клиента |
| 10334 | `payroll_report` | Хендлер отчёта по зарплате |
| 10368 | `build_master_orders_report_text` | Сборка текста отчёта по заказам мастера |
| 10472 | `build_cash_report_text_for_period` | Сборка текста отчёта по кассе за период |
| 10574 | `build_profit_report_text_for_period` | Сборка текста отчёта по прибыли за период |
| 10602 | `build_payment_methods_report_text` | Сборка текста отчёта по способам оплаты |
| 10634 | `_today_period_bounds` | Границы периода «сегодня» |
| 10644 | `build_daily_cash_summary_text` | Сводка по кассе за сегодня |
| 10649 | `build_profit_summary_text` | Сводка по прибыли за сегодня |
| 10654 | `build_daily_orders_admin_summary_text` | Сводка по заказам за сегодня для админов |
| 10714 | `cash_report` | Хендлер отчёта по кассе |
| 10733 | `cash_balance_report` | Хендлер отчёта остатка кассы |
| 10741 | `profit_report` | Хендлер отчёта по прибыли |
| 10760 | `payments_report` | Хендлер отчёта по способам оплаты |
| 10779 | `daily_cash_report` | Хендлер суточного отчёта по кассе |
| 10787 | `daily_profit_report` | Хендлер суточного отчёта по прибыли |
| 10795 | `daily_orders_report` | Хендлер суточного отчёта по заказам |
| 10803 | `orders_report` | Хендлер отчёта по заказам |
| 10966 | `reports_start` | Хендлер входа в раздел отчётов |
| 10973 | `rep_master_orders_entry` | Хендлер входа в отчёт «заказы мастера» |
| 10988 | `rep_master_salary_entry` | Хендлер входа в отчёт «зарплата мастера» |
| 11003 | `reports_pick_period` | Хендлер выбора периода отчёта |
| 11014 | `reports_payment_methods` | Хендлер отчёта по способам оплаты из меню отчётов |
| 11023 | `rep_period_back` | Хендлер «назад» на шаге выбора периода отчёта |
| 11042 | `reports_exit_to_admin` | Хендлер выхода из отчётов в админ-меню |
| 11049 | `reports_pick_master_cancel_or_back` | Хендлер отмены/назад при выборе мастера для отчёта |
| 11056 | `rep_master_back` | Хендлер «назад» при выборе мастера отчёта |
| 11062 | `reports_root_back` | Хендлер «назад» в корне отчётов |
| 11070 | `reports_cancel` | Хендлер отмены раздела отчётов |
| 11077 | `admin_salary_start` | Хендлер начала расчёта зарплаты мастера (админ) |
| 11086 | `admin_salary_pick_master` | Хендлер выбора мастера для расчёта зарплаты |
| 11124 | `admin_salary_pick_start` | Хендлер выбора начала периода зарплаты |
| 11146 | `admin_salary_pick_end` | Хендлер выбора конца периода зарплаты |
| 11188 | `adm_root_reports` | Хендлер быстрого перехода к отчётам из корня админки |
| 11196 | `adm_root_cash` | Хендлер быстрого перехода к кассе из корня админки |
| 11201 | `adm_root_profit` | Хендлер быстрого перехода к прибыли из корня админки |
| 11206 | `adm_root_tx_last` | Хендлер быстрого перехода к последним транзакциям |
| 11214 | `admin_root_back` | Хендлер «Назад» в главном меню и в подменю «Операции»/«Клининг» — главное меню админа |
| 11222 | `admin_root_exit` | Хендлер выхода из админки |
| 11230 | `adm_root_whoami` | Хендлер команды «кто я» из корня админки |
| 11235 | `income_wizard_start` | Хендлер начала мастера ввода дохода (кнопка «Приход» подменю «Операции») |
| 11245 | `income_cancel_any` | Хендлер отмены на любом шаге ввода дохода |
| 11252 | `income_back_to_method` | Хендлер возврата к выбору способа оплаты дохода |
| 11258 | `income_back_to_amount` | Хендлер возврата к вводу суммы дохода |
| 11271 | `income_wizard_pick_method` | Хендлер выбора способа оплаты дохода |
| 11289 | `income_wizard_amount` | Хендлер ввода суммы дохода |
| 11310 | `_fetch_pending_wire_entries` | Выборка записей кассы, ожидающих привязки перевода |
| 11333 | `_format_pending_wire_entry_line` | Форматирование строки записи для привязки перевода |
| 11340 | `_format_pending_wire_entry_label` | Короткая подпись записи для привязки перевода |
| 11346 | `_format_pending_order_label` | Подпись заказа для привязки перевода |
| 11352 | `_link_mode_kb` | Клавиатура выбора режима привязки перевода |
| 11361 | `_link_confirm_kb` | Клавиатура подтверждения привязки перевода |
| 11369 | `_link_list_kb` | Клавиатура списка для выбора при привязке перевода |
| 11397 | `_link_store_message` | Сохранение сообщения в состоянии сценария привязки |
| 11401 | `_link_edit` | Редактирование сообщения сценария привязки перевода |
| 11417 | `_link_cancel_flow` | Отмена сценария привязки перевода |
| 11428 | `_link_show_mode` | Показ экрана выбора режима привязки |
| 11433 | `_link_show_payments` | Показ списка платежей для привязки |
| 11442 | `_link_show_orders` | Показ списка заказов для привязки |
| 11451 | `_link_prompt_master` | Запрос выбора мастера в сценарии привязки |
| 11468 | `_link_build_summary` | Сборка сводки перед подтверждением привязки |
| 11489 | `_link_show_summary` | Показ сводки перед подтверждением привязки |
| 11496 | `_begin_wire_entry_selection` | Запуск выбора записи перевода для привязки |
| 11519 | `link_payment_cmd` | Хендлер команды привязки платежа |
| 11531 | `link_payment_menu` | Хендлер меню привязки платежа |
| 11543 | `link_pick_mode` | Хендлер выбора режима привязки (callback) |
| 11557 | `link_back_mode` | Хендлер «назад» к выбору режима привязки |
| 11564 | `link_back_payments` | Хендлер «назад» к списку платежей |
| 11571 | `link_back_orders` | Хендлер «назад» к списку заказов |
| 11578 | `link_refresh_payments` | Хендлер обновления списка платежей |
| 11589 | `link_refresh_orders` | Хендлер обновления списка заказов |
| 11600 | `link_cancel` | Хендлер отмены привязки перевода (callback) |
| 11607 | `link_pick_payment` | Хендлер выбора платежа для привязки |
| 11644 | `link_pick_order` | Хендлер выбора заказа для привязки |
| 11689 | `_link_prepare_masters` | Подготовка списка мастеров для привязки |
| 11706 | `link_master_amount_input` | Хендлер ввода суммы по мастеру при привязке |
| 11737 | `link_confirm` | Хендлер подтверждения привязки перевода |
| 11776 | `income_wizard_comment` | Хендлер ввода комментария к доходу |
| 11787 | `_send_income_confirm` | Отправка экрана подтверждения дохода |
| 11803 | `wire_link_pick_entry` | Хендлер выбора записи перевода для привязки к заказу |
| 11848 | `expense_wizard_start` | Хендлер начала мастера ввода расхода (кнопка «Расход» подменю «Операции») |
| 11861 | `expense_wizard_amount` | Хендлер ввода суммы расхода |
| 11887 | `investment_start` | Хендлер начала ввода инвестиции |
| 11900 | `investment_amount_input` | Хендлер ввода суммы инвестиции |
| 11916 | `investment_owner_input` | Хендлер ввода владельца инвестиции |
| 11936 | `investment_comment_input` | Хендлер ввода комментария к инвестиции |
| 11959 | `expense_wizard_comment` | Хендлер ввода комментария к расходу |
| 11977 | `expense_category_handler` | Хендлер выбора категории расхода |
| 12017 | `expense_wizard_owner` | Хендлер выбора владельца/ответственного за расход |
| 12051 | `rep_master_pick` | Хендлер выбора мастера в отчёте |
| 12088 | `tx_remove_start` | Хендлер начала удаления транзакции |
| 12103 | `tx_remove_pick_date` | Хендлер выбора даты для удаления транзакции |
| 12166 | `tx_remove_choose` | Хендлер выбора транзакции для удаления |
| 12222 | `tx_remove_confirm` | Хендлер подтверждения удаления транзакции |
| 12315 | `order_remove_start` | Хендлер начала удаления заказа |
| 12330 | `order_remove_pick_date` | Хендлер выбора даты для удаления заказа |
| 12405 | `order_remove_choose` | Хендлер выбора заказа для удаления |
| 12498 | `_record_deleted_order` | Пишет строку в `deleted_orders` внутри уже открытой транзакции (INSERT ... ON CONFLICT DO NOTHING) |
| 12530 | `order_remove_confirm` | Хендлер подтверждения удаления заказа |
| 12747 | `bonus_backfill` | Хендлер разового пересчёта/бэкфилла бонусов |
| 12848 | `income_confirm_handler` | Хендлер подтверждения записи дохода (callback) |
| 12917 | `expense_confirm_handler` | Хендлер подтверждения записи расхода (callback) |
| 12979 | `investment_confirm_handler` | Хендлер подтверждения записи инвестиции (callback) |
| 13044 | `income_wire_choice` | Хендлер выбора «привязать к переводу» при вводе дохода |
| 13086 | `wire_nudge_link_cb` | Хендлер напоминания привязать перевод (callback) |
| 13099 | `wire_nudge_later_cb` | Хендлер «напомнить позже» о привязке перевода |
| 13108 | `add_income` | Хендлер команды добавления дохода |
| 13158 | `add_expense` | Хендлер команды добавления расхода |
| 13222 | `tx_last_cmd` | Хендлер команды «последние транзакции» |
| 13235 | `tx_last_presets` | Хендлер быстрых пресетов последних транзакций |
| 13244 | `tx_delete` | Хендлер команды удаления транзакции |
| 13270 | `withdraw_start` | Хендлер команды начала вывода средств |
| 13275 | `dividend_start` | Хендлер начала выплаты дивидендов |
| 13289 | `dividend_amount_input` | Хендлер ввода суммы дивидендов |
| 13312 | `dividend_owner_input` | Хендлер ввода получателя дивидендов |
| 13332 | `dividend_comment_input` | Хендлер ввода комментария к дивидендам |
| 13355 | `dividend_confirm_handler` | Хендлер подтверждения выплаты дивидендов |
| 13430 | `jenya_card_status` | Хендлер запроса статуса карты «Женя» |
| 13461 | `my_salary` | Хендлер запроса своей зарплаты (мастер) |
| 13511 | `my_income` | Хендлер запроса своего дохода (мастер) |
| 13549 | `master_main_kb` | Главная клавиатура мастера |
| 13590 | `cancel_any` | Универсальный хендлер отмены текущего сценария |
| 13640 | `admin_operations_root` | Кнопка «Операции» (`admin_menu_idle`): подменю «Операции», состояние `AdminMenuFSM.operations` |
| 13648 | `admin_cleaning_root` | Кнопка «Клининг» (`admin_menu_idle`): подменю «Клининг», состояние `AdminMenuFSM.cleaning` |
| 13658 | `admin_cleaning_income` | «Приход» в подменю «Клининг» → `/cleaning_cash_add` (`start_cash_add`) |
| 13663 | `admin_cleaning_expense` | «Расход» в подменю «Клининг» → `/cleaning_expense` (`foreman_expense_start`) |
| 13668 | `admin_cleaning_balance` | Кнопка «Баланс» (`admin_menu_idle`): баланс клининга (`cleaning_balance_cmd`) с главным меню админа, состояние `root` |
| 13675 | `admin_cleaning_move` | Кнопка «Перемещение» (`admin_menu_idle`) → `/cleaning_move` (`start_cash_move`) |
| 13682 | `admin_cleaning_order` | Кнопка «Провести уборку» подменю «Клининг» (фильтр `admin_menu_idle`) → `start_cleaning_order`, путь админа с шагом «Оля / Дима» (ТЗ 2026-10-30-admin-cleaning-order) |
| 13687 | `admin_cleaning_dividend` | Кнопка «Выплата прибыли» (`admin_menu_idle`) → `/cleaning_dividend` (`start_cleaning_dividend`) |
| 13692 | `admin_pick_section` | «Приход»/«Расход» вне подменю (без состояния или в главном меню): «Выберите раздел:», главное меню, `root` |
| 13703 | `admin_root_fallback` | Хендлер прочего текста в меню админа (главное меню и подменю): «Выберите действие…» с клавиатурой текущего меню |
| 13714 | `is_admin` | Проверка, является ли пользователь админом |
| 13717 | `ensure_master` | Проверка права пользователя создавать заказы/клиентов (доступ мастера) |
| 13722 | `keyboard_for_user` | Подбор клавиатуры под роль пользователя |
| 13735 | `start_handler` | Хендлер команды /start |
| 13765 | `find_cmd` | Хендлер команды поиска (клиента/заказа) |
| 13792 | `OrderFSM` | Состояния FSM оформления заказа |
| 13817 | `MasterFSM` | Состояния FSM сценариев мастера |
| 13824 | `start_order` | Хендлер начала оформления заказа |
| 13834 | `_order_continue_after_phone` | Продолжение сценария после телефона (имя/правка имени/сумма) — общее для обычного пути и для пути после выбора записи календаря (задача 9 ТЗ «цепочка заказа», 2026-09-22) |
| 13864 | `_order_pick_calendar_job` | Запрос к `adminbot.calendar_jobs` по телефону и веткам 0/1/2+ записей; выключатель `ORDER_CALENDAR_PICK`, сбой запроса не роняет сценарий (задача 9 того же ТЗ) |
| 13935 | `got_calendar_job_pick` | Хендлер выбора записи календаря (кнопки «1»…«N»/«Не из списка») в состоянии `OrderFSM.pick_job` |
| 13953 | `got_phone` | Хендлер получения телефона клиента при заказе |
| 13983 | `fix_name` | Хендлер исправления имени клиента |
| 13994 | `parse_money` | Разбор денежной суммы из текста |
| 14004 | `got_name` | Хендлер получения имени клиента |
| 14010 | `got_amount` | Хендлер получения суммы заказа |
| 14027 | `got_upsell_flag` | Хендлер флага доп. продажи (апсейл) |
| 14036 | `got_upsell_amount` | Хендлер суммы доп. продажи |
| 14046 | `ask_bonus` | Хендлер запроса списания бонусов |
| 14080 | `got_bonus_spend` | Хендлер суммы списания бонусов |
| 14112 | `bonus_custom_amount` | Хендлер произвольной суммы списания бонусов |
| 14139 | `order_pick_method` | Хендлер выбора способа оплаты заказа |
| 14176 | `_prompt_payment_split` | Запрос разбивки оплаты по способам |
| 14202 | `_payment_parts_from_state` | Сборка частей оплаты из состояния FSM |
| 14216 | `_fetch_order_payment_parts` | Выборка частей оплаты по заказам из БД |
| 14237 | `order_payment_split_prompt` | Хендлер экрана разбивки оплаты заказа |
| 14274 | `order_payment_split_amount` | Хендлер ввода суммы части разбивки оплаты |
| 14304 | `order_payment_split_method` | Хендлер выбора способа для части разбивки оплаты |
| 14351 | `ensure_primary_master_info` | Определение основного мастера заказа |
| 14370 | `ask_extra_master` | Хендлер вопроса о доп. мастере |
| 14396 | `_prompt_pick_extra_master` | Запрос выбора доп. мастера |
| 14427 | `handle_add_more_masters` | Хендлер добавления ещё одного мастера к заказу |
| 14440 | `pick_extra_master` | Хендлер выбора доп. мастера |
| 14475 | `_format_pending_wire_comment` | Форматирование комментария ожидающей записи перевода |
| 14483 | `_mark_wire_entry_pending` | Пометка записи как ожидающей привязки перевода |
| 14498 | `_ensure_pending_wire_on_abort` | Сохранение записи в ожидании при прерывании сценария |
| 14506 | `_exit_wire_link_pending` | Выход из сценария привязки перевода с сохранением ожидания |
| 14518 | `_fetch_orders_waiting_wire` | Выборка заказов, ожидающих перевода |
| 14541 | `_format_wire_order_line` | Форматирование строки заказа, ожидающего перевода |
| 14556 | `_prompt_wire_order_selection` | Запрос выбора заказа для привязки перевода |
| 14577 | `_load_order_masters` | Загрузка списка мастеров заказа |
| 14606 | `wire_link_pick_order` | Хендлер выбора заказа для привязки перевода |
| 14672 | `wire_link_master_amount` | Хендлер ввода суммы перевода по мастеру |
| 14715 | `_prompt_next_wire_master` | Запрос суммы по следующему мастеру перевода |
| 14734 | `_finalize_wire_link_flow` | Завершение сценария привязки перевода к заказу |
| 14765 | `_apply_wire_link` | Применение привязки перевода к заказу в БД |
| 14837 | `_unlink_wire_entry` | Откат привязки перевода при удалении её транзакции: заказ снова ждёт оплату по счёту, сумма и зарплата — как до привязки |
| 14902 | `_ensure_address_before_confirm` | Проверка наличия адреса перед подтверждением заказа |
| 14907 | `proceed_order_finalize` | Переход к финализации заказа |
| 14923 | `got_bday` | Хендлер получения даты рождения клиента при заказе |
| 14933 | `show_confirm` | Хендлер показа экрана подтверждения заказа; строка «📍 из календаря» при выбранной записи (задача 9 того же ТЗ) |
| 15017 | `cancel_order` | Хендлер отмены оформления заказа |
| 15023 | `commit_order` | Фиксация заказа в БД — основная логика оформления; INSERT кладёт `calendar_event_id`/`deal_lead_id` (задача 9 того же ТЗ) |
| 15334 | `master_find_start` | Хендлер начала поиска мастера |
| 15345 | `master_find_phone` | Хендлер поиска мастера по телефону |
| 15374 | `master_salary_prompt` | Хендлер запроса периода для расчёта зарплаты мастера |
| 15384 | `master_salary_calc` | Хендлер расчёта зарплаты мастера |
| 15430 | `master_income` | Хендлер запроса дохода мастера |
| 15458 | `master_rewash_start` | Хендлер начала оформления перемыва |
| 15468 | `master_rewash_date` | Хендлер выбора даты исходного заказа для перемыва |
| 15561 | `master_rewash_order` | Хендлер выбора заказа для перемыва |
| 15664 | `cleaner_button_bridge` | Мост: пять кнопок клавиатуры клинера идут до cleaning-хендлеров в обход заглушки `unknown` |
| 15683 | `unknown` | Хендлер нераспознанных сообщений |
| 15707 | `main` | Точка входа: инициализация пула БД, прав, фоновых задач и запуск polling |

# Карта функций `bot.py` (tgbot-v1)

Дата: 2026-12-17
Файл: `bot.py`, строк: 15746
Объявлений верхнего уровня (`grep -c "^def \|^class \|^async def " bot.py`): 505.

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
| 464 | `_parse_telegram_api_ips` | Разбор списка IP Telegram API из настроек |
| 482 | `_build_telegram_session` | Сборка aiohttp-сессии для Telegram с нужными IP |
| 494 | `_make_telegram_bot` | Создание объекта бота по токену |
| 506 | `_google_access_token` | Получение токена доступа Google (для Sheets) |
| 518 | `_fetch_sheet_rows` | Чтение строк из Google Sheets |
| 534 | `_parse_sheet_texts` | Разбор строк таблицы в тексты рассылок |
| 555 | `get_promo_texts` | Получение текстов промо-рассылки |
| 567 | `get_birthday_texts` | Получение текстов поздравлений с днём рождения |
| 579 | `_log_missing_messenger` | Лог отсутствия мессенджера у контакта |
| 615 | `IgnoreNonPrivateMiddleware` | Middleware, игнорирующее не-приватные чаты |
| 643 | `_try_enqueue_notification` | Постановка уведомления в очередь отправки |
| 671 | `_format_expire_label` | Форматирование даты сгорания бонусов для текста |
| 683 | `_get_next_bonus_expire_date` | Получение ближайшей даты сгорания бонусов клиента; журнал не читается (`LedgerLoadError`) — «нет даты» и строка в журнал работы |
| 695 | `ensure_promo_schema` | Создание/проверка таблиц схемы промо-рассылок |
| 786 | `ensure_daily_job_schema` | Создание/проверка таблицы учёта суточных джобов |
| 797 | `ensure_service_heartbeat_schema` | Создание/проверка таблицы heartbeat сервисов |
| 888 | `ensure_jenya_card_schema` | Создание/проверка таблицы карты «Женя» |
| 934 | `ensure_client_channels_schema` | Создание/проверка таблицы каналов связи с клиентом |
| 1002 | `ensure_amocrm_api_schema` | Создание/проверка таблиц API-обмена с amoCRM |
| 1043 | `ensure_client_messaging_schema` | Создание/проверка таблиц переписки с клиентами |
| 1164 | `_amocrm_get_cursor` | Чтение курсора последней обработки потока amoCRM |
| 1183 | `_amocrm_set_cursor` | Сохранение курсора обработки потока amoCRM |
| 1197 | `_to_int` | Безопасное приведение значения к int |
| 1206 | `_amocrm_api_enabled` | Проверка, включена ли интеграция API amoCRM |
| 1210 | `_amocrm_default_cursor` | Значение курсора amoCRM по умолчанию |
| 1215 | `_amocrm_created_at` | Извлечение даты создания из payload amoCRM |
| 1221 | `_amocrm_payload_json` | Сериализация payload amoCRM в JSON-строку |
| 1225 | `_amocrm_payload_from_db` | Десериализация payload amoCRM из БД |
| 1238 | `_amocrm_mark_event_action` | Отметка выполненного действия по событию amoCRM |
| 1261 | `_amocrm_fetch_first_contact` | Получение первого контакта сделки amoCRM |
| 1278 | `_exchange_fetch_deal` | Получение сделки amoCRM для модуля «Обмен» |
| 1292 | `_exchange_handle_lead` | Обработка сделки в рамках сценария «Обмен» |
| 1327 | `_amocrm_poll_exchange_once` | Один цикл опроса сделок «Обмен» |
| 1440 | `run_exchange_cycle` | Запуск цикла обработки «Обмен» с обработкой ошибок |
| 1457 | `run_weekly_leads_exchange` | Еженедельный прогон обмена/рассылки по лидам |
| 1539 | `_confirmation_find_deal` | Поиск сделки amoCRM для подтверждения заказа |
| 1577 | `_confirmation_apply` | Применение результата подтверждения к заказу в БД |
| 1654 | `_confirmation_handle_lead` | Обработка сделки в сценарии подтверждения заказа |
| 1707 | `_amocrm_poll_confirmations_once` | Один цикл опроса сделок на подтверждение |
| 1801 | `_confirmation_poll_cancellations` | Опрос сделок на предмет отмены подтверждения |
| 1887 | `_confirmation_enqueue_cancel` | Постановка в очередь уведомления об отмене |
| 1949 | `run_client_messaging_cycle` | Цикл обработки очереди переписки с клиентами |
| 1972 | `_confirmation_moved_to` | Причина отмены старого вопроса «заказ перенесён на ДД.ММ.ГГГГ ЧЧ:ММ» (по Москве) (ТЗ 2026-10-13 перенос заказа, задача 1) |
| 1980 | `_confirmation_iso` | Дата в ISO-строку для журнала, `None` — как есть |
| 1984 | `_confirmation_reschedule` | Пересчёт вопроса после переноса заказа: блокировки как у работника (письмо, потом ожидание), под ними решает `decide_on_reschedule`; старое письмо в отправке не в руках зовущего — `busy`, ничего не трогает; `replan`/`reask` — отмена старого письма (кроме письма в руках работника), новое за сутки до новой даты, сброс ответа, `rescheduled_at` — только при `reask`; `update_time` — только `order_at`; `drop` (новая дата прошла) — снять ждущий вопрос, закрыть ожидание с `reschedule_dropped_at`, без ждущего письма — `none`; журнал `confirmation_reschedule` |
| 2161 | `_confirmation_check_moved` | Последняя проверка перед вопросом: дата в сделке другая (`replan`) или уже прошла (`drop`) → пересчёт и вердикт `cancel` «заказ перенесён на …»; репетиция — только лог; сбой пересчёта или `busy` — `retry` |
| 2215 | `_confirmation_before_send` | Проверка перед отправкой уведомления подтверждения (PreSendVerdict); письмо-вопрос без ожидания — `cancel` «вопрос больше не связан с заказом»; `may_ask_question` с признаком переноса, последней — дата сделки (`_confirmation_check_moved`) |
| 2327 | `_confirmation_after_send` | Действия после отправки уведомления подтверждения |
| 2350 | `run_unasked_question_watch` | Слежение за незаданными вопросами клиентов |
| 2423 | `run_confirmation_deferred_retry` | Повторная попытка отложенного подтверждения |
| 2480 | `run_confirmation_silence_watch` | Слежение за молчанием клиента после подтверждения |
| 2565 | `_confirmation_watch_deal` | Один заказ обхода переносов: читает сделку; нет / не воронка реализации / «ведёт владелец» — `skip`; сбой CRM — `crm_silent`; правило `decide_on_reschedule` (со статусом ожидания), репетиция — только лог; адрес из лида, если в сделке пусто (кроме `drop`); исход `none` пересчёта в лог не пишется; пересчёт `_confirmation_reschedule` (ТЗ 2026-10-13 перенос заказа, задача 2) |
| 2636 | `run_confirmation_reschedule_watch` | Обход переносов раз в 10 минут: живые ожидания со сделкой (`planned`/`confirmed`/`refused`/`owner_notified`) и закрытые пересчётом (`dropped` с `reschedule_dropped_at`), сохранённая дата не старше 7 дней (`RESCHEDULE_DEPTH`); первый проход после старта — на 30 дней назад (`RESCHEDULE_FIRST_PASS_DEPTH`), засчитывается только чистый (без исходов `RESCHEDULE_UNFINISHED` и без упора в лимит), лимит `RESCHEDULE_WATCH_LIMIT` = 200; один клиент amoCRM на проход |
| 2700 | `_amocrm_mark_unsorted_action` | Отметка действия и причины по записи в `amocrm_unsorted_seen` (ТЗ 2026-09-23 карточки «Неразобранного», задача 3) |
| 2714 | `_amocrm_poll_unsorted_once` | Один цикл опроса «Неразобранного»: заводит дело в `amocrm_unsorted_cards` (или отмечает пропуск, в том числе «сообщения выключены»), в Telegram не пишет; курсор `unsorted` — на каждом проходе |
| 2816 | `_unsorted_card_from_row` | Карточка «Неразобранного» (`UnsortedCard`) из строки `amocrm_unsorted_cards`, ссылка — `build_lead_link` |
| 2828 | `_unsorted_card_messages` | Сообщения карточки из колонки `messages` парами (чат, сообщение) |
| 2838 | `_unsorted_card_keyboard` | Кнопки карточки: «Перейти в сделку» (если есть сделка) и «Я перезвонил»/«Ответил» (`unsorted_done:<id>`) |
| 2851 | `_unsorted_card_deliver` | Единственная точка доставки карточки админам: отправка (удалить прежнюю, прислать заново) или закрытый вид; при переезде на шину меняется только она |
| 2919 | `_unsorted_card_send_due` | Отправка одного наступившего дела под блокировкой строки (`FOR UPDATE`) — гонка с нажатием кнопки |
| 2958 | `_unsorted_close_message_cards` | Сообщения выключены (`AMOCRM_UNSORTED_MESSAGES`): закрывает открытые дела по сообщениям (`done_by` пустой — бот), у админов закрытый вид «✅ Ответил» |
| 2990 | `run_unsorted_cards_dispatch` | Проход рассылки карточек «Неразобранного» (раз в минуту, выключатель `AMOCRM_UNSORTED_CARDS`): первая отправка и напоминания раз в час; сообщения выключены — сначала `_unsorted_close_message_cards` |
| 3033 | `unsorted_card_done_cb` | Хендлер «Я перезвонил»/«Ответил» (`unsorted_done:<id>`): только `ADMIN_TG_IDS`, закрывает дело «только если открыто», у обоих админов закрытый вид; уже закрыто — «Уже отмечено». Зарегистрирован раньше хендлеров по состоянию сценария |
| 3094 | `_order_close_candidates` | Сторож проведения заказов: записи календаря (`ORDER_CLOSE_JOBS_SOURCE` = `adminbot.calendar_jobs`) за «сегодня − 14 … вчера» без проведённого заказа плюс все с открытым напоминанием (`order_close_reminders`); признаки `conducted` (заказ по `calendar_event_id` или по номеру записи, не удалённая уборка клининга — с дня накануне записи) и `gone` (запись пропала из календаря) |
| 3173 | `_order_close_now` | Текущее время для кнопки «Напомнить завтра» (тесты подменяют часы) |
| 3178 | `_order_close_chats` | Чаты напоминаний сторожа проведения: `ORDERS_CONFIRM_CHAT_ID` и `STAFF_CHAT_ID`, нулевые пропускаются |
| 3187 | `_order_close_fields` | Поля текста напоминания из записи календаря; записи нет — только дата |
| 3199 | `_order_close_delete` | Удалить сообщения напоминания, ошибки Telegram — в журнал и дальше |
| 3211 | `_order_close_edit` | Переписать сообщения напоминания текстом без кнопки (`parse_mode=None`), ошибки — в журнал и дальше |
| 3233 | `_order_close_refresh` | Строка напоминания по свежему кандидату: завести; переоткрыть `closed`/`gone`; открытую — закрыть «✅ Заказ проведён», удалить при пропаже записи (`gone`), при переносе на сегодня и позже — удалить сообщения и ждать новой даты |
| 3331 | `_order_close_send_due` | Отправка одного наступившего напоминания под `FOR UPDATE`: удалить прежние сообщения, в каждый чат — новое с кнопкой, `next_send_at` +30 минут в окне даже при сбое |
| 3393 | `run_order_close_reminders` | Проход сторожа проведения заказов (раз в 5 минут, выключатель `ORDER_CLOSE_REMINDER_ENABLED`): обновить кандидатов, в окне 10–20 МСК разослать наступившие |
| 3452 | `order_close_snooze_cb` | Хендлер «Напомнить завтра» (`order_close_snooze:<id>`): любой в чате; «только если открыто» — тишина до 10:00 завтра, в обоих чатах «Отложено до завтра — <кто>»; закрыто — короткий ответ и кнопку убрать. Зарегистрирован раньше хендлеров по состоянию; из групп его пропускает `IgnoreNonPrivateMiddleware` |
| 3548 | `autocall_called_cb` | Хендлер «Я уже перезвонил» робота автозвонка (`autocall_called:<lead_id>`, сообщение шлёт админ-бот ключом рабочего бота): статус цепочки из `AUTOCALL_LEADS_SOURCE` (= `adminbot.autocall_leads`); живая (`queued`/`calling`/`error`) — строка в `autocall_manager_callbacks` (`ON CONFLICT DO NOTHING`), к сообщению «✅ Принято…», кнопку убрать; цепочки нет или финал — без записи, «Робот по этой заявке уже не звонит», кнопку убрать. Зарегистрирован раньше хендлеров по состоянию |
| 3647 | `amocrm_api_polling_loop` | Основной фоновый цикл опроса amoCRM API |
| 3706 | `_compact_text_for_matching` | Нормализация текста для сравнения/поиска |
| 3710 | `_resolve_channel_kind` | Определение канала связи (whatsapp/telegram и т.п.) |
| 3724 | `_extract_wahelp_message_id` | Извлечение id сообщения из payload WAHelp |
| 3747 | `_log_lead_send` | Лог отправки сообщения по лиду |
| 3771 | `_update_lead_log_status` | Обновление статуса записи лога по лиду |
| 3810 | `_log_lead_response` | Лог ответа клиента по лиду |
| 3830 | `_lead_promo_awaiting_answer` | Было ли лиду промо из `LEADS_PROMO_CAMPAIGNS` без ответа interest/stop после самой поздней рассылки (ТЗ 2026-09-23 «автозвонок по промо», задача 1) |
| 3866 | `_record_promo_callback` | Строка заявки на звонок в `promo_callbacks` по засчитанному отклику; сбой — в журнал, не роняет автоответ (то же ТЗ, задача 3); `kind='burn_warning'` с суммой и датой — «1» на предупреждение о сгорании (задача 3 ТЗ 2026-12-11-бонусы-предупреждение) |
| 3915 | `_send_lead_auto_reply` | Отправка автоответа по лиду |
| 3955 | `_get_leads_campaign_text` | Получение текста рассылки по лидам (кампания/вариант) |
| 3961 | `_random_leads_interval` | Случайный интервал между отправками рассылки лидам |
| 3965 | `_sleep_between_leads` | Пауза между отправками в рассылке лидам |
| 3971 | `_select_leads_for_campaign` | Выборка лидов для рассылочной кампании |
| 3990 | `_send_leads_campaign_batch` | Рассылка очередной пачки сообщений лидам |
| 4176 | `ensure_order_masters_schema` | Создание/проверка таблицы мастеров заказа |
| 4197 | `ensure_orders_wire_schema` | Создание/проверка полей привязки перевода к заказу |
| 4212 | `ensure_orders_address_schema` | Создание/проверка поля адреса заказа |
| 4221 | `ensure_pending_order_reports_schema` | Создание/проверка таблицы очереди отложенного отчёта и сообщения о деньгах |
| 4256 | `ensure_cashbook_wire_schema` | Создание/проверка полей перевода в кассовой книге |
| 4285 | `ensure_order_payments_schema` | Создание/проверка таблицы способов оплаты заказа |
| 4315 | `ensure_orders_rating_schema` | Создание/проверка поля оценки заказа |
| 4327 | `_add_months` | Прибавление месяцев к дате |
| 4337 | `_format_bonus_amount` | Форматирование суммы бонусов для текста |
| 4345 | `_ensure_min_bonus_for_promo` | Проверка минимального бонуса для промо-условия |
| 4378 | `_schedule_promo_notification` | Планирование промо-уведомления клиенту |
| 4401 | `_split_amount` | Разбиение суммы на равные части |
| 4419 | `_format_staff_name` | Форматирование имени сотрудника для текста |
| 4427 | `_schedule_birthday_congrats` | Планирование поздравления с днём рождения |
| 4463 | `_enqueue_wire_payment_received` | Постановка в очередь уведомления о получении перевода |
| 4477 | `_process_promo_stage` | Обработка очередного этапа промо-рассылки |
| 4528 | `_confirmation_notify_owner` | Уведомление владельца о подтверждении заказа |
| 4538 | `_confirmation_owner_phone` | Получение телефона владельца для звонка подтверждения |
| 4548 | `_confirmation_link` | Формирование ссылки подтверждения заказа |
| 4555 | `_confirmation_order_at_msk` | Время заказа в московской зоне для подтверждения |
| 4562 | `_confirmation_pending_for` | Поиск ожидающего подтверждения по цифрам телефона |
| 4596 | `_confirmation_accept` | Принятие подтверждения заказа |
| 4678 | `_confirmation_call_owner` | Звонок/уведомление владельцу по подтверждению |
| 4716 | `_inbound_channel_number` | Номер канала Wahelp во входящем: `channel_id`, иначе `user.channel_id`; только цифры (до 12), иначе None (Р-36) |
| 4732 | `_inbound_channel_kind` | Вид канала входящего: по номеру канала через `CHANNEL_NUMBER_TO_KIND` (Р-36; номер WhatsApp — клиентский, не «лиды»), иначе по uuid/имени из `data.channel` через `_resolve_channel_kind`; не узнали — пустая строка |
| 4747 | `_inbound_shape` | Строка журнала «устройство входящего» WAHelp: вид канала по `_inbound_channel_kind` и номер канала (Р-36; не узнали — «неизвестный, номер …, uuid …последние 4»), имена ключей `data` и `data["channel"]`, у `user`/`contact` — ключ=вид значения («есть номер (N цифр)», «число из N цифр», «текст», «пусто»…); ни цифр номера, ни текста, ни имён (задача 2 ТЗ 2026-12-16-второй-max, Р-32) |
| 4811 | `_inbound_phone_digits` | Номер собеседника во входящем WAHelp цифрами, как `clients.phone_digits` (`user.phone`/`uid2`/`uid`, затем `contact.phone`, `normalize_phone_for_db`); нет — None. `use_uid=False` — без `uid2`/`uid` (правило основного канала, Р-36). Вынесен из `handle_wahelp_inbound` (задача 3 ТЗ 2026-12-16-второй-max, Р-32); номер-число разбирается как строка цифр, логическое значение и прочие не-строки — «номера нет» (None) |
| 4842 | `_note_client_channel` | Правило «основной — где клиент написал» (Р-32, задача 3): канал — `_inbound_channel_kind` (по номеру канала, Р-36); на каждое входящее из клиентского канала — строка журнала «WAHelp сверка кода» (клиент по телефону найден ли, код собеседника совпал / другой / запомненного нет — без номеров; и при выключенном правиле, Р-36); при `MAIN_CHANNEL_RULE_ENABLED` и включённом канале находит клиента по номеру (без `uid`), иначе по коду собеседника `user.id` в строке канала `client_channels`, и зовёт `wahelp_dispatcher.mark_client_main_channel`; ошибки ловит, в журнал — только вид ошибки |
| 4924 | `handle_wahelp_inbound` | Обработка входящего сообщения WAHelp: только метки клиента (`WAHELP_CLIENT_DESTINATIONS`), сразу после фильтра — строка журнала `_inbound_shape` и правило основного канала `_note_client_channel`, номер — `_inbound_phone_digits`, дальше подтверждение заказа, «1»/«стоп» на предупреждение о сгорании (если оно последнее письмо с вопросом), оценка, отписка, промо |
| 5259 | `_select_pending_rating_order` | Выбор работы клиента, ожидающей оценки: заказ химчистки или уборка с отметкой «попросили» (самая свежая просьба), возвращает `kind`, `id` и `asked_at` (задача 2 ТЗ 2026-09-30-cleaning-ratings) |
| 5304 | `_burn_warning_owner` | Предупреждение о сгорании, к которому относится «1»/«стоп»: самое позднее ушедшее предупреждение клиента (письмо `sent`, по `sent_at`), если оно ушло позже самой поздней ушедшей просьбы об оценке по всем работам клиента, ждущим оценки (только для «1» — `compare_rating`; ни одна не ушла — не сравниваем), и позже самого позднего ушедшего письма промо `promo_reengage_*` (ни одно не ушло — не сравниваем); иначе `None` (задача 3 ТЗ 2026-12-11-бонусы-предупреждение; Р-18 п. 1 и 4) |
| 5384 | `_process_rating_response` | Обработка ответа клиента с оценкой: пишет в таблицу своего вида (`orders`/`cleaning_orders`), в `payload` — `kind` |
| 5435 | `_notify_rating_admins` | Уведомление админов об оценке: «по заказу #id» или «по уборке №id» |
| 5466 | `_enqueue_bonus_change` | Постановка в очередь уведомления об изменении бонусов |
| 5500 | `_enqueue_order_completed_notification` | Постановка в очередь уведомления о завершении заказа |
| 5555 | `_load_notification_rules` | Загрузка правил уведомлений из конфига |
| 5565 | `ensure_staff_role_schema` | Создание/проверка таблицы ролей сотрудников |
| 5581 | `get_user_role` | Получение роли пользователя по id |
| 5588 | `has_permission` | Проверка права доступа пользователя |
| 5687 | `init_permissions` | Инициализация справочника прав доступа (вставка канона PERMISSIONS_CANON) |
| 5710 | `only_digits` | Извлечение только цифр из строки |
| 5713 | `normalize_phone_for_db` | Нормализация телефона для хранения в БД |
| 5761 | `_escape_html` | Экранирование HTML-спецсимволов |
| 5765 | `_bold_html` | Обёртка текста в HTML bold |
| 5769 | `_format_money_signed` | Форматирование суммы со знаком |
| 5775 | `mask_phone_last4` | Маскирование телефона (видны последние 4 цифры) |
| 5787 | `mask_phones_in_text` | Маскирование всех телефонов внутри текста (журнал, текст ошибки) |
| 5791 | `extract_street` | Извлечение улицы из адреса |
| 5811 | `is_bad_name` | Проверка «плохого»/подозрительного имени клиента |
| 5824 | `qround_ruble` | Округление суммы до рубля |
| 5829 | `parse_birthday_str` | Разбор строки даты рождения |
| 5857 | `_find_client_by_phone` | Поиск клиента по телефону |
| 5885 | `_fmt_client_row` | Форматирование строки клиента для вывода |
| 5900 | `payment_method_kb` | Клавиатура выбора способа оплаты |
| 5911 | `admin_payment_method_kb` | Клавиатура выбора способа оплаты (админ) |
| 5921 | `reports_root_kb` | Клавиатура корневого меню отчётов |
| 5932 | `reports_period_kb` | Клавиатура выбора периода отчёта |
| 5940 | `period_input_kb` | Клавиатура ввода произвольного периода |
| 5947 | `_parse_user_date` | Разбор даты, введённой пользователем |
| 5978 | `_parse_range_tokens` | Разбор диапазона дат из введённых токенов |
| 5993 | `_format_period_label` | Форматирование подписи периода отчёта |
| 6003 | `_dates_to_utc_bounds` | Преобразование дат периода в границы UTC |
| 6009 | `_resolve_period_dates` | Определение дат периода по ключевому слову (сегодня/месяц и т.п.) |
| 6028 | `_build_report_text` | Сборка текста отчёта по типу и периоду |
| 6044 | `_build_interval_report_text` | Сборка текста отчёта за произвольный интервал |
| 6074 | `build_report_masters_kb` | Клавиатура выбора мастера для отчёта |
| 6104 | `admin_root_kb` | Клавиатура главного меню админа: `[Операции, Отчёты]`, `[Клиенты, Клининг]` |
| 6112 | `admin_operations_kb` | Клавиатура подменю «Операции»: `[Приход, Расход, Изъятие]`, `[Привязать, Рассчитать ЗП]`, `[Назад]` |
| 6122 | `admin_cleaning_kb` | Клавиатура подменю «Клининг»: `[Провести уборку]`, `[Приход, Расход, Баланс]`, `[Перемещение, Выплата прибыли]`, `[Назад]` |
| 6133 | `admin_menu_idle` | Фильтр кнопок меню админа: пропускает в состоянии `AdminMenuFSM` или без состояния у админа (право `view_orders_reports`) |
| 6148 | `admin_menu_return` | Админ закончил клининговую операцию: состояние `AdminMenuFSM.root` и главное меню; роутер клининга получает её через `dp["admin_menu_return"]` |
| 6161 | `build_salary_master_kb` | Клавиатура выбора мастера для расчёта зарплаты |
| 6193 | `build_salary_summary_text` | Сборка текста сводки по зарплате мастера |
| 6288 | `admin_clients_kb` | Клавиатура раздела «Клиенты» в админке |
| 6296 | `admin_cancel_kb` | Клавиатура отмены в админке |
| 6303 | `client_edit_fields_kb` | Клавиатура выбора поля клиента для редактирования |
| 6313 | `client_view_kb` | Клавиатура просмотра карточки клиента |
| 6321 | `client_find_phone_kb` | Клавиатура поиска клиента по телефону |
| 6326 | `tx_last_kb` | Клавиатура последних транзакций |
| 6334 | `_send_tx_last` | Отправка списка последних транзакций |
| 6383 | `get_master_cash_on_orders` | Сумма наличных мастера по заказам |
| 6401 | `_ensure_bonus_posted_column` | Проверка/добавление колонки признака начисления бонуса |
| 6421 | `bonus_baseline_init` | Инициализация базового значения бонусов |
| 6457 | `post_order_bonus_delta` | Начисление изменения бонусов по заказу |
| 6500 | `format_money` | Форматирование денежной суммы |
| 6516 | `_format_payment_label` | Подпись способа оплаты |
| 6522 | `_format_payment_parts` | Форматирование частей разбитого платежа |
| 6541 | `_format_payment_summary` | Сводка по способам оплаты для текста |
| 6569 | `_format_dividend_comment` | Форматирование комментария к дивиденду |
| 6576 | `_withdrawal_filter_sql` | SQL-условие фильтра выводов средств |
| 6585 | `_non_profit_expense_filter` | SQL-условие фильтра непрофильных расходов |
| 6594 | `_cashbook_active_filter` | SQL-условие активных записей кассовой книги |
| 6603 | `_cashbook_daily_aggregates_sql` | SQL для суточных агрегатов кассовой книги |
| 6617 | `get_cash_balance_excluding_withdrawals` | Остаток кассы без учёта выводов |
| 6637 | `build_masters_kb` | Клавиатура списка мастеров |
| 6674 | `_amo_normalize_phone` | Нормализация телефона из amoCRM (обмен с amoCRM, `incoming_from_amo`) |
| 6692 | `_last_birthday_date` | Последняя дата дня рождения относительно сегодня |
| 6710 | `_exchange_find_existing` | Поиск существующей записи «Обмен» в БД |
| 6739 | `_exchange_apply` | Применение решения по сделке «Обмен» в БД |
| 6782 | `_accrue_birthday_bonuses` | Начисление бонусов ко дню рождения; журнал клиента не читается — подарка нет, клиент в ошибках и журнале работы |
| 6870 | `_expire_old_bonuses` | Сгорание просроченных бонусов: обход номеров клиентов с журналом, `settle_client` каждому (журнал читается под блокировкой клиента, без утреннего снимка) |
| 6905 | `_should_run_daily_job` | Проверка, нужно ли запускать суточный джоб |
| 6914 | `_mark_daily_job_run` | Отметка о выполнении суточного джоба |
| 6942 | `build_exchange_daily_summary_text` | Сводка за сутки по модулю «Обмен» |
| 7001 | `build_client_messaging_daily_summary_text` | Сводка за сутки по переписке с клиентами |
| 7047 | `send_daily_reports` | Отправка суточных отчётов админам |
| 7086 | `_mark_hung_channel` | Канал с письмом без «доставлено» 10 минут: `unavailable` со сбросом `priority_set_at`; при правиле основного (`wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED`, Р-32) строка `priority` при первом зависании остаётся основной (только ошибка `sent_timeout`), второе подряд — прошлое `sent_timeout` позже `last_success_at` и `priority_set_at` — снимает её, как раньше (Р-35 п. 2); решение «трогать ли строку» — условием в самих командах `UPDATE`, без отдельного чтения |
| 7139 | `retry_pending_sent_messages` | Повторная отправка зависших сообщений: каналы WA → TG → новый MAX (`wahelp_dispatcher.MAX2_CHANNEL_ENABLED`) → старый MAX; ключ строки канала — `wahelp_dispatcher.CHANNEL_TO_KEY`; зависший канал — `_mark_hung_channel`, повтор только в свободные (`empty`) |
| 7330 | `wire_pending_reminder_job` | Напоминание о непривязанных переводах |
| 7390 | `run_birthday_jobs` | Джоб обработки дней рождения (бонусы + поздравления) |
| 7580 | `_bonus_correction_payload` | Переменные письма «Корректировка бонусов»: сумма возврата, остаток, строка ближайшего сгорания (не больше остатка) или пусто |
| 7598 | `_send_bonus_correction_letters` | Раз в день: возвраты исправления с `meta.notify='pending'` — 10 ближайших к сгоранию по расчёту журнала; в транзакции клиента сначала `settle_client` на `now_utc`, потом карточка: 0 — `skipped`, иначе письмо `bonus_correction` (остаток — карточка) в очередь и `sent` одной транзакцией; постановка упала — `pending`, остальные дальше; журнал клиента не читается — клиент пропущен, `pending`, строка в журнал работы |
| 7695 | `run_bonus_correction_letters` | Джоб писем «Корректировка бонусов» (11:00 МСК, `bonus_correction_letters`) |
| 7706 | `_send_bonus_burn_warnings` | Раз в день: письма «🔥 Бонусы сгорают» за 5 дней до сгорания (Р-15); окно дат — `warning_window` от последнего запуска (догон после простоя), выключено — только отметка запуска; кандидаты без отказа от рассылок с порцией в окне; по клиенту транзакция: `settle_client`, `due_burns`, карточка 0 — без письма, иначе строка `bonus_burn_warnings` (одна на дату) и письмо `bonus_burn_warning` вместе; журнал не читается — клиент пропущен |
| 7826 | `run_bonus_burn_warnings` | Джоб предупреждений о сгорании бонусов (15:00 МСК, `bonus_burn_warnings`, выключатель `BONUS_BURN_WARNINGS_ENABLED`) |
| 7841 | `run_promo_reminders` | Джоб промо-напоминаний |
| 7855 | `check_rewash_master_counter` | Проверка счётчика перемывов мастера, уведомление при 5 в месяц |
| 7921 | `_backfill_address_for_table` | Один проход дозаполнения адреса для пары заказы+связки (химчистка или уборки) |
| 7963 | `run_address_backfill` | Фоновый цикл: дозаполняет адрес заказа и клиента из связки админ-бота с CRM |
| 7998 | `run_leadcall_apply` | Проход по итогам автообзвона лидов (раз в минуту, выключатель `LEADCALL_APPLY_ENABLED`; источник `LEADCALL_CALLS_SOURCE` = `adminbot.leadcall_calls`, через порцию `LEADCALL_DAYS_SOURCE` — кампания `LEADCALL_CAMPAIGNS_SOURCE` = `adminbot.leadcall_campaigns`): «1» — карточка, бонусы и срок кампании, её название — метка в журнале бонусов, «2» — «стоп» лиду (`loyalty/leadcall.py`), отметка в `leadcall_applied` |
| 8051 | `_order_report_payload_from_db` | Разбор payload очереди отчётов из БД (jsonb/строка) в словарь |
| 8064 | `_dispatch_order_report` | Отправка отчёта в чат и сообщения о деньгах по одному заказу из очереди |
| 8090 | `_dispatch_cleaning_order_report` | Отправка сообщения о проведённой уборке в кассу клининга (kind='cleaning' очереди) с адресом, прочитанным заново перед отправкой; строка «Деньги Оли», если в payload есть `olya_balance` |
| 8119 | `_alert_deal_created_without_address` | Сигнал в LOGS_CHAT_ID: сделка создана с нуля и без адреса (возможно, неверный телефон) |
| 8145 | `_alert_admin_bot_silent` | Сигнал в LOGS_CHAT_ID: связка с CRM не появилась за 30 минут (авария) |
| 8164 | `run_pending_order_reports` | Фоновый цикл: досылает отчёт и сообщение о деньгах по связке с CRM, шлёт сигналы задачи 6 |
| 8233 | `schedule_daily_job` | Планировщик ежедневного запуска джоба в заданное время (МСК) |
| 8261 | `schedule_periodic_job` | Планировщик периодического запуска джоба |
| 8271 | `_format_health_dt` | Форматирование времени для отчёта о здоровье сервиса |
| 8279 | `_send_client_bot_health_alert` | Отправка алерта о состоянии клиентского бота |
| 8290 | `check_client_bot_health` | Проверка heartbeat клиентского бота |
| 8401 | `write_own_heartbeat` | Пульс рабочего бота в service_heartbeats (оповещения, задача 6) |
| 8434 | `clear_dead_channels_weekly` | Еженедельная очистка неактивных каналов связи |
| 8461 | `withdraw_nav_kb` | Клавиатура навигации вывода средств |
| 8469 | `withdraw_confirm_kb` | Клавиатура подтверждения вывода средств |
| 8477 | `confirm_inline_kb` | Универсальная инлайн-клавиатура подтверждения |
| 8485 | `expense_category_suggestion_kb` | Клавиатура подсказки категории расхода |
| 8494 | `expense_category_pick_kb` | Клавиатура выбора категории расхода |
| 8503 | `_is_withdraw_entry` | Проверка, является ли запись выводом средств |
| 8516 | `_tx_type_label` | Подпись типа транзакции |
| 8525 | `reports_root` | Хендлер открытия корневого меню отчётов |
| 8535 | `reports_shortcut_cash` | Хендлер быстрого отчёта по кассе |
| 8549 | `reports_shortcut_profit` | Хендлер быстрого отчёта по прибыли |
| 8563 | `reports_shortcut_payment_types` | Хендлер быстрого отчёта по способам оплаты |
| 8575 | `reports_run_period_day` | Хендлер отчёта за день |
| 8582 | `reports_run_period_month` | Хендлер отчёта за месяц |
| 8589 | `reports_run_period_year` | Хендлер отчёта за год |
| 8596 | `reports_period_cancel` | Хендлер отмены выбора периода отчёта |
| 8603 | `reports_period_back` | Хендлер возврата на шаг назад в выборе периода |
| 8622 | `reports_period_start_input` | Хендлер ввода начала произвольного периода |
| 8632 | `reports_period_end_cancel` | Хендлер отмены на шаге ввода конца периода |
| 8639 | `reports_period_end_back` | Хендлер возврата на шаге ввода конца периода |
| 8645 | `reports_period_end_input` | Хендлер ввода конца произвольного периода |
| 8676 | `_record_income` | Запись дохода в кассовую книгу |
| 8718 | `_record_expense` | Запись расхода в кассовую книгу |
| 8747 | `_notify_order_income` | Уведомление о доходе по заказу |
| 8766 | `_record_order_income` | Запись дохода по заказу в кассу |
| 8807 | `_build_order_report_lines` | Сборка текста отчёта о заказе (адрес подставляется в момент отправки) |
| 8855 | `_enqueue_order_report` | Постановка заказа в очередь pending_order_reports (отчёт и сообщение о деньгах) |
| 8908 | `_record_withdrawal` | Запись вывода средств в кассу |
| 8937 | `_get_jenya_card_balance` | Остаток на карте «Женя» |
| 8952 | `_record_jenya_card_entry` | Запись операции по карте «Женя» |
| 9017 | `_remove_jenya_card_entry` | Удаление операции по карте «Женя» |
| 9054 | `norm_pay_method_py` | Приведение способа оплаты к канону (PAYMENT_METHODS/подарочный сертификат) |
| 9079 | `set_commands` | Регистрация списка команд бота в Telegram |
| 9140 | `list_masters` | Хендлер списка мастеров |
| 9167 | `masters_all` | Хендлер полного списка мастеров |
| 9195 | `add_master` | Хендлер начала добавления мастера |
| 9215 | `add_master_tg` | Хендлер ввода Telegram-данных нового мастера |
| 9233 | `add_master_phone` | Хендлер ввода телефона нового мастера |
| 9248 | `add_master_name` | Хендлер ввода имени нового мастера |
| 9288 | `add_master_cancel` | Хендлер отмены добавления мастера |
| 9295 | `remove_master` | Хендлер запроса на удаление мастера |
| 9311 | `admin_menu_start` | Хендлер входа в админ-меню |
| 9320 | `admin_withdraw_entry` | Хендлер входа в раздел вывода средств |
| 9346 | `admin_clients_root` | Хендлер входа в раздел «Клиенты» |
| 9355 | `client_find_start` | Хендлер начала поиска клиента |
| 9361 | `client_edit_start` | Хендлер начала редактирования клиента |
| 9367 | `admin_clients_back` | Хендлер «назад» в разделе «Клиенты» |
| 9373 | `admin_clients_cancel` | Хендлер отмены в разделе «Клиенты» |
| 9378 | `get_master_wallet` | Остатки кошелька мастера (нал/безнал) |
| 9400 | `parse_amount_ru` | Разбор денежной суммы, введённой в русском формате |
| 9436 | `withdraw_amount_cancel` | Хендлер отмены на шаге ввода суммы вывода |
| 9444 | `withdraw_amount_back` | Хендлер «назад» на шаге ввода суммы вывода |
| 9464 | `withdraw_amount_got` | Хендлер получения суммы вывода |
| 9534 | `withdraw_master_cancel` | Хендлер отмены на шаге выбора мастера для вывода |
| 9542 | `withdraw_master_pick` | Хендлер выбора мастера для вывода средств |
| 9613 | `withdraw_confirm_handler` | Хендлер подтверждения вывода средств |
| 9708 | `admin_clients_states_back` | Хендлер «назад» в состояниях раздела «Клиенты» |
| 9759 | `admin_clients_states_cancel` | Хендлер отмены в состояниях раздела «Клиенты» |
| 9766 | `client_find_got_phone` | Хендлер получения телефона при поиске клиента |
| 9777 | `client_view_edit` | Хендлер перехода к редактированию из просмотра клиента |
| 9792 | `client_edit_got_phone` | Хендлер получения телефона клиента для редактирования |
| 9805 | `client_edit_pick_field` | Хендлер выбора поля клиента для редактирования |
| 9819 | `client_edit_apply` | Хендлер применения изменений карточки клиента |
| 9886 | `admin_panel_alias` | Хендлер алиаса входа в админ-панель |
| 9891 | `help_cmd` | Хендлер команды /help |
| 9939 | `order_open_master_flow` | Хендлер открытия сценария заказа для мастера |
| 9948 | `whoami` | Хендлер команды «кто я» (роль/права) |
| 9985 | `client_info` | Хендлер вывода информации о клиенте |
| 9999 | `client_set_name` | Хендлер установки имени клиента |
| 10016 | `client_set_birthday` | Хендлер установки даты рождения клиента |
| 10057 | `_manual_bonus_or_refuse` | Ручная правка бонусов админом через `apply_manual_bonus`; журнал клиента не читается — отказ админу (Р-13) |
| 10077 | `client_set_bonus` | Хендлер установки бонусов клиента |
| 10100 | `client_add_bonus` | Хендлер добавления бонусов клиенту |
| 10123 | `client_set_phone` | Хендлер установки телефона клиента |
| 10154 | `payroll_report` | Хендлер отчёта по зарплате |
| 10188 | `build_master_orders_report_text` | Сборка текста отчёта по заказам мастера |
| 10292 | `build_cash_report_text_for_period` | Сборка текста отчёта по кассе за период |
| 10394 | `build_profit_report_text_for_period` | Сборка текста отчёта по прибыли за период |
| 10422 | `build_payment_methods_report_text` | Сборка текста отчёта по способам оплаты |
| 10454 | `_today_period_bounds` | Границы периода «сегодня» |
| 10464 | `build_daily_cash_summary_text` | Сводка по кассе за сегодня |
| 10469 | `build_profit_summary_text` | Сводка по прибыли за сегодня |
| 10474 | `build_daily_orders_admin_summary_text` | Сводка по заказам за сегодня для админов |
| 10534 | `cash_report` | Хендлер отчёта по кассе |
| 10553 | `cash_balance_report` | Хендлер отчёта остатка кассы |
| 10561 | `profit_report` | Хендлер отчёта по прибыли |
| 10580 | `payments_report` | Хендлер отчёта по способам оплаты |
| 10599 | `daily_cash_report` | Хендлер суточного отчёта по кассе |
| 10607 | `daily_profit_report` | Хендлер суточного отчёта по прибыли |
| 10615 | `daily_orders_report` | Хендлер суточного отчёта по заказам |
| 10623 | `orders_report` | Хендлер отчёта по заказам |
| 10786 | `reports_start` | Хендлер входа в раздел отчётов |
| 10793 | `rep_master_orders_entry` | Хендлер входа в отчёт «заказы мастера» |
| 10808 | `rep_master_salary_entry` | Хендлер входа в отчёт «зарплата мастера» |
| 10823 | `reports_pick_period` | Хендлер выбора периода отчёта |
| 10834 | `reports_payment_methods` | Хендлер отчёта по способам оплаты из меню отчётов |
| 10843 | `rep_period_back` | Хендлер «назад» на шаге выбора периода отчёта |
| 10862 | `reports_exit_to_admin` | Хендлер выхода из отчётов в админ-меню |
| 10869 | `reports_pick_master_cancel_or_back` | Хендлер отмены/назад при выборе мастера для отчёта |
| 10876 | `rep_master_back` | Хендлер «назад» при выборе мастера отчёта |
| 10882 | `reports_root_back` | Хендлер «назад» в корне отчётов |
| 10890 | `reports_cancel` | Хендлер отмены раздела отчётов |
| 10897 | `admin_salary_start` | Хендлер начала расчёта зарплаты мастера (админ) |
| 10906 | `admin_salary_pick_master` | Хендлер выбора мастера для расчёта зарплаты |
| 10944 | `admin_salary_pick_start` | Хендлер выбора начала периода зарплаты |
| 10966 | `admin_salary_pick_end` | Хендлер выбора конца периода зарплаты |
| 11008 | `adm_root_reports` | Хендлер быстрого перехода к отчётам из корня админки |
| 11016 | `adm_root_cash` | Хендлер быстрого перехода к кассе из корня админки |
| 11021 | `adm_root_profit` | Хендлер быстрого перехода к прибыли из корня админки |
| 11026 | `adm_root_tx_last` | Хендлер быстрого перехода к последним транзакциям |
| 11034 | `admin_root_back` | Хендлер «Назад» в главном меню и в подменю «Операции»/«Клининг» — главное меню админа |
| 11042 | `admin_root_exit` | Хендлер выхода из админки |
| 11050 | `adm_root_whoami` | Хендлер команды «кто я» из корня админки |
| 11055 | `income_wizard_start` | Хендлер начала мастера ввода дохода (кнопка «Приход» подменю «Операции») |
| 11065 | `income_cancel_any` | Хендлер отмены на любом шаге ввода дохода |
| 11072 | `income_back_to_method` | Хендлер возврата к выбору способа оплаты дохода |
| 11078 | `income_back_to_amount` | Хендлер возврата к вводу суммы дохода |
| 11091 | `income_wizard_pick_method` | Хендлер выбора способа оплаты дохода |
| 11109 | `income_wizard_amount` | Хендлер ввода суммы дохода |
| 11130 | `_fetch_pending_wire_entries` | Выборка записей кассы, ожидающих привязки перевода |
| 11153 | `_format_pending_wire_entry_line` | Форматирование строки записи для привязки перевода |
| 11160 | `_format_pending_wire_entry_label` | Короткая подпись записи для привязки перевода |
| 11166 | `_format_pending_order_label` | Подпись заказа для привязки перевода |
| 11172 | `_link_mode_kb` | Клавиатура выбора режима привязки перевода |
| 11181 | `_link_confirm_kb` | Клавиатура подтверждения привязки перевода |
| 11189 | `_link_list_kb` | Клавиатура списка для выбора при привязке перевода |
| 11217 | `_link_store_message` | Сохранение сообщения в состоянии сценария привязки |
| 11221 | `_link_edit` | Редактирование сообщения сценария привязки перевода |
| 11237 | `_link_cancel_flow` | Отмена сценария привязки перевода |
| 11248 | `_link_show_mode` | Показ экрана выбора режима привязки |
| 11253 | `_link_show_payments` | Показ списка платежей для привязки |
| 11262 | `_link_show_orders` | Показ списка заказов для привязки |
| 11271 | `_link_prompt_master` | Запрос выбора мастера в сценарии привязки |
| 11288 | `_link_build_summary` | Сборка сводки перед подтверждением привязки |
| 11309 | `_link_show_summary` | Показ сводки перед подтверждением привязки |
| 11316 | `_begin_wire_entry_selection` | Запуск выбора записи перевода для привязки |
| 11339 | `link_payment_cmd` | Хендлер команды привязки платежа |
| 11351 | `link_payment_menu` | Хендлер меню привязки платежа |
| 11363 | `link_pick_mode` | Хендлер выбора режима привязки (callback) |
| 11377 | `link_back_mode` | Хендлер «назад» к выбору режима привязки |
| 11384 | `link_back_payments` | Хендлер «назад» к списку платежей |
| 11391 | `link_back_orders` | Хендлер «назад» к списку заказов |
| 11398 | `link_refresh_payments` | Хендлер обновления списка платежей |
| 11409 | `link_refresh_orders` | Хендлер обновления списка заказов |
| 11420 | `link_cancel` | Хендлер отмены привязки перевода (callback) |
| 11427 | `link_pick_payment` | Хендлер выбора платежа для привязки |
| 11464 | `link_pick_order` | Хендлер выбора заказа для привязки |
| 11509 | `_link_prepare_masters` | Подготовка списка мастеров для привязки |
| 11526 | `link_master_amount_input` | Хендлер ввода суммы по мастеру при привязке |
| 11557 | `link_confirm` | Хендлер подтверждения привязки перевода |
| 11596 | `income_wizard_comment` | Хендлер ввода комментария к доходу |
| 11607 | `_send_income_confirm` | Отправка экрана подтверждения дохода |
| 11623 | `wire_link_pick_entry` | Хендлер выбора записи перевода для привязки к заказу |
| 11668 | `expense_wizard_start` | Хендлер начала мастера ввода расхода (кнопка «Расход» подменю «Операции») |
| 11681 | `expense_wizard_amount` | Хендлер ввода суммы расхода |
| 11707 | `investment_start` | Хендлер начала ввода инвестиции |
| 11720 | `investment_amount_input` | Хендлер ввода суммы инвестиции |
| 11736 | `investment_owner_input` | Хендлер ввода владельца инвестиции |
| 11756 | `investment_comment_input` | Хендлер ввода комментария к инвестиции |
| 11779 | `expense_wizard_comment` | Хендлер ввода комментария к расходу |
| 11797 | `expense_category_handler` | Хендлер выбора категории расхода |
| 11837 | `expense_wizard_owner` | Хендлер выбора владельца/ответственного за расход |
| 11871 | `rep_master_pick` | Хендлер выбора мастера в отчёте |
| 11908 | `tx_remove_start` | Хендлер начала удаления транзакции |
| 11923 | `tx_remove_pick_date` | Хендлер выбора даты для удаления транзакции |
| 11986 | `tx_remove_choose` | Хендлер выбора транзакции для удаления |
| 12042 | `tx_remove_confirm` | Хендлер подтверждения удаления транзакции |
| 12135 | `order_remove_start` | Хендлер начала удаления заказа |
| 12150 | `order_remove_pick_date` | Хендлер выбора даты для удаления заказа |
| 12225 | `order_remove_choose` | Хендлер выбора заказа для удаления |
| 12318 | `_record_deleted_order` | Пишет строку в `deleted_orders` внутри уже открытой транзакции (INSERT ... ON CONFLICT DO NOTHING) |
| 12350 | `order_remove_confirm` | Хендлер подтверждения удаления заказа |
| 12567 | `bonus_backfill` | Хендлер разового пересчёта/бэкфилла бонусов |
| 12668 | `income_confirm_handler` | Хендлер подтверждения записи дохода (callback) |
| 12737 | `expense_confirm_handler` | Хендлер подтверждения записи расхода (callback) |
| 12799 | `investment_confirm_handler` | Хендлер подтверждения записи инвестиции (callback) |
| 12864 | `income_wire_choice` | Хендлер выбора «привязать к переводу» при вводе дохода |
| 12906 | `wire_nudge_link_cb` | Хендлер напоминания привязать перевод (callback) |
| 12919 | `wire_nudge_later_cb` | Хендлер «напомнить позже» о привязке перевода |
| 12928 | `add_income` | Хендлер команды добавления дохода |
| 12978 | `add_expense` | Хендлер команды добавления расхода |
| 13042 | `tx_last_cmd` | Хендлер команды «последние транзакции» |
| 13055 | `tx_last_presets` | Хендлер быстрых пресетов последних транзакций |
| 13064 | `tx_delete` | Хендлер команды удаления транзакции |
| 13090 | `withdraw_start` | Хендлер команды начала вывода средств |
| 13095 | `dividend_start` | Хендлер начала выплаты дивидендов |
| 13109 | `dividend_amount_input` | Хендлер ввода суммы дивидендов |
| 13132 | `dividend_owner_input` | Хендлер ввода получателя дивидендов |
| 13152 | `dividend_comment_input` | Хендлер ввода комментария к дивидендам |
| 13175 | `dividend_confirm_handler` | Хендлер подтверждения выплаты дивидендов |
| 13250 | `jenya_card_status` | Хендлер запроса статуса карты «Женя» |
| 13281 | `my_salary` | Хендлер запроса своей зарплаты (мастер) |
| 13331 | `my_income` | Хендлер запроса своего дохода (мастер) |
| 13369 | `master_main_kb` | Главная клавиатура мастера |
| 13410 | `cancel_any` | Универсальный хендлер отмены текущего сценария |
| 13460 | `admin_operations_root` | Кнопка «Операции» (`admin_menu_idle`): подменю «Операции», состояние `AdminMenuFSM.operations` |
| 13468 | `admin_cleaning_root` | Кнопка «Клининг» (`admin_menu_idle`): подменю «Клининг», состояние `AdminMenuFSM.cleaning` |
| 13478 | `admin_cleaning_income` | «Приход» в подменю «Клининг» → `/cleaning_cash_add` (`start_cash_add`) |
| 13483 | `admin_cleaning_expense` | «Расход» в подменю «Клининг» → `/cleaning_expense` (`foreman_expense_start`) |
| 13488 | `admin_cleaning_balance` | Кнопка «Баланс» (`admin_menu_idle`): баланс клининга (`cleaning_balance_cmd`) с главным меню админа, состояние `root` |
| 13495 | `admin_cleaning_move` | Кнопка «Перемещение» (`admin_menu_idle`) → `/cleaning_move` (`start_cash_move`) |
| 13502 | `admin_cleaning_order` | Кнопка «Провести уборку» подменю «Клининг» (фильтр `admin_menu_idle`) → `start_cleaning_order`, путь админа с шагом «Оля / Дима» (ТЗ 2026-10-30-admin-cleaning-order) |
| 13507 | `admin_cleaning_dividend` | Кнопка «Выплата прибыли» (`admin_menu_idle`) → `/cleaning_dividend` (`start_cleaning_dividend`) |
| 13512 | `admin_pick_section` | «Приход»/«Расход» вне подменю (без состояния или в главном меню): «Выберите раздел:», главное меню, `root` |
| 13523 | `admin_root_fallback` | Хендлер прочего текста в меню админа (главное меню и подменю): «Выберите действие…» с клавиатурой текущего меню |
| 13534 | `is_admin` | Проверка, является ли пользователь админом |
| 13537 | `ensure_master` | Проверка права пользователя создавать заказы/клиентов (доступ мастера) |
| 13542 | `keyboard_for_user` | Подбор клавиатуры под роль пользователя |
| 13555 | `start_handler` | Хендлер команды /start |
| 13585 | `find_cmd` | Хендлер команды поиска (клиента/заказа) |
| 13612 | `OrderFSM` | Состояния FSM оформления заказа |
| 13637 | `MasterFSM` | Состояния FSM сценариев мастера |
| 13644 | `start_order` | Хендлер начала оформления заказа |
| 13654 | `_order_continue_after_phone` | Продолжение сценария после телефона (имя/правка имени/сумма) — общее для обычного пути и для пути после выбора записи календаря (задача 9 ТЗ «цепочка заказа», 2026-09-22) |
| 13684 | `_order_pick_calendar_job` | Запрос к `adminbot.calendar_jobs` по телефону и веткам 0/1/2+ записей; выключатель `ORDER_CALENDAR_PICK`, сбой запроса не роняет сценарий (задача 9 того же ТЗ) |
| 13755 | `got_calendar_job_pick` | Хендлер выбора записи календаря (кнопки «1»…«N»/«Не из списка») в состоянии `OrderFSM.pick_job` |
| 13773 | `got_phone` | Хендлер получения телефона клиента при заказе |
| 13803 | `fix_name` | Хендлер исправления имени клиента |
| 13814 | `parse_money` | Разбор денежной суммы из текста |
| 13824 | `got_name` | Хендлер получения имени клиента |
| 13830 | `got_amount` | Хендлер получения суммы заказа |
| 13847 | `got_upsell_flag` | Хендлер флага доп. продажи (апсейл) |
| 13856 | `got_upsell_amount` | Хендлер суммы доп. продажи |
| 13866 | `ask_bonus` | Хендлер запроса списания бонусов |
| 13900 | `got_bonus_spend` | Хендлер суммы списания бонусов |
| 13932 | `bonus_custom_amount` | Хендлер произвольной суммы списания бонусов |
| 13959 | `order_pick_method` | Хендлер выбора способа оплаты заказа |
| 13996 | `_prompt_payment_split` | Запрос разбивки оплаты по способам |
| 14022 | `_payment_parts_from_state` | Сборка частей оплаты из состояния FSM |
| 14036 | `_fetch_order_payment_parts` | Выборка частей оплаты по заказам из БД |
| 14057 | `order_payment_split_prompt` | Хендлер экрана разбивки оплаты заказа |
| 14094 | `order_payment_split_amount` | Хендлер ввода суммы части разбивки оплаты |
| 14124 | `order_payment_split_method` | Хендлер выбора способа для части разбивки оплаты |
| 14171 | `ensure_primary_master_info` | Определение основного мастера заказа |
| 14190 | `ask_extra_master` | Хендлер вопроса о доп. мастере |
| 14216 | `_prompt_pick_extra_master` | Запрос выбора доп. мастера |
| 14247 | `handle_add_more_masters` | Хендлер добавления ещё одного мастера к заказу |
| 14260 | `pick_extra_master` | Хендлер выбора доп. мастера |
| 14295 | `_format_pending_wire_comment` | Форматирование комментария ожидающей записи перевода |
| 14303 | `_mark_wire_entry_pending` | Пометка записи как ожидающей привязки перевода |
| 14318 | `_ensure_pending_wire_on_abort` | Сохранение записи в ожидании при прерывании сценария |
| 14326 | `_exit_wire_link_pending` | Выход из сценария привязки перевода с сохранением ожидания |
| 14338 | `_fetch_orders_waiting_wire` | Выборка заказов, ожидающих перевода |
| 14361 | `_format_wire_order_line` | Форматирование строки заказа, ожидающего перевода |
| 14376 | `_prompt_wire_order_selection` | Запрос выбора заказа для привязки перевода |
| 14397 | `_load_order_masters` | Загрузка списка мастеров заказа |
| 14426 | `wire_link_pick_order` | Хендлер выбора заказа для привязки перевода |
| 14492 | `wire_link_master_amount` | Хендлер ввода суммы перевода по мастеру |
| 14535 | `_prompt_next_wire_master` | Запрос суммы по следующему мастеру перевода |
| 14554 | `_finalize_wire_link_flow` | Завершение сценария привязки перевода к заказу |
| 14585 | `_apply_wire_link` | Применение привязки перевода к заказу в БД |
| 14657 | `_unlink_wire_entry` | Откат привязки перевода при удалении её транзакции: заказ снова ждёт оплату по счёту, сумма и зарплата — как до привязки |
| 14722 | `_ensure_address_before_confirm` | Проверка наличия адреса перед подтверждением заказа |
| 14727 | `proceed_order_finalize` | Переход к финализации заказа |
| 14743 | `got_bday` | Хендлер получения даты рождения клиента при заказе |
| 14753 | `show_confirm` | Хендлер показа экрана подтверждения заказа; строка «📍 из календаря» при выбранной записи (задача 9 того же ТЗ) |
| 14837 | `cancel_order` | Хендлер отмены оформления заказа |
| 14843 | `commit_order` | Фиксация заказа в БД — основная логика оформления; INSERT кладёт `calendar_event_id`/`deal_lead_id` (задача 9 того же ТЗ) |
| 15154 | `master_find_start` | Хендлер начала поиска мастера |
| 15165 | `master_find_phone` | Хендлер поиска мастера по телефону |
| 15194 | `master_salary_prompt` | Хендлер запроса периода для расчёта зарплаты мастера |
| 15204 | `master_salary_calc` | Хендлер расчёта зарплаты мастера |
| 15250 | `master_income` | Хендлер запроса дохода мастера |
| 15278 | `master_rewash_start` | Хендлер начала оформления перемыва |
| 15288 | `master_rewash_date` | Хендлер выбора даты исходного заказа для перемыва |
| 15381 | `master_rewash_order` | Хендлер выбора заказа для перемыва |
| 15484 | `cleaner_button_bridge` | Мост: пять кнопок клавиатуры клинера идут до cleaning-хендлеров в обход заглушки `unknown` |
| 15503 | `unknown` | Хендлер нераспознанных сообщений |
| 15527 | `main` | Точка входа: инициализация пула БД, прав, фоновых задач и запуск polling |

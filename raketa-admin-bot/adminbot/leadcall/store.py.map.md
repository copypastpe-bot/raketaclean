# Карта функций: adminbot/leadcall/store.py

Заведена 2026-12-14 (задача 3 ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`: очередь
звонков — проверка перед звонком, «звоним до», снятие, дни «не звоним», пауза робота;
файл перешёл порог 500 строк — 544). Номера строк сняты по факту разбором файла.

| Строка | Имя | Назначение |
|---|---|---|
| 26 | `_PHONE10_SQL` | SQL: последние 10 цифр телефона из любого текста, иначе NULL |
| 31 | `_phone10` | Подставить выражение в `_PHONE10_SQL` |
| 39 | `_CANDIDATES_SQL` | Кандидаты обзвона из `public` с отсевом (стоп, отказ, клиент, заказ, сотрудник) |
| 76 | `_PRECALL_SQL` | Проверка перед звонком: первая причина — `staff`, `opt_out`, `stop`, `ordered` (заказ или проведённая уборка после постановки) |
| 102 | `_clean_name` | Имя лида; телефон в поле «имя» именем не считается |
| 111 | `load_candidates` | Все, кому можно звонить, склеенные по телефону (через `bot_pool`) |
| 122 | `precall_reason` | Почему номеру сейчас не звоним (через `bot_pool`, только чтение) или None |
| 133 | `LeadcallCampaign` (класс) | Кампания: предложение, «звоним до», проба, статус |
| 147 | `LeadcallDay` (класс) | Порция номеров (бывший заказ дня) с кампанией |
| 161 | `LeadcallCall` (класс) | Строка звонка для цикла: статус, кампания, проба, момент постановки |
| 177 | `LeadcallCrmCall` (класс) | Законченный звонок для записи в amoCRM |
| 193 | `CALLED_STATUSES` | Статусы «звонили» (Р-29) для запрета повторного звонка |
| 207 | `_campaign` | Строка базы → `LeadcallCampaign` |
| 214 | `_crm_call` | Строка базы → `LeadcallCrmCall` |
| 221 | `_call` | Строка базы → `LeadcallCall` |
| 231 | `PgLeadcallStore` (класс) | Своё состояние в схеме `adminbot`, через `own_pool` |
| 237 | `PgLeadcallStore.new_days` | Новые порции с кампаниями |
| 251 | `PgLeadcallStore.campaign` | Кампания по номеру |
| 260 | `PgLeadcallStore.called_phones` | Номера «звонили»: обычные строки `CALLED_STATUSES` |
| 272 | `PgLeadcallStore.plan_day` | Строки звонков и порция `planned` — одной транзакцией |
| 299 | `PgLeadcallStore.mark_rehearsed` | Порция разобрана в репетиции |
| 308 | `PgLeadcallStore.fail_day` | Порция не запущена: `failed` и причина |
| 319 | `PgLeadcallStore.active_call` | Звонок, который ещё идёт |
| 327 | `PgLeadcallStore.next_planned` | Следующая строка очереди кампаний `active`: пробные первыми, затем старшая порция и порядок строк |
| 339 | `PgLeadcallStore.last_started_at` | Момент последнего начатого звонка — для паузы между звонками |
| 343 | `PgLeadcallStore.autocall_busy` | Автозвонок сейчас кому-то звонит |
| 349 | `PgLeadcallStore.start_dialing` | Намерение позвонить — до команды АТС; только строке `planned` кампании `active` |
| 367 | `PgLeadcallStore.set_informer` | id автоинформатора в строку звонка |
| 373 | `PgLeadcallStore.wait_history` | Линия ответила — ждём историю АТС |
| 384 | `PgLeadcallStore.finish_call` | Итог звонка; нажавшему «1» — сделка в очередь |
| 400 | `PgLeadcallStore.fail_call` | Звонок не создан: `failed` и ошибка |
| 410 | `PgLeadcallStore.failed_in_a_row` | Последние N начатых звонков всех кампаний после снятия паузы — все `failed` |
| 423 | `PgLeadcallStore.unknown_in_a_row` | Последние N завершённых звонков после снятия паузы — все `unknown` |
| 456 | `PgLeadcallStore.skip_call` | Проверка не пустила: `planned` → `skipped` с причиной |
| 440 | `PgLeadcallStore.has_booking` | В календаре есть запись клиента на сегодня или позже, по любому телефону записи (Р-45) |
| 463 | `PgLeadcallStore.expire_campaigns` | «Звоним до» прошла: `planned` действующих кампаний → `expired` |
| 480 | `PgLeadcallStore.remove_stopped` | Кампания снята: её `planned` → `removed` |
| 493 | `PgLeadcallStore.is_skip_day` | Дата в списке «не звоним» |
| 499 | `PgLeadcallStore.active_pause` | Момент паузы робота, которую ещё не сняли; None — паузы нет |
| 505 | `PgLeadcallStore.pause` | Поставить паузу робота; False — пауза уже стоит |
| 513 | `PgLeadcallStore.waiting_count` | Сколько номеров ждёт: `planned` не снятых кампаний |
| 526 | `PgLeadcallStore.deals_without_note` | Сделка заведена, примечания ещё нет |
| 534 | `PgLeadcallStore.next_queued_deal` | Старшая строка очереди сделок без сделки |
| 542 | `PgLeadcallStore.last_deal_created_at` | Момент последней заведённой сделки |
| 547 | `PgLeadcallStore.save_deal` | Номер сделки сразу после создания |
| 554 | `PgLeadcallStore.pending_metka` | Линия ответила без «1», метки ещё нет |
| 563 | `PgLeadcallStore.set_crm_status` | Отметка сделки или метки и последняя ошибка |

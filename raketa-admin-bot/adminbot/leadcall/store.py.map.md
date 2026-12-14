# Карта функций: adminbot/leadcall/store.py

Заведена 2026-12-14 (задача 3 ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`: очередь
звонков — проверка перед звонком, «звоним до», снятие, дни «не звоним», пауза робота;
файл перешёл порог 500 строк — 544). Номера строк сняты по факту разбором файла.

| Строка | Имя | Назначение |
|---|---|---|
| 24 | `_PHONE10_SQL` | SQL: последние 10 цифр телефона из любого текста, иначе NULL |
| 29 | `_phone10` | Подставить выражение в `_PHONE10_SQL` |
| 37 | `_CANDIDATES_SQL` | Кандидаты обзвона из `public` с отсевом (стоп, отказ, клиент, заказ, сотрудник) |
| 73 | `_PRECALL_SQL` | Проверка перед звонком: первая причина — `staff`, `opt_out`, `stop`, `ordered` |
| 95 | `_clean_name` | Имя лида; телефон в поле «имя» именем не считается |
| 104 | `load_candidates` | Все, кому можно звонить, склеенные по телефону (через `bot_pool`) |
| 115 | `precall_reason` | Почему номеру сейчас не звоним (через `bot_pool`, только чтение) или None |
| 126 | `LeadcallCampaign` (класс) | Кампания: предложение, «звоним до», проба, статус |
| 140 | `LeadcallDay` (класс) | Порция номеров (бывший заказ дня) с кампанией |
| 154 | `LeadcallCall` (класс) | Строка звонка для цикла: статус, кампания, проба, момент постановки |
| 170 | `LeadcallCrmCall` (класс) | Законченный звонок для записи в amoCRM |
| 186 | `CALLED_STATUSES` | Статусы «звонили» (Р-29) для запрета повторного звонка |
| 200 | `_campaign` | Строка базы → `LeadcallCampaign` |
| 207 | `_crm_call` | Строка базы → `LeadcallCrmCall` |
| 214 | `_call` | Строка базы → `LeadcallCall` |
| 224 | `PgLeadcallStore` (класс) | Своё состояние в схеме `adminbot`, через `own_pool` |
| 230 | `PgLeadcallStore.new_days` | Новые порции с кампаниями |
| 244 | `PgLeadcallStore.campaign` | Кампания по номеру |
| 253 | `PgLeadcallStore.called_phones` | Номера «звонили»: обычные строки `CALLED_STATUSES` |
| 265 | `PgLeadcallStore.plan_day` | Строки звонков и порция `planned` — одной транзакцией |
| 292 | `PgLeadcallStore.mark_rehearsed` | Порция разобрана в репетиции |
| 301 | `PgLeadcallStore.fail_day` | Порция не запущена: `failed` и причина |
| 312 | `PgLeadcallStore.active_call` | Звонок, который ещё идёт |
| 320 | `PgLeadcallStore.next_planned` | Следующая строка очереди: пробные первыми, затем старшая порция и порядок строк |
| 328 | `PgLeadcallStore.last_started_at` | Момент последнего начатого звонка — для паузы между звонками |
| 332 | `PgLeadcallStore.autocall_busy` | Автозвонок сейчас кому-то звонит |
| 338 | `PgLeadcallStore.start_dialing` | Намерение позвонить — до команды АТС |
| 349 | `PgLeadcallStore.set_informer` | id автоинформатора в строку звонка |
| 355 | `PgLeadcallStore.wait_history` | Линия ответила — ждём историю АТС |
| 366 | `PgLeadcallStore.finish_call` | Итог звонка; нажавшему «1» — сделка в очередь |
| 382 | `PgLeadcallStore.fail_call` | Звонок не создан: `failed` и ошибка |
| 392 | `PgLeadcallStore.failed_in_a_row` | Последние N начатых звонков всех кампаний после снятия паузы — все `failed` |
| 405 | `PgLeadcallStore.unknown_in_a_row` | Последние N завершённых звонков после снятия паузы — все `unknown` |
| 422 | `PgLeadcallStore.skip_call` | Проверка не пустила: `planned` → `skipped` с причиной |
| 429 | `PgLeadcallStore.expire_campaigns` | «Звоним до» прошла: `planned` действующих кампаний → `expired` |
| 446 | `PgLeadcallStore.remove_stopped` | Кампания снята: её `planned` → `removed` |
| 459 | `PgLeadcallStore.is_skip_day` | Дата в списке «не звоним» |
| 465 | `PgLeadcallStore.active_pause` | Момент паузы робота, которую ещё не сняли; None — паузы нет |
| 471 | `PgLeadcallStore.pause` | Поставить паузу робота; False — пауза уже стоит |
| 479 | `PgLeadcallStore.waiting_count` | Сколько номеров ждёт: `planned` не снятых кампаний |
| 492 | `PgLeadcallStore.deals_without_note` | Сделка заведена, примечания ещё нет |
| 500 | `PgLeadcallStore.next_queued_deal` | Старшая строка очереди сделок без сделки |
| 508 | `PgLeadcallStore.last_deal_created_at` | Момент последней заведённой сделки |
| 513 | `PgLeadcallStore.save_deal` | Номер сделки сразу после создания |
| 520 | `PgLeadcallStore.pending_metka` | Линия ответила без «1», метки ещё нет |
| 529 | `PgLeadcallStore.set_crm_status` | Отметка сделки или метки и последняя ошибка |

# Карта функций: adminbot/leadcall/store.py

Заведена 2026-12-14 (задача 3 ТЗ `docs/plans/2026-12-14-таблица-обзвона.md`: очередь
звонков — проверка перед звонком, «звоним до», снятие, дни «не звоним», пауза робота;
файл перешёл порог 500 строк — 544). Номера строк сняты по факту разбором файла.

| Строка | Имя | Назначение |
|---|---|---|
| 24 | `_PHONE10_SQL` | SQL: последние 10 цифр телефона из любого текста, иначе NULL |
| 29 | `_phone10` | Подставить выражение в `_PHONE10_SQL` |
| 37 | `_CANDIDATES_SQL` | Кандидаты обзвона из `public` с отсевом (стоп, отказ, клиент, заказ, сотрудник) |
| 74 | `_PRECALL_SQL` | Проверка перед звонком: первая причина — `staff`, `opt_out`, `stop`, `ordered` (заказ или проведённая уборка после постановки) |
| 100 | `_clean_name` | Имя лида; телефон в поле «имя» именем не считается |
| 109 | `load_candidates` | Все, кому можно звонить, склеенные по телефону (через `bot_pool`) |
| 120 | `precall_reason` | Почему номеру сейчас не звоним (через `bot_pool`, только чтение) или None |
| 131 | `LeadcallCampaign` (класс) | Кампания: предложение, «звоним до», проба, статус |
| 145 | `LeadcallDay` (класс) | Порция номеров (бывший заказ дня) с кампанией |
| 159 | `LeadcallCall` (класс) | Строка звонка для цикла: статус, кампания, проба, момент постановки |
| 175 | `LeadcallCrmCall` (класс) | Законченный звонок для записи в amoCRM |
| 191 | `CALLED_STATUSES` | Статусы «звонили» (Р-29) для запрета повторного звонка |
| 205 | `_campaign` | Строка базы → `LeadcallCampaign` |
| 212 | `_crm_call` | Строка базы → `LeadcallCrmCall` |
| 219 | `_call` | Строка базы → `LeadcallCall` |
| 229 | `PgLeadcallStore` (класс) | Своё состояние в схеме `adminbot`, через `own_pool` |
| 235 | `PgLeadcallStore.new_days` | Новые порции с кампаниями |
| 249 | `PgLeadcallStore.campaign` | Кампания по номеру |
| 258 | `PgLeadcallStore.called_phones` | Номера «звонили»: обычные строки `CALLED_STATUSES` |
| 270 | `PgLeadcallStore.plan_day` | Строки звонков и порция `planned` — одной транзакцией |
| 297 | `PgLeadcallStore.mark_rehearsed` | Порция разобрана в репетиции |
| 306 | `PgLeadcallStore.fail_day` | Порция не запущена: `failed` и причина |
| 317 | `PgLeadcallStore.active_call` | Звонок, который ещё идёт |
| 325 | `PgLeadcallStore.next_planned` | Следующая строка очереди кампаний `active`: пробные первыми, затем старшая порция и порядок строк |
| 337 | `PgLeadcallStore.last_started_at` | Момент последнего начатого звонка — для паузы между звонками |
| 341 | `PgLeadcallStore.autocall_busy` | Автозвонок сейчас кому-то звонит |
| 347 | `PgLeadcallStore.start_dialing` | Намерение позвонить — до команды АТС; только строке `planned` кампании `active` |
| 365 | `PgLeadcallStore.set_informer` | id автоинформатора в строку звонка |
| 371 | `PgLeadcallStore.wait_history` | Линия ответила — ждём историю АТС |
| 382 | `PgLeadcallStore.finish_call` | Итог звонка; нажавшему «1» — сделка в очередь |
| 398 | `PgLeadcallStore.fail_call` | Звонок не создан: `failed` и ошибка |
| 408 | `PgLeadcallStore.failed_in_a_row` | Последние N начатых звонков всех кампаний после снятия паузы — все `failed` |
| 421 | `PgLeadcallStore.unknown_in_a_row` | Последние N завершённых звонков после снятия паузы — все `unknown` |
| 438 | `PgLeadcallStore.skip_call` | Проверка не пустила: `planned` → `skipped` с причиной |
| 445 | `PgLeadcallStore.expire_campaigns` | «Звоним до» прошла: `planned` действующих кампаний → `expired` |
| 462 | `PgLeadcallStore.remove_stopped` | Кампания снята: её `planned` → `removed` |
| 475 | `PgLeadcallStore.is_skip_day` | Дата в списке «не звоним» |
| 481 | `PgLeadcallStore.active_pause` | Момент паузы робота, которую ещё не сняли; None — паузы нет |
| 487 | `PgLeadcallStore.pause` | Поставить паузу робота; False — пауза уже стоит |
| 495 | `PgLeadcallStore.waiting_count` | Сколько номеров ждёт: `planned` не снятых кампаний |
| 508 | `PgLeadcallStore.deals_without_note` | Сделка заведена, примечания ещё нет |
| 516 | `PgLeadcallStore.next_queued_deal` | Старшая строка очереди сделок без сделки |
| 524 | `PgLeadcallStore.last_deal_created_at` | Момент последней заведённой сделки |
| 529 | `PgLeadcallStore.save_deal` | Номер сделки сразу после создания |
| 536 | `PgLeadcallStore.pending_metka` | Линия ответила без «1», метки ещё нет |
| 545 | `PgLeadcallStore.set_crm_status` | Отметка сделки или метки и последняя ошибка |

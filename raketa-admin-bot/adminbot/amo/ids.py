"""Константы amoCRM аккаунта raketacleancrm (id 29605198).

Значения проверены разведкой 2026-08-24 — `tgbot-v1/recon/01-amocrm.md`.
Меняются только вместе с перепроверкой в интерфейсе амо.
"""

# --- Воронки ---
PIPELINE_PRIMARY = 4482751          # Воронка первичной обработки
PIPELINE_REALIZATION = 4482787      # Воронка для реализации

# Галочка «заказ ведёт владелец»: пометка в карточке амо, по которой оба робота
# компании обходят сделку стороной. Живёт в CRM, а не в базе бота, потому что
# рабочий бот (tgbot-v1) в нашу базу не смотрит и смотреть не должен — общий
# язык у роботов только один, и это сама карточка сделки.
FIELD_OWNER_HANDLES = 1461165
PIPELINE_CARPETS = 4645519          # Ковры Кристал (v1 их НЕ трогает)
PIPELINE_CARPETS_LEGACY = 5215336   # Воронка ковров реализация — рудимент, тоже не трогаем

# Воронки, которые робот игнорирует при поиске сделки: ковровые (заказ из бота
# ковровым быть не может — ковры приходят только из Excel партнёра) и архивные.
PIPELINE_ARCHIVED = (4482808, 4781380, 7554370)
PIPELINES_IGNORED = frozenset((PIPELINE_CARPETS, PIPELINE_CARPETS_LEGACY, *PIPELINE_ARCHIVED))

# --- Служебные этапы (одинаковы во всех воронках) ---
STATUS_SUCCESS = 142                # успешный этап любой воронки
STATUS_CLOSED = 143                 # «Закрыто и не реализовано»
STATUSES_FINAL = frozenset((STATUS_SUCCESS, STATUS_CLOSED))

# «Неразобранное» есть в каждой воронке под своим id. Это сырой след обращения
# (пропущенный звонок, заявка с сайта): кандидат последней очереди.
STATUS_UNSORTED_PRIMARY = 41463532
STATUS_UNSORTED_REALIZATION = 41463829
STATUSES_UNSORTED = frozenset((STATUS_UNSORTED_PRIMARY, STATUS_UNSORTED_REALIZATION))

# --- Этапы воронки первичной обработки ---
PRIM_STAGE_NEW_LEAD = 41463535       # Новый лид
PRIM_STAGE_CORRESPONDENCE = 41463538  # Переписка
PRIM_STAGE_NO_CONTACT = 41463541      # Не было 1-го касания
PRIM_STAGE_DIALOG_DONE = 41463544     # Диалог состоялся
PRIM_STAGE_DIALOG = 43489399          # Ведем Диалог

# --- Этапы воронки реализации ---
REAL_STAGE_CREATED = 41463832       # Заказ оформлен
REAL_STAGE_CONFIRMED = 41463838     # Заказ подтвержден, Мастер назначен
REAL_STAGE_DONE = 41463964          # Заказ выполнен

# --- Кастомные поля сделки ---
FIELD_SERVICE = 271915              # Услуга (multiselect)
# Значения «Услуги», которые проставляет робот (по мастеру заказа, решение владельца №7).
# Взяты из боевого справочника полей 2026-08-25; в сделках бота встречаются именно они.
SERVICE_ENUM_FURNITURE = 933165     # «Чистка мебели» — Никита, Дмитрий
SERVICE_ENUM_CLEANING = 772345      # «Уборка» — Ольга
# Точные услуги из календаря (решение владельца 2026-08-26): запись называет
# предмет, и ставить общее «Чистка мебели» там, где известен матрас или ковролин,
# незачем. Диваны и кресла остаются общей «Чисткой мебели»: формы дивана
# (прямой / угловой / П-образный) в записи не видно, а выдумывать её нельзя.
SERVICE_ENUM_MATTRESS = 128971      # «Чистка матрасов»
SERVICE_ENUM_CARPETING = 128981     # «Чистка ковролина»
SERVICE_ENUM_RUG_HOME = 878959      # «чистка ковра на дому» — не ковры партнёра
SERVICE_ENUM_WINDOWS = 933169       # «Мойка окон»
SERVICE_ENUM_SOFA_PREMIUM = 878955  # «Диван премиум»
SERVICE_ENUM_OTHER = 128983         # «Другое» — нестандартные работы
SERVICE_ENUM_RUG_PICKUP = 878957    # «Ковер вывоз» — на фабрику своими силами, не «Кристалл»
SERVICE_ENUM_FACADES = 933167       # «Фасады/Вывески»
FIELD_SPECIALIST = 39243            # Специалист (multiselect): мастер, выполнявший заказ
# «Специалист» уборки — всегда Ольга Скоропашкина, кто бы ни был бригадиром
# (решение владельца 2026-09-10). Бригадир уходит в примечание сделки.
SPECIALIST_ENUM_CLEANING = 952251   # «Ольга Скоропашкина»
FIELD_ORDER_DATETIME = 18701        # Дата и время заказа (unix-время)
FIELD_ADDRESS = 18639               # Адрес
FIELD_PAYMENT_DATE = 18643          # Дата оплаты (тип date)
FIELD_PAYMENT_TYPE = 464605         # Вариант оплаты (select)
FIELD_CLIENT_TYPE = 1453545         # Тип клиента (select)
FIELD_SOURCE = 18781                # Источник сделки (select)
SOURCE_ENUM_WORD_OF_MOUTH = 235979  # «Сарафанное радио» — клиент пришёл впервые
SOURCE_ENUM_REPEAT = 235981         # «Повторный заказ» — у клиента уже были заказы в боте
SOURCE_ENUM_ACTIVE_SALE = 892307    # «Активная продажа» — сделка автообзвона (проверено 12.12)
FIELD_COMMENT = 18693               # Комментарий к заказу — заполнится на этапе календаря
FIELD_DISTRICT = 1453415            # Район города — тоже из календаря
# «Причина закрытия» — своё поле владельца (select), не встроенные «причины отказа»
# амо: те в аккаунте выключены. Значение ставит отмена по календарю; его же
# читает рабочий бот, чтобы написать клиенту (ТЗ 2026-09-10).
FIELD_CLOSE_REASON = 19215
CLOSE_REASON_ENUM_NO_NEED = 8299    # «Пропала потребность»

# «Вариант оплаты»: как способы оплаты бота ложатся на список амо
# (маппинг подтверждён владельцем 2026-08-25).
PAYMENT_ENUM_CASH = 235849          # Наличка
PAYMENT_ENUM_CARD = 235851          # Перевод на карту
PAYMENT_ENUM_ACQUIRING = 235853     # Эквайринг
PAYMENT_ENUM_ONLINE_CASH = 235855   # Онлайн-касса
PAYMENT_ENUM_WIRE = 235857          # Безнал
# Уборку можно оплатить подарочным сертификатом (клининг-контур, решение
# владельца 2026-09-10). У химчистки такого способа нет.
PAYMENT_ENUM_CERTIFICATE = 884545   # «Сертификат + деньги»

# «Тип клиента»
CLIENT_TYPE_COMPANY = 947089        # Юр лицо
CLIENT_TYPE_PERSON = 947091         # Физ лицо

# --- Кастомные поля контакта ---
# «Бонусные баллы» (numeric): автообзвон пишет туда 1000 ответившим без «1»
# (ТЗ 2026-12-12, задача 3).
FIELD_CONTACT_BONUS = 1407397

# --- Автозадачи ---
# Закрываем при проведении сделки (решение владельца №6).
TASK_TYPES_TO_CLOSE = frozenset((2270716, 2270737, 2270740, 2270743, 2301196))
# «Получить ОС» — закрываем ТОЛЬКО если клиент уже поставил оценку боту (решение №9).
TASK_TYPE_FEEDBACK = 2270746
TASK_TYPE_CONTACT = 1               # «Связаться» — стандартный тип amoCRM

# --- Ковровая воронка «Ковры Кристал» (прочитано из боевой CRM 2026-08-26) ---
CARPET_STAGE_UNSORTED = 42638824      # Неразобранное
CARPET_STAGE_HANDED_OVER = 42638827   # «Передано в работу (ВПО)» — ждёт результата партнёра
CARPET_STAGE_IN_WORK = 71292730       # Заказ в работе
CARPET_STAGE_DELIVERED = 142          # «Заказ доставлен» = успех воронки
CARPET_STAGE_REFUSED = 143            # «Закрыто и не реализовано»

# Ковровые заказы ищем только в действующей воронке: «Воронка ковров реализация»
# (PIPELINE_CARPETS_LEGACY) — рудимент, писать туда нельзя.
PIPELINES_IGNORED_CARPETS = frozenset((PIPELINE_CARPETS_LEGACY, *PIPELINE_ARCHIVED))

# Поля ковровой сделки
FIELD_CARPET_PICKUP = 1414101         # «Дата забора ковра»   ← колонка «Факт забор»
FIELD_CARPET_RETURN = 1414103         # «Дата возврата ковра» ← колонка «Факт сдача»
SERVICE_ENUM_CARPETS = 947369         # «Ковры КРИСТАЛ» в списке «Услуга»

# Группы «Услуги» (решение владельца 2026-09-30): по ним робот сверяет сделку
# с видом заказа. Значения, удалённые из справочника, ни в какую группу не входят
# и выбору сделки не мешают.
SERVICE_GROUP_HOME = "home"            # химчистка на дому у заказчика
SERVICE_GROUP_CLEANING = "cleaning"    # уборка
SERVICE_GROUP_CARPETS = "carpets"      # ковры партнёра «Кристалл», из календаря не приходят
SERVICE_GROUP_OTHER = "other"          # вывоз своими силами и нестандартные работы
SERVICE_GROUPS: dict[int, str] = {
    SERVICE_ENUM_FURNITURE: SERVICE_GROUP_HOME,
    SERVICE_ENUM_MATTRESS: SERVICE_GROUP_HOME,
    SERVICE_ENUM_CARPETING: SERVICE_GROUP_HOME,
    SERVICE_ENUM_RUG_HOME: SERVICE_GROUP_HOME,
    SERVICE_ENUM_SOFA_PREMIUM: SERVICE_GROUP_HOME,
    SERVICE_ENUM_CLEANING: SERVICE_GROUP_CLEANING,
    SERVICE_ENUM_WINDOWS: SERVICE_GROUP_CLEANING,
    SERVICE_ENUM_CARPETS: SERVICE_GROUP_CARPETS,
    SERVICE_ENUM_OTHER: SERVICE_GROUP_OTHER,
    SERVICE_ENUM_RUG_PICKUP: SERVICE_GROUP_OTHER,
    SERVICE_ENUM_FACADES: SERVICE_GROUP_OTHER,
}
SPECIALIST_ENUM_CARPETS = 947245      # «Кристал» в списке «Специалист»

# «Район города» (поле FIELD_DISTRICT): название из отчёта партнёра → значение списка.
DISTRICT_ENUMS = {
    "автозаводский": 946951, "советский": 946953, "сормовский": 946955,
    "ленинский": 946957, "нижегородский": 946959, "приокский": 946961,
    "канавинский": 946963, "московский": 946965, "анкудиновка": 946967,
    "новинки": 946969, "кстовский": 946971, "борский": 946973,
    "богородский": 946975, "дзержинский": 947035, "юридическое лицо": 946977,
}

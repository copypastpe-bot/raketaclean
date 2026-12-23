import asyncio, os, re, logging, html, random, json
import calendar
from decimal import Decimal, ROUND_DOWN
from datetime import date, datetime, timezone, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo
from aiogram import Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.types import (
    Message,
    CallbackQuery,
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ContentType,
)
from aiogram.filters import CommandStart, Command, CommandObject, StateFilter
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from typing import Mapping, Any, Sequence, Callable, List, Dict
import requests
from google.oauth2 import service_account
from google.auth.transport.requests import Request as GoogleRequest

# ===== FSM State Groups =====
class AdminMenuFSM(StatesGroup):
    root       = State()
    operations = State()  # подменю «Операции»
    cleaning   = State()  # подменю «Клининг»
    clients    = State()


class AdminClientsFSM(StatesGroup):
    find_wait_phone = State()
    view_client      = State()
    edit_wait_phone = State()
    edit_pick_field = State()
    edit_wait_value = State()


class AdminPayrollFSM(StatesGroup):
    waiting_master = State()
    waiting_start = State()
    waiting_end = State()


class IncomeFSM(StatesGroup):
    waiting_method = State()
    waiting_amount = State()
    waiting_comment = State()
    waiting_confirm = State()
    waiting_wire_choice = State()


class WireLinkFSM(StatesGroup):
    waiting_mode = State()
    waiting_entry = State()
    waiting_order = State()
    waiting_master_amount = State()
    waiting_confirm = State()


class ExpenseFSM(StatesGroup):
    waiting_amount = State()
    waiting_comment = State()
    waiting_category = State()
    waiting_owner = State()
    waiting_confirm = State()


class WithdrawFSM(StatesGroup):
    waiting_amount  = State()
    waiting_master  = State()
    waiting_comment = State()
    waiting_confirm = State()

class TxDeleteFSM(StatesGroup):
    waiting_date = State()
    waiting_pick = State()
    waiting_confirm = State()

class DividendFSM(StatesGroup):
    waiting_amount = State()
    waiting_owner = State()
    waiting_comment = State()
    waiting_confirm = State()

class InvestmentFSM(StatesGroup):
    waiting_amount = State()
    waiting_owner = State()
    waiting_comment = State()
    waiting_confirm = State()


class OrderDeleteFSM(StatesGroup):
    waiting_date = State()
    waiting_pick = State()
    waiting_confirm = State()


class AddMasterFSM(StatesGroup):
    waiting_tg_id = State()
    waiting_phone = State()
    waiting_name  = State()


class ReportsFSM(StatesGroup):
    waiting_root        = State()
    waiting_pick_master = State()
    waiting_pick_period = State()  # используется для мастеров (старый режим)
    waiting_period_start = State()
    waiting_period_end   = State()
from dotenv import load_dotenv

import asyncpg
from notifications import (
    PRE_SEND_OK,
    NotificationOutboxEntry,
    NotificationRules,
    NotificationWorker,
    PreSendVerdict,
    WahelpWebhookServer,
    cancel_pending_outbox,
    extract_provider_message_id,
    ensure_notification_schema,
    enqueue_notification,
    load_notification_rules,
    start_wahelp_webhook,
)
from notifications.amo_exchange import (
    WEEKLY_LEADS_PERIOD_DAYS,
    ExchangeDecision,
    ExistingClient,
    IncomingClient,
    decide_exchange,
    incoming_from_amo,
    is_weekly_leads_day,
    outcome_of_event,
    prefer_deal_fields,
)
from notifications.client_messaging import (
    AMO_PIPELINE_REALIZATION,
    AMO_STAGE_CONFIRMED,
    CANCEL_LETTER_EVENT,
    CANCEL_LETTER_MAX_AGE,
    CONFIRM_REQUEST_EVENT,
    PENDING_TTL_AFTER_ORDER,
    SILENCE_LIMIT,
    ConfirmationPlan,
    OrderDetails,
    child_deal_id,
    decide_on_answer,
    decide_on_reschedule,
    is_question_letter,
    letter_failure_words,
    letter_payload,
    decide_on_order,
    may_ask_question,
    order_from_lead,
    owner_handles,
    should_keep_waiting,
    owner_alert_text,
    parse_answer,
    pick_realization_deal,
    plan_confirmation,
    prefer_deal_details,
    should_call_owner,
    should_move_deal,
    should_notify_cancel,
    should_report_unasked,
)
from notifications.amocrm_api import (
    AmoCRMAPIAuthError,
    AmoCRMAPIClient,
    AmoCRMAPIError,
    AmoCRMAPIRateLimitError,
    build_lead_link,
    extract_event_entity_id,
    normalize_lead,
)
from notifications.amocrm_unsorted import (
    KIND_MESSAGE as UNSORTED_KIND_MESSAGE,
    OPEN_LEAD_BUTTON_TEXT,
    UnsortedCard,
    build_unsorted_card,
    done_button_text,
    first_send_at,
    next_reminder_at,
    render_card_text,
    unsorted_kind,
)
# Под другими именами: `first_send_at` и `next_reminder_at` уже взяты из amocrm_unsorted.
from notifications.order_close_reminder import (
    LOOKBACK_DAYS as ORDER_CLOSE_LOOKBACK_DAYS,
    SNOOZE_BUTTON_TEXT as ORDER_CLOSE_SNOOZE_BUTTON_TEXT,
    first_send_at as order_close_first_send_at,
    in_window as order_close_in_window,
    next_reminder_at as order_close_next_reminder_at,
    render_done_text as order_close_done_text,
    render_snoozed_text as order_close_snoozed_text,
    render_text as order_close_text,
    snooze_until as order_close_snooze_until,
)
from expense_categories import EXPENSE_CATEGORIES, normalize_expense_category, suggest_expense_category
from telegram_transport import TelegramIPFallbackResolver
from cleaning.schema import ensure_cleaning_schema
from cleaning.handlers import (
    cleaning_balance_cmd,
    cleaning_client_lookup_start,
    cleaning_main_kb,
    foreman_expense_start,
    router as cleaning_router,
    start_cash_add,
    start_cash_move,
    start_cleaning_dividend,
    start_cleaning_order,
)
from cleaning.format import format_order_provided_alert as _format_cleaning_order_provided_alert
from cleaning.notify import send_cleaning_money_flow
from crm import (
    ChannelKind,
    ClientContact,
    DailySendLimitReached,
    WahelpAPIError,
    is_channel_allowed_for_event,
    send_via_channel,
    send_with_rules,
    set_missing_messenger_logger,
)
# Флаги каналов (MAX2_CHANNEL_ENABLED и др.) читаются через модуль в момент вызова,
# не копией: тесты подменяют их в wahelp_dispatcher и last_channel.
from crm import last_channel, wahelp_dispatcher
from loyalty.burn_warning import due_burns, warning_window
from loyalty.leadcall import apply_leadcall_bonus, apply_leadcall_stop
from loyalty.ledger import compute_state, next_burn
from loyalty.store import LedgerLoadError, apply_manual_bonus, load_ledger, settle_client

# Проверка формата телефона: допускаем +7XXXXXXXXXX, 8XXXXXXXXXX или 9XXXXXXXXX
# Разрешаем пробелы, дефисы и скобки в пользовательском вводе

def is_valid_phone_format(s: str) -> bool:
    d = re.sub(r"[^0-9]", "", s or "")  # оставляем только цифры
    # 11 цифр и начинается с 7 или 8 — ок; 10 цифр и начинается с 9 — ок
    return (len(d) == 11 and d[0] in ("7", "8")) or (len(d) == 10 and d[0] == "9")


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or str(default)).strip())
    except Exception:
        return default


load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
DB_DSN = os.getenv("DB_DSN")
if not BOT_TOKEN: raise RuntimeError("BOT_TOKEN is not set")
if not DB_DSN:    raise RuntimeError("DB_DSN is not set")
ADMIN_TG_IDS: set[int] = set()
_admin_ids_env = os.getenv("ADMIN_TG_IDS", "") or os.getenv("ADMIN_IDS", "")
for part in re.split(r"[ ,;]+", _admin_ids_env.strip()):
    if part.isdigit():
        ADMIN_TG_IDS.add(int(part))

# chat ids for notifications (2 чата: «Заказы подтверждения» и «Ракета деньги»)
ORDERS_CONFIRM_CHAT_ID = int(os.getenv("ORDERS_CONFIRM_CHAT_ID", "0") or "0")  # Заказы подтверждения (в т.ч. З/П)
MONEY_FLOW_CHAT_ID     = int(os.getenv("MONEY_FLOW_CHAT_ID", "0") or "0")      # «Ракета деньги»
LOGS_CHAT_ID           = int(os.getenv("LOGS_CHAT_ID", "0") or "0")
JENYA_CARD_CHAT_ID     = int(os.getenv("JENYA_CARD_CHAT_ID", "0") or "0")
JENYA_CARD_INITIAL_BALANCE = Decimal(os.getenv("JENYA_CARD_INITIAL_BALANCE", "0") or "0")
WAHELP_WEBHOOK_HOST = os.getenv("WAHELP_WEBHOOK_HOST", "0.0.0.0")
WAHELP_WEBHOOK_PORT = int(os.getenv("WAHELP_WEBHOOK_PORT", "0") or "0")
WAHELP_WEBHOOK_TOKEN = os.getenv("WAHELP_WEBHOOK_TOKEN")
AMOCRM_API_BASE = (os.getenv("AMOCRM_API_BASE") or "").strip().rstrip("/")
AMOCRM_API_TOKEN = (os.getenv("AMOCRM_API_TOKEN") or "").strip()
AMOCRM_PIPELINE_ID = _env_int("AMOCRM_PIPELINE_ID", 0)
AMOCRM_POLL_INTERVAL_SEC = max(10, _env_int("AMOCRM_POLL_INTERVAL_SEC", 30))
AMOCRM_LOOKBACK_MINUTES = max(1, _env_int("AMOCRM_LOOKBACK_MINUTES", 30))
# Автообмен amoCRM -> база бота. Умолчания намеренно осторожные: функция
# выключена, а если её включат — сперва репетиция, без единой записи в базу.
AMOCRM_EXCHANGE_ENABLED = _env_int("AMOCRM_EXCHANGE_ENABLED", 0) == 1
AMOCRM_EXCHANGE_DRY_RUN = _env_int("AMOCRM_EXCHANGE_DRY_RUN", 1) == 1
# Раз в 10 минут: клиента почти всегда заводит сам робот, когда проводит
# сделку. Опрос остаётся страховкой для того, что оформили мимо него —
# заявка с сайта, звонок, сделка руками владельца.
AMOCRM_EXCHANGE_INTERVAL_SEC = max(60, _env_int("AMOCRM_EXCHANGE_INTERVAL_SEC", 600))
# Разговор с клиентом до работы: подтверждение заказа и вопрос за сутки.
# Умолчания такие же осторожные: выключено, а включат — сперва репетиция,
# в которой клиенту не уходит ни одного письма.
CLIENT_MESSAGING_ENABLED = _env_int("CLIENT_MESSAGING_ENABLED", 0) == 1
CLIENT_MESSAGING_DRY_RUN = _env_int("CLIENT_MESSAGING_DRY_RUN", 1) == 1
CLIENT_MESSAGING_INTERVAL_SEC = max(60, _env_int("CLIENT_MESSAGING_INTERVAL_SEC", 600))
# Ночная тишина (решение владельца 13.10): с 20:00 до 10:00 МСК письмо клиенту
# из очереди ждёт 10:00. Ответы на сообщение клиента идут сразу. Включено
# по умолчанию; часы — константы в `notifications/quiet_hours.py`.
CLIENT_QUIET_HOURS_ENABLED = _env_int("CLIENT_QUIET_HOURS_ENABLED", 1) == 1
SHEETS_CREDENTIALS_PATH = os.getenv("GOOGLE_SHEETS_CREDENTIALS", "docs/Sheets.json")
TEXTS_SHEET_ID = os.getenv("TEXTS_SHEET_ID")
TEXTS_PROMO_RANGE = os.getenv("TEXTS_PROMO_RANGE", "promo!A:C")
TEXTS_BDAY_RANGE = os.getenv("TEXTS_BDAY_RANGE", "birthday!A:C")
TELEGRAM_PROXY_URL = (os.getenv("TELEGRAM_PROXY_URL") or "").strip()
TELEGRAM_API_IP = (os.getenv("TELEGRAM_API_IP") or "").strip()
TELEGRAM_API_IPS_RAW = (os.getenv("TELEGRAM_API_IPS") or "").strip()
TELEGRAM_IP_PROBE_TIMEOUT_SEC = float(os.getenv("TELEGRAM_IP_PROBE_TIMEOUT_SEC", "1.5") or "1.5")
TELEGRAM_IP_RECHECK_SEC = float(os.getenv("TELEGRAM_IP_RECHECK_SEC", "30") or "30")
CLIENT_BOT_HEALTH_SERVICE_KEY = (os.getenv("CLIENT_BOT_HEALTH_SERVICE_KEY") or "telegram-bot-client").strip()
CLIENT_BOT_HEALTH_DISPLAY_NAME = (
    os.getenv("CLIENT_BOT_HEALTH_DISPLAY_NAME") or "Клиентский Telegram бот"
).strip()
CLIENT_BOT_HEALTHCHECK_INTERVAL_SEC = int(
    os.getenv("CLIENT_BOT_HEALTHCHECK_INTERVAL_SEC", "60") or "60"
)
CLIENT_BOT_HEALTH_MAX_AGE_SEC = int(
    os.getenv("CLIENT_BOT_HEALTH_MAX_AGE_SEC", "300") or "300"
)
# Свой пульс рабочего бота (ТЗ 2026-09-18 «оповещения», задача 6): раз в
# минуту отмечается «я жив» в той же таблице service_heartbeats, которую уже
# читает check_client_bot_health для клиентского бота — формат тот же самый,
# только service_key другой, чтобы сторож (raketa-notify/notifyd/watchdog.py)
# мог проверить оба пульса одним и тем же запросом. Свой выключатель, по
# умолчанию ВЫКЛЮЧЕН (правило проекта) — по «Порядку выката» ТЗ включается
# вместе со сторожем, отдельным шагом.
SERVICE_HEARTBEAT_ENABLED = _env_int("SERVICE_HEARTBEAT_ENABLED", 0) == 1
SERVICE_HEARTBEAT_SERVICE_KEY = (
    os.getenv("SERVICE_HEARTBEAT_SERVICE_KEY") or "telegram-bot-worker"
).strip()
SERVICE_HEARTBEAT_DISPLAY_NAME = (
    os.getenv("SERVICE_HEARTBEAT_DISPLAY_NAME") or "Рабочий бот (заказы)"
).strip()
SERVICE_HEARTBEAT_INTERVAL_SEC = max(30, _env_int("SERVICE_HEARTBEAT_INTERVAL_SEC", 60))
# Дозаполнение адреса заказа/клиента из связки админ-бота с CRM (ТЗ 2026-09-16
# «адреса до конца», задача 4). Раз в минуту, глубина — неделя: заказы старше
# решает владелец руками.
ADDRESS_BACKFILL_INTERVAL_SEC = max(30, _env_int("ADDRESS_BACKFILL_INTERVAL_SEC", 60))
ADDRESS_BACKFILL_LOOKBACK_DAYS = 7
# Очередь отчёта в чат и сообщения о деньгах: обе рассылки ждут связку с CRM
# (та же adminbot.amo_links/cleaning_links) и уходят с адресом либо без него,
# если связка не появилась за отведённое время (ТЗ 2026-09-16, задача 5).
PENDING_ORDER_REPORTS_INTERVAL_SEC = max(15, _env_int("PENDING_ORDER_REPORTS_INTERVAL_SEC", 60))
DEAL_LINK_WAIT_TIMEOUT_SEC = max(60, _env_int("DEAL_LINK_WAIT_TIMEOUT_SEC", 1800))
# Выбор записи календаря после телефона в сценарии «🧾 Заказ» (ТЗ «цепочка
# заказа» 2026-09-22, задача 9): при двух и более открытых записях на один
# номер за сегодня/вчера мастер выбирает, какую проводит, и заказ уезжает
# в базу со ссылкой на запись/сделку (adminbot.calendar_jobs, задача 8 того
# же ТЗ). По умолчанию выключено — бот в представление не смотрит вовсе.
ORDER_CALENDAR_PICK = _env_int("ORDER_CALENDAR_PICK", 0) == 1
# Карточки «Неразобранного» amoCRM админам (ТЗ docs/plans/2026-09-23-amo-unsorted-cards.md):
# опрос заводит дело на каждую новую запись, отдельный цикл раз в минуту рассылает
# карточку обоим админам и напоминает раз в час, пока кто-то не нажмёт кнопку.
# По умолчанию выключено: записи только отмечаются пропущенными, дел и рассылки нет.
AMOCRM_UNSORTED_CARDS = _env_int("AMOCRM_UNSORTED_CARDS", 0) == 1
# Карточки на сообщения (звонки — только под AMOCRM_UNSORTED_CARDS). Решение владельца
# 2026-11-30: не нужны, переписку ведёт другая служба. Выключено: сообщение отмечается
# пропущенным, открытые дела по сообщениям рассылка закрывает видом «✅ Ответил».
AMOCRM_UNSORTED_MESSAGES = _env_int("AMOCRM_UNSORTED_MESSAGES", 0) == 1
UNSORTED_CARDS_DISPATCH_INTERVAL_SEC = 60
UNSORTED_DONE_CB_PREFIX = "unsorted_done:"
# Сторож проведения заказов (ТЗ docs/plans/2026-10-13-order-close-reminder.md):
# запись-заказ в календаре есть, а заказа в боте нет — раз в 5 минут напоминание
# в «Заказы подтверждения» (ORDERS_CONFIRM_CHAT_ID) и «Ракета чат сотрудников»
# (STAFF_CHAT_ID, 0 — туда не слать) с кнопкой «Напомнить завтра».
# По умолчанию выключено: ни строк, ни сообщений.
ORDER_CLOSE_REMINDER_ENABLED = _env_int("ORDER_CLOSE_REMINDER_ENABLED", 0) == 1
STAFF_CHAT_ID = _env_int("STAFF_CHAT_ID", 0)
ORDER_CLOSE_REMINDER_INTERVAL_SEC = 300
ORDER_CLOSE_SNOOZE_CB_PREFIX = "order_close_snooze:"
# Кнопка «Я уже перезвонил» робота автозвонка (ТЗ docs/plans/2026-10-23-autocall-manager-button.md):
# сообщение с ней шлёт менеджеру админ-бот ключом рабочего бота, нажатие приходит сюда.
# Тот же префикс собирает кнопку в админ-боте — менять только вместе. Выключателя
# здесь нет: кнопка появляется, только когда её включил админ-бот.
AUTOCALL_CALLED_CB_PREFIX = "autocall_called:"
# Предупреждение клиенту за 5 дней до сгорания бонусов, 15:00 МСК (Р-15,
# ТЗ docs/plans/2026-12-11-бонусы-предупреждение.md). Выключено: задача только
# отмечает запуск — после включения первый день пишет ровно «через 5 дней».
BONUS_BURN_WARNINGS_ENABLED = _env_int("BONUS_BURN_WARNINGS_ENABLED", 0) == 1
# Автообзвон лидов (Р-20, ТЗ docs/plans/2026-12-12-автообзвон-лидов.md, задача 4):
# раз в минуту итоги звонков админ-бота — «1» → карточка и 1000 бонусов,
# «2» → «стоп» лиду. Выключено: цикл не запускается.
LEADCALL_APPLY_ENABLED = _env_int("LEADCALL_APPLY_ENABLED", 0) == 1
LEADCALL_APPLY_INTERVAL_SEC = 60

# env rules
MIN_CASH = Decimal(os.getenv("MIN_CASH", "2500"))
BONUS_RATE = Decimal(os.getenv("BONUS_RATE_PERCENT", "5")) / Decimal(100)
MAX_BONUS_RATE = Decimal(os.getenv("MAX_BONUS_SPEND_RATE_PERCENT", "50")) / Decimal(100)
FUEL_PAY = Decimal(os.getenv("FUEL_PAY", "150"))
MASTER_PER_3000 = Decimal(os.getenv("MASTER_RATE_PER_3000", "1000"))
UPSELL_PER_3000 = Decimal(os.getenv("UPSELL_RATE_PER_3000", "500"))

MOSCOW_TZ = ZoneInfo("Europe/Moscow")
BONUS_BIRTHDAY_VALUE = Decimal("300")
PROMO_BONUS_VALUE = 200
PROMO_REMINDER_FIRST_GAP_MONTHS = 8
PROMO_REMINDER_SECOND_GAP_MONTHS = 2
PROMO_RANDOM_DELAY_RANGE = (60, 3600)
PROMO_BONUS_TTL_DAYS = 365
PROMO_DAILY_LIMIT = int(os.getenv("PROMO_DAILY_LIMIT", "30"))
WAHELP_CLIENTS_MAX_ENABLED = (os.getenv("WAHELP_CLIENTS_MAX_ENABLED", "1") or "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
LEADS_PROMO_CAMPAIGN = os.getenv("LEADS_PROMO_CAMPAIGN", "week1")
LEADS_MAX_PER_DAY = int(os.getenv("LEADS_MAX_PER_DAY", "20"))
LEADS_RATE_LIMIT_INTERVAL = int(os.getenv("LEADS_RATE_LIMIT_INTERVAL", 60))  # legacy env; random interval is used instead
LEADS_SEND_START_HOUR = 14  # MSK
LEADS_MIN_INTERVAL_SEC = 60
LEADS_MAX_INTERVAL_SEC = 600
CHANNEL_ALIAS_TO_KIND: dict[str, ChannelKind] = {
    "clients_tg": "clients_tg",
    "clients_telegram": "clients_tg",
    "clients_wa": "clients_wa",
    "clients_whatsapp": "clients_wa",
    "clients_max": "clients_max",
    "clients_max2": "clients_max2",
    "leads": "leads",
}
CHANNEL_UUID_TO_KIND: dict[str, ChannelKind] = {}
for _env_name, _kind in (
    ("WAHELP_CLIENTS_CHANNEL_UUID", "clients_tg"),
    ("WAHELP_CLIENTS_WA_CHANNEL_UUID", "clients_wa"),
    ("WAHELP_CLIENTS_MAX_CHANNEL_UUID", "clients_max"),
    ("WAHELP_CLIENTS_MAX2_CHANNEL_UUID", "clients_max2"),
    ("WAHELP_LEADS_CHANNEL_UUID", "leads"),
):
    _uuid = (os.getenv(_env_name) or "").strip().lower()
    if _uuid:
        CHANNEL_UUID_TO_KIND[_uuid] = _kind
# Номер канала Wahelp → вид (Р-36). Во входящих Wahelp присылает номер канала
# (`channel_id`), а не его uuid. «Лидов» здесь нет: их WhatsApp — тот же канал,
# что у клиентов, и по номеру он клиентский.
CHANNEL_NUMBER_TO_KIND: dict[str, ChannelKind] = {}
for _env_name, _kind in (
    ("WAHELP_CLIENTS_CHANNEL_NUMBER", "clients_tg"),
    ("WAHELP_CLIENTS_WA_CHANNEL_NUMBER", "clients_wa"),
    ("WAHELP_CLIENTS_MAX_CHANNEL_NUMBER", "clients_max"),
    ("WAHELP_CLIENTS_MAX2_CHANNEL_NUMBER", "clients_max2"),
):
    _number = (os.getenv(_env_name) or "").strip()
    if _number:
        CHANNEL_NUMBER_TO_KIND[_number] = _kind
# Робот crm-agent: где клиент писал последним (Р-41, Р-42). Выключатель —
# LAST_CHANNEL_LOOKUP_ENABLED в crm/last_channel.py.
CRM_AGENT_LOOKUP_URL = (os.getenv("CRM_AGENT_LOOKUP_URL") or "").strip()
CRM_AGENT_LOOKUP_KEY = (os.getenv("CRM_AGENT_LOOKUP_KEY") or "").strip()
MARKETING_LOG_CHAT_ID = int(os.getenv("MARKETING_LOG_CHAT_ID", "-1005025733003"))
MAX_ORDER_MASTERS = 5
BDAY_TEMPLATE_KEYS = (
    "birthday_congrats_variant_1",
    "birthday_congrats_variant_2",
    "birthday_congrats_variant_3",
)
DIVIDEND_METHOD = "Дивиденды"
DIVIDEND_COMMENT_PREFIX = "[DIV]"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _parse_telegram_api_ips() -> list[str]:
    raw: list[str] = []
    if TELEGRAM_API_IP:
        raw.append(TELEGRAM_API_IP)
    if TELEGRAM_API_IPS_RAW:
        raw.extend(part.strip() for part in re.split(r"[,\s;]+", TELEGRAM_API_IPS_RAW) if part.strip())
    seen: set[str] = set()
    ordered: list[str] = []
    for ip in raw:
        if ip not in seen:
            seen.add(ip)
            ordered.append(ip)
    return ordered


TELEGRAM_API_IP_POOL = _parse_telegram_api_ips()


def _build_telegram_session() -> AiohttpSession:
    session = AiohttpSession(proxy=TELEGRAM_PROXY_URL or None)
    if TELEGRAM_API_IP_POOL:
        session._connector_init["resolver"] = TelegramIPFallbackResolver(
            TELEGRAM_API_IP_POOL,
            probe_timeout=TELEGRAM_IP_PROBE_TIMEOUT_SEC,
            recheck_sec=TELEGRAM_IP_RECHECK_SEC,
        )
        session._connector_init["ttl_dns_cache"] = 0
    return session


def _make_telegram_bot(token: str) -> Bot:
    return Bot(token=token, session=_build_telegram_session())


bot = _make_telegram_bot(BOT_TOKEN)
dp = Dispatcher()
dp.include_router(cleaning_router)

_texts_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
TEXTS_CACHE_TTL_SEC = 900


def _google_access_token() -> str:
    if not TEXTS_SHEET_ID or not Path(SHEETS_CREDENTIALS_PATH).exists():
        raise RuntimeError("Sheets credentials or sheet id not configured")
    creds = service_account.Credentials.from_service_account_file(
        SHEETS_CREDENTIALS_PATH,
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    if not creds.valid:
        creds.refresh(GoogleRequest())
    return creds.token


def _fetch_sheet_rows(range_name: str) -> list[list[str]]:
    cache_key = f"{TEXTS_SHEET_ID}:{range_name}"
    now_ts = datetime.now(timezone.utc).timestamp()
    cached = _texts_cache.get(cache_key)
    if cached and cached[0] > now_ts:
        return cached[1]
    token = _google_access_token()
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{TEXTS_SHEET_ID}/values/{range_name}"
    resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    rows: list[list[str]] = data.get("values") or []
    _texts_cache[cache_key] = (now_ts + TEXTS_CACHE_TTL_SEC, rows)
    return rows


def _parse_sheet_texts(rows: list[list[str]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for row in rows[1:]:  # skip header
        if len(row) < 2:
            continue
        type_val = row[0].strip() if len(row) >= 1 else ""
        text_val = row[1].strip()
        date_val = row[2].strip() if len(row) >= 3 else ""
        if not text_val:
            continue
        results.append({"type": type_val, "text": text_val, "date": date_val})
    if not results:
        return results
    # фильтруем по самой свежей дате, если указан столбец
    dates = [r["date"] for r in results if r.get("date")]
    if dates:
        latest = max(dates)
        results = [r for r in results if r.get("date") == latest]
    return results


def get_promo_texts() -> list[str]:
    if not TEXTS_SHEET_ID:
        return []
    try:
        rows = _fetch_sheet_rows(TEXTS_PROMO_RANGE)
        parsed = _parse_sheet_texts(rows)
        return [p["text"] for p in parsed if p.get("text")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch promo texts from Sheets: %s", exc)
        return []


def get_birthday_texts() -> list[str]:
    if not TEXTS_SHEET_ID:
        return []
    try:
        rows = _fetch_sheet_rows(TEXTS_BDAY_RANGE)
        parsed = _parse_sheet_texts(rows)
        return [p["text"] for p in parsed if p.get("text")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch birthday texts from Sheets: %s", exc)
        return []


async def _log_missing_messenger(contact: ClientContact, channel: ChannelKind, reason: str) -> None:
    return


set_missing_messenger_logger(_log_missing_messenger)

BASE_DIR = Path(__file__).resolve().parent
NOTIFICATION_RULES_PATH = BASE_DIR / "docs" / "notification_rules.json"

notification_rules: NotificationRules | None = None
notification_worker: NotificationWorker | None = None
last_channel_client: last_channel.LastChannelClient | None = None  # один на процесс: в нём счёт сбоев
wahelp_webhook: WahelpWebhookServer | None = None
wire_reminder_task: asyncio.Task | None = None
leads_promo_task: asyncio.Task | None = None
rewash_counter_task: asyncio.Task | None = None
dead_channels_cleanup_task: asyncio.Task | None = None
exchange_task: asyncio.Task | None = None          # обмен amoCRM -> база бота
weekly_leads_task: asyncio.Task | None = None      # понедельничные лиды из amoCRM
client_messaging_task: asyncio.Task | None = None  # письма клиенту до работы
confirmation_watch_task: asyncio.Task | None = None  # сторож молчунов
reschedule_watch_task: asyncio.Task | None = None    # обход переносов заказа
unasked_watch_task: asyncio.Task | None = None       # сторож незаданных вопросов
deferred_retry_task: asyncio.Task | None = None      # добор заказов без дочерней сделки
client_bot_health_task: asyncio.Task | None = None
amocrm_api_task: asyncio.Task | None = None
address_backfill_task: asyncio.Task | None = None  # дозаполнение адреса из связки админ-бота
pending_order_reports_task: asyncio.Task | None = None  # отложенный отчёт и сообщение о деньгах
own_heartbeat_task: asyncio.Task | None = None      # пульс рабочего бота (оповещения, задача 6)
unsorted_cards_task: asyncio.Task | None = None     # карточки «Неразобранного» админам
order_close_task: asyncio.Task | None = None        # сторож проведения заказов
leadcall_apply_task: asyncio.Task | None = None     # итоги автообзвона лидов
BONUS_CHANGE_NOTIFICATIONS_ENABLED = False

# === Ignore group/supergroup/channel updates; work only in private chats ===
from aiogram import BaseMiddleware

class IgnoreNonPrivateMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        chat = data.get("event_chat")
        # Исключение — кнопка «Напомнить завтра» сторожа проведения заказов: она
        # живёт в рабочих чатах (группах), нажимать может любой в чате. Только
        # нажатия с её префиксом; сообщения и прочие кнопки из групп глушатся.
        if isinstance(event, CallbackQuery) and (event.data or "").startswith(
            ORDER_CLOSE_SNOOZE_CB_PREFIX
        ):
            return await handler(event, data)
        # If event has no chat (rare), or chat is not private — swallow
        if chat and getattr(chat, "type", None) != "private":
            return
        return await handler(event, data)

# Apply to all message & callback updates
dp.message.middleware(IgnoreNonPrivateMiddleware())
dp.callback_query.middleware(IgnoreNonPrivateMiddleware())

pool: asyncpg.Pool | None = None
daily_reports_task: asyncio.Task | None = None
birthday_task: asyncio.Task | None = None
bonus_correction_task: asyncio.Task | None = None
bonus_burn_warning_task: asyncio.Task | None = None
promo_task: asyncio.Task | None = None
sent_retry_task: asyncio.Task | None = None


async def _try_enqueue_notification(
    conn: asyncpg.Connection,
    *,
    event_key: str,
    client_id: int,
    payload: Mapping[str, object],
    scheduled_at: datetime | None = None,
) -> None:
    if notification_rules is None:
        return
    try:
        await enqueue_notification(
            conn,
            notification_rules,
            event_key=event_key,
            client_id=client_id,
            payload=payload,
            scheduled_at=scheduled_at,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to enqueue notification %s for client %s: %s",
            event_key,
            client_id,
            exc,
        )


def _format_expire_label(value: datetime | date | None) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        dt_local = value.astimezone(MOSCOW_TZ)
    else:
        dt_local = datetime.combine(value, time(), tzinfo=MOSCOW_TZ)
    return dt_local.strftime("%d.%m.%Y")


async def _get_next_bonus_expire_date(conn: asyncpg.Connection, client_id: int) -> datetime | None:
    # По остаткам журнала: потраченное начисление со сроком датой сгорания не считается.
    try:
        rows = await load_ledger(conn, client_id)
    except LedgerLoadError as exc:
        # Р-12 п. 6: битая строка не роняет письмо — даты просто нет.
        logger.warning("Дата сгорания бонусов не посчитана: %s", exc)
        return None
    upcoming = next_burn(compute_state(rows, datetime.now(timezone.utc)))
    return upcoming[1] if upcoming else None


async def ensure_promo_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE clients
        ADD COLUMN IF NOT EXISTS promo_opt_out boolean NOT NULL DEFAULT false;
        """
    )
    await conn.execute(
        """
        ALTER TABLE clients
        ADD COLUMN IF NOT EXISTS promo_opt_out_at timestamptz;
        """
    )
    await conn.execute(
        """
        ALTER TABLE clients
        ADD COLUMN IF NOT EXISTS last_bday_template smallint NOT NULL DEFAULT 0;
        """
    )
    await conn.execute(
        """
        ALTER TABLE leads
        ADD COLUMN IF NOT EXISTS promo_last_sent_at timestamptz,
        ADD COLUMN IF NOT EXISTS promo_stop boolean NOT NULL DEFAULT false,
        ADD COLUMN IF NOT EXISTS promo_stop_at timestamptz,
        ADD COLUMN IF NOT EXISTS promo_last_campaign text,
        ADD COLUMN IF NOT EXISTS promo_last_variant smallint
        """
    )
    await conn.execute(
        """
        ALTER TABLE leads
        ADD COLUMN IF NOT EXISTS wahelp_user_id_leads bigint,
        ADD COLUMN IF NOT EXISTS wahelp_requires_connection boolean NOT NULL DEFAULT false
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lead_logs (
            id bigserial PRIMARY KEY,
            lead_id bigint NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
            campaign text NOT NULL,
            variant smallint,
            wahelp_message_id text,
            status text NOT NULL,
            sent_at timestamptz,
            delivered_at timestamptz,
            read_at timestamptz,
            failed_at timestamptz,
            last_status_payload jsonb,
            response_kind text,
            response_text text,
            response_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT NOW(),
            updated_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_lead_logs_message ON lead_logs(wahelp_message_id) WHERE wahelp_message_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_lead_logs_campaign ON lead_logs(campaign);
        """
    )
    await conn.execute(
        """
        ALTER TABLE lead_logs
        ADD COLUMN IF NOT EXISTS last_status_payload jsonb,
        ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT NOW();
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS promo_reengagements (
            client_id integer PRIMARY KEY REFERENCES clients(id) ON DELETE CASCADE,
            last_variant_sent smallint NOT NULL DEFAULT 0,
            last_sent_at timestamptz,
            next_send_at timestamptz,
            responded_at timestamptz,
            response_kind text
        );
        """
    )
    await conn.execute(
        """
        ALTER TABLE promo_reengagements
        ADD COLUMN IF NOT EXISTS response_kind text;
        """
    )


async def ensure_daily_job_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS daily_job_runs (
            job_name text PRIMARY KEY,
            last_run timestamptz NOT NULL
        );
        """
    )


async def ensure_service_heartbeat_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS service_heartbeats (
            service_key text PRIMARY KEY,
            display_name text NOT NULL,
            status text NOT NULL DEFAULT 'starting',
            last_seen_at timestamptz NOT NULL DEFAULT NOW(),
            last_ok_at timestamptz,
            last_error text,
            alert_open boolean NOT NULL DEFAULT FALSE,
            last_alerted_at timestamptz,
            last_recovered_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT NOW(),
            updated_at timestamptz NOT NULL DEFAULT NOW(),
            CONSTRAINT service_heartbeats_status_check
                CHECK (status IN ('starting', 'ok', 'error'))
        );
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS display_name text;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'starting';
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS last_seen_at timestamptz NOT NULL DEFAULT NOW();
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS last_ok_at timestamptz;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS last_error text;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS alert_open boolean NOT NULL DEFAULT FALSE;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS last_alerted_at timestamptz;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS last_recovered_at timestamptz;
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT NOW();
        """
    )
    await conn.execute(
        """
        ALTER TABLE service_heartbeats
        ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT NOW();
        """
    )
    await conn.execute(
        """
        UPDATE service_heartbeats
        SET display_name = COALESCE(NULLIF(display_name, ''), service_key),
            updated_at = COALESCE(updated_at, NOW())
        WHERE display_name IS NULL
           OR display_name = '';
        """
    )


async def ensure_jenya_card_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jenya_card_entries (
            id bigserial PRIMARY KEY,
            kind text NOT NULL,
            amount numeric(12,2) NOT NULL,
            comment text,
            happened_at timestamptz NOT NULL DEFAULT NOW(),
            created_at timestamptz NOT NULL DEFAULT NOW(),
            created_by bigint,
            is_deleted boolean NOT NULL DEFAULT FALSE,
            cash_entry_id bigint
        );
        """
    )
    await conn.execute("ALTER TABLE jenya_card_entries ADD COLUMN IF NOT EXISTS cash_entry_id bigint;")
    await conn.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE c.conname = 'jenya_card_entries_cash_entry_id_key'
                  AND t.relname = 'jenya_card_entries'
            ) THEN
                ALTER TABLE jenya_card_entries
                    ADD CONSTRAINT jenya_card_entries_cash_entry_id_key UNIQUE (cash_entry_id);
            END IF;
        END $$;
        """
    )
    exists = await conn.fetchval("SELECT 1 FROM jenya_card_entries LIMIT 1")
    if not exists and JENYA_CARD_INITIAL_BALANCE > 0:
        await conn.execute(
            """
            INSERT INTO jenya_card_entries(kind, amount, comment, happened_at, created_at)
            VALUES ('opening_balance', $1, 'Начальный остаток', NOW(), NOW())
            """,
            JENYA_CARD_INITIAL_BALANCE,
        )


async def ensure_client_channels_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS client_channels (
            id bigserial PRIMARY KEY,
            client_id integer NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
            phone text,
            channel text NOT NULL,
            wahelp_user_id bigint,
            status text NOT NULL DEFAULT 'empty',
            priority_set_at timestamptz,
            dead_set_at timestamptz,
            unavailable_set_at timestamptz,
            last_attempt_at timestamptz,
            last_success_at timestamptz,
            last_error_at timestamptz,
            last_error_code text,
            created_at timestamptz NOT NULL DEFAULT NOW(),
            updated_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    # Когда клиент писал и когда мессенджер закрылся (Р-42) — зеркало миграции 0022.
    await conn.execute(
        """
        ALTER TABLE client_channels
            ADD COLUMN IF NOT EXISTS last_inbound_at timestamptz,
            ADD COLUMN IF NOT EXISTS closed_at timestamptz;
        """
    )
    await conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_client_channels_client_channel
        ON client_channels(client_id, channel);
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_client_channels_status
        ON client_channels(status);
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_client_channels_channel
        ON client_channels(channel);
        """
    )

    # Backfill rows for existing clients (wa, tg, max)
    await conn.execute(
        """
        INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status)
        SELECT c.id, c.phone, 'wa', c.wahelp_user_id_wa, 'empty'
        FROM clients c
        ON CONFLICT (client_id, channel) DO NOTHING;
        """
    )
    await conn.execute(
        """
        INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status)
        SELECT c.id, c.phone, 'tg', c.wahelp_user_id_tg, 'empty'
        FROM clients c
        ON CONFLICT (client_id, channel) DO NOTHING;
        """
    )
    await conn.execute(
        """
        INSERT INTO client_channels (client_id, phone, channel, wahelp_user_id, status)
        SELECT c.id, c.phone, 'max', c.wahelp_user_id_max, 'empty'
        FROM clients c
        ON CONFLICT (client_id, channel) DO NOTHING;
        """
    )


async def ensure_amocrm_api_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS amocrm_api_state (
            stream text PRIMARY KEY,
            cursor_created_at integer NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS amocrm_api_events (
            event_id text PRIMARY KEY,
            event_type text NOT NULL,
            entity_id text,
            payload jsonb NOT NULL,
            action text NOT NULL,
            error text,
            created_at integer,
            processed_at timestamptz NOT NULL DEFAULT NOW(),
            notified_at timestamptz
        );
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS amocrm_unsorted_seen (
            uid text PRIMARY KEY,
            pipeline_id bigint,
            payload jsonb NOT NULL,
            action text NOT NULL,
            error text,
            created_at integer,
            processed_at timestamptz NOT NULL DEFAULT NOW(),
            notified_at timestamptz
        );
        """
    )


async def ensure_client_messaging_schema(conn: asyncpg.Connection) -> None:
    """Ожидания подтверждения заказа: по одной строке на заказ.

    Ключ — лид, а не клиент: у клиента бывает два заказа подряд, и ответ «Да»
    должен подтвердить тот, о котором спросили последним. Рядом лежит `deal_id` —
    дочерняя сделка воронки реализации, которую этот ответ и двигает.

    Репетиция сюда не пишет. Строка означает «этим заказом робот уже занялся»;
    появись она в репетиции — боевой запуск увидел бы её и промолчал, решив,
    что вопрос давно задан.

    Времени в строке два, и путать их нельзя. `asked_at` — когда вопрос
    *собирались* задать (за сутки до работы), `asked_sent_at` — когда письмо
    действительно ушло клиенту. Ответом считается только то, что пришло после
    второго: до него робот вопроса не задавал, и отвечать клиенту не на что.
    """
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS order_confirmations (
            lead_id       bigint PRIMARY KEY,     -- лид воронки первичной обработки
            deal_id       bigint,                 -- дочерняя сделка воронки реализации
            client_id     bigint,                 -- clients.id, если клиент найден
            phone_digits  text NOT NULL,          -- по нему ищем ответ клиента
            order_at      timestamptz,            -- когда работа
            status        text NOT NULL,          -- planned|confirmed|refused|owner_notified|dropped
            outbox_id     bigint,                 -- письмо-вопрос в очереди
            asked_at      timestamptz,            -- плановое время вопроса; NULL — вопроса не будет
            asked_sent_at timestamptz,            -- когда вопрос ушёл клиенту; NULL — ещё не ушёл
            answered_at   timestamptz,
            answer_text   text,
            notified_at   timestamptz,            -- когда позвали владельца
            created_at    timestamptz NOT NULL DEFAULT NOW(),
            updated_at    timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    await conn.execute(
        """
        ALTER TABLE order_confirmations
        ADD COLUMN IF NOT EXISTS asked_sent_at timestamptz;
        """
    )
    # Ожидания, заведённые до этой правки, факта отправки не знают. Берём его
    # у самого письма: без этого живые заказы, по которым вопрос уже ушёл,
    # разом перестали бы принимать ответы клиентов.
    await conn.execute(
        """
        UPDATE order_confirmations oc
        SET asked_sent_at = o.sent_at
        FROM notification_outbox o
        WHERE oc.outbox_id = o.id
          AND oc.asked_sent_at IS NULL
          AND o.sent_at IS NOT NULL;
        """
    )
    # Отметка «об отмене клиенту сообщили». Она и есть гарантия «одно письмо
    # на сделку»: проход ходит раз в десять минут, а сделка остаётся закрытой
    # навсегда — без отметки клиент получал бы «заказ отменён» каждые десять
    # минут до самого дня работы.
    await conn.execute(
        """
        ALTER TABLE order_confirmations
        ADD COLUMN IF NOT EXISTS cancel_notified_at timestamptz;
        """
    )
    # Отметка «заказ переносили после заданного вопроса, спрашиваем заново»
    # (ставит только `reask`). По ней повторный вопрос проходит и в «Заказ
    # подтвержден»: клиент сказал «да» про старую дату, сделка там и осталась
    # (решение владельца 13.10, п.4).
    await conn.execute(
        """
        ALTER TABLE order_confirmations
        ADD COLUMN IF NOT EXISTS rescheduled_at timestamptz;
        """
    )
    # Отметка «ожидание закрыл пересчёт после переноса»: до новой даты меньше
    # суток или она уже прошла. Такие `dropped` обход переносов смотрит и
    # дальше — заказ могут передвинуть ещё раз; прочие `dropped` (сделка
    # закрыта, владелец ведёт сам) — нет. `rescheduled_at` для этого не
    # годится: его ставит только повторный вопрос (ревью 13.10, правки 3 и 4).
    await conn.execute(
        """
        ALTER TABLE order_confirmations
        ADD COLUMN IF NOT EXISTS reschedule_dropped_at timestamptz;
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_confirmations_phone
        ON order_confirmations(phone_digits, status);
        """
    )
    # Имя индекса, а не его состав, решает для `IF NOT EXISTS`: оставь мы старое
    # имя — на проде так и жил бы индекс по плановому времени, а сторож молчунов
    # ходил бы по нему вслепую.
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_confirmations_asked_sent
        ON order_confirmations(status, asked_sent_at);
        """
    )
    await conn.execute("DROP INDEX IF EXISTS idx_order_confirmations_asked;")
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_confirmations_outbox
        ON order_confirmations(outbox_id)
        WHERE outbox_id IS NOT NULL;
        """
    )
    # Проход отмен ходит по одной и той же горстке строк раз в десять минут:
    # те, о чьей отмене ещё не сообщали. Частичный индекс держит выборку
    # маленькой и не растёт вместе с историей заказов.
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_confirmations_cancel_watch
        ON order_confirmations(order_at)
        WHERE cancel_notified_at IS NULL AND client_id IS NOT NULL;
        """
    )


async def _amocrm_get_cursor(conn: asyncpg.Connection, stream: str, default_created_at: int) -> int:
    value = await conn.fetchval(
        "SELECT cursor_created_at FROM amocrm_api_state WHERE stream=$1",
        stream,
    )
    if value is None:
        await conn.execute(
            """
            INSERT INTO amocrm_api_state (stream, cursor_created_at)
            VALUES ($1, $2)
            ON CONFLICT (stream) DO NOTHING
            """,
            stream,
            default_created_at,
        )
        return default_created_at
    return int(value)


async def _amocrm_set_cursor(conn: asyncpg.Connection, stream: str, cursor_created_at: int) -> None:
    await conn.execute(
        """
        INSERT INTO amocrm_api_state (stream, cursor_created_at, updated_at)
        VALUES ($1, $2, NOW())
        ON CONFLICT (stream) DO UPDATE
        SET cursor_created_at=EXCLUDED.cursor_created_at,
            updated_at=NOW()
        """,
        stream,
        cursor_created_at,
    )


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None:
            return default
        return int(str(value).strip())
    except Exception:
        return default


def _amocrm_api_enabled() -> bool:
    return bool(AMOCRM_API_BASE and AMOCRM_API_TOKEN and AMOCRM_PIPELINE_ID)


def _amocrm_default_cursor() -> int:
    dt = datetime.now(timezone.utc) - timedelta(minutes=AMOCRM_LOOKBACK_MINUTES)
    return int(dt.timestamp())


def _amocrm_created_at(payload: Mapping[str, Any], default: int | None = None) -> int:
    if default is None:
        default = _amocrm_default_cursor()
    return _to_int(payload.get("created_at"), default)


def _amocrm_payload_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(dict(payload), ensure_ascii=False)


def _amocrm_payload_from_db(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
            if isinstance(loaded, Mapping):
                return dict(loaded)
        except Exception:
            return {}
    return {}


async def _amocrm_mark_event_action(
    conn: asyncpg.Connection,
    event_id: str,
    action: str,
    *,
    error: str | None = None,
    notified: bool = False,
) -> None:
    await conn.execute(
        """
        UPDATE amocrm_api_events
        SET action=$2,
            error=$3,
            notified_at=CASE WHEN $4 THEN NOW() ELSE notified_at END
        WHERE event_id=$1
        """,
        event_id,
        action,
        error,
        notified,
    )


async def _amocrm_fetch_first_contact(
    client: AmoCRMAPIClient,
    lead_contact_ids: Sequence[int],
) -> Mapping[str, Any] | None:
    for contact_id in lead_contact_ids:
        try:
            return await client.fetch_contact(int(contact_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch amoCRM contact %s: %s", contact_id, exc)
    return None


# Закладка репетиции: живёт в памяти процесса и умирает вместе с ним. В базу её
# писать нельзя — см. пояснение внутри поллера.
_exchange_rehearsal_cursor: int | None = None


async def _exchange_fetch_deal(client: AmoCRMAPIClient, lead_id: int) -> dict | None:
    """Дочерняя сделка лида — по ссылке, которую amoCRM кладёт в примечание.

    Ошибка здесь не должна ронять обмен: не прочитали сделку — работаем по
    данным лида, как раньше.
    """
    try:
        deal_id = child_deal_id(await client.fetch_lead_notes(lead_id))
        return await client.fetch_lead(int(deal_id)) if deal_id else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Обмен: дочерняя сделка лида %s не прочитана: %s", lead_id, exc)
        return None


async def _exchange_handle_lead(client: AmoCRMAPIClient, lead_id: int, outcome: str,
                                *, dry_run: bool, journal_key: str) -> str:
    """Разобрать одну сделку и применить решение. Возвращает, что произошло.

    Общая часть двух проходов: ежеминутного (успешные сделки) и понедельничного
    (отказные). Карточка запрашивается только ради полей заказа — чем сделка
    закончилась, уже сказало событие.
    """
    lead = await client.fetch_lead(lead_id)
    contact = await _amocrm_fetch_first_contact(client, normalize_lead(lead).contact_ids)
    incoming = incoming_from_amo(lead, contact, normalize_phone=_amo_normalize_phone)

    if outcome == "won":
        # Адрес и услугу берём из дочерней сделки: в лид адрес подставляет
        # автозаполнение из контакта, то есть прошлый. У отказных сделки нет,
        # да и адрес им не пишется.
        incoming = prefer_deal_fields(incoming, await _exchange_fetch_deal(client, lead_id))

    async with pool.acquire() as conn:
        existing = (await _exchange_find_existing(conn, incoming.digits)
                    if incoming.digits else None)
        decision = decide_exchange(outcome=outcome, incoming=incoming, existing=existing)
        if dry_run:
            logger.info("Обмен (репетиция): сделка %s, %s -> %s (%s)",
                        lead_id, outcome, decision.action, decision.reason)
            result = f"rehearsal_{decision.action}"
        else:
            result = await _exchange_apply(conn, decision, existing)
        # Отметка в журнале, а не в памяти: отчёт переживает перезапуск,
        # и всегда видно, что робот сделал по каждой сделке.
        await _amocrm_mark_event_action(conn, journal_key, result,
                                        error=decision.reason or None)
    return result


async def _amocrm_poll_exchange_once(client: AmoCRMAPIClient, *,
                                     dry_run: bool = True) -> dict[str, int]:
    """Один проход автообмена: закрывшиеся сделки первичной воронки → база бота.

    Устройство то же, что у соседнего опроса новых лидов, и по тем же причинам:

    - **своя закладка** (поток `exchange_events`), поэтому обмен не мешает
      другим опросам и переживает перезапуск;
    - **закладка двигается в самом конце**, поэтому сбой означает «повторим»,
      а не «пропустим»;
    - **событие отмечается в журнале до обработки**, поэтому повторный проход
      не заведёт клиента дважды;
    - **одна плохая сделка не роняет проход**: остальные обрабатываются.

    Возвращает счётчики для отчёта владельцу.
    """
    if pool is None:
        return {}

    counters: dict[str, int] = {}

    def count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    global _exchange_rehearsal_cursor

    if dry_run:
        # В репетиции закладка живёт в памяти процесса. Записать её в базу —
        # значит подарить боевому запуску «изменений нет»: он начнёт с того
        # места, до которого репетиция досмотрела вхолостую, и молча пропустит
        # всех клиентов. Ровно так 2026-08-26 репетиция съела письма партнёра.
        cursor = (_exchange_rehearsal_cursor if _exchange_rehearsal_cursor is not None
                  else _amocrm_default_cursor())
    else:
        async with pool.acquire() as conn:
            cursor = await _amocrm_get_cursor(conn, "exchange_events",
                                              _amocrm_default_cursor())

    events = await client.fetch_events(event_types=["lead_status_changed"],
                                       created_from=cursor)
    max_created_at = cursor

    for event in events:
        event_id = str(event.get("id") or "")
        if not event_id:
            continue
        created_at = _amocrm_created_at(event, cursor)
        max_created_at = max(max_created_at, created_at)
        lead_id = extract_event_entity_id(event)
        if not lead_id:
            continue

        # Чужие сделки отсеиваем по самому событию: в нём уже есть новый статус
        # и воронка. Событий смены этапа за сутки сотни, и тянуть карточку по
        # каждому значило бы жечь лимиты API впустую.
        outcome = outcome_of_event(event)
        if outcome is None:
            count("не наша сделка")
            continue
        if outcome == "lost":
            # Отказные потоком не заводим: их собирает понедельничный проход
            # (решение владельца 2026-08-28). Сообщений им никто не пишет,
            # значит срочности нет, а пачку проверять легче, чем ручеёк.
            count("отказ — ждёт понедельника")
            continue

        # Ключи репетиции и боя не пересекаются намеренно: иначе просмотренное
        # вхолостую событие боевой режим счёл бы уже обработанным и пропустил.
        journal_key = f"{'exchange_rehearsal' if dry_run else 'exchange'}:{event_id}"
        journal_type = "exchange_rehearsal" if dry_run else "exchange_status"

        async with pool.acquire() as conn:
            inserted = await conn.fetchval(
                """
                INSERT INTO amocrm_api_events (
                    event_id, event_type, entity_id, payload, action, created_at
                )
                VALUES ($1, $2, $3, $4::jsonb, 'pending', $5)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """,
                journal_key,
                journal_type,
                str(lead_id),
                _amocrm_payload_json(event),
                created_at,
            )
        if not inserted:
            continue                          # это событие уже разбирали

        try:
            count(await _exchange_handle_lead(client, lead_id, outcome,
                                              dry_run=dry_run, journal_key=journal_key))
        except Exception as exc:              # noqa: BLE001 — сделка не роняет проход
            logger.exception("Обмен: сделка %s не разобрана: %s", lead_id, exc)
            async with pool.acquire() as conn:
                await _amocrm_mark_event_action(conn, journal_key,
                                                "error", error=str(exc)[:500])
            count("ошибка")

    # Сдвигаем закладку на секунду дальше последнего события: amoCRM отдаёт
    # события «с этого момента включительно», и без сдвига последнее событие
    # возвращалось бы в каждом проходе. Для наших сделок это ловил журнал,
    # а чужие пересчитывались каждые полминуты и засоряли лог.
    next_cursor = max_created_at + 1 if events else max_created_at
    if dry_run:
        _exchange_rehearsal_cursor = next_cursor
    else:
        async with pool.acquire() as conn:
            await _amocrm_set_cursor(conn, "exchange_events", next_cursor)
    return counters


async def run_exchange_cycle() -> None:
    """Проход обмена по своему расписанию, отдельно от общего опроса amoCRM.

    Раз в 10 минут, а не раз в полминуты (решение владельца 2026-08-28):
    клиента почти всегда заводит сам робот, когда проводит сделку, и искать
    его в CRM ежеминутно незачем. На уведомления задержка не влияет — письмо
    клиенту всё равно уходит за сутки до работы.
    """
    if not AMOCRM_EXCHANGE_ENABLED or not _amocrm_api_enabled():
        return
    async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
        counters = await _amocrm_poll_exchange_once(
            client, dry_run=AMOCRM_EXCHANGE_DRY_RUN)
    if counters:
        logger.info("Обмен amoCRM: %s", counters)


async def run_weekly_leads_exchange() -> None:
    """Понедельник, 10:00 МСК: заводим лидов из отказных сделок за неделю.

    Почему пачкой, а не потоком (решение владельца 2026-08-28): отказным никто
    не пишет сообщений, значит срочности нет. Прогон проходит без участия
    владельца: каждая сделка журналируется в `amocrm_api_events`, итог
    пишется только в лог (`logger.info`), личных сводок не шлёт.
    """
    if not AMOCRM_EXCHANGE_ENABLED or pool is None:
        return
    if not _amocrm_api_enabled():
        logger.info("Обмен: недельные лиды пропущены — опрос amoCRM выключен")
        return

    now_msk = datetime.now(MOSCOW_TZ)
    if not is_weekly_leads_day(now_msk):
        return

    since = int((now_msk - timedelta(days=WEEKLY_LEADS_PERIOD_DAYS)).timestamp())
    counters: dict[str, int] = {}

    def count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
        events = await client.fetch_events(event_types=["lead_status_changed"],
                                           created_from=since, limit=250)
        for event in events:
            event_id = str(event.get("id") or "")
            lead_id = extract_event_entity_id(event)
            if not event_id or not lead_id:
                continue
            if outcome_of_event(event) != "lost":
                continue

            # Ключ свой: успешные ходят под `exchange:`, репетиция под
            # `exchange_rehearsal:`. Пересечение означало бы, что один проход
            # незаметно съедает работу другого.
            prefix = ("weekly_leads_rehearsal" if AMOCRM_EXCHANGE_DRY_RUN
                      else "weekly_leads")
            journal_key = f"{prefix}:{event_id}"
            async with pool.acquire() as conn:
                inserted = await conn.fetchval(
                    """
                    INSERT INTO amocrm_api_events (
                        event_id, event_type, entity_id, payload, action, created_at
                    )
                    VALUES ($1, $2, $3, $4::jsonb, 'pending', $5)
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING event_id
                    """,
                    journal_key,
                    "exchange_weekly_leads",
                    str(lead_id),
                    _amocrm_payload_json(event),
                    _amocrm_created_at(event, since),
                )
            if not inserted:
                continue                      # эту сделку уже заводили

            try:
                count(await _exchange_handle_lead(
                    client, lead_id, "lost",
                    dry_run=AMOCRM_EXCHANGE_DRY_RUN, journal_key=journal_key))
            except Exception as exc:          # noqa: BLE001 — сделка не роняет проход
                logger.exception("Недельные лиды: сделка %s не разобрана: %s",
                                 lead_id, exc)
                async with pool.acquire() as conn:
                    await _amocrm_mark_event_action(conn, journal_key, "error",
                                                    error=str(exc)[:500])
                count("ошибка")

    logger.info("Обмен, недельные лиды за %s дней: %s",
                WEEKLY_LEADS_PERIOD_DAYS, counters or "ничего не было")


# Закладка репетиции разговора с клиентом. Живёт в памяти процесса ровно по той
# же причине, что и у обмена: записанная в базу, она подарила бы боевому запуску
# «событий нет», и первые настоящие письма никуда бы не ушли.
_client_messaging_rehearsal_cursor: int | None = None


async def _confirmation_find_deal(client: AmoCRMAPIClient, lead_id: int,
                                  order: OrderDetails) -> int | None:
    """Найти сделку реализации, которую подтвердит ответ «Да».

    Робот владельца заводит её той же минутой, что и лид, и amoCRM оставляет
    в лиде примечание со ссылкой — это связь родитель-подчинённая, самая точная.
    Если примечания нет, ищем открытую сделку с той же датой работы среди
    заведённых рядом по времени. Не нашли — заказ всё равно обслуживаем,
    просто сделку по «Да» подвинет человек.
    """
    try:
        deal_id = child_deal_id(await client.fetch_lead_notes(lead_id))
        if deal_id:
            return deal_id
    except Exception as exc:  # noqa: BLE001 — связь не критична для писем
        logger.warning("Лид %s: не смог прочитать примечания: %s", lead_id, exc)

    if not order.order_at_raw:
        return None
    try:
        lead = await client.fetch_lead(lead_id)
        created_at = int(lead.get("created_at") or 0)
        if not created_at:
            return None
        payload = await client.get("/api/v4/leads", params={
            "filter[pipeline_id]": AMO_PIPELINE_REALIZATION,
            "filter[created_at][from]": created_at - 3600,
            "filter[created_at][to]": created_at + 3600,
            "with": "contacts",
            "limit": 250,
        })
        deals = list(((payload.get("_embedded") or {}).get("leads") or []))
        return pick_realization_deal(deals, order_at_raw=order.order_at_raw)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Лид %s: не смог подобрать сделку реализации: %s", lead_id, exc)
        return None


async def _confirmation_apply(conn: asyncpg.Connection, *, lead_id: int,
                              deal_id: int | None,
                              incoming: IncomingClient, order: OrderDetails,
                              plan: ConfirmationPlan,
                              dry_run: bool) -> tuple[str, str]:
    """Поставить письма клиенту и завести ожидание. Возвращает (отметка, причина).

    В репетиции не пишется ничего: ни письма в очередь, ни строки ожидания.
    Строка означает «этой сделкой робот занялся», и оставь её репетиция —
    боевой запуск прошёл бы мимо клиента молча.
    """
    if not plan.send_confirmation:
        return "not_needed", plan.reason
    if not incoming.digits:
        return "no_phone", "в сделке нет телефона"

    client_row = await conn.fetchrow(
        """
        SELECT id, full_name
        FROM clients
        WHERE phone_digits = $1
           OR regexp_replace(COALESCE(phone, ''), '[^0-9]+', '', 'g') = $1
        LIMIT 1
        """,
        incoming.digits,
    )
    if client_row is None:
        # Писать некому: очередь умеет отправлять только записям из `clients`.
        # Это работа автообмена, а не наша — просто считаем и идём дальше.
        return "no_client", "клиента нет в базе бота"

    already = await conn.fetchval(
        "SELECT 1 FROM order_confirmations WHERE lead_id = $1", lead_id)
    if already:
        # Сделку могли вернуть в «Заказ оформлен» руками. Второе письмо про
        # тот же заказ клиенту не нужно.
        return "already_planned", "по этой сделке клиенту уже писали"

    result = "confirmation_sent" if plan.ask_at else "confirmation_only"
    if dry_run:
        return f"rehearsal_{result}", plan.reason

    payload = letter_payload(order_at=order.order_at, address=order.address)
    await enqueue_notification(conn, notification_rules, event_key="order_created",
                               client_id=int(client_row["id"]), payload=payload)
    outbox_id: int | None = None
    if plan.ask_at is not None:
        outbox_id = await enqueue_notification(
            conn, notification_rules, event_key=CONFIRM_REQUEST_EVENT,
            client_id=int(client_row["id"]), payload=payload,
            scheduled_at=plan.ask_at)

    # `asked_at` — только плановое время вопроса. Факт отправки появится
    # отдельно, в `asked_sent_at`, когда письмо действительно уйдёт клиенту:
    # до этого момента ожидание спит и ответом ничего не считает.
    # Строка заводится всё равно сразу — она держит связь письмо ↔ заказ ↔ сделка,
    # без которой нечего было бы отменять и нечего двигать по ответу «да».
    await conn.execute(
        """
        INSERT INTO order_confirmations (
            lead_id, deal_id, client_id, phone_digits, order_at, status,
            outbox_id, asked_at
        )
        VALUES ($1, $2, $3, $4, $5, 'planned', $6, $7)
        ON CONFLICT (lead_id) DO NOTHING
        """,
        lead_id,
        deal_id,
        int(client_row["id"]),
        incoming.digits,
        order.order_at,
        outbox_id,
        plan.ask_at,
    )
    return result, plan.reason


async def _confirmation_handle_lead(client: AmoCRMAPIClient, lead_id: int, *,
                                    dry_run: bool, journal_key: str) -> str:
    """Разобрать один оформленный заказ. Возвращает, что произошло.

    Данные берём из лида: дату работы и адрес туда кладёт робот владельца,
    когда переносит заказ из календаря в CRM. Сделка реализации нужна только
    для того, чтобы её подвинул ответ «Да».
    """
    lead = await client.fetch_lead(lead_id)
    contact = await _amocrm_fetch_first_contact(client, normalize_lead(lead).contact_ids)
    incoming = incoming_from_amo(lead, contact, normalize_phone=_amo_normalize_phone)
    order = order_from_lead(lead, tz=MOSCOW_TZ)

    # Данные для письма берём из дочерней сделки: её заводит робот владельца
    # прямо из календаря. В лид те же поля попадают из карточки клиента и
    # приходят испорченными — 2026-08-28 вместо адреса там стояло слово «адрес».
    deal_id = await _confirmation_find_deal(client, lead_id, order)
    deal: Mapping[str, Any] | None = None
    if deal_id:
        try:
            deal = await client.fetch_lead(int(deal_id))
        except Exception as exc:  # noqa: BLE001 — решим на следующем проходе
            # Раньше письмо уходило по данным лида. Но по непрочитанной карточке
            # нельзя сказать, наш ли это заказ вообще, — а писать вслепую как раз
            # и означает написать клиенту чужой воронки.
            logger.warning("Сделка %s не прочитана, отложу заказ: %s", deal_id, exc)
            deal = None

    verdict, reason = decide_on_order(lead=lead, deal=deal)
    if verdict != "take":
        result = "deferred" if verdict == "wait" else "not_ours"
        async with pool.acquire() as conn:
            await _amocrm_mark_event_action(conn, journal_key, result, error=reason)
        logger.info("Разговор с клиентом: лид %s — %s (%s)", lead_id, result, reason)
        return result

    order = prefer_deal_details(order_from_lead(deal, tz=MOSCOW_TZ), order)

    plan = plan_confirmation(order_at=order.order_at, now=datetime.now(MOSCOW_TZ))

    async with pool.acquire() as conn:
        result, reason = await _confirmation_apply(
            conn, lead_id=lead_id, deal_id=deal_id, incoming=incoming, order=order,
            plan=plan, dry_run=dry_run)
        if dry_run:
            logger.info("Разговор с клиентом (репетиция): сделка %s -> %s (%s)",
                        lead_id, result, reason)
        # Отметка в журнале, а не в памяти: отчёт переживает перезапуск службы.
        await _amocrm_mark_event_action(conn, journal_key, result,
                                        error=reason or None)
    return result


async def _amocrm_poll_confirmations_once(client: AmoCRMAPIClient, *,
                                          dry_run: bool = True) -> dict[str, int]:
    """Один проход: оформленные заказы → письмо клиенту и ожидание ответа.

    Устройство повторяет автообмен (своя закладка, журнал до обработки, сдвиг
    закладки в самом конце) и повторяет намеренно: общий каркас появится, когда
    обмен пройдёт проверку на живых данных. Сейчас трогать его — значит рисковать
    работающей репетицией ради экономии полусотни строк.
    """
    if pool is None:
        return {}

    counters: dict[str, int] = {}

    def count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    global _client_messaging_rehearsal_cursor

    if dry_run:
        cursor = (_client_messaging_rehearsal_cursor
                  if _client_messaging_rehearsal_cursor is not None
                  else _amocrm_default_cursor())
    else:
        async with pool.acquire() as conn:
            cursor = await _amocrm_get_cursor(conn, "confirmation_events",
                                              _amocrm_default_cursor())

    events = await client.fetch_events(event_types=["lead_status_changed"],
                                       created_from=cursor)
    max_created_at = cursor

    for event in events:
        event_id = str(event.get("id") or "")
        if not event_id:
            continue
        created_at = _amocrm_created_at(event, cursor)
        max_created_at = max(max_created_at, created_at)
        lead_id = extract_event_entity_id(event)
        if not lead_id:
            continue

        # Триггер — «Передано в работу» в воронке лидов: именно в этот момент
        # робот владельца переносит заказ из календаря в CRM и заводит сделку
        # реализации. В саму «Заказ оформлен» сделка не переходит — она там
        # рождается, поэтому события смены этапа туда не бывает (проверено
        # на живом аккаунте 2026-08-28).
        if outcome_of_event(event) != "won":
            count("не оформленный заказ")
            continue

        journal_key = (f"{'confirmation_rehearsal' if dry_run else 'confirmation'}"
                       f":{event_id}")
        journal_type = "confirmation_rehearsal" if dry_run else "confirmation_status"

        async with pool.acquire() as conn:
            inserted = await conn.fetchval(
                """
                INSERT INTO amocrm_api_events (
                    event_id, event_type, entity_id, payload, action, created_at
                )
                VALUES ($1, $2, $3, $4::jsonb, 'pending', $5)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """,
                journal_key,
                journal_type,
                str(lead_id),
                _amocrm_payload_json(event),
                created_at,
            )
        if not inserted:
            continue                          # это событие уже разбирали

        try:
            count(await _confirmation_handle_lead(client, lead_id, dry_run=dry_run,
                                                  journal_key=journal_key))
        except Exception as exc:              # noqa: BLE001 — сделка не роняет проход
            logger.exception("Разговор с клиентом: сделка %s не разобрана: %s",
                             lead_id, exc)
            async with pool.acquire() as conn:
                await _amocrm_mark_event_action(conn, journal_key, "error",
                                                error=str(exc)[:500])
            count("ошибка")

    next_cursor = max_created_at + 1 if events else max_created_at
    if dry_run:
        _client_messaging_rehearsal_cursor = next_cursor
    else:
        async with pool.acquire() as conn:
            await _amocrm_set_cursor(conn, "confirmation_events", next_cursor)
    return counters


async def _confirmation_poll_cancellations(client: AmoCRMAPIClient, *,
                                           dry_run: bool = True) -> dict[str, int]:
    """Проход по отменённым заказам: закрытая сделка → письмо «заказ отменён».

    Заказ отменяется руками: владелец удаляет запись из календаря, а сделку
    в amoCRM закрывают как «Закрыто и не реализовано» с причиной «Пропала
    потребность». Клиент об этом до сих пор не узнавал ничего, хотя письмо
    «Ваш заказ принят» ему уже приходило.

    Сигнал идёт через карточку CRM, а не через базу: админ-бот в таблицы
    рабочего бота не пишет — это его жёсткое правило. Поэтому смотрим сами.

    Ходим только по свежим ожиданиям: где об отмене ещё не сообщали, клиент
    известен и день работы не прошёл. Их единицы — столько же запросов
    в CRM за проход.
    """
    if pool is None:
        return {}

    counters: dict[str, int] = {}

    def count(key: str) -> None:
        counters[key] = counters.get(key, 0) + 1

    now = datetime.now(MOSCOW_TZ)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT lead_id, deal_id, client_id, order_at, status, outbox_id,
                   asked_sent_at, cancel_notified_at
            FROM order_confirmations
            WHERE cancel_notified_at IS NULL
              AND client_id IS NOT NULL
              AND order_at >= $1
            ORDER BY order_at
            """,
            now - CANCEL_LETTER_MAX_AGE,
        )

    crm_silent: str | None = None
    for row in rows:
        # Причину закрытия ставят на той карточке, которую закрывают. Дочерней
        # сделки может не быть вовсе — тогда закрывают сам лид.
        card_id = int(row["deal_id"] or row["lead_id"])
        try:
            deal: Mapping[str, Any] | None = await client.fetch_lead(card_id)
        except AmoCRMAPIError as exc:
            if exc.status == 404:
                deal = None                   # карточку удалили — это не отмена
            else:
                crm_silent = crm_silent or f"сделка {card_id}: {exc}"
                count("отмен не проверено — CRM не ответила")
                continue
        except Exception as exc:  # noqa: BLE001 — сеть моргнула, вернёмся через 10 минут
            crm_silent = crm_silent or f"сделка {card_id}: {exc}"
            count("отмен не проверено — CRM не ответила")
            continue

        send, reason = should_notify_cancel(deal=deal, row=row,
                                            now=datetime.now(MOSCOW_TZ))
        if not send:
            continue

        if dry_run:
            # Репетиция ничего не пишет: поставь она отметку, боевой запуск
            # решил бы, что клиенту уже сообщили, и промолчал бы.
            count("cancel_rehearsal")
            logger.info("Отмена заказа (репетиция): сделка %s — написал бы клиенту",
                        card_id)
            continue

        try:
            await _confirmation_enqueue_cancel(row, reason=reason)
        except Exception as exc:  # noqa: BLE001 — одна сделка не роняет проход
            logger.exception("Отмена заказа: сделка %s не разобрана: %s",
                             card_id, exc)
            count("ошибка")
            continue
        count("cancel_notified")
        logger.info("Отмена заказа: сделка %s — клиенту сообщили", card_id)

    if crm_silent:
        logger.warning("Отмены заказов: CRM ответила не на всё (%s)", crm_silent)
    return counters


async def _confirmation_enqueue_cancel(row: Mapping[str, Any], *,
                                       reason: str) -> None:
    """Поставить письмо об отмене в очередь — одной транзакцией.

    Разойдись письмо и отметка — клиент получал бы «заказ отменён» каждые
    десять минут до самого дня работы.
    """
    # Дата работы приходит из базы в UTC, а печатать её надо по-московски:
    # заказ на 00:30 иначе ушёл бы клиенту вчерашним числом.
    payload = letter_payload(
        order_at=row["order_at"].astimezone(MOSCOW_TZ), address=None)
    lead_id = int(row["lead_id"])
    async with pool.acquire() as conn:
        async with conn.transaction():
            await enqueue_notification(
                conn, notification_rules, event_key=CANCEL_LETTER_EVENT,
                client_id=int(row["client_id"]),
                payload={"date": payload["date"]})
            await conn.execute(
                """
                UPDATE order_confirmations
                SET cancel_notified_at = NOW(),
                    updated_at = NOW()
                WHERE lead_id = $1
                """,
                lead_id,
            )
            # Вопрос «подтверждаете заказ?» ещё лежит в очереди и уйдёт
            # своим часом. Отменяем его здесь же: получить вопрос после
            # «заказ отменён» — худшее, что робот может сделать с клиентом.
            if (row["status"] == "planned" and row["asked_sent_at"] is None
                    and row["outbox_id"]):
                dropped = await cancel_pending_outbox(
                    conn, int(row["outbox_id"]), "заказ отменён")
                if dropped:
                    await conn.execute(
                        """
                        UPDATE order_confirmations
                        SET status = 'dropped',
                            updated_at = NOW()
                        WHERE lead_id = $1
                          AND status = 'planned'
                        """,
                        lead_id,
                    )
            await conn.execute(
                """
                INSERT INTO amocrm_api_events (
                    event_id, event_type, entity_id, payload, action, created_at
                )
                VALUES ($1, 'confirmation_status', $2, $3::jsonb,
                        'cancel_notified', $4)
                ON CONFLICT (event_id) DO NOTHING
                """,
                f"confirmation_cancelled:{lead_id}",
                str(lead_id),
                json.dumps({"deal_id": row["deal_id"], "reason": reason},
                           ensure_ascii=False),
                int(datetime.now(timezone.utc).timestamp()),
            )


async def run_client_messaging_cycle() -> None:
    """Проход разговора с клиентом: раз в 10 минут, как и обмен.

    Задержка ни на что не влияет: письмо-подтверждение уходит в тот же день,
    а вопрос — за сутки до работы, и его время задаёт очередь, а не этот проход.
    """
    if not CLIENT_MESSAGING_ENABLED or not _amocrm_api_enabled():
        return
    if notification_rules is None:
        logger.warning("Разговор с клиентом: правила уведомлений не загружены")
        return
    async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
        counters = await _amocrm_poll_confirmations_once(
            client, dry_run=CLIENT_MESSAGING_DRY_RUN)
        # Отмены разбираются тем же проходом и под тем же выключателем:
        # письмо об отмене — часть того же разговора с клиентом.
        for key, total in (await _confirmation_poll_cancellations(
                client, dry_run=CLIENT_MESSAGING_DRY_RUN)).items():
            counters[key] = counters.get(key, 0) + total
    if counters:
        logger.info("Разговор с клиентом: %s", counters)


def _confirmation_moved_to(order_at: datetime) -> str:
    """Причина отмены старого вопроса — «заказ перенесён на 31.10.2026 10:00».

    Дата и время по-московски: заказ на 00:30 иначе выглядел бы вчерашним.
    """
    return f"заказ перенесён на {order_at.astimezone(MOSCOW_TZ):%d.%m.%Y %H:%M}"


def _confirmation_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


async def _confirmation_reschedule(conn: asyncpg.Connection, lead_id: int, *,
                                   order: OrderDetails, now: datetime,
                                   in_hand_outbox_id: int | None = None) -> str:
    """Заказ перенесли — переставить вопрос «подтверждаете заказ?».

    Вопрос планируется один раз, при оформлении заказа, а перенос в календаре
    админ-бот пишет только в поле сделки. 2026-10-10 клиенту ушёл вопрос про
    11.10, хотя заказ ещё 08.10 перенесли на 31.10 (сделка 31703481).

    `order` — заказ, как он лежит в CRM сейчас: дата из сделки, адрес из сделки,
    недостающее — из лида, ровно как при планировании. Что делать, решает
    правило `decide_on_reschedule` — здесь, под блокировкой строки ожидания:
    проверка перед отправкой и обход могут прийти к одному заказу одновременно,
    и второй не должен поставить второе письмо. Возвращает сделанное: `none`,
    `replan`, `reask`, `update_time`, `drop` (новая дата уже прошла — вопрос,
    ждавший очереди, снят, ожидание закрыто) или `busy` (ничего не сделано,
    повторить).

    Всё одной транзакцией: старое письмо отменено, новое поставлено, строка
    переписана, след в журнале — либо всё, либо ничего.

    `in_hand_outbox_id` — письмо, которое работник очереди держит в руках
    прямо сейчас. Его отменяет он сам, по вердикту проверки; здесь его номер
    не трогаем. Старое письмо успело уйти (отменить не вышло) — это уже
    `reask`: клиент получил вопрос про старую дату, новый ставится всё равно.

    Старое письмо в отправке (`sending`), и это не письмо в руках у того, кто
    зовёт, — `busy`: ничего не трогаем, обход повторит через 10 минут. Письмо
    в отправке может вернуться в очередь (ночная тишина, повтор проверки, сбой
    отправки), и, перевесь мы вопрос, оно ушло бы про старую дату: ожидание на
    него больше не ссылалось бы (ревью 13.10, правка 1).

    Владельцу о перестановке не пишем никак (решение 3): ни сообщением, ни
    строкой в суточной сводке. Поэтому у журнала свой `event_type` —
    `confirmation_reschedule`: сводка считает `confirmation_status`.
    """
    async with conn.transaction():
        # Блокировки — в том же порядке, что у работника очереди: сначала
        # письмо, потом ожидание. Он отмечает письмо отправленным и той же
        # транзакцией пишет факт отправки в ожидание (`mark_outbox_sent`, затем
        # `after_send`); возьми пересчёт их наоборот — транзакции ждали бы
        # друг друга. Номер письма меняется только под блокировкой ожидания,
        # поэтому после обеих блокировок он сверяется ещё раз.
        old_outbox_id = await conn.fetchval(
            "SELECT outbox_id FROM order_confirmations WHERE lead_id = $1",
            lead_id,
        )
        letter_status: str | None = None
        if old_outbox_id:
            letter_status = await conn.fetchval(
                "SELECT status FROM notification_outbox WHERE id = $1 FOR UPDATE",
                int(old_outbox_id),
            )
        row = await conn.fetchrow(
            """
            SELECT deal_id, client_id, order_at, status, outbox_id, asked_at,
                   asked_sent_at, answer_text
            FROM order_confirmations
            WHERE lead_id = $1
            FOR UPDATE
            """,
            lead_id,
        )
        if row is None:
            return "none"
        if row["outbox_id"] != old_outbox_id:
            # Вопрос переставили, пока брали блокировки, — в этот раз ничего.
            return "busy"
        action = decide_on_reschedule(
            saved_order_at=row["order_at"], deal_order_at=order.order_at,
            asked_sent_at=row["asked_sent_at"], status=row["status"],
            now=now, tz=MOSCOW_TZ)
        if action == "none":
            return action
        in_hand = bool(old_outbox_id) and int(old_outbox_id) == in_hand_outbox_id
        if action == "drop" and not in_hand and letter_status not in ("pending", "sending"):
            # Новая дата уже прошла, а вопроса в очереди нет (не было, отменён,
            # сгорел): снимать нечего, строку не трогаем (правка 5).
            return "none"

        new_at = order.order_at
        asked_at = row["asked_at"]
        if action == "update_time":
            # Вопрос уже задан, день тот же: заново не спрашиваем, только
            # запоминаем время — иначе следующий обход увидел бы «перенос» снова.
            await conn.execute(
                """
                UPDATE order_confirmations
                SET order_at = $2,
                    updated_at = NOW()
                WHERE lead_id = $1
                """,
                lead_id,
                new_at,
            )
        else:
            if old_outbox_id and not in_hand:
                if letter_status == "sending":
                    return "busy"
                cancelled = await cancel_pending_outbox(
                    conn, int(old_outbox_id), _confirmation_moved_to(new_at))
                if not cancelled and action == "replan":
                    action = "reask"
            plan = plan_confirmation(order_at=new_at, now=now)
            asked_at = plan.ask_at
            outbox_id: int | None = None
            if plan.ask_at is not None:
                outbox_id = await enqueue_notification(
                    conn, notification_rules, event_key=CONFIRM_REQUEST_EVENT,
                    client_id=row["client_id"],
                    payload=letter_payload(order_at=new_at.astimezone(MOSCOW_TZ),
                                           address=order.address),
                    scheduled_at=plan.ask_at)
            # Старое ожидание закрыто целиком: ответ и «звали владельца»
            # относились к старой дате (решение 2). До работы меньше суток —
            # вопроса нет, и ожидание закрыто как `dropped`: сторож незаданных
            # вопросов такие не трогает.
            #
            # Отметка «переносился» — только у повторного вопроса (`reask`):
            # по ней вопрос проходит и в «Заказ подтвержден», куда сделку по «да»
            # перевёл сам робот (решение 4). При `replan` вопроса не было, и
            # сделка в «Заказ подтвержден» — дело рук человека: там вопрос не
            # нужен. Прежняя отметка (переносили уже после ответа) остаётся.
            #
            # Закрыто пересчётом — своя отметка: обход переносов смотрит такие
            # ожидания и дальше, второй перенос вернёт вопрос (правка 4).
            await conn.execute(
                """
                UPDATE order_confirmations
                SET order_at = $2,
                    asked_at = $3,
                    outbox_id = $4,
                    status = $5,
                    asked_sent_at = NULL,
                    answered_at = NULL,
                    answer_text = NULL,
                    notified_at = NULL,
                    rescheduled_at = CASE WHEN $6 THEN NOW() ELSE rescheduled_at END,
                    reschedule_dropped_at = CASE WHEN $7 THEN NOW() END,
                    updated_at = NOW()
                WHERE lead_id = $1
                """,
                lead_id,
                new_at,
                plan.ask_at,
                outbox_id,
                "planned" if plan.ask_at is not None else "dropped",
                action == "reask",
                plan.ask_at is None,
            )

        stamp = datetime.now(timezone.utc)
        await conn.execute(
            """
            INSERT INTO amocrm_api_events (
                event_id, event_type, entity_id, payload, action, created_at
            )
            VALUES ($1, 'confirmation_reschedule', $2, $3::jsonb, $4, $5)
            ON CONFLICT (event_id) DO NOTHING
            """,
            f"confirmation_reschedule:{lead_id}:{int(stamp.timestamp() * 1_000_000)}",
            str(lead_id),
            json.dumps({
                "deal_id": row["deal_id"],
                "old_order_at": _confirmation_iso(row["order_at"]),
                "old_status": row["status"],
                "old_asked_sent_at": _confirmation_iso(row["asked_sent_at"]),
                "old_answer_text": row["answer_text"],
                "new_order_at": _confirmation_iso(new_at),
                "new_asked_at": _confirmation_iso(asked_at),
            }, ensure_ascii=False),
            action,
            int(stamp.timestamp()),
        )
    return action


async def _confirmation_check_moved(entry: NotificationOutboxEntry,
                                    pending: Mapping[str, Any], *,
                                    deal: Mapping[str, Any],
                                    lead: Mapping[str, Any] | None) -> PreSendVerdict:
    """Последняя проверка перед вопросом: заказ не перенесли?

    Зовётся, когда все прочие проверки уже сказали «можно». Дата в сделке
    другая — письмо в руках у работника очереди спрашивает не о том дне: вопрос
    пересчитывается на новую дату, а это письмо отменяется (решение владельца
    13.10, п.1). Новая дата уже прошла — письмо тоже отменяется, ожидание
    закрывается (ревью 13.10, правка 5). Владельцу не пишем, след — только
    в журнале (п.3).

    Пересчитать не вышло (база моргнула) — письмо откладываем, а не шлём:
    вопрос про старую дату и есть та беда, ради которой проверка заведена.
    """
    deal_order = order_from_lead(deal, tz=MOSCOW_TZ)
    now = datetime.now(timezone.utc)
    action = decide_on_reschedule(
        saved_order_at=pending["order_at"], deal_order_at=deal_order.order_at,
        asked_sent_at=pending["asked_sent_at"], status=pending["status"],
        now=now, tz=MOSCOW_TZ)
    if action not in ("replan", "drop"):
        return PRE_SEND_OK

    deal_id = int(pending["deal_id"])
    was = (pending["order_at"].astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")
           if pending["order_at"] else "без даты")
    became = deal_order.order_at.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")
    if CLIENT_MESSAGING_DRY_RUN:
        logger.info("Разговор с клиентом (репетиция): перенос: сделка %s, %s → %s, %s",
                    deal_id, was, became, action)
        return PRE_SEND_OK

    order = prefer_deal_details(deal_order, order_from_lead(lead or {}, tz=MOSCOW_TZ))
    try:
        async with pool.acquire() as conn:
            done = await _confirmation_reschedule(
                conn, int(pending["lead_id"]), order=order, now=now,
                in_hand_outbox_id=entry.id)
    except Exception as exc:  # noqa: BLE001 — письмо подождёт следующей попытки
        logger.exception("Разговор с клиентом: перенос сделки %s не пересчитан: %s",
                         deal_id, exc)
        return PreSendVerdict("retry",
                              f"перенос сделки {deal_id} пересчитать не удалось: {exc}")
    if done == "busy":
        # Вопрос переставляли одновременно с нами: письмо подождёт, следующая
        # проверка увидит, ссылается ли на него ещё ожидание.
        return PreSendVerdict("retry", f"перенос сделки {deal_id} пересчитывается")
    logger.info("Разговор с клиентом: перенос: сделка %s, %s → %s, %s",
                deal_id, was, became, done)
    return PreSendVerdict("cancel", _confirmation_moved_to(deal_order.order_at))


async def _confirmation_before_send(entry: NotificationOutboxEntry) -> PreSendVerdict:
    """Можно ли задавать вопрос по этому заказу прямо сейчас.

    Между планированием вопроса и его отправкой проходят сутки, и за эти сутки
    заказ мог исчезнуть. 2026-09-03 сделку удалили совсем — заказ завёлся по
    ошибке из дублированной записи календаря, — а письмо-вопрос осталось ждать
    своего часа. Решение владельца: по закрытой сделке вопросов не задаём.

    Владельцу об отмене не пишем: это не событие, а несостоявшееся событие.
    Счётчик уходит в суточную сводку разговора с клиентом.

    Три разных «нет» здесь путать нельзя. «Сделки нет» — отменяем письмо
    навсегда. «CRM не ответила» — откладываем: наказывать живого клиента
    за сетевую заминку нечестно. «Сделка не наша забота» (связь не нашлась
    ещё при заведении ожидания) — шлём: заказ, скорее всего, настоящий,
    и молчание было бы хуже лишнего вопроса.

    Последней сверяется дата: заказ жив, но его могли перенести (2026-10-10,
    сделка 31703481 — вопрос про 11.10 ушёл, хотя работа уже стояла на 31.10).
    Перенесли — вопрос пересчитывается на новую дату, а это письмо отменяется.
    В репетиции — только строка в логе, письмо уходит как раньше.
    """
    if not is_question_letter(entry.event_key):
        return PRE_SEND_OK
    if pool is None or not CLIENT_MESSAGING_ENABLED or not _amocrm_api_enabled():
        return PRE_SEND_OK

    async with pool.acquire() as conn:
        pending = await conn.fetchrow(
            """
            SELECT lead_id, deal_id, order_at, asked_sent_at, rescheduled_at, status
            FROM order_confirmations
            WHERE outbox_id = $1
            """,
            entry.id,
        )
    if pending is None:
        # Ни одно ожидание на это письмо не ссылается: вопрос переставили на
        # новое письмо, а это вернулось в очередь (ночная тишина, повтор, сбой
        # отправки). Ушло бы — клиент получил бы вопрос про старую дату, а
        # следом второй (ревью 13.10, правка 1). Законного пути получить такое
        # письмо иначе нет: ожидание и письмо ставятся вместе.
        logger.info("Разговор с клиентом: вопрос %s ни к одному заказу не относится",
                    entry.id)
        return PreSendVerdict("cancel", "вопрос больше не связан с заказом")
    if not pending["deal_id"]:
        return PRE_SEND_OK

    deal_id = int(pending["deal_id"])
    try:
        async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
            deal = await client.fetch_lead(deal_id)
    except AmoCRMAPIError as exc:
        if exc.status != 404:
            return PreSendVerdict("retry",
                                  f"amoCRM не ответила про сделку {deal_id}: {exc}")
        deal = None
    except Exception as exc:  # noqa: BLE001 — сеть моргнула, письмо подождёт
        return PreSendVerdict("retry",
                              f"сделку {deal_id} проверить не удалось: {exc}")

    if owner_handles(deal):
        allowed, reason = False, "владелец ведёт заказ сам"
    else:
        allowed, reason = may_ask_question(
            deal, rescheduled=pending["rescheduled_at"] is not None)

    # Галочку владелец мог поставить и на лиде — карточек в цепочке две, и
    # обещание «ставьте где удобно» держится только если робот смотрит обе.
    # Вопросов за сутки единицы, лишний запрос в CRM здесь ничего не стоит.
    lead: Mapping[str, Any] | None = None
    if allowed:
        try:
            async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
                lead = await client.fetch_lead(int(pending["lead_id"]))
                if owner_handles(lead):
                    allowed, reason = False, "владелец ведёт заказ сам"
        except Exception as exc:  # noqa: BLE001 — сеть моргнула, письмо подождёт
            return PreSendVerdict("retry",
                                  f"лид {pending['lead_id']} проверить не удалось: {exc}")
    if allowed:
        return await _confirmation_check_moved(entry, pending, deal=deal, lead=lead)

    logger.info("Разговор с клиентом: вопрос по сделке %s отменён — %s",
                deal_id, reason)
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE order_confirmations
            SET status = 'dropped',
                updated_at = NOW()
            WHERE outbox_id = $1
              AND status = 'planned'
            """,
            entry.id,
        )
        await conn.execute(
            """
            INSERT INTO amocrm_api_events (
                event_id, event_type, entity_id, payload, action, created_at
            )
            VALUES ($1, 'confirmation_status', $2, $3::jsonb, 'question_dropped', $4)
            ON CONFLICT (event_id) DO NOTHING
            """,
            f"confirmation_dropped:{entry.id}",
            str(pending["lead_id"]),
            json.dumps({"deal_id": deal_id, "reason": reason}, ensure_ascii=False),
            int(datetime.now(timezone.utc).timestamp()),
        )
    return PreSendVerdict("cancel", reason)


async def _confirmation_after_send(conn: asyncpg.Connection,
                                   entry: NotificationOutboxEntry) -> None:
    """Вопрос ушёл клиенту — с этой секунды ожидание живое.

    До этой отметки ответом не считается ничего: клиент мог написать по своему
    делу, и робот не имеет права принять это за «да». Запись идёт той же
    транзакцией, что и отметка «письмо отправлено», — разойдись они, робот
    получил бы отправленный вопрос, про который не помнит, что задавал.
    """
    if not is_question_letter(entry.event_key):
        return
    await conn.execute(
        """
        UPDATE order_confirmations
        SET asked_sent_at = NOW(),
            updated_at = NOW()
        WHERE outbox_id = $1
          AND asked_sent_at IS NULL
        """,
        entry.id,
    )


async def run_unasked_question_watch() -> None:
    """Письмо-вопрос умерло, так и не уйдя клиенту — зовём владельца.

    Заказ остаётся неподтверждённым, и робот по нему больше ничего не сделает:
    ждать ответа не на что, сторож молчунов такие заказы не видит (вопроса
    не было). Промолчать здесь значило бы оставить владельца в уверенности,
    что робот заказ ведёт.

    Отменённое письмо сюда тоже попадает: клиент вопроса не получил, а почему —
    ему всё равно. Не попадает единственная отмена — та, что робот сделал
    осознанно, узнав, что заказа больше нет в CRM (ожидание в статусе `dropped`).

    Ходит тем же ритмом, что и сторож молчунов: сигнал опаздывает максимум
    на десять минут.
    """
    if not CLIENT_MESSAGING_ENABLED or pool is None:
        return

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT oc.lead_id, oc.deal_id, oc.order_at, oc.asked_sent_at,
                   oc.notified_at, oc.phone_digits, oc.status,
                   o.status AS letter_status, o.last_error,
                   c.full_name, c.phone
            FROM order_confirmations oc
            JOIN notification_outbox o ON o.id = oc.outbox_id
            LEFT JOIN clients c ON c.id = oc.client_id
            WHERE oc.status = 'planned'
              AND oc.asked_sent_at IS NULL
              AND oc.notified_at IS NULL
              AND o.status IN ('failed', 'cancelled')
            ORDER BY oc.asked_at
            LIMIT 50
            """
        )

    called = 0
    for row in rows:
        # Запрос уже сузил выборку, но решение принимает правило: разойдись
        # они однажды — молчаливо победил бы SQL, а он тестами не покрыт.
        if not should_report_unasked(pending_status=str(row["status"]),
                                     letter_status=str(row["letter_status"]),
                                     asked_sent_at=row["asked_sent_at"],
                                     notified_at=row["notified_at"]):
            continue
        await _confirmation_notify_owner(owner_alert_text(
            kind="not_asked",
            name=row["full_name"],
            phone=_confirmation_owner_phone(row),
            order_at=_confirmation_order_at_msk(row),
            answer_text=None,
            lead_link=_confirmation_link(row),
            reason=letter_failure_words(row["last_error"]),
        ))
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_confirmations
                SET status = 'owner_notified',
                    notified_at = NOW(),
                    updated_at = NOW()
                WHERE lead_id = $1
                """,
                row["lead_id"],
            )
        called += 1

    if called:
        logger.info("Разговор с клиентом: позвал владельца к %s незаданным вопросам",
                    called)


async def run_confirmation_deferred_retry() -> None:
    """Заказы, отложенные до появления дочерней сделки, — разобрать заново.

    Сейлзбот amoCRM создаёт сделку через секунды после «Передано в работу»,
    но наш проход иногда приходит раньше него. Раньше робот в этом случае писал
    клиенту по данным лида и оставался без номера сделки: отменить такое письмо
    потом было нечем (2026-08-31, гостиница «Заречная» — сделку удалили, а
    вопрос клиенту продолжал ждать своего часа).

    Ходит тем же ритмом, что и опрос. Час ожидания — примерно шесть попыток;
    не появилась — бросаем и считаем в суточной сводке. Ждать дольше нечестно:
    вопрос уходит за сутки до работы, и бесконечное ожидание молча съело бы
    и письмо, и вопрос.
    """
    if not CLIENT_MESSAGING_ENABLED or pool is None or not _amocrm_api_enabled():
        return

    journal_type = ("confirmation_rehearsal" if CLIENT_MESSAGING_DRY_RUN
                    else "confirmation_status")
    now = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT event_id, entity_id, created_at
            FROM amocrm_api_events
            WHERE event_type = $1
              AND action = 'deferred'
            ORDER BY created_at
            LIMIT 50
            """,
            journal_type,
        )
    if not rows:
        return

    async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
        for row in rows:
            event_at = datetime.fromtimestamp(int(row["created_at"] or 0),
                                              tz=timezone.utc)
            if not should_keep_waiting(event_at=event_at, now=now):
                async with pool.acquire() as conn:
                    await _amocrm_mark_event_action(
                        conn, row["event_id"], "deal_never_came",
                        error="дочерняя сделка так и не появилась")
                logger.info("Разговор с клиентом: лид %s брошен — сделки нет",
                            row["entity_id"])
                continue
            try:
                await _confirmation_handle_lead(
                    client, int(row["entity_id"]),
                    dry_run=CLIENT_MESSAGING_DRY_RUN,
                    journal_key=str(row["event_id"]))
            except Exception as exc:  # noqa: BLE001 — один заказ не роняет проход
                logger.exception("Разговор с клиентом: отложенный лид %s "
                                 "не разобран: %s", row["entity_id"], exc)


async def run_confirmation_silence_watch() -> None:
    """Клиент молчит три часа после вопроса — зовём владельца, ровно один раз.

    Причина молчания роли не играет (решение владельца): не ответил, не увидел,
    нет мессенджера — владельцу в любом случае нужно позвонить самому.

    Три часа отсчитываются от факта отправки. По плановому времени робот звал бы
    владельца к молчанию по вопросу, которого ещё не задавал: между заведением
    ожидания и самим вопросом проходят дни.
    """
    if not CLIENT_MESSAGING_ENABLED or pool is None:
        return

    now = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT oc.lead_id, oc.deal_id, oc.order_at, oc.asked_sent_at,
                   oc.notified_at, oc.phone_digits, c.full_name, c.phone
            FROM order_confirmations oc
            LEFT JOIN clients c ON c.id = oc.client_id
            WHERE oc.status = 'planned'
              AND oc.asked_sent_at IS NOT NULL
              AND oc.notified_at IS NULL
              AND oc.asked_sent_at <= $1
            ORDER BY oc.asked_sent_at
            LIMIT 50
            """,
            now - SILENCE_LIMIT,
        )

    called = 0
    for row in rows:
        # Запрос уже сузил выборку, но решение принимает правило: разойдись
        # они однажды — молчаливо победил бы SQL, а он тестами не покрыт.
        if not should_call_owner(asked_sent_at=row["asked_sent_at"],
                                 notified_at=row["notified_at"], now=now):
            continue
        await _confirmation_notify_owner(owner_alert_text(
            kind="silence",
            name=row["full_name"],
            phone=_confirmation_owner_phone(row),
            order_at=_confirmation_order_at_msk(row),
            answer_text=None,
            lead_link=_confirmation_link(row),
        ))
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_confirmations
                SET status = 'owner_notified',
                    notified_at = NOW(),
                    updated_at = NOW()
                WHERE lead_id = $1
                """,
                row["lead_id"],
            )
        called += 1

    if called:
        logger.info("Разговор с клиентом: позвал владельца к %s молчунам", called)


# Обход переносов (ТЗ 2026-10-13, задача 2). Первый проход после старта бота
# смотрит на 30 дней назад по сохранённой дате: так подхватываются заказы,
# перенесённые до этой правки или пока бот стоял (сделка 31703481: вопрос про
# 11.10 ушёл, а работа уже стояла на 31.10). Дальше — на 7 дней назад: заказ
# переносят и тогда, когда старая дата уже прошла (работа не состоялась,
# заказ передвинули на следующую неделю; ревью 13.10, правка 4).
RESCHEDULE_FIRST_PASS_DEPTH = timedelta(days=30)
RESCHEDULE_DEPTH = timedelta(days=7)
# Лимит больше, чем у сторожей (50): те закрывают разобранное, и выборка
# у них тает, а здесь заказ остаётся в выборке до дня работы. Упрись обход
# в лимит — дальние заказы не проверялись бы вовсе, и перенос такого заказа
# на раннюю дату прошёл бы мимо. Поэтому лимит — потолок с запасом над всеми
# заказами впереди, а упёрлись в него — предупреждение в лог.
RESCHEDULE_WATCH_LIMIT = 200
# Чем кончаются заказы, которые проход не досмотрел: CRM не ответила, разбор
# упал, письмо было в отправке. Такой первый проход не засчитывается — иначе
# заказ с прошедшей сохранённой датой не проверился бы больше никогда
# (ревью 13.10, правка 2: 429 от amo клиент не повторяет).
RESCHEDULE_UNFINISHED = frozenset({"crm_silent", "error", "busy"})
_reschedule_watch_first_pass_done = False


async def _confirmation_watch_deal(client: AmoCRMAPIClient,
                                   row: Mapping[str, Any]) -> str:
    """Один заказ обхода переносов. Возвращает, чем кончилось.

    Действие правила (`none`, `replan`, `reask`, `update_time`), `rehearsal`
    в репетиции, `skip` — заказ не наш, `crm_silent` — CRM не ответила.
    """
    deal_id = int(row["deal_id"])
    try:
        deal: Mapping[str, Any] | None = await client.fetch_lead(deal_id)
    except AmoCRMAPIError as exc:
        if exc.status != 404:
            logger.warning("Перенос заказа: сделка %s не прочитана: %s", deal_id, exc)
            return "crm_silent"
        deal = None
    except Exception as exc:  # noqa: BLE001 — сеть моргнула, следующий проход повторит
        logger.warning("Перенос заказа: сделка %s не прочитана: %s", deal_id, exc)
        return "crm_silent"

    # Сделки нет, она ушла из воронки реализации или заказ ведёт владелец —
    # это работа отмены и проверки перед отправкой, обход туда не лезет.
    if (not deal or not deal.get("id")
            or int(deal.get("pipeline_id") or 0) != AMO_PIPELINE_REALIZATION
            or owner_handles(deal)):
        return "skip"

    deal_order = order_from_lead(deal, tz=MOSCOW_TZ)
    now = datetime.now(timezone.utc)
    action = decide_on_reschedule(
        saved_order_at=row["order_at"], deal_order_at=deal_order.order_at,
        asked_sent_at=row["asked_sent_at"], status=row["status"],
        now=now, tz=MOSCOW_TZ)
    if action == "none":
        return action

    was = row["order_at"].astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")
    became = deal_order.order_at.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M")
    if CLIENT_MESSAGING_DRY_RUN:
        logger.info("Разговор с клиентом (репетиция): перенос: сделка %s, %s → %s, %s",
                    deal_id, was, became, action)
        return "rehearsal"

    order = deal_order
    if not deal_order.address and action != "drop":
        # Адрес — как при планировании: из сделки, недостающее — из лида.
        # Лид читаем только тогда: заказов за проход много, переносов единицы.
        # Снятому вопросу (`drop`) нового письма нет — и адрес не нужен.
        try:
            lead: Mapping[str, Any] | None = await client.fetch_lead(int(row["lead_id"]))
        except AmoCRMAPIError as exc:
            if exc.status != 404:
                logger.warning("Перенос заказа: лид %s не прочитан: %s",
                               row["lead_id"], exc)
                return "crm_silent"
            lead = None
        except Exception as exc:  # noqa: BLE001 — следующий проход повторит
            logger.warning("Перенос заказа: лид %s не прочитан: %s", row["lead_id"], exc)
            return "crm_silent"
        order = prefer_deal_details(deal_order, order_from_lead(lead or {}, tz=MOSCOW_TZ))

    async with pool.acquire() as conn:
        done = await _confirmation_reschedule(conn, int(row["lead_id"]),
                                              order=order, now=now)
    if done != "none":
        # `none` здесь — снимать было нечего (вопрос в очереди не ждал): такая
        # строка придёт и в следующий проход, лог через каждые 10 минут не нужен.
        logger.info("Разговор с клиентом: перенос: сделка %s, %s → %s, %s",
                    deal_id, was, became, done)
    return done


async def run_confirmation_reschedule_watch() -> None:
    """Заказ перенесли — переставить вопрос «подтверждаете заказ?» заранее.

    Проверка перед отправкой видит перенос, только когда письмо уже в руках
    у работника очереди: за сутки до старой даты. Перенос на более раннюю дату
    к этому часу опоздал бы, а перенос после заданного вопроса она не видит
    вовсе — письма в очереди уже нет. Поэтому раз в 10 минут обход сверяет
    дату в сделке со всеми живыми ожиданиями. Что делать, решает правило
    `decide_on_reschedule`, пересчёт — `_confirmation_reschedule`: те же,
    что у проверки перед отправкой.

    Владельцу о перестановке не пишем (решение 3): след — только в журнале.
    В репетиции — только строка в логе, в базу и очередь ничего.
    """
    global _reschedule_watch_first_pass_done
    if not CLIENT_MESSAGING_ENABLED or pool is None or not _amocrm_api_enabled():
        return

    depth = (RESCHEDULE_DEPTH if _reschedule_watch_first_pass_done
             else RESCHEDULE_FIRST_PASS_DEPTH)
    async with pool.acquire() as conn:
        # Закрытые пересчётом (до новой даты было меньше суток) — тоже: второй
        # перенос на следующую неделю вернёт вопрос. Прочие `dropped` — нет.
        rows = await conn.fetch(
            """
            SELECT lead_id, deal_id, order_at, asked_sent_at, status
            FROM order_confirmations
            WHERE (status IN ('planned', 'confirmed', 'refused', 'owner_notified')
                   OR (status = 'dropped' AND reschedule_dropped_at IS NOT NULL))
              AND deal_id IS NOT NULL
              AND deal_id <> 0
              AND order_at > $1
            ORDER BY order_at
            LIMIT $2
            """,
            datetime.now(timezone.utc) - depth,
            RESCHEDULE_WATCH_LIMIT,
        )
    hit_limit = len(rows) >= RESCHEDULE_WATCH_LIMIT
    if hit_limit:
        logger.warning("Перенос заказа: выборка упёрлась в лимит %s — "
                       "дальние заказы в этот проход не сверены",
                       RESCHEDULE_WATCH_LIMIT)

    counters: dict[str, int] = {}
    if rows:
        async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
            for row in rows:
                try:
                    outcome = await _confirmation_watch_deal(client, row)
                except Exception as exc:  # noqa: BLE001 — один заказ не роняет проход
                    logger.exception("Перенос заказа: сделка %s не разобрана: %s",
                                     row["deal_id"], exc)
                    outcome = "error"
                counters[outcome] = counters.get(outcome, 0) + 1
    # Первый проход засчитывается, только если прошёл чисто; иначе следующий
    # снова смотрит на всю первую глубину.
    if not hit_limit and not RESCHEDULE_UNFINISHED.intersection(counters):
        _reschedule_watch_first_pass_done = True

    if any(key not in ("none", "skip") for key in counters):
        logger.info("Перенос заказа: %s", counters)


async def _amocrm_mark_unsorted_action(
    conn: asyncpg.Connection,
    uid: str,
    action: str,
    error: str | None = None,
) -> None:
    await conn.execute(
        "UPDATE amocrm_unsorted_seen SET action=$2, error=$3 WHERE uid=$1",
        uid,
        action,
        error,
    )


async def _amocrm_poll_unsorted_once(client: AmoCRMAPIClient) -> None:
    """Один проход опроса «Неразобранного» воронки `AMOCRM_PIPELINE_ID`.

    Новая запись отмечается в `amocrm_unsorted_seen`: выключатель
    `AMOCRM_UNSORTED_CARDS` выключен → `ignored` «выключено»; категория не
    `sip`/`chats` → `ignored` с названием категории; иначе заводится дело в
    `amocrm_unsorted_cards` со временем первой отправки и отметка `carded`.
    Курсор `unsorted` пишется на каждом проходе, даже пустом: по его
    `updated_at` сторож службы оповещений судит, жив ли опрос.
    """
    if pool is None:
        return
    default_cursor = _amocrm_default_cursor()
    async with pool.acquire() as conn:
        cursor = await _amocrm_get_cursor(conn, "unsorted", default_cursor)

    items = await client.fetch_unsorted(pipeline_id=AMOCRM_PIPELINE_ID, created_from=cursor)
    max_created_at = cursor
    for item in items:
        uid = str(item.get("uid") or item.get("id") or "").strip()
        if not uid:
            continue
        created_at = _amocrm_created_at(item, cursor)
        max_created_at = max(max_created_at, created_at)
        pipeline_id = _to_int(item.get("pipeline_id"), 0)
        if pipeline_id and pipeline_id != AMOCRM_PIPELINE_ID:
            continue
        async with pool.acquire() as conn:
            inserted = await conn.fetchval(
                """
                INSERT INTO amocrm_unsorted_seen (
                    uid, pipeline_id, payload, action, created_at
                )
                VALUES ($1, $2, $3::jsonb, 'pending', $4)
                ON CONFLICT (uid) DO NOTHING
                RETURNING uid
                """,
                uid,
                pipeline_id or None,
                _amocrm_payload_json(item),
                created_at,
            )
        if not inserted:
            continue
        # Сам опрос в Telegram не пишет: он только заводит дело, карточку шлёт
        # рассылка (`run_unsorted_cards_dispatch`).
        try:
            if not AMOCRM_UNSORTED_CARDS:
                async with pool.acquire() as conn:
                    await _amocrm_mark_unsorted_action(conn, uid, "ignored", "выключено")
                continue
            kind = unsorted_kind(item)
            if kind is None:
                category = str(item.get("category") or "").strip() or "нет"
                async with pool.acquire() as conn:
                    await _amocrm_mark_unsorted_action(conn, uid, "ignored", f"категория {category}")
                continue
            if kind == UNSORTED_KIND_MESSAGE and not AMOCRM_UNSORTED_MESSAGES:
                async with pool.acquire() as conn:
                    await _amocrm_mark_unsorted_action(conn, uid, "ignored", "сообщения выключены")
                continue
            embedded = item.get("_embedded") if isinstance(item.get("_embedded"), Mapping) else {}
            contacts = embedded.get("contacts") if isinstance(embedded.get("contacts"), list) else []
            contact = None
            if contacts and isinstance(contacts[0], Mapping) and contacts[0].get("id") is not None:
                try:
                    contact = await client.fetch_contact(int(contacts[0]["id"]))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to fetch amoCRM unsorted contact %s: %s", contacts[0].get("id"), exc)
            card = build_unsorted_card(item, api_base=AMOCRM_API_BASE, contact=contact)
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        """
                        INSERT INTO amocrm_unsorted_cards (
                            uid, kind, lead_id, contact_name, phone, event_at, next_send_at
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, $7)
                        ON CONFLICT (uid) DO NOTHING
                        """,
                        uid,
                        card.kind,
                        card.lead_id,
                        card.contact_name,
                        card.phone,
                        card.event_at,
                        first_send_at(datetime.now(timezone.utc)),
                    )
                    await _amocrm_mark_unsorted_action(conn, uid, "carded")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to process amoCRM unsorted %s: %s", uid, exc)
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE amocrm_unsorted_seen SET action='error', error=$2 WHERE uid=$1",
                    uid,
                    str(exc)[:500],
                )

    async with pool.acquire() as conn:
        await _amocrm_set_cursor(conn, "unsorted", max_created_at)


def _unsorted_card_from_row(row: Mapping[str, Any]) -> UnsortedCard:
    return UnsortedCard(
        uid=row["uid"],
        kind=row["kind"],
        lead_id=row["lead_id"],
        contact_name=row["contact_name"],
        phone=row["phone"],
        event_at=row["event_at"],
        link=build_lead_link(AMOCRM_API_BASE, row["lead_id"]),
    )


def _unsorted_card_messages(value: Any) -> list[tuple[int, int]]:
    """Сообщения карточки из колонки `messages` ({"<tg id>": message_id}) парами (чат, сообщение)."""
    pairs: list[tuple[int, int]] = []
    for chat_id, message_id in _amocrm_payload_from_db(value).items():
        chat, message = _to_int(chat_id, 0), _to_int(message_id, 0)
        if chat and message:
            pairs.append((chat, message))
    return pairs


def _unsorted_card_keyboard(card: UnsortedCard, card_id: int) -> InlineKeyboardMarkup:
    row: list[InlineKeyboardButton] = []
    if card.link:
        row.append(InlineKeyboardButton(text=OPEN_LEAD_BUTTON_TEXT, url=card.link))
    row.append(
        InlineKeyboardButton(
            text=done_button_text(card.kind),
            callback_data=f"{UNSORTED_DONE_CB_PREFIX}{card_id}",
        )
    )
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def _unsorted_card_deliver(
    card: UnsortedCard,
    card_id: int,
    *,
    previous: Sequence[tuple[int, int]],
    closed: bool = False,
) -> dict[int, int]:
    """Единственная точка доставки карточки «Неразобранного» админам.

    Всё, что уходит админам по делу — первая карточка, напоминание, закрытый
    вид, — идёт только через эту функцию. При переезде на шину оповещений её
    заменят на «положить событие в ящик»; дела, кнопки и текст останутся
    (ТЗ docs/plans/2026-09-23-amo-unsorted-cards.md, решение владельца 10, задача 3).

    `closed=False` — отправка: у каждого сообщения из `previous` удалить его
    (ошибку проглотить и записать в журнал), каждому админу из `ADMIN_TG_IDS`
    прислать карточку с кнопками заново; ответ — новые {админ: message_id}
    (кому не ушло, того в ответе нет).
    `closed=True` — закрытый вид: каждое сообщение из `previous` переписать
    текстом с «✅ …» и без кнопок; ответ — `previous` как есть.
    Текст простой, без разметки: в именах клиентов бывают `<` и `&`.
    """
    if closed:
        text = render_card_text(card, closed=True)
        for chat_id, message_id in previous:
            try:
                await bot.edit_message_text(
                    text=text,
                    chat_id=chat_id,
                    message_id=message_id,
                    parse_mode=None,
                    disable_web_page_preview=True,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Неразобранное: дело %s, не удалось закрыть карточку %s у %s: %s",
                    card_id, message_id, chat_id, exc,
                )
        return dict(previous)

    for chat_id, message_id in previous:
        try:
            await bot.delete_message(chat_id, message_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Неразобранное: дело %s, не удалось удалить карточку %s у %s: %s",
                card_id, message_id, chat_id, exc,
            )
    text = render_card_text(card)
    keyboard = _unsorted_card_keyboard(card, card_id)
    sent: dict[int, int] = {}
    for admin_id in sorted(ADMIN_TG_IDS):
        try:
            message = await bot.send_message(
                admin_id,
                text,
                parse_mode=None,
                disable_web_page_preview=True,
                reply_markup=keyboard,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Неразобранное: дело %s, не удалось отправить карточку %s: %s", card_id, admin_id, exc)
            continue
        sent[admin_id] = message.message_id
    return sent


async def _unsorted_card_send_due(card_id: int, moment: datetime) -> None:
    """Отправить одно наступившее дело под блокировкой его строки.

    Строка держится `FOR UPDATE` всё время отправки, до записи новых номеров
    сообщений. Нажатие кнопки (`unsorted_card_done_cb`) закрывает дело
    обновлением той же строки, поэтому ждёт конца отправки и получает уже новые
    номера сообщений — карточки у админов гарантированно переходят в закрытый
    вид. Закрыли раньше, чем дошла очередь, — выборка пустая, отправки нет.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT *
                FROM amocrm_unsorted_cards
                WHERE id=$1 AND status='open' AND next_send_at <= $2
                FOR UPDATE
                """,
                card_id,
                moment,
            )
            if row is None:
                return
            sent = await _unsorted_card_deliver(
                _unsorted_card_from_row(row),
                card_id,
                previous=_unsorted_card_messages(row["messages"]),
            )
            # Не ушло никому — время не двигаем: следующий проход через минуту
            # попробует снова, а не через час.
            next_send_at = next_reminder_at(moment) if sent else row["next_send_at"]
            await conn.execute(
                "UPDATE amocrm_unsorted_cards SET messages=$2::jsonb, next_send_at=$3 WHERE id=$1",
                card_id,
                json.dumps({str(chat_id): message_id for chat_id, message_id in sent.items()}),
                next_send_at,
            )


async def _unsorted_close_message_cards() -> None:
    """Сообщения выключены (`AMOCRM_UNSORTED_MESSAGES`): закрыть открытые дела по сообщениям.

    Решение владельца 2026-11-30. Закрываются все открытые дела вида «сообщение»,
    наступившие и нет; `done_by` пустой — закрыл бот, не админ. У админов карточка
    переходит в закрытый вид («✅ Ответил», без кнопок) — тем же путём, что после
    нажатия. Строку, которую держит рассылка, обновление ждёт и получает свежие
    номера сообщений.
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            UPDATE amocrm_unsorted_cards
            SET status='done', done_at=NOW()
            WHERE status='open' AND kind=$1
            RETURNING *
            """,
            UNSORTED_KIND_MESSAGE,
        )
    for row in rows:
        logger.info(
            "Неразобранное: дело %s (сообщение, сделка %s) закрыто ботом — сообщения выключены",
            row["id"], row["lead_id"],
        )
        await _unsorted_card_deliver(
            _unsorted_card_from_row(row),
            row["id"],
            previous=_unsorted_card_messages(row["messages"]),
            closed=True,
        )


async def run_unsorted_cards_dispatch(now: datetime | None = None) -> None:
    """Один проход рассылки карточек «Неразобранного» (фоновая задача, раз в минуту).

    Берёт открытые дела с наступившим временем отправки; по каждому у админов
    удаляет прежнюю карточку, присылает её заново и ставит время следующего
    напоминания (+1 час в окне 9–20 МСК). Независима от цикла опроса amoCRM:
    тот выходит навсегда при сбое авторизации, напоминания от этого не встают.
    Сообщения выключены (`AMOCRM_UNSORTED_MESSAGES`) — сначала закрывает открытые
    дела по сообщениям (`_unsorted_close_message_cards`).
    """
    if pool is None or not ADMIN_TG_IDS:
        return
    if not AMOCRM_UNSORTED_MESSAGES:
        try:
            await _unsorted_close_message_cards()
        except Exception as exc:  # noqa: BLE001
            # Сбой закрытия не должен останавливать карточки звонков ниже.
            logger.exception("Неразобранное: не удалось закрыть дела по сообщениям: %s", exc)
    moment = now or datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        due = await conn.fetch(
            """
            SELECT id
            FROM amocrm_unsorted_cards
            WHERE status='open' AND next_send_at <= $1
            ORDER BY next_send_at, id
            LIMIT 50
            """,
            moment,
        )
    for record in due:
        try:
            await _unsorted_card_send_due(record["id"], moment)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Неразобранное: дело %s, рассылка не удалась: %s", record["id"], exc)


# Регистрируется здесь, а не рядом с остальными кнопками ниже по файлу: там есть
# обработчики, отобранные только по состоянию сценария (например,
# `IncomeFSM.waiting_confirm`), — они перехватили бы нажатие админа, который
# в этот момент стоит в таком сценарии. Обработчики проверяются по порядку
# регистрации, этот — раньше их.
@dp.callback_query(F.data.startswith(UNSORTED_DONE_CB_PREFIX))
async def unsorted_card_done_cb(query: CallbackQuery):
    """Нажатие «Я перезвонил» / «Ответил» на карточке «Неразобранного» (задача 4 ТЗ 2026-09-23).

    Нажимать может только админ из `ADMIN_TG_IDS`. Дело закрывается одним
    обновлением «только если открыто» (ждёт, если строку держит рассылка, и
    получает её свежие номера сообщений); удалось — у обоих админов карточка
    переходит в закрытый вид. Уже закрыто — «Уже отмечено», у нажатого сообщения
    кнопки убираются (закрытый вид).
    """
    user_id = query.from_user.id
    if user_id not in ADMIN_TG_IDS:
        await query.answer("Недостаточно прав.")
        return
    card_id = _to_int((query.data or "")[len(UNSORTED_DONE_CB_PREFIX):], 0)
    if not card_id or pool is None:
        await query.answer("Дело не найдено.")
        return
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE amocrm_unsorted_cards
            SET status='done', done_by=$2, done_at=NOW()
            WHERE id=$1 AND status='open'
            RETURNING *
            """,
            card_id,
            user_id,
        )
        closed_now = row is not None
        if row is None:
            row = await conn.fetchrow("SELECT * FROM amocrm_unsorted_cards WHERE id=$1", card_id)
    if row is None:
        await query.answer("Дело не найдено.")
        return
    pressed = (
        (query.message.chat.id, query.message.message_id) if query.message is not None else None
    )
    if closed_now:
        logger.info(
            "Неразобранное: дело %s (%s, сделка %s) закрыл админ %s в %s",
            card_id, row["kind"], row["lead_id"], user_id, row["done_at"].isoformat(),
        )
        await query.answer()
        targets = _unsorted_card_messages(row["messages"])
        if pressed is not None and pressed not in targets:
            # Нажали на карточку, которой нет в деле (прежняя не удалилась
            # или номер не успел записаться), — её тоже закрыть.
            targets.append(pressed)
    else:
        await query.answer("Уже отмечено")
        targets = [pressed] if pressed is not None else []
    await _unsorted_card_deliver(_unsorted_card_from_row(row), card_id, previous=targets, closed=True)


# --- Сторож проведения заказов (ТЗ docs/plans/2026-10-13-order-close-reminder.md) ---

# Откуда брать записи календаря. Константа, а не имя прямо в запросе: тесты
# подменяют её таблицей с теми же колонками в своей схеме.
ORDER_CLOSE_JOBS_SOURCE = "adminbot.calendar_jobs"


async def _order_close_candidates(conn: Any, today: date) -> list[Any]:
    """Записи календаря для сторожа проведения заказов (задача 1 ТЗ 2026-10-13).

    Берёт две группы:
    - записи с `order_date` от `today − 14` до `today − 1` (московские даты),
      которые не проведены;
    - все записи с открытым напоминанием (`order_close_reminders.status='open'`)
      любой давности — проведённые тоже, чтобы рассылка их закрыла; открытое
      напоминание, чьей записи в календаре больше нет, приходит с `gone=True`.

    «Проведён» — любое из, начиная с 00:00 МСК дня накануне записи и без
    верхней границы (заказ бывает проведён через неделю):
    - заказ химчистки, привязанный к записи (`orders.calendar_event_id`);
    - заказ химчистки, где последние 10 цифр `orders.phone_digits` — любой из
      номеров записи;
    - не удалённая уборка клининга клиента с любым из номеров записи (дата —
      `coalesce(happened_at, created_at)`).

    Строка ответа: `event_id`, `order_date`, `client_name`, `address`,
    `services` (у пропавшей записи — дата из напоминания, остальное None),
    `reminder_id` и `reminder_status` (строка напоминания любого статуса, если
    есть), `gone`, `conducted`. Порядок — по дате записи. Ошибки базы не
    глушит: решает вызывающий.
    """
    first_day = today - timedelta(days=ORDER_CLOSE_LOOKBACK_DAYS)
    last_day = today - timedelta(days=1)
    return await conn.fetch(
        f"""
        WITH jobs AS (
            SELECT j.event_id, j.phones, j.order_date, j.client_name, j.address, j.services,
                   ((j.order_date - 1)::timestamp AT TIME ZONE 'Europe/Moscow') AS since
            FROM {ORDER_CLOSE_JOBS_SOURCE} j
            WHERE j.order_date BETWEEN $1 AND $2
               OR j.event_id IN (
                   SELECT event_id FROM order_close_reminders WHERE status = 'open'
               )
        ),
        checked AS (
            SELECT jobs.*,
                   (
                       EXISTS (
                           SELECT 1
                           FROM orders o
                           WHERE o.created_at >= jobs.since
                             AND (o.calendar_event_id = jobs.event_id
                                  OR right(o.phone_digits, 10) = ANY(jobs.phones))
                       )
                       OR EXISTS (
                           SELECT 1
                           FROM cleaning_orders co
                           JOIN clients c ON c.id = co.client_id
                           WHERE co.deleted_at IS NULL
                             AND coalesce(co.happened_at, co.created_at) >= jobs.since
                             AND right(c.phone_digits, 10) = ANY(jobs.phones)
                       )
                   ) AS conducted
            FROM jobs
        )
        SELECT coalesce(c.event_id, r.event_id) AS event_id,
               coalesce(c.order_date, r.order_date) AS order_date,
               c.client_name,
               c.address,
               c.services,
               r.id AS reminder_id,
               r.status AS reminder_status,
               (c.event_id IS NULL) AS gone,
               coalesce(c.conducted, false) AS conducted
        FROM checked c
        FULL JOIN order_close_reminders r ON r.event_id = c.event_id
        WHERE r.status = 'open'
           OR (c.event_id IS NOT NULL AND NOT c.conducted
               AND c.order_date BETWEEN $1 AND $2)
        ORDER BY order_date, event_id
        """,
        first_day,
        last_day,
    )


def _order_close_now() -> datetime:
    """Текущее время для рассылки и кнопки «Напомнить завтра» (тесты подменяют часы)."""
    return datetime.now(timezone.utc)


def _order_close_chats() -> list[int]:
    """Чаты напоминаний: «Заказы подтверждения» и чат сотрудников; 0 — не слать."""
    chats: list[int] = []
    for chat_id in (ORDERS_CONFIRM_CHAT_ID, STAFF_CHAT_ID):
        if chat_id and chat_id not in chats:
            chats.append(chat_id)
    return chats


def _order_close_fields(job: Mapping[str, Any] | None, order_date: date) -> dict[str, Any]:
    """Поля текста из записи календаря; записи нет — только дата из напоминания."""
    if job is None:
        return {"order_date": order_date, "client_name": None, "address": None, "services": None}
    return {
        "order_date": job["order_date"],
        "client_name": job["client_name"],
        "address": job["address"],
        "services": job["services"],
    }


async def _order_close_delete(reminder_id: int, messages: Sequence[tuple[int, int]]) -> None:
    """Удалить сообщения напоминания; не вышло (старое, удалено руками) — пропустить."""
    for chat_id, message_id in messages:
        try:
            await bot.delete_message(chat_id, message_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Сторож проведения: напоминание %s, не удалось удалить сообщение %s в %s: %s",
                reminder_id, message_id, chat_id, exc,
            )


async def _order_close_edit(reminder_id: int, messages: Sequence[tuple[int, int]], text: str) -> None:
    """Переписать сообщения напоминания текстом `text` и убрать кнопку; ошибки — пропустить.

    Текст простой, без разметки (`parse_mode=None`): в именах и адресах бывают `<`, `>`, `&`.
    """
    for chat_id, message_id in messages:
        try:
            await bot.edit_message_text(
                text=text,
                chat_id=chat_id,
                message_id=message_id,
                parse_mode=None,
                disable_web_page_preview=True,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Сторож проведения: напоминание %s, не удалось изменить сообщение %s в %s: %s",
                reminder_id, message_id, chat_id, exc,
            )


async def _order_close_refresh(job: Mapping[str, Any], moment: datetime, today: date) -> None:
    """Привести строку напоминания в соответствие свежему кандидату (до рассылки).

    - строки нет — завести открытой, первое напоминание `order_date + 1, 10:00`;
    - строка `closed`/`gone`, а запись снова среди непроведённых (заказ в боте
      удалили, запись вернули в календарь) — открыть, напомнить сразу (в окне);
    - открытая, запись пропала из календаря — последние сообщения удалить,
      статус `gone`, молча;
    - открытая, заказ провели — последние сообщения переписать на «✅ Заказ
      проведён» без кнопки, статус `closed`;
    - открытая, запись перенесли на сегодня или позже — последние сообщения
      удалить, строку не закрывать, ждать первого напоминания по новой дате.

    Изменения открытой строки — под `FOR UPDATE`: нажатие кнопки ждёт и видит
    уже новое состояние.
    """
    event_id = job["event_id"]
    status = job["reminder_status"]
    order_date = job["order_date"]
    if status is None:
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO order_close_reminders (event_id, order_date, next_send_at)
                VALUES ($1, $2, $3)
                ON CONFLICT (event_id) DO NOTHING
                """,
                event_id,
                order_date,
                order_close_first_send_at(order_date, moment),
            )
        logger.info("Сторож проведения: запись %s от %s не проведена — напоминание заведено", event_id, order_date)
        return
    if status != "open":
        async with pool.acquire() as conn:
            reopened = await conn.fetchval(
                """
                UPDATE order_close_reminders
                SET status='open', closed_at=NULL, order_date=$2, next_send_at=$3
                WHERE event_id=$1 AND status IN ('closed', 'gone')
                RETURNING id
                """,
                event_id,
                order_date,
                order_close_first_send_at(order_date, moment),
            )
        if reopened:
            logger.info("Сторож проведения: напоминание %s (запись %s) открыто заново", reopened, event_id)
        return
    if not (job["gone"] or job["conducted"] or order_date >= today):
        return
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT * FROM order_close_reminders WHERE event_id=$1 AND status='open' FOR UPDATE",
                event_id,
            )
            if row is None:
                return
            messages = _unsorted_card_messages(row["messages"])
            if job["gone"]:
                await _order_close_delete(row["id"], messages)
                await conn.execute(
                    "UPDATE order_close_reminders SET status='gone', closed_at=$2, messages='{}'::jsonb WHERE id=$1",
                    row["id"],
                    moment,
                )
                logger.info("Сторож проведения: напоминание %s (запись %s) — запись пропала из календаря", row["id"], event_id)
            elif job["conducted"]:
                await _order_close_edit(
                    row["id"], messages, order_close_done_text(**_order_close_fields(job, order_date))
                )
                await conn.execute(
                    "UPDATE order_close_reminders SET status='closed', closed_at=$2 WHERE id=$1",
                    row["id"],
                    moment,
                )
                logger.info("Сторож проведения: напоминание %s (запись %s) — заказ проведён", row["id"], event_id)
            else:
                next_send_at = order_close_first_send_at(order_date, moment)
                if messages or row["next_send_at"] != next_send_at or row["order_date"] != order_date:
                    await _order_close_delete(row["id"], messages)
                    await conn.execute(
                        """
                        UPDATE order_close_reminders
                        SET messages='{}'::jsonb, next_send_at=$2, order_date=$3
                        WHERE id=$1
                        """,
                        row["id"],
                        next_send_at,
                        order_date,
                    )
                    logger.info(
                        "Сторож проведения: напоминание %s (запись %s) — запись перенесли на %s",
                        row["id"], event_id, order_date,
                    )


async def _order_close_send_due(
    job: Mapping[str, Any], moment: datetime, chats: Sequence[int]
) -> None:
    """Отправить одно наступившее напоминание под блокировкой его строки.

    Как у «Неразобранного» (`_unsorted_card_send_due`): строка держится
    `FOR UPDATE` до записи новых номеров сообщений, нажатие «Напомнить завтра»
    ждёт и правит уже новые сообщения. Прежние сообщения удаляются, в каждый чат
    уходит новое с кнопкой. Отправка в один чат упала — в журнал, остальные
    чаты идут дальше; время следующего напоминания (+30 минут в окне)
    сдвигается всё равно, чтобы не повторять каждые 5 минут.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT *
                FROM order_close_reminders
                WHERE event_id=$1 AND status='open' AND next_send_at <= $2
                FOR UPDATE
                """,
                job["event_id"],
                moment,
            )
            if row is None:
                return
            reminder_id = row["id"]
            await _order_close_delete(reminder_id, _unsorted_card_messages(row["messages"]))
            text = order_close_text(**_order_close_fields(job, row["order_date"]))
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[[
                    InlineKeyboardButton(
                        text=ORDER_CLOSE_SNOOZE_BUTTON_TEXT,
                        callback_data=f"{ORDER_CLOSE_SNOOZE_CB_PREFIX}{reminder_id}",
                    )
                ]]
            )
            sent: dict[int, int] = {}
            for chat_id in chats:
                try:
                    message = await bot.send_message(
                        chat_id,
                        text,
                        parse_mode=None,
                        disable_web_page_preview=True,
                        reply_markup=keyboard,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Сторож проведения: напоминание %s, не удалось отправить в %s: %s",
                        reminder_id, chat_id, exc,
                    )
                    continue
                sent[chat_id] = message.message_id
            await conn.execute(
                "UPDATE order_close_reminders SET messages=$2::jsonb, next_send_at=$3 WHERE id=$1",
                reminder_id,
                json.dumps({str(chat_id): message_id for chat_id, message_id in sent.items()}),
                order_close_next_reminder_at(moment),
            )


async def run_order_close_reminders(now: datetime | None = None) -> None:
    """Один проход сторожа проведения заказов (фоновая задача, раз в 5 минут).

    Только при `ORDER_CLOSE_REMINDER_ENABLED`. Обновляет напоминания по
    кандидатам (`_order_close_candidates`, `_order_close_refresh`), затем —
    только в окне 10:00–20:00 МСК — по каждой открытой с наступившим временем
    удаляет прежние сообщения и шлёт новые в каждый заданный чат
    (`_order_close_send_due`). Ошибка по одному заказу не останавливает остальные.
    """
    if pool is None or not ORDER_CLOSE_REMINDER_ENABLED:
        return
    chats = _order_close_chats()
    if not chats:
        return
    moment = now or _order_close_now()
    today = moment.astimezone(MOSCOW_TZ).date()
    async with pool.acquire() as conn:
        candidates = await _order_close_candidates(conn, today)
    jobs: dict[str, Any] = {}
    for job in candidates:
        jobs[job["event_id"]] = job
        try:
            await _order_close_refresh(job, moment, today)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Сторож проведения: запись %s, обновление не удалось: %s", job["event_id"], exc)
    if not order_close_in_window(moment):
        return
    async with pool.acquire() as conn:
        due = await conn.fetch(
            """
            SELECT event_id
            FROM order_close_reminders
            WHERE status='open' AND next_send_at <= $1
            ORDER BY next_send_at, id
            LIMIT 50
            """,
            moment,
        )
    for record in due:
        job = jobs.get(record["event_id"])
        # Обновление строки могло упасть — тогда она осталась открытой, хотя заказ
        # уже проведён или перенесён. Решаем по свежему разбору кандидата
        # (ревью 13.10, п.2): лишнее «не проведён» хуже пропущенного прохода.
        if job is None or job["gone"] or job["conducted"] or job["order_date"] >= today:
            continue
        # Окно — перед каждой отправкой: на заказ до четырёх обращений к Telegram,
        # и медленный прокси утащил бы хвост прохода за 20:00 (ревью 13.10, п.3).
        if not order_close_in_window(now or _order_close_now()):
            break
        try:
            await _order_close_send_due(job, moment, chats)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Сторож проведения: запись %s, рассылка не удалась: %s", record["event_id"], exc)


# Регистрируется здесь, раньше обработчиков по состоянию сценария, — по той же
# причине, что и `unsorted_card_done_cb` выше. Нажатие приходит из рабочих чатов
# (групп): `IgnoreNonPrivateMiddleware` пропускает его по префиксу.
@dp.callback_query(F.data.startswith(ORDER_CLOSE_SNOOZE_CB_PREFIX))
async def order_close_snooze_cb(query: CallbackQuery):
    """Нажатие «Напомнить завтра» на напоминании сторожа проведения (задача 2 ТЗ 2026-10-13).

    Нажимать может любой в чате. Одно обновление «только если открыто»: тишина
    до 10:00 следующего дня, кто и когда нажал (ждёт, если строку держит
    рассылка, и получает её свежие номера сообщений). Удалось — в обоих чатах
    «Отложено до завтра — <кто нажал>», без кнопки. Уже проведён или запись
    пропала — короткий ответ и кнопка у нажатого сообщения убирается.
    """
    reminder_id = _to_int((query.data or "")[len(ORDER_CLOSE_SNOOZE_CB_PREFIX):], 0)
    if not reminder_id or pool is None:
        await query.answer("Напоминание не найдено.")
        return
    moment = _order_close_now()
    user = query.from_user
    name = (getattr(user, "full_name", None) or "").strip()
    if not name:
        name = f"@{user.username}" if getattr(user, "username", None) else str(user.id)
    job = None
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE order_close_reminders
            SET next_send_at=$2, snoozed_by=$3, snoozed_by_name=$4, snoozed_at=$5
            WHERE id=$1 AND status='open'
            RETURNING *
            """,
            reminder_id,
            order_close_snooze_until(moment),
            user.id,
            name,
            moment,
        )
        snoozed = row is not None
        if row is None:
            row = await conn.fetchrow("SELECT * FROM order_close_reminders WHERE id=$1", reminder_id)
        else:
            job = await conn.fetchrow(
                f"""
                SELECT order_date, client_name, address, services
                FROM {ORDER_CLOSE_JOBS_SOURCE}
                WHERE event_id=$1
                """,
                row["event_id"],
            )
    if row is None:
        await query.answer("Напоминание не найдено.")
        return
    pressed = (
        (query.message.chat.id, query.message.message_id) if query.message is not None else None
    )
    if snoozed:
        logger.info(
            "Сторож проведения: напоминание %s (запись %s) отложил до %s пользователь %s",
            reminder_id, row["event_id"], row["next_send_at"].isoformat(), user.id,
        )
        await query.answer()
        targets = _unsorted_card_messages(row["messages"])
        if pressed is not None and pressed not in targets:
            # Нажали на сообщение, которого нет в напоминании (прежнее не удалилось) — его тоже.
            targets.append(pressed)
        text = order_close_snoozed_text(**_order_close_fields(job, row["order_date"]), snoozed_by=name)
        await _order_close_edit(reminder_id, targets, text)
        return
    await query.answer("Заказ уже проведён" if row["status"] == "closed" else "Напоминание закрыто")
    if pressed is None:
        return
    try:
        await bot.edit_message_reply_markup(
            chat_id=pressed[0],
            message_id=pressed[1],
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Сторож проведения: напоминание %s, не удалось убрать кнопку у %s в %s: %s",
            reminder_id, pressed[1], pressed[0], exc,
        )


# --- Кнопка «Я уже перезвонил» робота автозвонка (ТЗ docs/plans/2026-10-23-autocall-manager-button.md) ---

# Откуда брать статус цепочки звонков. Константа, а не имя прямо в запросе:
# тесты подменяют её таблицей с теми же колонками в своей схеме.
AUTOCALL_LEADS_SOURCE = "adminbot.autocall_leads"
# Живая цепочка — те же статусы, что ACTIVE_STATUSES в
# raketa-admin-bot/adminbot/autocall/chain.py. Остальные (done, no_contact,
# gave_up, cancelled) — робот по сделке больше не звонит.
AUTOCALL_LIVE_STATUSES = ("queued", "calling", "error")
AUTOCALL_CALLED_ACCEPTED_LINE = "✅ Принято: робот по этой заявке больше не позвонит."


# Регистрируется здесь, раньше обработчиков по состоянию сценария, — по той же
# причине, что и `unsorted_card_done_cb` выше. Нажатие приходит из лички
# менеджера: `IgnoreNonPrivateMiddleware` его не глушит.
@dp.callback_query(F.data.startswith(AUTOCALL_CALLED_CB_PREFIX))
async def autocall_called_cb(query: CallbackQuery):
    """Нажатие «Я уже перезвонил» на сообщении робота автозвонка (задача 1 ТЗ 2026-10-23).

    Сообщение шлёт менеджеру админ-бот ключом рабочего бота, ролей не проверяем.
    Цепочка звонков по сделке живая — строка в `autocall_manager_callbacks`
    (повторное нажатие строку не трогает), к сообщению дописывается «✅ Принято…»,
    кнопка убирается; по этой строке админ-бот перед повтором остановит робота.
    Цепочки нет или она закончилась — без записи, кнопка убирается. Не удалась
    правка сообщения — нажатие всё равно записано: запись важнее вида сообщения.
    """
    if pool is None:
        await query.answer("Не получилось записать нажатие, нажмите ещё раз")
        return
    lead_id = _to_int((query.data or "")[len(AUTOCALL_CALLED_CB_PREFIX):], 0)
    user_id = query.from_user.id
    try:
        async with pool.acquire() as conn:
            status = await conn.fetchval(
                f"SELECT status FROM {AUTOCALL_LEADS_SOURCE} WHERE lead_id=$1",
                lead_id,
            )
            live = status in AUTOCALL_LIVE_STATUSES
            if live:
                await conn.execute(
                    """
                    INSERT INTO autocall_manager_callbacks (lead_id, tg_user_id)
                    VALUES ($1, $2)
                    ON CONFLICT (lead_id) DO NOTHING
                    """,
                    lead_id,
                    user_id,
                )
    except Exception:  # noqa: BLE001
        logger.exception(
            "Автозвонок: сбой базы при нажатии «Я уже перезвонил» по сделке %s",
            lead_id,
        )
        await query.answer("Не получилось записать нажатие, нажмите ещё раз")
        return
    message = query.message
    if live:
        logger.info(
            "Автозвонок: менеджер %s нажал «Я уже перезвонил» по сделке %s (цепочка %s)",
            user_id, lead_id, status,
        )
        await query.answer("Принято")
        if message is None:
            return
        old_text = getattr(message, "text", None) or ""
        if not old_text:
            # Telegram прислал недоступное сообщение без текста — текст не трогаем,
            # только убираем кнопку, как в ветке «уже не звонит».
            try:
                await bot.edit_message_reply_markup(
                    chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Автозвонок: сделка %s, нажатие записано, но кнопку убрать не удалось у %s: %s",
                    lead_id, message.message_id, exc,
                )
            return
        text = f"{old_text}\n\n{AUTOCALL_CALLED_ACCEPTED_LINE}"
        try:
            await bot.edit_message_text(
                text=text,
                chat_id=message.chat.id,
                message_id=message.message_id,
                parse_mode=None,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Автозвонок: сделка %s, нажатие записано, но сообщение %s не изменилось: %s",
                lead_id, message.message_id, exc,
            )
        return
    logger.info(
        "Автозвонок: «Я уже перезвонил» по сделке %s — цепочка %s, робот уже не звонит",
        lead_id, status or "не найдена",
    )
    await query.answer("Робот по этой заявке уже не звонит")
    if message is None:
        return
    try:
        await bot.edit_message_reply_markup(
            chat_id=message.chat.id,
            message_id=message.message_id,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[]),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Автозвонок: сделка %s, не удалось убрать кнопку у сообщения %s: %s",
            lead_id, message.message_id, exc,
        )


async def amocrm_api_polling_loop() -> None:
    if not _amocrm_api_enabled():
        logger.info("amoCRM API polling disabled")
        return
    logger.info("amoCRM API polling enabled for pipeline %s", AMOCRM_PIPELINE_ID)
    async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
        while True:
            try:
                await _amocrm_poll_unsorted_once(client)
            except AmoCRMAPIAuthError as exc:
                logger.error("amoCRM API auth failed; polling stopped: %s", exc)
                return
            except AmoCRMAPIRateLimitError as exc:
                logger.warning("amoCRM API rate limited; next cycle will retry: %s", exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.exception("amoCRM API polling cycle failed: %s", exc)
            await asyncio.sleep(AMOCRM_POLL_INTERVAL_SEC)


LEADS_PROMO_CAMPAIGNS: dict[str, list[str]] = {
    "week1": [
        "🚀 Ракета Клин\nДарим вам 300 бонусов на следующие 30 дней. Можно использовать на уборку или химчистку мебели и матрасов.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Здравствуйте! Мы из «Ракета Клин». На ваш счёт начислено 300 бонусов (действуют 30 дней). Используйте на любую химчистку или уборку.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
    "week2": [
        "🪑 Подарок! При чистке дивана или матраса — бесплатная чистка двух кухонных стульев или пуфика.\nБез спешки и мелкого текста — просто приятный бонус.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Чистим диван или матрас? 🎁 Подарим чистку 2 стульев или пуфика — в знак внимания.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
    "week3": [
        "🎁 На ваш счёт начислено 500 бонусов, они действуют 30 дней. Можно использовать на уборку или химчистку мебели и матрасов.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Небольшой повод обновить уют дома ✨ — 500 бонусов на 30 дней. Потратьте их на любую химчистку или уборку.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
    "week4": [
        "🔖 Скидка 10 % на наши услуги для вас. Если нужна уборка или чистка мебели — самое время.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Минус 10 % на уборку и химчистку мебели. Акция действует 30 дней 🙂\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
    "week5": [
        "💸 Скидка 500 ₽ на любой заказ — уборка или чистка мебели и матрасов. Акция действует 30 дней.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Немного сэкономим вам бюджет 🙂 — минус 500 ₽ на заказ. Услуги по уборке и химчистке мебели, действует 30 дней.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
    "week6": [
        "🧊 При заказе генеральной уборки — мойка холодильника в подарок. Чистота и свежесть без лишних слов.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
        "Дом любит заботу ✨ — закажите генеральную уборку, и мойка холодильника войдёт в подарок.\n🌐 raketaclean.ru  📞 +7 904 043 75 23\nОтветьте 1 и мы вам перезвоним. Для отписки — STOP",
    ],
}

LEADS_AUTO_REPLY = "Спасибо! Свяжемся с вами в ближайшее время."
# Отклик на промо — только чистая «1»: «1», «1.», «1!», «1)», с пробелами вокруг
# (решение владельца 1, ТЗ 2026-09-23 «автозвонок по промо»). Сверяется с
# текстом после strip(), целиком. Раньше хватало единицы в начале, и «160 на
# 200» уходило админам как отклик. Одна на ветки клиентов и лидов.
PROMO_INTEREST_RE = re.compile(r"1[.!)]?")
STOP_AUTO_REPLY = "Вы отписаны от промо рассылки и акций. Если понадобимся, просто напишите нам.\nraketaclean.ru +79040437523"
CLIENT_PROMO_INTEREST_REPLY = "Спасибо! Свяжемся с вами в ближайшее время."
LEADS_AUTO_REPLY_CAMPAIGN_PREFIX = "inbound_auto_reply"


def _compact_text_for_matching(value: str) -> str:
    return re.sub(r"[^0-9a-zа-я]+", "", value)


def _resolve_channel_kind(alias: str | None, default: str, channel_uuid: str | None = None) -> str:
    if channel_uuid:
        key = channel_uuid.strip().lower()
        mapped = CHANNEL_UUID_TO_KIND.get(key)
        if mapped:
            return mapped
    if alias:
        key = alias.strip().lower()
        mapped = CHANNEL_ALIAS_TO_KIND.get(key)
        if mapped:
            return mapped
    return default


def _extract_wahelp_message_id(payload: Mapping[str, Any] | None) -> str | None:
    if not isinstance(payload, Mapping):
        return None
    data = payload.get("data")
    candidates: Sequence[str] = ("message_id", "id", "wahelp_id")
    if isinstance(data, Mapping):
        for key in candidates:
            val = data.get(key)
            if val:
                return str(val)
        message = data.get("message")
        if isinstance(message, Mapping):
            for key in candidates:
                val = message.get(key)
                if val:
                    return str(val)
    for key in candidates:
        val = payload.get(key)
        if val:
            return str(val)
    return None


async def _log_lead_send(
    conn: asyncpg.Connection,
    *,
    lead_id: int,
    campaign: str,
    variant: int | None,
    wahelp_message_id: str | None,
    status: str = "sent",
) -> None:
    await conn.execute(
        """
        INSERT INTO lead_logs (
            lead_id, campaign, variant, wahelp_message_id, status, sent_at, created_at
        )
        VALUES ($1, $2, $3, $4, $5, NOW(), NOW())
        """,
        lead_id,
        campaign,
        variant,
        wahelp_message_id,
        status,
    )


async def _update_lead_log_status(
    conn: asyncpg.Connection,
    *,
    wahelp_message_id: str,
    status: str,
    event_time: datetime,
) -> bool:
    row = await conn.fetchrow(
        """
        SELECT id, status
        FROM lead_logs
        WHERE wahelp_message_id=$1
        ORDER BY id DESC
        LIMIT 1
        """,
        wahelp_message_id,
    )
    if not row:
        return False
    updates: list[str] = ["status = $2", "updated_at = NOW()"]
    params: list[Any] = [wahelp_message_id, status]
    idx = 3
    if status in {"delivered", "read"}:
        updates.append(f"delivered_at = COALESCE(delivered_at, ${idx})")
        params.append(event_time)
        idx += 1
    if status == "read":
        updates.append(f"read_at = COALESCE(read_at, ${idx})")
        params.append(event_time)
        idx += 1
    if status == "failed":
        updates.append(f"failed_at = COALESCE(failed_at, ${idx})")
        params.append(event_time)
        idx += 1
    sql = "UPDATE lead_logs SET " + ", ".join(updates) + " WHERE wahelp_message_id = $1"
    await conn.execute(sql, *params)
    return True


async def _log_lead_response(
    conn: asyncpg.Connection,
    *,
    lead_id: int,
    response_kind: str,
    response_text: str,
) -> None:
    await conn.execute(
        """
        INSERT INTO lead_logs (
            lead_id, campaign, variant, status, response_kind, response_text, response_at, created_at
        )
        VALUES ($1, 'inbound', NULL, 'received', $2, $3, NOW(), NOW())
        """,
        lead_id,
        response_kind,
        response_text,
    )


async def _lead_promo_awaiting_answer(conn: asyncpg.Connection, lead_id: int) -> bool:
    """Приходило ли лиду промо, на которое он ещё не ответил.

    Правило владельца (решение 2, ТЗ 2026-09-23 «автозвонок по промо») — одно
    для клиентов и лидов, срок не ограничен. Рассылка — строка `lead_logs` с
    кампанией из `LEADS_PROMO_CAMPAIGNS`, `sent_at` и статусом не `failed`
    (недошедшая рассылка промо не считается — правка 1, ревью 2026-09-23);
    ответ — входящее `interest` или `stop` позже самой поздней такой рассылки.
    Автоответы (`inbound_auto_reply_*`) и прочие входящие рассылкой не считаются.
    """
    return bool(await conn.fetchval(
        """
        WITH last_promo AS (
            SELECT MAX(sent_at) AS sent_at
            FROM lead_logs
            WHERE lead_id = $1
              AND campaign = ANY($2::text[])
              AND sent_at IS NOT NULL
              AND COALESCE(status, '') <> 'failed'
        )
        SELECT lp.sent_at IS NOT NULL
           AND NOT EXISTS (
               SELECT 1
               FROM lead_logs r
               WHERE r.lead_id = $1
                 AND r.campaign = 'inbound'
                 AND r.response_kind IN ('interest', 'stop')
                 AND r.response_at > lp.sent_at
           )
        FROM last_promo lp
        """,
        lead_id,
        list(LEADS_PROMO_CAMPAIGNS),
    ))


async def _record_promo_callback(
    conn: asyncpg.Connection,
    *,
    source: str,
    client_id: int | None = None,
    lead_id: int | None = None,
    phone: str | None,
    name: str | None,
    response_text: str,
    kind: str = "promo",
    burn_amount: int | None = None,
    burn_date: date | None = None,
) -> None:
    """Заявка на звонок по отклику на промо — строка `promo_callbacks`.

    Договорённость с админ-ботом (миграция 0015): он читает новые строки,
    заводит сделку в «Новом лиде» с тегом «Отклик на промо», дальше звонит
    автозвонок. Рабочий бот в CRM не пишет. Сбой записи не должен лишить
    человека ответа: исключение уходит в журнал, обработчик идёт дальше.

    `kind='burn_warning'` — «1» на предупреждение о сгорании бонусов (Р-15,
    миграция 0020): с суммой и датой из письма админ-бот называет сделку
    «Сгорание бонусов — <имя>» и пишет примечание.
    """
    try:
        await conn.execute(
            """
            INSERT INTO promo_callbacks
                (source, client_id, lead_id, phone, name, response_text, kind, burn_amount, burn_date)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            source,
            client_id,
            lead_id,
            phone,
            name,
            response_text,
            kind,
            burn_amount,
            burn_date,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "Не записал заявку на звонок по отклику на промо (%s %s)",
            source,
            client_id if source == "client" else lead_id,
        )


async def _send_lead_auto_reply(
    conn: asyncpg.Connection,
    *,
    lead_row: Mapping[str, Any],
    response_kind: str,
    text: str,
    channel_kind: str = "leads",
) -> None:
    status = "sent"
    wahelp_message_id: str | None = None
    try:
        name = lead_row["full_name"] or lead_row["name"] or "Лид"
        contact = ClientContact(
            client_id=lead_row["id"],
            phone=lead_row["phone"],
            name=name,
            preferred_channel=channel_kind,
            recipient_kind="lead",
            lead_user_id=lead_row.get("wahelp_user_id_leads"),
            requires_connection=bool(lead_row.get("wahelp_requires_connection")),
        )
        result = await send_with_rules(conn, contact, text=text)
        payload = result.response if isinstance(result.response, Mapping) else None
        wahelp_message_id = _extract_wahelp_message_id(payload)
    except DailySendLimitReached as exc:
        status = "failed"
        logger.warning("Daily limit reached for lead auto-reply %s: %s", lead_row["id"], exc)
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        logger.warning("Failed to send %s auto-reply to lead %s: %s", response_kind, lead_row["id"], exc)
    await _log_lead_send(
        conn,
        lead_id=lead_row["id"],
        campaign=f"{LEADS_AUTO_REPLY_CAMPAIGN_PREFIX}_{response_kind}",
        variant=None,
        wahelp_message_id=wahelp_message_id,
        status=status,
    )


def _get_leads_campaign_text(campaign: str, variant: int) -> str:
    variants = LEADS_PROMO_CAMPAIGNS.get(campaign) or []
    idx = max(1, min(len(variants), variant)) - 1
    return variants[idx]


def _random_leads_interval() -> int:
    return random.randint(LEADS_MIN_INTERVAL_SEC, LEADS_MAX_INTERVAL_SEC)


async def _sleep_between_leads(current_index: int, total: int) -> None:
    if current_index >= total - 1:
        return
    await asyncio.sleep(_random_leads_interval())


async def _select_leads_for_campaign(conn: asyncpg.Connection, *, campaign: str, limit: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT id, phone, full_name, name, promo_last_sent_at,
               wahelp_user_id_leads,
               COALESCE(wahelp_requires_connection, false) AS wahelp_requires_connection
        FROM leads
        WHERE NOT COALESCE(promo_stop, false)
          AND phone IS NOT NULL
          AND phone <> ''
          AND tg_id IS NOT NULL
          AND (promo_last_sent_at IS NULL OR promo_last_sent_at <= NOW() - INTERVAL '4 months')
        ORDER BY promo_last_sent_at NULLS FIRST, id
        LIMIT $1
        """,
        limit,
    )


async def _send_leads_campaign_batch() -> None:
    if pool is None:
        return
    if LEADS_MAX_PER_DAY <= 0:
        logger.info("Leads promo disabled: LEADS_MAX_PER_DAY=%s", LEADS_MAX_PER_DAY)
        return
    promo_texts = get_promo_texts()
    available_campaigns = list(LEADS_PROMO_CAMPAIGNS.keys())
    async with pool.acquire() as conn:
        campaign = LEADS_PROMO_CAMPAIGN
        if not promo_texts:
            if not available_campaigns:
                logger.warning("No leads promo campaigns defined")
                return
            if campaign not in LEADS_PROMO_CAMPAIGNS:
                campaign = available_campaigns[0]
        leads = await _select_leads_for_campaign(conn, campaign=campaign, limit=LEADS_MAX_PER_DAY)
        if not leads:
            logger.info("No leads to send for campaign %s", campaign)
            return
        sent = delivered = read = failed = 0
        responses_interest = responses_stop = responses_other = 0
        today_start_msk = datetime.now(MOSCOW_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_utc = today_start_msk.astimezone(timezone.utc)
        total_leads = len(leads)
        for idx, lead in enumerate(leads):
            if lead.get("wahelp_requires_connection"):
                logger.info("Skipping lead %s due to missing Wahelp connection", lead["id"])
                failed += 1
                await _sleep_between_leads(idx, total_leads)
                continue
            if promo_texts:
                current_campaign = "sheet"
                variant = (idx % len(promo_texts)) + 1
                text = promo_texts[idx % len(promo_texts)]
            else:
                current_campaign = random.choice(available_campaigns)
                variants = LEADS_PROMO_CAMPAIGNS.get(current_campaign) or []
                variant = random.randint(1, len(variants)) if variants else 1
                text = _get_leads_campaign_text(current_campaign, variant)
            name = lead["full_name"] or lead["name"] or "Клиент"
            phone = lead["phone"]
            wahelp_payload = None
            wahelp_message_id = None
            try:
                contact = ClientContact(
                    client_id=lead["id"],
                    phone=phone,
                    name=name,
                    preferred_channel="leads",
                    recipient_kind="lead",
                    lead_user_id=lead.get("wahelp_user_id_leads"),
                    requires_connection=bool(lead.get("wahelp_requires_connection")),
                )
                result = await send_with_rules(conn, contact, text=text)
                wahelp_payload = result.response if isinstance(result.response, Mapping) else None
                wahelp_message_id = _extract_wahelp_message_id(wahelp_payload)
                sent += 1
                await _log_lead_send(
                    conn,
                    lead_id=lead["id"],
                    campaign=current_campaign,
                    variant=variant,
                    wahelp_message_id=wahelp_message_id,
                    status="sent",
                )
                await conn.execute(
                    """
                    UPDATE leads
                    SET promo_last_sent_at = NOW(),
                        promo_last_campaign = $2,
                        promo_last_variant = $3,
                        last_updated = NOW()
                    WHERE id = $1
                    """,
                    lead["id"],
                    current_campaign,
                    variant,
                )
            except DailySendLimitReached as exc:
                logger.warning("Daily limit reached during leads promo: %s", exc)
                break
            except WahelpAPIError as exc:
                error_text = str(exc)
                if "Too Many Requests" in error_text or "Слишком много попыток" in error_text:
                    logger.warning("Lead promo rate limited (lead=%s): %s", lead["id"], exc)
                    await _log_lead_send(
                        conn,
                        lead_id=lead["id"],
                        campaign=current_campaign,
                        variant=variant,
                        wahelp_message_id=wahelp_message_id,
                        status="failed",
                    )
                    failed += 1
                    await _sleep_between_leads(idx, total_leads)
                    continue
                failed += 1
                logger.warning("Lead promo send failed (lead=%s): %s", lead["id"], exc)
                await _log_lead_send(
                    conn,
                    lead_id=lead["id"],
                    campaign=current_campaign,
                    variant=variant,
                    wahelp_message_id=wahelp_message_id,
                    status="failed",
                )
                await _sleep_between_leads(idx, total_leads)
                continue
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.warning("Lead promo send failed (lead=%s): %s", lead["id"], exc)
                await _log_lead_send(
                    conn,
                    lead_id=lead["id"],
                    campaign=current_campaign,
                    variant=variant,
                    wahelp_message_id=wahelp_message_id,
                    status="failed",
                )
                await _sleep_between_leads(idx, total_leads)
                continue

            await _sleep_between_leads(idx, total_leads)

    # Подсчёт статусов/реакций за сегодня
    today_start_msk = datetime.now(MOSCOW_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_utc = today_start_msk.astimezone(timezone.utc)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT status, count(*) AS cnt
            FROM lead_logs
            WHERE sent_at >= $1
              AND campaign = ANY($2::text[])
            GROUP BY status
            """,
            today_start_utc,
            available_campaigns,
        )
        for row in rows:
            if row["status"] == "sent":
                sent = row["cnt"]
            elif row["status"] == "delivered":
                delivered = row["cnt"]
            elif row["status"] == "read":
                read = row["cnt"]
            elif row["status"] == "failed":
                failed = row["cnt"]
        resp_rows = await conn.fetch(
            """
            SELECT response_kind, count(*) AS cnt
            FROM lead_logs
            WHERE response_at >= $1
              AND campaign = 'inbound'
            GROUP BY response_kind
            """,
            today_start_utc,
        )
        for row in resp_rows:
            kind = (row["response_kind"] or "").lower()
            if kind == "interest":
                responses_interest = row["cnt"]
            elif kind == "stop":
                responses_stop = row["cnt"]
            else:
                responses_other += row["cnt"]
    summary_lines = [
        f"Промо лиды ({', '.join(available_campaigns)})",
        f"Отправлено: {sent}",
        f"Доставлено: {delivered}",
        f"Прочитано: {read}",
        f"1: {responses_interest}",
        f"STOP: {responses_stop}",
        f"Другое: {responses_other}",
        f"Failed: {failed}",
    ]
    try:
        target_chat = LOGS_CHAT_ID or MARKETING_LOG_CHAT_ID
        if target_chat:
            await bot.send_message(target_chat, "\n".join(summary_lines))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to send marketing summary: %s", exc)



async def ensure_order_masters_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS order_masters (
            order_id    integer REFERENCES orders(id) ON DELETE CASCADE,
            master_id   integer REFERENCES staff(id) ON DELETE CASCADE,
            share_fraction numeric(10,4) NOT NULL DEFAULT 1.0,
            fuel_pay    numeric(12,2) NOT NULL DEFAULT 0,
            created_at  timestamptz NOT NULL DEFAULT NOW(),
            PRIMARY KEY (order_id, master_id)
        );
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_masters_master
        ON order_masters(master_id);
        """
    )


async def ensure_orders_wire_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE orders
        ADD COLUMN IF NOT EXISTS awaiting_wire_payment boolean NOT NULL DEFAULT false;
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_promo_reeng_next
        ON promo_reengagements(next_send_at)
        """
    )


async def ensure_orders_address_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE orders
        ADD COLUMN IF NOT EXISTS address text;
        """
    )


async def ensure_pending_order_reports_schema(conn: asyncpg.Connection) -> None:
    """Очередь отложенного отчёта в чат и сообщения о деньгах — двух контуров:
    заказы химчистки (задача 5 ТЗ «адреса до конца», 2026-09-16) и уборки
    клининга (задача 3 ТЗ «адреса в клининге», 2026-09-17). Номера уборок и
    заказов пересекаются, поэтому контур различает явная колонка `kind`
    ('order'|'cleaning'), а не догадка по `order_id` — ключ составной.
    См. app/migrations/0009_pending_order_reports.sql,
    0011_pending_order_reports_kind.sql."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_order_reports (
            kind        text NOT NULL DEFAULT 'order',
            order_id    integer NOT NULL,
            payload     jsonb NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            sent_at     timestamptz,
            PRIMARY KEY (kind, order_id)
        );
        """
    )
    await conn.execute(
        """
        ALTER TABLE pending_order_reports
        ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'order';
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_pending_order_reports_pending
        ON pending_order_reports (created_at)
        WHERE sent_at IS NULL;
        """
    )


async def ensure_cashbook_wire_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE cashbook_entries
        ADD COLUMN IF NOT EXISTS awaiting_order boolean NOT NULL DEFAULT false;
        """
    )
    await conn.execute(
        """
        ALTER TABLE cashbook_entries
        ADD COLUMN IF NOT EXISTS category text;
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_cashbook_entries_awaiting
        ON cashbook_entries(awaiting_order)
        WHERE kind='income';
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_cashbook_entries_expense_category
        ON cashbook_entries(category)
        WHERE kind='expense' AND category IS NOT NULL;
        """
    )


async def ensure_order_payments_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS order_payments (
            id serial PRIMARY KEY,
            order_id integer REFERENCES orders(id) ON DELETE CASCADE,
            method text NOT NULL,
            amount numeric(12,2) NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT NOW()
        );
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_order_payments_order
        ON order_payments(order_id);
        """
    )
    await conn.execute(
        """
        INSERT INTO order_payments (order_id, method, amount, created_at)
        SELECT o.id, o.payment_method, COALESCE(o.amount_cash, 0), COALESCE(o.created_at, NOW())
        FROM orders o
        WHERE NOT EXISTS (
            SELECT 1 FROM order_payments op WHERE op.order_id = o.id
        );
        """
    )


async def ensure_orders_rating_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE orders
        ADD COLUMN IF NOT EXISTS rating_score smallint,
        ADD COLUMN IF NOT EXISTS rating_comment text,
        ADD COLUMN IF NOT EXISTS rating_requested_at timestamptz,
        ADD COLUMN IF NOT EXISTS rating_replied_at timestamptz;
        """
    )


def _add_months(dt: datetime, months: int) -> datetime:
    if months == 0:
        return dt
    month = dt.month - 1 + months
    year = dt.year + month // 12
    month = month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _format_bonus_amount(amount: int | Decimal) -> str:
    try:
        value = int(Decimal(amount))
    except Exception:  # pragma: no cover - fallback
        value = int(amount)
    return f"{value:,}".replace(",", " ")


async def _ensure_min_bonus_for_promo(conn: asyncpg.Connection, client_id: int) -> tuple[int, datetime | None]:
    current_balance = await conn.fetchval(
        "SELECT COALESCE(bonus_balance, 0) FROM clients WHERE id=$1",
        client_id,
    )
    expire_at = await _get_next_bonus_expire_date(conn, client_id)
    if (current_balance or 0) > 0:
        return int(current_balance or 0), expire_at

    amount = PROMO_BONUS_VALUE
    expires_at = (datetime.now(MOSCOW_TZ) + timedelta(days=PROMO_BONUS_TTL_DAYS)).astimezone(timezone.utc)
    await conn.execute(
        """
        INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at, expires_at, meta)
        VALUES ($1, $2, 'promo', NOW(), NOW(), $3, jsonb_build_object('bonus_type','promo_reengage'))
        """,
        client_id,
        amount,
        expires_at,
    )
    await conn.execute(
        """
        UPDATE clients
        SET bonus_balance = COALESCE(bonus_balance,0) + $1,
            last_updated = NOW()
        WHERE id=$2
        """,
        amount,
        client_id,
    )
    return amount, expires_at


async def _schedule_promo_notification(
    conn: asyncpg.Connection,
    *,
    client_id: int,
    event_key: str,
) -> bool:
    bonus_amount, expire_at = await _ensure_min_bonus_for_promo(conn, client_id)
    delay_seconds = random.randint(*PROMO_RANDOM_DELAY_RANGE)
    scheduled_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
    payload = {
        "bonus": _format_bonus_amount(bonus_amount),
        "expire_date": _format_expire_label(expire_at),
    }
    await _try_enqueue_notification(
        conn,
        event_key=event_key,
        client_id=client_id,
        payload=payload,
        scheduled_at=scheduled_at,
    )
    return True


def _split_amount(amount: Decimal, parts: int) -> list[Decimal]:
    if parts <= 0:
        return []
    if parts == 1:
        return [amount]
    per_part = (amount / parts)
    result: list[Decimal] = []
    remaining = amount
    for idx in range(parts):
        if idx == parts - 1:
            portion = remaining
        else:
            portion = qround_ruble(per_part)
            remaining -= portion
        result.append(portion)
    return result


def _format_staff_name(record: Mapping[str, Any]) -> str:
    first = (record.get("first_name") or "").strip()
    last = (record.get("last_name") or "").strip()
    if first or last:
        return f"{first} {last}".strip()
    return record.get("nickname") or record.get("display") or f"ID {record.get('id')}"


async def _schedule_birthday_congrats(
    conn: asyncpg.Connection,
    *,
    client_id: int,
    bonus_balance: int,
) -> None:
    current_variant = await conn.fetchval(
        "SELECT COALESCE(last_bday_template, 0) FROM clients WHERE id=$1",
        client_id,
    ) or 0
    next_variant = (int(current_variant) % len(BDAY_TEMPLATE_KEYS)) + 1
    await conn.execute(
        """
        UPDATE clients
        SET last_bday_template=$1,
            last_updated = NOW()
        WHERE id=$2
        """,
        next_variant,
        client_id,
    )
    event_key = BDAY_TEMPLATE_KEYS[next_variant - 1]
    delay_seconds = random.randint(60, 3600)
    scheduled_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
    payload = {
        "bonus_balance": _format_bonus_amount(bonus_balance),
    }
    await _try_enqueue_notification(
        conn,
        event_key=event_key,
        client_id=client_id,
        payload=payload,
        scheduled_at=scheduled_at,
    )


async def _enqueue_wire_payment_received(
    conn: asyncpg.Connection,
    *,
    client_id: int,
    amount: Decimal,
) -> None:
    await _try_enqueue_notification(
        conn,
        event_key="order_wire_payment_received",
        client_id=client_id,
        payload={"amount_paid": format_money(amount)},
    )


async def _process_promo_stage(conn: asyncpg.Connection, stage: int) -> int:
    """Отбор кандидатов на промо. Работает только первый этап.

    Второй этап (повторное касание, promo_reengage_second) отключён 2026-08-12:
    он никогда не отправлял сообщений, кандидатов не выбирал. Решение владельца —
    оставить одно касание. Текст promo_reengage_second сохранён в
    docs/notification_rules.json как заготовка.
    """
    if stage == 1:
        rows = await conn.fetch(
            """
            SELECT c.id AS client_id
            FROM clients c
            LEFT JOIN promo_reengagements pr ON pr.client_id = c.id
            WHERE c.phone IS NOT NULL
              AND c.phone <> ''
              AND c.phone_digits IS NOT NULL
              AND c.last_order_at IS NOT NULL
              AND c.last_order_at <= (NOW() - INTERVAL '8 months')
              AND COALESCE(c.notifications_enabled, true)
              AND NOT COALESCE(c.promo_opt_out, false)
              AND COALESCE(pr.response_kind, '') <> 'stop'
            ORDER BY pr.last_sent_at NULLS FIRST, c.id
            LIMIT $1
            """,
            PROMO_DAILY_LIMIT,
        )
        if not rows:
            return 0
        count = 0
        for row in rows:
            if await _schedule_promo_notification(conn, client_id=row["client_id"], event_key="promo_reengage_first"):
                await conn.execute(
                    """
                    INSERT INTO promo_reengagements (client_id, last_variant_sent, last_sent_at, next_send_at, responded_at, response_kind)
                    VALUES ($1, 1, NOW(), NULL, NULL, NULL)
                    ON CONFLICT (client_id) DO UPDATE
                    SET last_variant_sent = 1,
                        last_sent_at = NOW(),
                        next_send_at = NULL,
                        responded_at = NULL,
                        response_kind = NULL
                    """,
                    row["client_id"],
                )
                count += 1
        return count

    return 0


async def _confirmation_notify_owner(text: str) -> None:
    """Сообщение владельцу. Он единственный получатель этого бота."""
    for admin_id in ADMIN_TG_IDS:
        try:
            await bot.send_message(admin_id, text, disable_web_page_preview=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось написать владельцу %s о заказе: %s",
                           admin_id, exc)


def _confirmation_owner_phone(pending: Mapping[str, Any]) -> str:
    """Телефон для владельца — целиком (его решение 2026-08-26): бот приватный,
    и владельцу нужно позвонить клиенту, не открывая CRM."""
    phone = pending.get("phone")
    if phone:
        return str(phone)
    digits = str(pending.get("phone_digits") or "")
    return f"+{digits}" if digits else "неизвестен"


def _confirmation_link(pending: Mapping[str, Any]) -> str | None:
    """Ссылка для владельца — на сделку реализации: в ней заказ и живёт.
    Связь не нашлась — даём лид, чтобы он всё равно попал в нужную карточку."""
    return build_lead_link(AMOCRM_API_BASE,
                           pending.get("deal_id") or pending.get("lead_id"))


def _confirmation_order_at_msk(pending: Mapping[str, Any]) -> datetime | None:
    """Время работы в московском поясе: в базе оно лежит в UTC, а владелец
    читает часы своего города."""
    order_at = pending.get("order_at")
    return order_at.astimezone(MOSCOW_TZ) if order_at is not None else None


async def _confirmation_pending_for(digits: str | Sequence[str]) -> asyncpg.Record | None:
    """Живое ожидание подтверждения по телефону клиента.

    Номеров может быть несколько — один собеседник у двух клиентов (Р-42 п. 4):
    тогда ответ относится к последнему заданному вопросу. Номер один — к
    последнему заведённому ожиданию.

    Живое — значит вопрос клиенту **уже ушёл** (`asked_sent_at`). Заведённое,
    но ещё не отправленное ожидание сюда не попадает: пока вопроса не было,
    любое письмо клиента — его собственное дело. Отбор идёт в запросе, а не
    после него, ради редкого, но злого случая: у клиента два заказа подряд,
    свежий ещё не спрошен, а ответ пришёл на предыдущий.

    Ожидание умирает с началом работы (`PENDING_TTL_AFTER_ORDER`, решение
    владельца 2026-10-23): подтверждать уже нечего — мастер на месте.
    """
    if pool is None:
        return None
    numbers = [digits] if isinstance(digits, str) else list(dict.fromkeys(digits))
    order_column = "created_at" if len(numbers) == 1 else "asked_sent_at"
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            f"""
            SELECT oc.lead_id, oc.deal_id, oc.client_id, oc.status, oc.order_at,
                   oc.phone_digits, oc.notified_at, oc.asked_sent_at,
                   c.full_name, c.phone
            FROM order_confirmations oc
            LEFT JOIN clients c ON c.id = oc.client_id
            WHERE oc.phone_digits = ANY($1::text[])
              AND oc.status IN ('planned', 'owner_notified')
              AND oc.asked_sent_at IS NOT NULL
              AND (oc.order_at IS NULL OR oc.order_at >= NOW() - $2::interval)
            ORDER BY oc.{order_column} DESC
            LIMIT 1
            """,
            numbers,
            PENDING_TTL_AFTER_ORDER,
        )


async def _confirmation_accept(pending: Mapping[str, Any], answer_text: str) -> None:
    """Клиент подтвердил заказ: двигаем сделку реализации и молчим.

    Молчим по решению владельца — подтверждение проходит без его участия.
    Исключение одно: сделку не удалось подвинуть. Промолчать здесь значило бы
    оставить владельца в уверенности, что в CRM всё сошлось, когда это не так.
    """
    lead_id = int(pending["lead_id"])
    deal_id = pending.get("deal_id")
    failure: str | None = None

    if CLIENT_MESSAGING_DRY_RUN:
        logger.info("Разговор с клиентом (репетиция): подтвердил бы сделку %s",
                    deal_id or lead_id)
    elif not deal_id:
        # Связь с дочерней сделкой не нашлась при заведении ожидания. Двигать
        # вслепую нельзя: у клиента в этой воронке десятки сделок.
        failure = "не знаю, какую сделку двигать: дочерняя сделка не найдена"
        logger.warning("Лид %s подтверждён, но сделка реализации неизвестна", lead_id)
    else:
        try:
            async with AmoCRMAPIClient(AMOCRM_API_BASE, AMOCRM_API_TOKEN) as client:
                deal = await client.fetch_lead(int(deal_id))
                if owner_handles(deal):
                    # Единственное место, где робот пишет в CRM, — и потому
                    # единственное, где он способен затереть ручную работу.
                    logger.info("Сделка %s: владелец ведёт заказ сам — не двигаю",
                                deal_id)
                elif should_move_deal(deal.get("status_id")):
                    await client.update_lead_status(int(deal_id), AMO_STAGE_CONFIRMED)
                else:
                    # Сделку уже двинул человек — его работу робот не откатывает.
                    logger.info("Сделка %s ушла с «Заказ оформлен» — не трогаю",
                                deal_id)
        except Exception as exc:  # noqa: BLE001
            failure = str(exc)[:300]
            logger.exception("Не удалось подтвердить сделку %s: %s", deal_id, exc)

    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE order_confirmations
            SET status = 'confirmed',
                answered_at = NOW(),
                answer_text = $2,
                updated_at = NOW()
            WHERE lead_id = $1
            """,
            lead_id,
            answer_text[:1000],
        )
        # Клиент написал человеку — человек отвечает. Молчание в ответ на «Да»
        # выглядит как «не дошло», и клиент пишет снова. Идёт независимо от CRM:
        # сделка — наша забота, а он свою часть выполнил.
        if not CLIENT_MESSAGING_DRY_RUN and notification_rules is not None \
                and pending.get("client_id"):
            try:
                await enqueue_notification(conn, notification_rules,
                                           event_key="order_confirmed_thanks",
                                           client_id=int(pending["client_id"]),
                                           payload={})
            except Exception as exc:  # noqa: BLE001 — подтверждение уже принято
                logger.warning("Не отправил клиенту благодарность по лиду %s: %s",
                               lead_id, exc)

    if failure:
        order_at = _confirmation_order_at_msk(pending)
        lines = [
            "⚠️ Клиент подтвердил заказ, но сделку подвинуть не удалось",
            f"Клиент: {pending.get('full_name') or 'без имени'}",
            f"Телефон: {_confirmation_owner_phone(pending)}",
        ]
        if order_at is not None:
            lines.append(f"Работа: {order_at.strftime('%d.%m.%Y')} в "
                         f"{order_at.strftime('%H:%M')}")
        lines.append(f"Причина: {failure}")
        link = _confirmation_link(pending)
        if link:
            lines.append(f"Сделка: {link}")
        await _confirmation_notify_owner("\n".join(lines))


async def _confirmation_call_owner(pending: Mapping[str, Any], *, answer: str,
                                   answer_text: str) -> None:
    """Позвать владельца к ответу клиента. Сделку робот при этом не трогает."""
    lead_id = int(pending["lead_id"])
    kind = "refused" if answer == "no" else "unclear"
    await _confirmation_notify_owner(owner_alert_text(
        kind=kind,
        name=pending.get("full_name"),
        phone=_confirmation_owner_phone(pending),
        order_at=_confirmation_order_at_msk(pending),
        answer_text=answer_text,
        lead_link=_confirmation_link(pending),
    ))
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE order_confirmations
            SET status = $2,
                answered_at = NOW(),
                answer_text = $3,
                notified_at = NOW(),
                updated_at = NOW()
            WHERE lead_id = $1
            """,
            lead_id,
            "refused" if answer == "no" else "owner_notified",
            answer_text[:1000],
        )


# Метки WAHelp «пишет клиент» (названия — из scripts/export_wahelp_chats.py).
# Всё остальное — мы сами: окно WAHelp, amoCRM web, Telegram на телефоне.
# 2026-10-21 «Да, счет и акт оставили» менеджера пришло не с «from_operator»,
# и робот принял его за ответ клиентки на вопрос о заказе. Поэтому список
# разрешённых, а не запрещённых меток (решение владельца 2026-10-23).
WAHELP_CLIENT_DESTINATIONS = frozenset({"from_client", "from"})


def _inbound_channel_number(data: Mapping[str, Any]) -> str | None:
    """Номер канала Wahelp во входящем: `channel_id`, иначе `user.channel_id`.

    Только цифры (до 12), иначе None (Р-36)."""
    user_info = data.get("user")
    candidates = (data.get("channel_id"),
                  user_info.get("channel_id") if isinstance(user_info, Mapping) else None)
    for raw in candidates:
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            continue
        text = str(raw).strip()
        if re.fullmatch(r"[0-9]{1,12}", text):
            return text
    return None


def _inbound_channel_kind(data: Mapping[str, Any]) -> str:
    """Вид канала входящего: по номеру канала (`CHANNEL_NUMBER_TO_KIND`, Р-36),
    иначе по uuid или имени из `data.channel`. Не узнали — пустая строка."""
    number = _inbound_channel_number(data)
    if number and number in CHANNEL_NUMBER_TO_KIND:
        return CHANNEL_NUMBER_TO_KIND[number]
    alias = uuid = None
    channel_info = data.get("channel")
    if isinstance(channel_info, Mapping):
        alias = channel_info.get("alias") or channel_info.get("name")
        uuid = channel_info.get("uuid") or channel_info.get("id")
    return _resolve_channel_kind(str(alias) if alias else None, "",
                                 str(uuid) if uuid else None)


def _inbound_shape(data: Mapping[str, Any]) -> str:
    """Устройство входящего для журнала: вид канала, имена ключей и только вид
    значений `user`/`contact`. Ни цифр номера, ни текста, ни имён (Р-32): по этой
    строке на пробе видно, передал ли MAX номер и где лежит код собеседника."""

    def names(keys: Any) -> str:
        # Имена полей приходят снаружи: чистим символы, режем длину и количество.
        cleaned = [re.sub(r"[^\w.\-]", "?", str(k))[:32] for k in sorted(keys, key=str)]
        extra = len(cleaned) - 20
        return ", ".join(cleaned[:20]) + (f", …+{extra}" if extra > 0 else "")

    def value_shape(value: Any) -> str:
        if value is None or (isinstance(value, (str, Mapping, list, tuple)) and not value):
            return "пусто"
        if isinstance(value, bool):
            return "флаг"
        if isinstance(value, (int, float)):
            return f"число из {len(re.sub(r'[^0-9]', '', str(value)))} цифр"
        if isinstance(value, str):
            digits = len(re.sub(r"[^0-9]", "", value))
            if not value.strip():
                return "пусто"
            if not digits:
                return "текст"
            if re.fullmatch(r"[0-9+()\-\s]+", value):
                return f"есть номер ({digits} цифр)"
            return f"текст ({digits} цифр)"
        if isinstance(value, Mapping):
            return "объект"
        if isinstance(value, (list, tuple)):
            return f"список из {len(value)}"
        return type(value).__name__

    def describe(key: str, with_shapes: bool) -> str:
        if key not in data:
            return f"{key}: нет"
        value = data[key]
        if not isinstance(value, Mapping):
            return f"{key}: {value_shape(value)}"
        if with_shapes:
            pairs = [(k, value_shape(value[k])) for k in sorted(value, key=str)]
            cleaned = [names([k]) + "=" + v for k, v in pairs]
            extra = len(cleaned) - 20
            return f"{key}: " + ", ".join(cleaned[:20]) + (f", …+{extra}" if extra > 0 else "")
        return f"{key}: " + names(value)

    uuid = None
    channel = data.get("channel")
    if isinstance(channel, Mapping):
        uuid = channel.get("uuid") or channel.get("id")
    kind = _inbound_channel_kind(data)
    number = _inbound_channel_number(data)
    number_part = f"номер {number}" if number else "номер нет"
    if kind:
        channel_part = f"канал {kind} ({number_part})"
    elif uuid:
        channel_part = f"канал неизвестный, {number_part}, uuid …{str(uuid).strip()[-4:]}"
    else:
        channel_part = f"канал неизвестный, {number_part}, uuid нет"
    data_keys = "data: " + names(data)
    return "; ".join((channel_part, data_keys, describe("user", True),
                      describe("contact", True), describe("channel", False)))


def _inbound_phone_digits(data: Mapping[str, Any], *, use_uid: bool = True) -> str | None:
    """Номер собеседника во входящем WAHelp — цифрами, как `clients.phone_digits`.

    Ищется в `user.phone`, `user.uid2`, `user.uid`, затем в `contact.phone`;
    нормализуется `normalize_phone_for_db`. Нет номера — None. `use_uid=False` —
    без `uid2` и `uid` (правило основного канала, Р-36: в `uid` бывает код
    Telegram, а не номер); «да», оценки и «стоп» ищут, как раньше.
    """
    phone_value = None
    user_info = data.get("user")
    if isinstance(user_info, Mapping):
        fields = ("phone", "uid2", "uid") if use_uid else ("phone",)
        for candidate in (user_info.get(field) for field in fields):
            if candidate:
                phone_value = candidate
                break
    if not phone_value:
        contact_info = data.get("contact")
        if isinstance(contact_info, Mapping):
            phone_value = contact_info.get("phone")
    if isinstance(phone_value, bool):
        return None
    if isinstance(phone_value, int):
        phone_value = str(phone_value)
    if not phone_value or not isinstance(phone_value, str):
        return None
    digits_raw = re.sub(r"[^0-9]", "", phone_value)
    digits_norm = only_digits(normalize_phone_for_db(phone_value))
    return digits_norm or digits_raw or None


def _sender_code(data: Mapping[str, Any]) -> int | None:
    """Код собеседника во входящем WAHelp (`user.id`): целое больше нуля, иное — None."""
    user_info = data.get("user")
    raw_id = user_info.get("id") if isinstance(user_info, Mapping) else None
    code = None
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        code = raw_id
    elif isinstance(raw_id, str) and re.fullmatch(r"[0-9]+", raw_id.strip()):
        code = int(raw_id.strip())
    return code if code is not None and code > 0 else None


async def _note_client_channel(data: Mapping[str, Any]) -> None:
    """Мессенджер, из которого клиент написал, — его основной (Р-32).

    Канал — по номеру канала Wahelp (`_inbound_channel_kind`, Р-36). Сверка
    (Р-36): на каждое входящее из клиентского канала — строка журнала без
    номеров: найден ли клиент по телефону и совпал ли код собеседника с
    запомненным в строке этого канала; пишется и при выключенном правиле.

    Правило работает при `WAHELP_MAIN_CHANNEL_RULE_ENABLED` и только для
    включённых клиентских каналов (WhatsApp, Telegram, оба MAX). Клиент — по
    номеру в `clients.phone_digits` (без `uid`, Р-36), без номера или не найден
    по номеру — по коду собеседника (`_sender_code`) в строке этого канала
    `client_channels`: код записан у нескольких клиентов — основной ставится
    у всех (Р-42). Не узнали — ничего. Ошибка пишется в журнал без номера
    и текста, обработчик идёт дальше.
    """
    if pool is None:
        return
    kind = None
    try:
        kind = _inbound_channel_kind(data)
        key = wahelp_dispatcher.CHANNEL_TO_KEY.get(kind)
        if key is None:
            return
        sender_id = _sender_code(data)
        digits = _inbound_phone_digits(data, use_uid=False)
        async with pool.acquire() as conn:
            client_id = None
            if digits:
                client_id = await conn.fetchval(
                    "SELECT id FROM clients WHERE phone_digits=$1 LIMIT 1",
                    digits,
                )
            # Сверка кода (Р-36): тот ли код собеседника во входящем, по
            # которому бот пишет клиенту. Только слова — ни номеров, ни кодов.
            if client_id is None:
                found, code = ("не найден" if digits else "телефона нет"), "—"
            else:
                found = "найден"
                stored_id = await conn.fetchval(
                    "SELECT wahelp_user_id FROM client_channels WHERE client_id = $1 AND channel = $2",
                    client_id,
                    key,
                )
                if sender_id is None:
                    code = "во входящем нет"
                elif stored_id is None:
                    code = "запомненного нет"
                else:
                    code = "совпал" if int(stored_id) == sender_id else "другой"
            logger.info("WAHelp сверка кода: канал %s; клиент по телефону: %s; код: %s",
                        kind, found, code)
            if (not wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED
                    or not wahelp_dispatcher.is_channel_enabled(kind)):
                return
            client_ids = [] if client_id is None else [client_id]
            if client_id is None and sender_id is not None:
                rows = await conn.fetch(
                    """
                    SELECT client_id FROM client_channels
                    WHERE channel = $1 AND wahelp_user_id = $2
                    ORDER BY client_id
                    """,
                    key,
                    sender_id,
                )
                client_ids = [row["client_id"] for row in rows]
            for found_id in client_ids:
                await wahelp_dispatcher.mark_client_main_channel(conn, found_id, kind, sender_id)
    except Exception as exc:  # noqa: BLE001
        # Только вид ошибки: в её тексте может оказаться номер.
        logger.warning("WAHelp: основной канал по входящему не записан (канал %s): %s",
                       kind or "?", type(exc).__name__)


def _make_last_channel_client() -> last_channel.LastChannelClient | None:
    """Вопросы роботу crm-agent о последнем мессенджере клиента (Р-42).

    Адрес или ключ не заполнены — `None`: робота не спрашиваем, письма идут
    как при выключенном выключателе.
    """
    if CRM_AGENT_LOOKUP_URL and CRM_AGENT_LOOKUP_KEY:
        return last_channel.LastChannelClient(
            CRM_AGENT_LOOKUP_URL,
            CRM_AGENT_LOOKUP_KEY,
            CHANNEL_NUMBER_TO_KIND,
            notify=_confirmation_notify_owner,
        )
    if last_channel.lookup_enabled():
        logger.warning("Где клиент писал последним: робота не спрашиваем — "
                       "не заполнены CRM_AGENT_LOOKUP_URL или CRM_AGENT_LOOKUP_KEY")
    return None


async def _refresh_client_channel(entry: NotificationOutboxEntry) -> bool:
    """Перед письмом из очереди: где клиент писал последним, тот мессенджер и основной (Р-41).

    `True` — пометки «нет ни одного мессенджера» у клиента нет. Выключено, лид,
    робот не ответил или ошибка — ответ по пометке из самого письма: оно идёт
    по прежним правилам.
    """
    as_before = not entry.client_requires_connection
    if (last_channel_client is None or entry.recipient_kind == "lead"
            or not last_channel.lookup_enabled()):
        return as_before
    try:
        # Связь с базой берём после ответа: робот может думать до трёх секунд.
        items = await last_channel_client.fetch(entry.client_phone or "")
        if items is None:
            return as_before
        async with pool.acquire() as conn:
            return await last_channel.apply_last_channels(conn, entry.client_id, items)
    except Exception as exc:  # noqa: BLE001
        # Только вид ошибки: в её тексте может оказаться номер.
        logger.warning("Письмо %s: где клиент писал последним, не применено (%s)",
                       entry.id, type(exc).__name__)
        return as_before


async def _clients_by_sender(data: Mapping[str, Any]) -> list[asyncpg.Record]:
    """Клиенты (`id`, `phone_digits`), у которых в этом мессенджере записан код собеседника
    из входящего (Р-42): новый MAX номера не передаёт.

    Клиенты без номера в базе не возвращаются. Канал не клиентский, кода нет или
    ошибка — пусто.
    """
    try:
        key = wahelp_dispatcher.CHANNEL_TO_KEY.get(_inbound_channel_kind(data))
        sender_id = _sender_code(data)
        if key is None or sender_id is None:
            return []
        async with pool.acquire() as conn:
            return await conn.fetch(
                """
                SELECT c.id, c.phone_digits
                FROM client_channels cc
                JOIN clients c ON c.id = cc.client_id
                WHERE cc.channel = $1
                  AND cc.wahelp_user_id = $2
                  AND c.phone_digits <> ''
                ORDER BY c.id
                """,
                key,
                sender_id,
            )
    except Exception as exc:  # noqa: BLE001
        # Только вид ошибки: в её тексте может оказаться код собеседника.
        logger.warning("WAHelp: клиент по коду собеседника не найден, ошибка: %s", type(exc).__name__)
        return []


# Письма, которые просят оценку (Р-42 п. 4). Письма, на которые отвечают «стоп», —
# в запросе `_reply_client_digits`; «1» — ответ и на те, и на другие.
_RATING_REQUEST_EVENTS = (
    "order_rating_reminder",
    "cleaning_order_rating_reminder",
    "order_completed_summary_and_rating",
)


async def _reply_client_digits(
    conn: asyncpg.Connection,
    clients: Sequence[Mapping[str, Any]],
    *,
    reply: str,
) -> str | None:
    """Номер клиента, к которому относится ответ из мессенджера без номера.

    `reply` — вид ответа: `rating` (оценка), `stop` («стоп») или `interest` (чистая
    «1» — и оценка, и отклик). Один клиент — его номер. Несколько (один собеседник у
    двух клиентов) — тот, кому ушло последнее письмо, которое просит такой ответ, в
    любом мессенджере (`notification_messages.sent_at`): оценку — просьбы об оценке,
    «стоп» — сгорание бонусов, промо и поздравления, «1» — любое из них. Таких писем
    нет или ошибка — `None`.
    """
    digits_by_id = {client["id"]: client["phone_digits"] for client in clients}
    if len(digits_by_id) == 1:
        return next(iter(digits_by_id.values()))
    try:
        client_id = await conn.fetchval(
            """
            SELECT client_id
            FROM notification_messages
            WHERE client_id = ANY($1::int[])
              AND (($2 AND event_key = ANY($3::text[]))
                   OR ($4 AND (event_key = 'bonus_burn_warning'
                               OR starts_with(event_key, 'promo_reengage_')
                               OR starts_with(event_key, 'birthday_congrats_'))))
            ORDER BY sent_at DESC, id DESC
            LIMIT 1
            """,
            list(digits_by_id),
            reply != "stop",
            list(_RATING_REQUEST_EVENTS),
            reply != "rating",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("WAHelp: чей ответ из общего мессенджера, не определено (%s)",
                       type(exc).__name__)
        return None
    return digits_by_id.get(client_id)


async def handle_wahelp_inbound(payload: Mapping[str, Any]) -> bool:
    if pool is None:
        return False
    data = payload.get("data")
    if not isinstance(data, Mapping):
        return False
    destination = str(data.get("destination") or data.get("direction") or "").lower()
    if destination not in WAHELP_CLIENT_DESTINATIONS:
        # Свои письма и их статусы идут потоком — их в журнал не пишем.
        # Чужую метку пишем без текста и телефона: по ней видно, что клиент
        # не потерялся под незнакомым названием.
        if destination not in {"", "from_operator"}:
            logger.info("WAHelp: метка %s (%s) — не клиент, пропускаю",
                        destination[:40], str(payload.get("event") or "")[:40])
        return False
    # Устройство входящего — без номеров и текста (Р-32, проба второго MAX).
    logger.info("WAHelp входящее: %s", _inbound_shape(data))
    # Клиент написал — его мессенджер становится основным (Р-32). До проверок
    # текста: фото без подписи — тоже «клиент написал». `channel.message.updated`
    # Wahelp шлёт, когда у СТАРОГО сообщения сменился статус: время старого
    # сообщения стало бы «сейчас», а закрытый мессенджер вернулся бы — пропускаем.
    event_name = str(payload.get("event") or payload.get("action") or "").strip().lower()
    if event_name != "channel.message.updated":
        await _note_client_channel(data)
    channel_alias = None
    channel_uuid = None
    channel_info = data.get("channel")
    if isinstance(channel_info, Mapping):
        alias_val = channel_info.get("alias") or channel_info.get("name")
        if alias_val:
            channel_alias = str(alias_val)
        uuid_val = channel_info.get("uuid") or channel_info.get("id")
        if uuid_val:
            channel_uuid = str(uuid_val)
    text = data.get("message")
    if isinstance(text, Mapping):
        text = text.get("text") or text.get("message")
    if not isinstance(text, str):
        return False
    normalized_text = text.strip()
    if not normalized_text:
        return False
    normalized_lower = normalized_text.lower()
    normalized_compact = _compact_text_for_matching(normalized_lower)
    rating_score: int | None = None
    rating_match = re.match(r"^([1-5])(?:\D.*)?$", normalized_lower)
    if rating_match:
        try:
            rating_score = int(rating_match.group(1))
        except ValueError:
            rating_score = None
    is_stop = normalized_compact in {"stop", "стоп", "стоn", "стоp"}
    is_interest = PROMO_INTEREST_RE.fullmatch(normalized_text) is not None
    # Сообщение, которое заберёт одна из давно работающих веток: оценка работы,
    # отписка, отклик на промо. Раньше на этом месте стоял выход — теперь ждём,
    # пока станет ясно, не подтверждения ли мы ждём от этого человека.
    # С 2026-09-23 отклик — только чистая «1»: «160 на 200» сюда больше не
    # попадает и от ждущего подтверждения клиента уходит владельцу как
    # непонятый ответ.
    known_branch = is_stop or is_interest or rating_score is not None

    # Номера нет — клиентов узнаём по коду собеседника (Р-42): их может быть
    # несколько. Не узнали — как раньше, номер ищем и в `uid`.
    digits: str | None = None
    senders: list[asyncpg.Record] = []
    if last_channel.lookup_enabled():
        digits = _inbound_phone_digits(data, use_uid=False)
        # Меньше 10 цифр — это код аккаунта, а не номер: номера нет.
        if digits and len(digits) < 10:
            digits = None
        if not digits:
            senders = await _clients_by_sender(data)
    if not digits and not senders:
        digits = _inbound_phone_digits(data)
        if not digits:
            return False

    # Ждём ли мы от этого клиента подтверждения заказа. Явные «да» и «нет»
    # забираем сразу: с оценками и отпиской они не пересекаются. А вот непонятое
    # сначала предлагаем старым веткам — клиент мог прислать «5» в ответ на
    # просьбу оценить прошлый заказ, и терять оценку из-за нашего вопроса нельзя.
    pending = None
    if CLIENT_MESSAGING_ENABLED:
        pending = await _confirmation_pending_for(
            digits or [client["phone_digits"] for client in senders])
    if pending is not None:
        answer = parse_answer(normalized_text)
        # Запрос уже отсеял неотправленные вопросы, но решение принимает правило:
        # разойдись они однажды — молчаливо победил бы SQL, а он не покрыт тестами.
        action = decide_on_answer(answer=answer, status=str(pending["status"]),
                                  asked_sent_at=pending["asked_sent_at"],
                                  order_at=pending["order_at"],
                                  now=datetime.now(timezone.utc))
        if action == "confirm":
            await _confirmation_accept(pending, normalized_text)
            return True
        if action == "call_owner" and not known_branch:
            await _confirmation_call_owner(pending, answer=answer,
                                           answer_text=normalized_text)
            return True

    if not known_branch:
        return False

    async with pool.acquire() as conn:
        if senders:
            reply = "stop" if is_stop else "interest" if is_interest else "rating"
            digits = await _reply_client_digits(conn, senders, reply=reply)
            if digits is None:
                return False
        client = await conn.fetchrow(
            """
            SELECT id, full_name, phone, wahelp_preferred_channel,
                   wahelp_user_id_wa, wahelp_user_id_tg, wahelp_user_id_max,
                   COALESCE(wahelp_requires_connection, false) AS wahelp_requires_connection
            FROM clients
            WHERE phone_digits=$1
            LIMIT 1
            """,
            digits,
        )
        lead = None
        if client is None:
            lead = await conn.fetchrow(
                """
                SELECT id, full_name, name, phone, wahelp_user_id_leads,
                       COALESCE(wahelp_requires_connection, false) AS wahelp_requires_connection
                FROM leads
                WHERE regexp_replace(COALESCE(phone,''), '[^0-9]+', '', 'g') = $1
                LIMIT 1
                """,
                digits,
            )
            if not lead:
                return False

            if is_stop:
                channel_kind = _resolve_channel_kind(channel_alias, "leads", channel_uuid)
                await conn.execute(
                    """
                    UPDATE leads
                    SET promo_stop = TRUE,
                        promo_stop_at = NOW(),
                        last_updated = NOW()
                    WHERE id=$1
                    """,
                    lead["id"],
                )
                await _log_lead_response(conn, lead_id=lead["id"], response_kind="stop", response_text=normalized_text)
                await _send_lead_auto_reply(
                    conn,
                    lead_row=lead,
                    response_kind="stop",
                    text=STOP_AUTO_REPLY,
                    channel_kind=channel_kind,
                )
                return True

            # Отклик лида засчитывается, только если промо ему приходило и он
            # на него ещё не отвечал (решение 2 ТЗ 2026-09-23); иначе «1» —
            # обычное входящее и уходит в «other» ниже.
            if is_interest and await _lead_promo_awaiting_answer(conn, lead["id"]):
                channel_kind = _resolve_channel_kind(channel_alias, "leads", channel_uuid)
                await _log_lead_response(conn, lead_id=lead["id"], response_kind="interest", response_text=normalized_text)
                await _record_promo_callback(
                    conn,
                    source="lead",
                    lead_id=lead["id"],
                    phone=lead.get("phone"),
                    name=lead.get("full_name") or lead.get("name"),
                    response_text=normalized_text,
                )
                await _send_lead_auto_reply(
                    conn,
                    lead_row=lead,
                    response_kind="interest",
                    text=LEADS_AUTO_REPLY,
                    channel_kind=channel_kind,
                )
                return True

            await _log_lead_response(conn, lead_id=lead["id"], response_kind="other", response_text=normalized_text)
            return True

        rating_order = None
        if rating_score is not None and client:
            rating_order = await _select_pending_rating_order(conn, client["id"])

        # «1» и «стоп» на предупреждение о сгорании бонусов (Р-15, ТЗ
        # docs/plans/2026-12-11-бонусы-предупреждение.md, задача 3): ответ
        # относится к последнему письму с вопросом — предупреждение забирает его,
        # только если ушло позже просьбы об оценке и позже промо (по факту
        # отправки, Р-18).
        if is_interest or is_stop:
            warning = await _burn_warning_owner(
                conn,
                client["id"],
                compare_rating=is_interest,
            )
            if warning is not None:
                if warning["responded_at"] is not None:
                    return False
                response_kind = "stop" if is_stop else "interest"
                if is_stop:
                    await conn.execute(
                        """
                        UPDATE clients
                        SET promo_opt_out = TRUE,
                            promo_opt_out_at = NOW(),
                            last_updated = NOW()
                        WHERE id=$1
                        """,
                        client["id"],
                    )
                await conn.execute(
                    """
                    UPDATE bonus_burn_warnings
                    SET responded_at = NOW(),
                        response_kind = $2
                    WHERE client_id = $1
                      AND responded_at IS NULL
                    """,
                    client["id"],
                    response_kind,
                )
                if is_interest:
                    await _record_promo_callback(
                        conn,
                        source="client",
                        client_id=client["id"],
                        phone=client["phone"],
                        name=client["full_name"],
                        response_text=normalized_text,
                        kind="burn_warning",
                        burn_amount=warning["amount"],
                        burn_date=warning["burn_date"],
                    )
                channel_kind = _resolve_channel_kind(channel_alias, "clients_tg", channel_uuid)
                try:
                    contact = ClientContact(
                        client_id=client["id"],
                        phone=client["phone"],
                        name=client["full_name"] or "Клиент",
                        preferred_channel=channel_kind or client.get("wahelp_preferred_channel"),
                        wa_user_id=client.get("wahelp_user_id_wa"),
                        tg_user_id=client.get("wahelp_user_id_tg"),
                        max_user_id=client.get("wahelp_user_id_max"),
                        requires_connection=bool(client.get("wahelp_requires_connection")),
                    )
                    await send_with_rules(
                        conn, contact, text=STOP_AUTO_REPLY if is_stop else CLIENT_PROMO_INTEREST_REPLY,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to send %s auto-reply to burn warning, client %s: %s",
                                   response_kind, client["id"], exc)
                return True

        if rating_score is not None and rating_order:
            await _process_rating_response(
                conn,
                client_row=client,
                order_id=rating_order["id"],
                kind=rating_order["kind"],
                rating_score=rating_score,
                raw_text=normalized_text,
            )
            return True

        promo_row = await conn.fetchrow(
            "SELECT last_variant_sent, responded_at FROM promo_reengagements WHERE client_id=$1",
            client["id"],
        )
        if not promo_row or promo_row["last_variant_sent"] == 0 or promo_row["responded_at"] is not None:
            return False

        if is_stop:
            channel_kind = _resolve_channel_kind(channel_alias, "clients_tg", channel_uuid)
            await conn.execute(
                """
                UPDATE clients
                SET promo_opt_out = TRUE,
                    promo_opt_out_at = NOW(),
                    last_updated = NOW()
                WHERE id=$1
                """,
                client["id"],
            )
            await conn.execute(
                """
                UPDATE promo_reengagements
                SET responded_at = NOW(),
                    response_kind = 'stop',
                    next_send_at = NULL
                WHERE client_id=$1
                """,
                client["id"],
            )
            try:
                contact = ClientContact(
                    client_id=client["id"],
                    phone=client["phone"],
                    name=client["full_name"] or "Клиент",
                    preferred_channel=channel_kind or client.get("wahelp_preferred_channel"),
                    wa_user_id=client.get("wahelp_user_id_wa"),
                    tg_user_id=client.get("wahelp_user_id_tg"),
                    max_user_id=client.get("wahelp_user_id_max"),
                    requires_connection=bool(client.get("wahelp_requires_connection")),
                )
                await send_with_rules(conn, contact, text=STOP_AUTO_REPLY)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to send stop auto-reply to client %s: %s", client["id"], exc)
            return True

        if is_interest:
            channel_kind = _resolve_channel_kind(channel_alias, "clients_tg", channel_uuid)
            await conn.execute(
                """
                UPDATE promo_reengagements
                SET responded_at = NOW(),
                    response_kind = 'interest',
                    next_send_at = NULL
                WHERE client_id=$1
                """,
                client["id"],
            )
            await _record_promo_callback(
                conn,
                source="client",
                client_id=client["id"],
                phone=client["phone"],
                name=client["full_name"],
                response_text=normalized_text,
            )
            try:
                contact = ClientContact(
                    client_id=client["id"],
                    phone=client["phone"],
                    name=client["full_name"] or "Клиент",
                    preferred_channel=channel_kind or client.get("wahelp_preferred_channel"),
                    wa_user_id=client.get("wahelp_user_id_wa"),
                    tg_user_id=client.get("wahelp_user_id_tg"),
                    max_user_id=client.get("wahelp_user_id_max"),
                    requires_connection=bool(client.get("wahelp_requires_connection")),
                )
                await send_with_rules(conn, contact, text=CLIENT_PROMO_INTEREST_REPLY)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to send interest auto-reply to client %s: %s", client["id"], exc)
            return True

    return False


RATING_LOOKBACK_DAYS = 30

# Вид работы, к которой относится ответ-цифра клиента, → её таблица
# (ТЗ docs/plans/2026-09-30-cleaning-ratings.md, задача 2).
_RATING_TABLES = {"order": "orders", "cleaning": "cleaning_orders"}


async def _select_pending_rating_order(conn: asyncpg.Connection, client_id: int) -> asyncpg.Record | None:
    """Работа клиента, к которой отнести ответ-цифру: `kind` ('order'|'cleaning'), `id`
    и `asked_at` — когда просили оценку.

    Кандидаты — работы за 30 дней без оценки. Заказы химчистки — как раньше;
    уборки — только те, по которым оценку просили (у уборок до выката оценку не
    ловим, решение владельца 30.09), и не удалённые. Берётся одна — с самой свежей
    просьбой по обеим таблицам вместе.
    """
    return await conn.fetchrow(
        """
        SELECT kind, id, asked_at
        FROM (
            SELECT 'order' AS kind, id,
                   COALESCE(rating_requested_at, created_at) AS asked_at
            FROM orders
            WHERE client_id = $1
              AND rating_score IS NULL
              AND created_at >= NOW() - INTERVAL '30 days'
            UNION ALL
            SELECT 'cleaning' AS kind, id,
                   rating_requested_at AS asked_at
            FROM cleaning_orders
            WHERE client_id = $1
              AND rating_score IS NULL
              AND rating_requested_at IS NOT NULL
              AND deleted_at IS NULL
              AND created_at >= NOW() - INTERVAL '30 days'
        ) AS candidates
        ORDER BY asked_at DESC
        LIMIT 1
        """,
        client_id,
    )


# Письмо-просьба оценить работу по её виду: в очереди писем у него
# `payload.order_id` — номер работы (`_enqueue_order_completed_notification`,
# cleaning/handlers.py `_enqueue_cleaning_completed_notifications`).
_RATING_REMINDER_EVENTS = {
    "order": "order_rating_reminder",
    "cleaning": "cleaning_order_rating_reminder",
}


async def _burn_warning_owner(
    conn: asyncpg.Connection,
    client_id: int,
    *,
    compare_rating: bool,
) -> asyncpg.Record | None:
    """Предупреждение о сгорании, к которому относится «1» или «стоп» клиента.

    Правило владельца (вопросы 5 и 17 брифа Р-15): ответ относится к последнему
    письму, в котором клиента о чём-то спросили. Письмом считается только
    ушедшее — `notification_outbox` со статусом `sent`, время — его `sent_at`
    (Р-18 п. 1 и 4). Берётся самое позднее ушедшее предупреждение клиента
    (отвеченное или нет) — оно владелец ответа, если ушло позже самой поздней
    ушедшей просьбы об оценке по всем работам клиента, ждущим оценки (только
    для «1» — `compare_rating`; ни одна не ушла — не сравниваем), и позже самого
    позднего ушедшего письма промо (ни одно не ушло — не сравниваем).
    Иначе — `None`, ответ идёт прежним веткам.
    """
    warning = await conn.fetchrow(
        """
        SELECT w.id, w.burn_date, w.amount, w.responded_at, o.sent_at
        FROM bonus_burn_warnings w
        JOIN notification_outbox o ON o.id = w.outbox_id
        WHERE w.client_id = $1
          AND o.status = 'sent'
        ORDER BY o.sent_at DESC, w.burn_date DESC, w.id DESC
        LIMIT 1
        """,
        client_id,
    )
    if warning is None:
        return None
    if compare_rating:
        # Работы, ждущие оценки, — те же, что рассматривает
        # `_select_pending_rating_order` (условия перенесены из её запроса).
        rating_sent_at = await conn.fetchval(
            """
            SELECT MAX(o.sent_at)
            FROM (
                SELECT $2::text AS event_key, id
                FROM orders
                WHERE client_id = $1
                  AND rating_score IS NULL
                  AND created_at >= NOW() - INTERVAL '30 days'
                UNION ALL
                SELECT $3::text AS event_key, id
                FROM cleaning_orders
                WHERE client_id = $1
                  AND rating_score IS NULL
                  AND rating_requested_at IS NOT NULL
                  AND deleted_at IS NULL
                  AND created_at >= NOW() - INTERVAL '30 days'
            ) AS candidates
            JOIN notification_outbox o
              ON o.event_key = candidates.event_key
             AND o.payload->>'order_id' = candidates.id::text
            WHERE o.status = 'sent'
            """,
            client_id,
            _RATING_REMINDER_EVENTS["order"],
            _RATING_REMINDER_EVENTS["cleaning"],
        )
        if rating_sent_at is not None and warning["sent_at"] <= rating_sent_at:
            return None
    # Письма промо-рассылки (`_process_promo_stage`) — ключи `promo_reengage_*`.
    promo_sent_at = await conn.fetchval(
        """
        SELECT MAX(sent_at)
        FROM notification_outbox
        WHERE client_id = $1
          AND starts_with(event_key, 'promo_reengage_')
          AND status = 'sent'
        """,
        client_id,
    )
    if promo_sent_at is not None and warning["sent_at"] <= promo_sent_at:
        return None
    return warning


async def _process_rating_response(
    conn: asyncpg.Connection,
    *,
    client_row: Mapping[str, Any],
    order_id: int,
    kind: str,
    rating_score: int,
    raw_text: str,
) -> None:
    table = _RATING_TABLES[kind]
    await conn.execute(
        f"""
        UPDATE {table}
        SET rating_score = $1,
            rating_comment = $2,
            rating_replied_at = NOW()
        WHERE id = $3
        """,
        rating_score,
        raw_text.strip(),
        order_id,
    )
    payload = {"order_id": order_id, "score": rating_score, "kind": kind}
    client_id = int(client_row["id"])
    if rating_score >= 5:
        await _try_enqueue_notification(
            conn,
            event_key="order_rating_response_high_client",
            client_id=client_id,
            payload=payload,
        )
        await _notify_rating_admins(client_row, order_id, rating_score, raw_text, notify=False, kind=kind)
    elif rating_score == 4:
        await _try_enqueue_notification(
            conn,
            event_key="order_rating_response_mid_client",
            client_id=client_id,
            payload=payload,
        )
        await _notify_rating_admins(client_row, order_id, rating_score, raw_text, notify=True, kind=kind)
    else:
        await _try_enqueue_notification(
            conn,
            event_key="order_rating_response_low_client",
            client_id=client_id,
            payload=payload,
        )
        await _notify_rating_admins(client_row, order_id, rating_score, raw_text, notify=True, urgent=True,
                                    kind=kind)


async def _notify_rating_admins(
    client_row: Mapping[str, Any],
    order_id: int,
    rating_score: int,
    message_text: str,
    notify: bool = True,
    urgent: bool = False,
    kind: str = "order",
) -> None:
    if not notify or not ADMIN_TG_IDS:
        return
    prefix = "⚠️" if urgent else ("ℹ️" if rating_score == 4 else "✅")
    name = (client_row.get("full_name") or "Клиент").strip() or "Клиент"
    phone = client_row.get("phone") or "неизвестно"
    work = f"уборке №{order_id}" if kind == "cleaning" else f"заказу #{order_id}"
    lines = [
        f"{prefix} Оценка {rating_score} по {work}",
        f"Клиент: {name}",
        f"Телефон: {phone}",
    ]
    comment = message_text.strip()
    if comment:
        lines.append(f"Сообщение: {comment}")
    text = "\n".join(lines)
    for admin_id in ADMIN_TG_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to notify admin %s about rating: %s", admin_id, exc)


async def _enqueue_bonus_change(
    conn: asyncpg.Connection,
    *,
    client_id: int,
    delta: int,
    balance_after: int | Decimal | None,
    expires_at: datetime | date | None = None,
) -> None:
    if delta == 0 or not BONUS_CHANGE_NOTIFICATIONS_ENABLED:
        return
    total_bonus: int
    if balance_after is not None:
        total_bonus = int(balance_after)
    else:
        bal = await conn.fetchval(
            "SELECT COALESCE(bonus_balance,0) FROM clients WHERE id=$1",
            client_id,
        )
        total_bonus = int(bal or 0)
    expire_target = expires_at
    if expire_target is None:
        if delta > 0:
            expire_target = (datetime.now(MOSCOW_TZ) + timedelta(days=365)).date()
        elif delta < 0:
            expire_target = await _get_next_bonus_expire_date(conn, client_id)
    payload = {
        "bonus": abs(int(delta)),
        "total_bonus": total_bonus,
        "expire_date": _format_expire_label(expire_target),
    }
    event_key = "bonus_credit" if delta > 0 else "bonus_debit"
    await _try_enqueue_notification(conn, event_key=event_key, client_id=client_id, payload=payload)


async def _enqueue_order_completed_notification(
    conn: asyncpg.Connection,
    *,
    order_id: int,
    client_id: int,
    total_sum: Decimal,
    used_bonus: int,
    earned_bonus: int,
    bonus_balance: int,
    cash_payment: Decimal,
    bonus_expires_at: datetime | date | None,
    wire_pending: bool = False,
) -> None:
    cash_amount = cash_payment if isinstance(cash_payment, Decimal) else Decimal(cash_payment)
    if wire_pending:
        await _try_enqueue_notification(
            conn,
            event_key="order_completed_wire_pending",
            client_id=client_id,
            payload={},
        )
    else:
        payload = {
            "total_sum": format_money(total_sum),
            "used_bonus": used_bonus,
            "earned_bonus": earned_bonus,
            "bonus_balance": bonus_balance,
            "amount_due": format_money(cash_amount),
            "bonus_expire_date": _format_expire_label(bonus_expires_at),
        }
        await _try_enqueue_notification(
            conn,
            event_key="order_completed_summary",
            client_id=client_id,
            payload=payload,
        )
    await _try_enqueue_notification(
        conn,
        event_key="order_rating_reminder",
        client_id=client_id,
        payload={"order_id": order_id},
    )
    await conn.execute(
        """
        UPDATE orders
        SET rating_requested_at = NOW(),
            rating_replied_at = NULL,
            rating_score = NULL,
            rating_comment = NULL
        WHERE id = $1
        """,
        order_id,
    )


def _load_notification_rules() -> NotificationRules | None:
    try:
        return load_notification_rules(NOTIFICATION_RULES_PATH)
    except FileNotFoundError:
        logger.warning("Notification rules file not found: %s", NOTIFICATION_RULES_PATH)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to load notification rules: %s", exc)
    return None

# ===== RBAC helpers (DB-driven) =====
async def ensure_staff_role_schema(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        ALTER TABLE staff
        DROP CONSTRAINT IF EXISTS staff_role_check
        """
    )
    await conn.execute(
        """
        ALTER TABLE staff
        ADD CONSTRAINT staff_role_check
        CHECK (role IN ('master', 'admin', 'superadmin', 'cleaner'))
        """
    )


async def get_user_role(conn: asyncpg.Connection, user_id: int) -> str | None:
    rec = await conn.fetchrow(
        "SELECT role FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1",
        user_id,
    )
    return rec["role"] if rec else None

async def has_permission(user_id: int, permission_name: str) -> bool:
    """Check permission by role via DB tables: permissions, role_permissions.
    Superadmin implicitly has all permissions.
    """
    global pool
    async with pool.acquire() as conn:
        role = await get_user_role(conn, user_id)
        if role is None:
            return False
        if role == "superadmin":
            return True
        rec = await conn.fetchrow(
            """
            SELECT 1
            FROM role_permissions rp
            JOIN permissions p ON p.id = rp.permission_id
            WHERE rp.role = $1 AND p.name = $2
            LIMIT 1
            """,
            role, permission_name,
        )
        return rec is not None


PERMISSIONS_CANON = [
    "view_orders_reports",
    "view_cash_reports",
    "view_profit_reports",
    "view_payments_by_method",
    "view_last_transactions",
    "manage_income",
    "manage_expense",
    "withdraw_cash",
    "record_cashflows",
    "manage_clients",
    "edit_client",
    "manage_masters",
    "add_master",
    "create_orders_clients",
    "view_salary_reports",
    "view_own_salary",
    "view_own_income",
    "import_leads",
    "cleaning_create_orders",
    "cleaning_view_balance",
    "cleaning_view_clients",
    "cleaning_record_expense",
    "cleaning_view_reports",
    "cleaning_manage_cash",
    "cleaning_cancel_orders",
    "cleaning_pay_dividend",
]

ROLE_MATRIX = {
    "superadmin": PERMISSIONS_CANON,
    "admin": [
        "view_orders_reports",
        "view_cash_reports",
        "view_profit_reports",
        "view_payments_by_method",
        "view_last_transactions",
        "manage_income",
        "manage_expense",
        "withdraw_cash",
        "record_cashflows",
        "manage_clients",
        "edit_client",
        "manage_masters",
        "add_master",
        "create_orders_clients",
        "view_salary_reports",
        "view_own_salary",
        "view_own_income",
        "import_leads",
        "cleaning_create_orders",
        "cleaning_view_balance",
        "cleaning_view_clients",
        "cleaning_record_expense",
        "cleaning_view_reports",
        "cleaning_manage_cash",
        "cleaning_cancel_orders",
        "cleaning_pay_dividend",
    ],
    "master": [
        "create_orders_clients",
        "view_own_salary",
        "view_own_income",
    ],
    "cleaner": [
        "cleaning_create_orders",
        "cleaning_view_balance",
        "cleaning_view_clients",
        "cleaning_record_expense",
        # Выплату прибыли клинер больше не проводит — только админы
        # (решение владельца 2026-10-05).
    ],
}


async def init_permissions(conn):
    for p in PERMISSIONS_CANON:
        await conn.execute(
            """
            INSERT INTO permissions(name)
            VALUES ($1)
            ON CONFLICT (name) DO NOTHING
            """,
            p,
        )
    for role, perms in ROLE_MATRIX.items():
        await conn.execute("DELETE FROM role_permissions WHERE role=$1", role)
        if not perms:
            continue
        await conn.executemany(
            """
            INSERT INTO role_permissions(role, permission_id)
            SELECT $1, id FROM permissions WHERE name=$2
            """,
            [(role, perm) for perm in perms],
        )

# ===== helpers =====
def only_digits(s: str) -> str:
    return re.sub(r"[^0-9]", "", s or "")

def normalize_phone_for_db(s: str) -> str:
    """
    Extract first valid RU phone subsequence from mixed text and normalize to +7XXXXXXXXXX.
    Rules:
    - If the first collected digit is '7' or '8' → take exactly 11 digits.
    - If it's '9' → take exactly 10 digits.
    - Stop as soon as enough digits are collected; ignore everything after.
    - Return +7XXXXXXXXXX for 8XXXXXXXXXX/7XXXXXXXXXX/9XXXXXXXXX.
    If nothing is detected, fall back to best-effort normalization of all digits.
    """
    if not s:
        return s
    first: str | None = None
    buf: list[str] = []
    for ch in s:
        if ch.isdigit():
            if first is None:
                # start only on 7/8/9 as per our formats
                if ch in ('7', '8', '9'):
                    first = ch
                    buf.append(ch)
            else:
                buf.append(ch)
            if first in ('7', '8') and len(buf) == 11:
                break
            if first == '9' and len(buf) == 10:
                break
    if buf:
        d = ''.join(buf)
        if len(d) == 10 and d.startswith('9'):
            return '+7' + d
        if len(d) == 11 and d.startswith('8'):
            return '+7' + d[1:]
        if len(d) == 11 and d.startswith('7'):
            return '+' + d
    # Fallback: use all digits we can find
    digits_all = re.sub(r"[^0-9]", "", s)
    if len(digits_all) == 10 and digits_all.startswith('9'):
        return '+7' + digits_all
    if len(digits_all) == 11 and digits_all.startswith('8'):
        return '+7' + digits_all[1:]
    if len(digits_all) == 11 and digits_all.startswith('7'):
        return '+' + digits_all
    if digits_all and not s.startswith('+'):
        return '+' + digits_all
    return s


def _escape_html(value: object) -> str:
    return html.escape("" if value is None else str(value))


def _bold_html(value: object) -> str:
    return f"<b>{_escape_html(value)}</b>"


def _format_money_signed(amount: Decimal) -> str:
    signed = format_money(amount)
    if amount > 0:
        return f"+{signed}"
    return signed

def mask_phone_last4(phone: str | None) -> str:
    d = re.sub(r"[^0-9]", "", phone or "")
    if len(d) >= 4:
        return f"…{d[-4:]}"
    return "…"

_PHONE_IN_TEXT = re.compile(
    r"(?<!\d)(?:\+?\d{10,}"
    r"|(?:(?:\+7|8|7)[\s(\-]*)?\d{3}[\s)\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2})(?!\d)"
)


def mask_phones_in_text(text: str) -> str:
    return _PHONE_IN_TEXT.sub(lambda m: mask_phone_last4(m.group(0)), text)


def extract_street(addr: str | None) -> str | None:
    """
    Возвращает только название улицы из адреса, если удаётся.
    Простая эвристика: берем фрагмент до первой запятой.
    """
    if not addr:
        return None
    x = (addr or "").strip()
    part = x.split(",")[0].strip()
    if not part:
        return None
    return part

BAD_NAME_PATTERNS = [
    r"^пропущенный\b",      # Пропущенный ...
    r"\bгугл\s*карты\b",    # (.. Гугл Карты)
    r"\bgoogle\s*maps\b",   # на случай англ. подписи
    r"\d{10,11}",           # длинная числовая последовательность (похожая на телефон)
]

def is_bad_name(name: str | None) -> bool:
    if not name:
        return False
    low = name.strip().lower()
    for pat in BAD_NAME_PATTERNS:
        if re.search(pat, low):
            return True
    # если имя целиком похоже на номер телефона — тоже считаем плохим
    digits = only_digits(low)
    if digits and (len(digits) in (10, 11)):
        return True
    return False

def qround_ruble(x: Decimal) -> Decimal:
    # округление вниз до рубля
    return x.quantize(Decimal("1."), rounding=ROUND_DOWN)

# Birthday parser: accepts DD.MM.YYYY or YYYY-MM-DD, returns ISO or None
def parse_birthday_str(s: str | None) -> date | None:
    """
    Accepts 'DD.MM.YYYY', 'D.M.YYYY' (1–2 digits) or 'YYYY-MM-DD'.
    Returns Python date or None.
    """
    if not s:
        return None
    s = s.strip()
    if not s:
        return None
    # try D.M.YYYY or DD.MM.YYYY (with optional spaces)
    m = re.fullmatch(r"\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})\s*", s)
    if m:
        dd, mm, yyyy = m.groups()
        try:
            return date(int(yyyy), int(mm), int(dd))
        except Exception:
            return None
    # try YYYY-MM-DD
    m = re.fullmatch(r"\s*(\d{4})-(\d{2})-(\d{2})\s*", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception:
            return None
    return None

# ===== Client edit helpers =====
async def _find_client_by_phone(conn: asyncpg.Connection, phone_input: str):
    """Lookup client by any phone format. Accepts 8XXXXXXXXXX, +7XXXXXXXXXX, 9XXXXXXXXX, mixed text.
    Uses normalize_phone_for_db first, then falls back to raw digits. Matches by phone_digits.
    """
    s = phone_input or ""
    # normalized to +7XXXXXXXXXX if possible
    norm = normalize_phone_for_db(s)
    norm_digits = re.sub(r"[^0-9]", "", norm or "")
    raw_digits = re.sub(r"[^0-9]", "", s)

    candidates: list[str] = []
    if norm_digits:
        candidates.append(norm_digits)
    if raw_digits and raw_digits != norm_digits:
        candidates.append(raw_digits)
    if not candidates:
        return None

    rec = await conn.fetchrow(
        """
        SELECT id, full_name, phone, birthday, bonus_balance, status, address
        FROM clients
        WHERE regexp_replace(COALESCE(phone,''), '[^0-9]+', '', 'g') = ANY($1::text[])
        """,
        candidates,
    )
    return rec

def _fmt_client_row(rec) -> str:
    bday = rec["birthday"].strftime("%Y-%m-%d") if rec["birthday"] else "—"
    return "\n".join([
        f"id: {rec['id']}",
        f"Имя: {rec['full_name'] or '—'}",
        f"Телефон: {rec['phone'] or '—'}",
        f"ДР: {bday}",
        f"Бонусы: {rec['bonus_balance']}",
        f"Статус: {rec['status']}",
    ])

# ==== Payment constants (canonical labels) ====
PAYMENT_METHODS = ["Карта Женя", "Карта Дима", "Наличные", "р/с"]
GIFT_CERT_LABEL = "Подарочный сертификат"

def payment_method_kb() -> ReplyKeyboardMarkup:
    btns = [KeyboardButton(text=m) for m in PAYMENT_METHODS + [GIFT_CERT_LABEL]]
    # разместим в 2-3 ряда
    rows = [
        [btns[0], btns[1]],
        [btns[2], btns[3]],
        [btns[4]],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def admin_payment_method_kb() -> ReplyKeyboardMarkup:
    btns = [KeyboardButton(text=m) for m in PAYMENT_METHODS]
    rows = [
        [btns[0], btns[1]],
        [btns[2], btns[3]],
        [KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def reports_root_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Мастер/Заказы/Оплаты")],
        [KeyboardButton(text="Мастер/Зарплата")],
        [KeyboardButton(text="Прибыль"), KeyboardButton(text="Касса")],
        [KeyboardButton(text="Типы оплат")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def reports_period_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="День"), KeyboardButton(text="Месяц"), KeyboardButton(text="Год")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Выйти"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def period_input_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def _parse_user_date(text: str) -> date | None:
    """
    Парсит дату в форматах:
    - "18.12" → текущий год (18.12.2025)
    - "23.07.2023" → указанный год
    - "сегодня", "вчера" → специальные значения
    """
    raw = (text or "").strip().lower()
    if not raw:
        return None
    today_local = datetime.now(MOSCOW_TZ).date()
    if raw in {"сегодня", "today"}:
        return today_local
    if raw in {"вчера", "yesterday"}:
        return today_local - timedelta(days=1)
    # Сначала пробуем форматы с годом (полный формат)
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    # Если не подошел ни один формат с годом, пробуем формат дд.мм (без года)
    # Добавляем текущий год
    if re.fullmatch(r"\d{1,2}\.\d{1,2}", raw):
        try:
            return datetime.strptime(f"{raw}.{today_local.year}", "%d.%m.%Y").date()
        except ValueError:
            return None
    return None


def _parse_range_tokens(tokens: Sequence[str]) -> tuple[date, date] | None:
    if not tokens:
        return None
    start_date = _parse_user_date(tokens[0])
    if not start_date:
        return None
    end_token = tokens[1] if len(tokens) > 1 else tokens[0]
    end_date = _parse_user_date(end_token)
    if not end_date:
        return None
    if end_date < start_date:
        start_date, end_date = end_date, start_date
    return start_date, end_date


def _format_period_label(start_date: date, end_date: date) -> str:
    if start_date == end_date:
        return start_date.strftime("%d.%m.%Y")
    if start_date.year == end_date.year:
        if start_date.month == end_date.month:
            return f"{start_date.strftime('%d')}–{end_date.strftime('%d.%m.%Y')}"
        return f"{start_date.strftime('%d.%m')}–{end_date.strftime('%d.%m.%Y')}"
    return f"{start_date.strftime('%d.%m.%Y')}–{end_date.strftime('%d.%m.%Y')}"


def _dates_to_utc_bounds(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    start_local = datetime.combine(start_date, time.min, tzinfo=MOSCOW_TZ)
    end_local = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=MOSCOW_TZ)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _resolve_period_dates(normalized: str) -> tuple[date, date]:
    today = datetime.now(MOSCOW_TZ).date()
    normalized = (normalized or "").lower()
    if normalized == "day":
        return today, today
    if normalized == "month":
        start = today.replace(day=1)
        last_day = calendar.monthrange(start.year, start.month)[1]
        return start, start.replace(day=last_day)
    if normalized == "year":
        return date(today.year, 1, 1), date(today.year, 12, 31)
    if normalized == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
        return start, end
    # default → single day (today)
    return today, today


async def _build_report_text(kind: str | None, data: Mapping[str, Any], normalized_period: str, state: FSMContext) -> str:
    start_date, end_date = _resolve_period_dates(normalized_period)
    start_utc, end_utc = _dates_to_utc_bounds(start_date, end_date)
    label = _format_period_label(start_date, end_date)
    return await _build_interval_report_text(
        kind,
        data,
        start_date,
        end_date,
        start_utc,
        end_utc,
        label,
        state,
    )


async def _build_interval_report_text(
    kind: str | None,
    data: Mapping[str, Any],
    start_date: date,
    end_date: date,
    start_utc: datetime,
    end_utc: datetime,
    label: str,
    state: FSMContext,
) -> str:
    normalized_kind = (kind or "").strip().lower()
    if normalized_kind in {"касса", "cash"}:
        return await build_cash_report_text_for_period(start_utc, end_utc, label)
    if normalized_kind in {"прибыль", "profit"}:
        return await build_profit_report_text_for_period(start_utc, end_utc, label)
    if normalized_kind in {"типы оплат", "payments"}:
        return await build_payment_methods_report_text(start_utc, end_utc, label)
    if normalized_kind in {"мастер/заказы/оплаты", "master_orders"}:
        master_id = data.get("report_master_id")
        if not master_id:
            return "Сначала выберите мастера."
        return await build_master_orders_report_text(int(master_id), start_utc, end_utc, label)
    if normalized_kind in {"мастер/зарплата", "master_salary"}:
        master_id = data.get("report_master_id")
        if not master_id:
            return "Сначала выберите мастера."
        return await build_salary_summary_text(int(master_id), start_date, end_date)
    return "Этот отчёт сейчас недоступен."


async def build_report_masters_kb(conn) -> tuple[str, ReplyKeyboardMarkup]:
    """
    Построить клавиатуру выбора мастера для отчётов по мастерам.
    Возвращает текст подсказки и клавиатуру.
    """
    masters = await conn.fetch(
        "SELECT id, tg_user_id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln "
        "FROM staff WHERE role IN ('master','admin') AND is_active ORDER BY id LIMIT 10"
    )
    if masters:
        kb = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text=f"{r['fn']} {r['ln']} | tg:{r['tg_user_id']}")] for r in masters
            ] + [
                [KeyboardButton(text="Ввести tg id вручную")],
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        return "Выберите мастера или введите tg id:", kb

    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    return "Введите tg id мастера:", kb


def admin_root_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Операции"), KeyboardButton(text="Отчёты")],
        [KeyboardButton(text="Клиенты"), KeyboardButton(text="Клининг")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def admin_operations_kb() -> ReplyKeyboardMarkup:
    """Подменю «Операции» (решение владельца 05.10, ТЗ 2026-10-05-admin-menu, задача 3)."""
    rows = [
        [KeyboardButton(text="Приход"), KeyboardButton(text="Расход"), KeyboardButton(text="Изъятие")],
        [KeyboardButton(text="Привязать"), KeyboardButton(text="Рассчитать ЗП")],
        [KeyboardButton(text="Назад")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def admin_cleaning_kb() -> ReplyKeyboardMarkup:
    """Подменю «Клининг»: существующие сценарии `cleaning/handlers.py` (задача 3)."""
    rows = [
        [KeyboardButton(text="Провести уборку")],
        [KeyboardButton(text="Приход"), KeyboardButton(text="Расход"), KeyboardButton(text="Баланс")],
        [KeyboardButton(text="Перемещение"), KeyboardButton(text="Выплата прибыли")],
        [KeyboardButton(text="Назад")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


async def admin_menu_idle(msg: Message, raw_state: str | None = None) -> bool:
    """Фильтр кнопок меню админа: кнопка срабатывает, когда админ не внутри сценария.

    Состояние в группе `AdminMenuFSM` — пропускает, как раньше фильтр `AdminMenuFSM.root`.
    Состояния нет (перезапуск бота, отмена, конец операции) — пропускает только админа
    (право `view_orders_reports`, как у заглушки `unknown`); остальных дальше ловит
    заглушка, как раньше. Внутри любого другого сценария — не пропускает.
    Своё право кнопка проверяет в обработчике. Ставится после фильтра текста:
    `@dp.message(F.text == "…", admin_menu_idle)`.
    """
    if raw_state is not None:
        return raw_state in AdminMenuFSM
    return await has_permission(msg.from_user.id, "view_orders_reports")


async def admin_menu_return(state: FSMContext) -> ReplyKeyboardMarkup:
    """Админ закончил клининговую операцию: состояние `AdminMenuFSM.root` и его главное меню.

    Роутер клининга (`cleaning/handlers.py`, `_after_op_kb`) получает функцию из
    данных диспетчера — так он не импортирует bot.py (ТЗ 2026-10-05-admin-menu, задача 3).
    """
    await state.set_state(AdminMenuFSM.root)
    return admin_root_kb()


dp["admin_menu_return"] = admin_menu_return


async def build_salary_master_kb() -> tuple[str, ReplyKeyboardMarkup]:
    """
    Возвращает подсказку и клавиатуру с активными мастерами для расчёта ЗП.
    """
    async with pool.acquire() as conn:
        masters = await conn.fetch(
            """
            SELECT id,
                   COALESCE(first_name,'') AS fn,
                   COALESCE(last_name,'')  AS ln
            FROM staff
            WHERE role='master' AND is_active
            ORDER BY fn, ln, id
            """
        )
    if not masters:
        kb = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Отмена")]],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        return "Активных мастеров не найдено.", kb

    rows = [
        [KeyboardButton(text=f"{(r['fn'] + ' ' + r['ln']).strip() or 'Мастер'} {r['id']}")]
        for r in masters
    ]
    rows.append([KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")])
    kb = ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)
    return "Выберите мастера:", kb


async def build_salary_summary_text(master_id: int, start_date: date, end_date: date) -> str:
    start_dt = datetime.combine(start_date, time.min, tzinfo=MOSCOW_TZ)
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=MOSCOW_TZ)
    label = f"{start_date:%d.%m.%Y}–{end_date:%d.%m.%Y}"
    async with pool.acquire() as conn:
        master = await conn.fetchrow(
            "SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln "
            "FROM staff WHERE id=$1",
            master_id,
        )
        if not master:
            return "Мастер не найден."

        rec = await conn.fetchrow(
            """
            SELECT
              COUNT(*)                                   AS orders,
              COALESCE(SUM(pi.base_pay),   0)::numeric(12,2) AS base_pay,
              COALESCE(SUM(pi.fuel_pay),   0)::numeric(12,2) AS fuel_pay,
              COALESCE(SUM(pi.upsell_pay), 0)::numeric(12,2) AS upsell_pay,
              COALESCE(SUM(pi.total_pay),  0)::numeric(12,2) AS total_pay
            FROM payroll_items pi
            JOIN orders o ON o.id = pi.order_id
            WHERE pi.master_id = $1
              AND o.created_at >= $2
              AND o.created_at <  $3
            """,
            master_id,
            start_dt,
            end_dt,
        )

        # Получаем детализацию по заказам
        order_details = await conn.fetch(
            """
            SELECT
              o.id AS order_id,
              o.amount_total,
              pi.base_pay,
              pi.fuel_pay,
              pi.upsell_pay,
              pi.total_pay
            FROM payroll_items pi
            JOIN orders o ON o.id = pi.order_id
            WHERE pi.master_id = $1
              AND o.created_at >= $2
              AND o.created_at <  $3
            ORDER BY o.created_at DESC
            """,
            master_id,
            start_dt,
            end_dt,
        )

        cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_id)

    orders = int(rec["orders"] or 0) if rec else 0
    base_pay = Decimal(rec["base_pay"] or 0) if rec else Decimal(0)
    fuel_pay = Decimal(rec["fuel_pay"] or 0) if rec else Decimal(0)
    upsell_pay = Decimal(rec["upsell_pay"] or 0) if rec else Decimal(0)
    total_pay = Decimal(rec["total_pay"] or 0) if rec else Decimal(0)
    on_hand = cash_on_orders - withdrawn_total
    if on_hand < Decimal(0):
        on_hand = Decimal(0)

    name = f"{master['fn']} {master['ln']}".strip() or f"Мастер #{master_id}"

    lines = [
        f"💼 {name} — {label}",
        f"Заказов выполнено: {orders}",
        f"Сумма к выплате: {format_money(total_pay)}₽",
        f"База: {format_money(base_pay)}₽",
        f"Бенз: {format_money(fuel_pay)}₽",
        f"Допы: {format_money(upsell_pay)}₽",
        f"Наличных на руках: {format_money(on_hand)}₽",
        "",
        "детализация по заказам (за этот период):",
    ]
    
    # Добавляем детализацию по каждому заказу
    for order in order_details:
        order_id = order["order_id"]
        amount_total = Decimal(order["amount_total"] or 0)
        order_base = Decimal(order["base_pay"] or 0)
        order_fuel = Decimal(order["fuel_pay"] or 0)
        order_upsell = Decimal(order["upsell_pay"] or 0)
        order_total_pay = Decimal(order["total_pay"] or 0)
        
        # Форматируем: #XXX - сумма чека/ЗП мастера (база/бенз/доп)
        detail_line = f"#{order_id} - {format_money(amount_total)}/{format_money(order_total_pay)} ({format_money(order_base)}/{format_money(order_fuel)}/{format_money(order_upsell)})"
        lines.append(detail_line)
    
    return "\n".join(lines)


def admin_clients_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Найти клиента"), KeyboardButton(text="Редактировать клиента")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def admin_cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

def client_edit_fields_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Имя"), KeyboardButton(text="Телефон")],
        [KeyboardButton(text="ДР"), KeyboardButton(text="Бонусы установить")],
        [KeyboardButton(text="Бонусы добавить/убавить")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def client_view_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="Редактировать")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def client_find_phone_kb() -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


def tx_last_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="/tx_last 10"), KeyboardButton(text="/tx_last 30"), KeyboardButton(text="/tx_last 50")],
        [KeyboardButton(text="Назад"), KeyboardButton(text="Выйти")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=True)


async def _send_tx_last(msg: Message, limit: int) -> None:
    # проверку прав оставляем как сейчас — через view_cash_reports
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        await msg.answer("Только для администраторов.")
        return

    if not (1 <= limit <= 200):
        limit = 30

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, happened_at, kind, method, amount,
                   COALESCE(order_id, 0) AS order_id,
                   COALESCE(master_id, 0) AS master_id,
                   COALESCE(comment,'') AS comment
            FROM cashbook_entries
            ORDER BY id DESC
            LIMIT $1
            """,
            limit,
        )

    if not rows:
        await msg.answer("Транзакций нет.")
        return

    lines = [f"Последние транзакции (показать: {limit}):"]
    for r in rows:
        sign = "+" if r["kind"] == "income" else "-"
        amt = format_money(Decimal(r["amount"] or 0))
        dt = (r["happened_at"] or datetime.now()).strftime("%d.%m.%Y %H:%M")
        base = f"#{r['id']} {dt} {sign}{amt}₽ [{r['kind']}/{r['method']}]"
        extras = []
        if r["order_id"]:
            extras.append(f"order:{r['order_id']}")
        if r["master_id"]:
            extras.append(f"master:{r['master_id']}")
        c = (r["comment"] or "").strip()
        if c:
            extras.append(c[:80])
        if extras:
            base += " — " + " | ".join(extras)
        lines.append(base)

    await msg.answer("\n".join(lines))
    await msg.answer("Быстрый выбор:", reply_markup=tx_last_kb())


async def get_master_cash_on_orders(conn, master_id: int) -> Decimal:
    """
    Возвращает сумму наличных, полученных мастером от заказов (все время).
    Считается по таблице order_payments (метод 'Наличные').
    """
    cash_sum = await conn.fetchval(
        """
        SELECT COALESCE(SUM(op.amount),0)
        FROM order_payments op
        JOIN orders o ON o.id = op.order_id
        WHERE op.method='Наличные'
          AND o.master_id=$1
        """,
        master_id,
    )
    return Decimal(cash_sum or 0)


async def _ensure_bonus_posted_column(conn):
    await conn.execute(
        """
        DO $$
        BEGIN
            BEGIN
                ALTER TABLE orders ADD COLUMN bonus_posted boolean NOT NULL DEFAULT false;
            EXCEPTION WHEN duplicate_column THEN
                PERFORM 1;
            END;
            BEGIN
                CREATE INDEX IF NOT EXISTS idx_orders_bonus_posted ON orders(bonus_posted);
            EXCEPTION WHEN others THEN
                PERFORM 1;
            END;
        END$$;
        """
    )


async def bonus_baseline_init(conn, client_id: int | None = None) -> int:
    if client_id is None:
        await conn.execute(
            """
            WITH agg AS (
                SELECT o.client_id, COALESCE(SUM(o.bonus_earned - o.bonus_spent),0) AS bal
                FROM orders o
                GROUP BY o.client_id
            )
            UPDATE clients c
            SET bonus_balance = COALESCE(a.bal, 0)
            FROM agg a
            WHERE a.client_id = c.id;
            """
        )
        await conn.execute("UPDATE orders SET bonus_posted = true;")
        rec = await conn.fetchval("SELECT COUNT(*) FROM clients")
        return int(rec or 0)
    await conn.execute(
        """
        WITH agg AS (
            SELECT o.client_id, COALESCE(SUM(o.bonus_earned - o.bonus_spent),0) AS bal
            FROM orders o
            WHERE o.client_id = $1
            GROUP BY o.client_id
        )
        UPDATE clients c
        SET bonus_balance = COALESCE((SELECT bal FROM agg WHERE client_id=c.id), 0)
        WHERE c.id = $1;
        """,
        client_id,
    )
    await conn.execute("UPDATE orders SET bonus_posted = true WHERE client_id = $1;", client_id)
    return 1


async def post_order_bonus_delta(conn, order_id: int) -> bool:
    row = await conn.fetchrow(
        """
        SELECT o.client_id, o.bonus_earned, o.bonus_spent, o.bonus_posted
        FROM orders o
        WHERE o.id = $1
        LIMIT 1
        """,
        order_id,
    )
    if not row:
        return False
    if row["bonus_posted"]:
        logging.info("[bonus_delta] order=%s already posted", order_id)
        return False

    delta = Decimal(row["bonus_earned"] or 0) - Decimal(row["bonus_spent"] or 0)
    async with conn.transaction():
        await conn.execute(
            """
            UPDATE clients
            SET bonus_balance = bonus_balance + $1
            WHERE id = $2
            """,
            delta,
            row["client_id"],
        )
        await conn.execute(
            """
            UPDATE orders SET bonus_posted = true WHERE id = $1
            """,
            order_id,
        )
    logging.info(
        "[bonus_delta] order=%s client=%s delta=%s applied=%s",
        order_id,
        row["client_id"],
        str(delta),
        True,
    )
    return True


def format_money(amount: Decimal) -> str:
    q = (amount or Decimal(0)).quantize(Decimal("0.1"))
    int_part, frac_part = f"{q:.1f}".split('.')
    int_formatted = f"{int(int_part):,}".replace(',', ' ')
    return f"{int_formatted},{frac_part}"


PAYMENT_LABELS: dict[str, str] = {
    "Наличные": "наличными",
    "Карта Дима": "карта Дима",
    "Карта Женя": "карта Жени",
    "р/с": "р/с",
    GIFT_CERT_LABEL: "сертификатом",
}


def _format_payment_label(method: str | None) -> str:
    if not method:
        return "—"
    return PAYMENT_LABELS.get(method, method.lower())


def _format_payment_parts(parts: Sequence[Mapping[str, Any]] | None, *, with_currency: bool = True) -> str:
    if not parts:
        return ""
    chunks: list[str] = []
    for entry in parts:
        try:
            amount = Decimal(str(entry.get("amount", "0")))
        except Exception:
            continue
        if amount <= 0:
            continue
        label = _format_payment_label(entry.get("method"))
        amt_text = format_money(amount)
        if with_currency:
            amt_text += "₽"
        chunks.append(f"{label} — {amt_text}")
    return ", ".join(chunks)


def _format_payment_summary(
    method_totals: Mapping[str, Decimal | float | int],
    *,
    multiline: bool = False,
    html_mode: bool = False,
) -> str:
    """Возвращает текстовое представление агрегированных оплат по методам."""
    if not method_totals:
        return "—"
    sorted_items = sorted(
        method_totals.items(),
        key=lambda item: Decimal(str(item[1] or 0)),
        reverse=True,
    )
    parts: list[str] = []
    for method, amount in sorted_items:
        try:
            value = Decimal(str(amount or 0))
        except Exception:
            continue
        label = _format_payment_label(method)
        amount_text = f"{format_money(value)}₽"
        fragment = f"{label}: {amount_text}"
        parts.append(fragment if not html_mode else _escape_html(fragment))
    separator = "\n" if multiline else ", "
    return separator.join(parts)


def _format_dividend_comment(text: str | None) -> str:
    base = (text or "Дивиденды").strip()
    if base.upper().startswith(DIVIDEND_COMMENT_PREFIX):
        return base
    return f"{DIVIDEND_COMMENT_PREFIX} {base}".strip()


def _withdrawal_filter_sql(alias: str = "e") -> str:
    """SQL-предикат для строк-изъятий из наличных мастера (не расходы компании)."""
    return (
        f"({alias}.kind='expense' AND {alias}.method='Наличные' "
        f"AND {alias}.order_id IS NULL AND {alias}.master_id IS NOT NULL "
        f"AND ({alias}.comment ILIKE '[WDR]%' OR {alias}.comment ILIKE 'изъят%'))"
    )


def _non_profit_expense_filter(alias: str = "e") -> str:
    """SQL-предикат для расходов, которые не учитываются в прибыли (изъятия, дивиденды)."""
    return (
        f"({_withdrawal_filter_sql(alias)} "
        f" OR {alias}.comment ILIKE '{DIVIDEND_COMMENT_PREFIX}%' "
        f" OR {alias}.method = '{DIVIDEND_METHOD}')"
    )


def _cashbook_active_filter(alias: str = "c") -> str:
    """Условие для выборок кассовых записей: не удалены и не стартовый остаток."""
    return (
        f"COALESCE({alias}.is_deleted,false)=FALSE "
        f"AND {alias}.kind <> 'opening_balance' "
        f"AND NOT ({alias}.kind='income' AND {alias}.comment ILIKE 'Стартовый остаток%')"
    )


def _cashbook_daily_aggregates_sql(start_sql: str, end_sql: str) -> str:
    """Собирает SQL для агрегации кассовых движений по дням в заданном диапазоне."""
    return f"""
        SELECT
            (c.happened_at AT TIME ZONE 'Europe/Moscow')::date AS day,
            SUM(CASE WHEN c.kind='income' THEN c.amount ELSE 0 END) AS income,
            SUM(CASE WHEN c.kind='expense' AND NOT ({_withdrawal_filter_sql("c")}) THEN c.amount ELSE 0 END) AS expense
        FROM cashbook_entries c
        WHERE c.happened_at >= {start_sql}
          AND c.happened_at < {end_sql}
          AND {_cashbook_active_filter("c")}
        GROUP BY 1
    """

async def get_cash_balance_excluding_withdrawals(conn) -> Decimal:
    """
    Остаток кассы: приход - расход, где изъятия [WDR] НЕ считаются расходом.
    """
    row = await conn.fetchrow(
        """
        SELECT
          COALESCE(SUM(CASE WHEN kind='income' THEN amount ELSE 0 END),0) AS income_sum,
          COALESCE(SUM(CASE WHEN kind='expense'
                             AND NOT (comment ILIKE '[WDR]%' OR (method='Наличные' AND order_id IS NULL AND master_id IS NOT NULL))
                            THEN amount ELSE 0 END),0) AS expense_sum
        FROM cashbook_entries
        WHERE COALESCE(is_deleted,false)=FALSE
        """
    )
    inc = Decimal(row["income_sum"] or 0)
    exp = Decimal(row["expense_sum"] or 0)
    return inc - exp


async def build_masters_kb(conn) -> ReplyKeyboardMarkup | None:
    """
    Построить reply-клавиатуру выбора мастера:
    - по одной кнопке в ряд для мастеров
    - нижний ряд: Отмена
    """
    masters = await conn.fetch(
        "SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln "
        "FROM staff WHERE role='master' AND is_active=true ORDER BY fn, ln, id"
    )

    rows: list[list[KeyboardButton]] = []
    for r in masters:
        cash_on_orders, withdrawn_total = await get_master_wallet(conn, r['id'])
        available = cash_on_orders - withdrawn_total
        if available < Decimal(0):
            available = Decimal(0)
        display_name = f"{r['fn']} {r['ln']}".strip()
        if not display_name:
            display_name = f"Мастер #{r['id']}"
        amount_str = format_money(available)
        label_core = f"{display_name} — {amount_str}₽"
        suffix = f" id:{r['id']}"
        max_len = 62
        if len(label_core) + len(suffix) > max_len:
            available_len = max_len - len(suffix) - 1  # reserve space and ellipsis
            label_core = label_core[:max(0, available_len)] + "…"
        label = label_core + suffix
        rows.append([KeyboardButton(text=label)])

    if not rows:
        return None

    rows.append([KeyboardButton(text="Отмена")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _amo_normalize_phone(raw: str) -> tuple[str | None, str | None]:
    if not raw:
        return None, None
    cleaned = raw.replace("'", "").replace('"', "").strip()
    normalized = normalize_phone_for_db(cleaned)
    digits = only_digits(normalized)
    if len(digits) == 10:
        normalized = "+7" + digits
    elif len(digits) == 11 and digits.startswith("8"):
        normalized = "+7" + digits[1:]
        digits = "7" + digits[1:]
    elif len(digits) == 11 and digits.startswith("7"):
        normalized = "+" + digits
    elif not digits:
        return None, None
    return normalized, digits


def _last_birthday_date(birthday: date, today: date) -> date:
    year = today.year
    while True:
        try:
            candidate = birthday.replace(year=year)
        except ValueError:
            candidate = date(year, 2, 28)
        if candidate <= today:
            return candidate
        year -= 1


# ===== Автообмен amoCRM -> база бота =====
# Тонкий слой: решение принимает notifications/amo_exchange.py, здесь только
# чтение существующей записи и запись результата. Логика там, потому что её
# можно проверить тестами без базы; тут — минимум кода в боевом файле.


async def _exchange_find_existing(conn: asyncpg.Connection,
                                  digits: str) -> ExistingClient | None:
    """Найти запись клиента по цифрам телефона.

    Сопоставление одно на весь обмен, поэтому вторая запись на того же человека
    не появляется, даже если в CRM он записан под другим именем. Второе условие
    ловит записи, заведённые до появления `phone_digits`.
    """
    row = await conn.fetchrow(
        """
        SELECT id, status, full_name, last_order_addr, last_service
        FROM clients
        WHERE phone_digits = $1
           OR regexp_replace(COALESCE(phone, ''), '[^0-9]+', '', 'g') = $1
        LIMIT 1
        """,
        digits,
    )
    if row is None:
        return None
    return ExistingClient(
        client_id=int(row["id"]),
        status=str(row["status"] or ""),
        name=row["full_name"],
        address=row["last_order_addr"],
        service=row["last_service"],
    )


async def _exchange_apply(conn: asyncpg.Connection, decision: ExchangeDecision,
                          existing: ExistingClient | None) -> str:
    """Применить решение к базе. Возвращает, что произошло, — для отчёта.

    `phone_digits` не пишем никогда: колонка вычисляемая, запись в неё роняет
    запрос (см. docs/db_production_contract.md).
    """
    if decision.action == "skip":
        return "skip"

    fields = {name: value for name, value in decision.fields.items()
              if value is not None}
    if not fields:
        return "skip"

    if decision.action in ("create_lead", "create_client"):
        columns = list(fields)
        placeholders = ", ".join(f"${i + 1}" for i in range(len(columns)))
        created = await conn.fetchval(
            f"""
            INSERT INTO clients ({", ".join(columns)}, created_at, last_updated)
            VALUES ({placeholders}, NOW(), NOW())
            ON CONFLICT (phone) DO NOTHING
            RETURNING id
            """,
            *[fields[name] for name in columns],
        )
        # Конфликт означает, что запись с таким телефоном уже есть, а поиск её
        # не нашёл — например, номер записан в другом виде. Молча ничего не
        # делаем: дубль хуже пропуска.
        return decision.action if created else "skip"

    assignments = ", ".join(f"{name} = ${i + 1}" for i, name in enumerate(fields))
    values = list(fields.values())
    values.append(existing.client_id)
    await conn.execute(
        f"UPDATE clients SET {assignments}, last_updated = NOW() "
        f"WHERE id = ${len(values)}",
        *values,
    )
    return "update"


async def _accrue_birthday_bonuses(conn: asyncpg.Connection) -> tuple[int, list[str], int]:
    today_local = datetime.now(MOSCOW_TZ).date()
    errors: list[str] = []
    lost_old_gift = 0

    rows = await conn.fetch(
        """
        SELECT id, full_name, phone, bonus_balance, birthday
        FROM clients
        WHERE birthday IS NOT NULL
          AND EXTRACT(MONTH FROM birthday) = $1
          AND EXTRACT(DAY FROM birthday) = $2
          AND COALESCE(notifications_enabled, true)
          AND NOT COALESCE(promo_opt_out, false)
        """,
        today_local.month,
        today_local.day,
    )

    if not rows:
        return 0, errors, 0

    processed = 0
    for row in rows:
        client_id = row["id"]
        existing = await conn.fetchval(
            """
            SELECT 1
            FROM bonus_transactions
            WHERE client_id=$1
              AND reason='birthday'
              AND date(happened_at AT TIME ZONE 'Europe/Moscow') = $2
            LIMIT 1
            """,
            client_id,
            today_local,
        )
        if existing:
            continue

        amount = BONUS_BIRTHDAY_VALUE.quantize(Decimal("1"))
        expires_at = (datetime.now(MOSCOW_TZ) + timedelta(days=365)).astimezone(timezone.utc)
        try:
            # Р-12 п. 6: журнал клиента не читается — подарок не пишем, клиент
            # пропущен (ошибка с номером строки — в журнал работы ниже).
            await load_ledger(conn, client_id)
            await conn.execute(
                """
                INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at, expires_at, meta)
                VALUES ($1, $2, 'birthday', NOW(), NOW(), $3::timestamptz, jsonb_build_object('bonus_type','birthday'))
                """,
                client_id,
                int(amount),
                expires_at,
            )
            await conn.execute(
                "UPDATE clients SET bonus_balance = COALESCE(bonus_balance,0) + $1, last_updated = NOW() WHERE id=$2",
                int(amount),
                client_id,
            )
            # Новый подарок сжигает остаток прежнего (подарок не копится), даже если
            # срок старого наступит через доли секунды. Баланс для писем — только после этого.
            if await settle_client(conn, client_id, datetime.now(timezone.utc)) > 0:
                lost_old_gift += 1
            new_balance = await conn.fetchval(
                "SELECT COALESCE(bonus_balance,0) FROM clients WHERE id=$1",
                client_id,
            ) or 0
            await _enqueue_bonus_change(
                conn,
                client_id=client_id,
                delta=int(amount),
                balance_after=int(new_balance),
                expires_at=expires_at,
            )
            await _schedule_birthday_congrats(
                conn,
                client_id=client_id,
                bonus_balance=int(new_balance),
            )
            processed += 1
        except Exception as exc:  # noqa: BLE001
            logging.exception("Birthday accrual failed for client %s: %s", client_id, exc)
            errors.append(f"client {client_id}: {exc}")

    return processed, errors, lost_old_gift


async def _expire_old_bonuses(conn: asyncpg.Connection) -> tuple[int, list[str]]:
    # Сгорает только несъеденный остаток начислений — расчёт по журналу клиента
    # (loyalty/). Момент берём до обхода: строка, дописанная позже, уже не может
    # взять начисление, сгоревшее к этому моменту. Журнал каждого клиента читает
    # `settle_client` под блокировкой, а не по утреннему снимку: ручная правка
    # или письмо могли сжечь его минуту назад.
    now_utc = datetime.now(timezone.utc)
    client_ids = await conn.fetch(
        "SELECT DISTINCT client_id FROM bonus_transactions WHERE client_id IS NOT NULL ORDER BY client_id"
    )

    expired = 0
    errors: list[str] = []
    for record in client_ids:
        client_id = record["client_id"]
        try:
            balance = await conn.fetchval("SELECT COALESCE(bonus_balance,0) FROM clients WHERE id=$1", client_id) or 0
            burned = await settle_client(conn, client_id, now_utc)
            if burned <= 0:
                continue
            expire_amount = min(balance, burned)
            await _enqueue_bonus_change(
                conn,
                client_id=client_id,
                delta=-int(expire_amount),
                balance_after=int(max(0, balance - expire_amount)),
            )
            expired += 1
        except Exception as exc:  # noqa: BLE001
            logging.exception("Bonus expire failed for client %s: %s", client_id, exc)
            errors.append(f"client {client_id}: {exc}")

    return expired, errors


async def _should_run_daily_job(conn: asyncpg.Connection, job_name: str, now_utc: datetime) -> bool:
    row = await conn.fetchrow("SELECT last_run FROM daily_job_runs WHERE job_name=$1", job_name)
    if row and row["last_run"]:
        last_local = row["last_run"].astimezone(MOSCOW_TZ)
        if last_local.date() >= now_utc.astimezone(MOSCOW_TZ).date():
            return False
    return True


async def _mark_daily_job_run(conn: asyncpg.Connection, job_name: str, now_utc: datetime) -> None:
    await conn.execute(
        """
        INSERT INTO daily_job_runs (job_name, last_run)
        VALUES ($1, $2)
        ON CONFLICT (job_name)
        DO UPDATE SET last_run = EXCLUDED.last_run
        """,
        job_name,
        now_utc,
    )


# Внутренние отметки журнала обмена → слова, понятные без объяснений.
EXCHANGE_ACTION_WORDS: dict[str, str] = {
    "create_client": "заведено клиентов",
    "create_lead": "заведено лидов",
    "update": "дописано в карточки",
    "skip": "без изменений",
    "ignored": "сделки не нашей воронки",
    "error": "ошибок — повторю",
    "rehearsal_create_client": "репетиция: завёл бы клиентов",
    "rehearsal_create_lead": "репетиция: завёл бы лидов",
    "rehearsal_update": "репетиция: дописал бы в карточки",
    "rehearsal_skip": "репетиция: без изменений",
}


async def build_exchange_daily_summary_text() -> str:
    """Что автообмен сделал с базой за сутки.

    Считаем по журналу событий, а не по счётчикам в памяти: отчёт переживает
    перезапуск службы и не врёт после сбоя.
    """
    if pool is None:
        return ""
    since = datetime.now(timezone.utc) - timedelta(days=1)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT action, count(*) AS total
            FROM amocrm_api_events
            WHERE event_type IN ('exchange_status', 'exchange_rehearsal',
                                 'exchange_weekly_leads')
              AND processed_at >= $1
            GROUP BY action
            ORDER BY count(*) DESC
            """,
            since,
        )
    if not rows:
        return "🔄 Обмен с amoCRM: закрытых сделок за сутки не было."

    lines = ["🔄 Обмен с amoCRM за сутки:"]
    for row in rows:
        word = EXCHANGE_ACTION_WORDS.get(row["action"], row["action"])
        lines.append(f"   • {word}: {row['total']}")
    return "\n".join(lines)


# Отметки журнала разговора с клиентом → слова, понятные без объяснений.
CLIENT_MESSAGING_ACTION_WORDS: dict[str, str] = {
    "confirmation_sent": "заказов: подтверждение и вопрос за сутки",
    "confirmation_only": "заказов меньше чем за сутки: только подтверждение",
    "no_client": "заказов пропущено — клиента нет в базе бота",
    "no_phone": "заказов без телефона в сделке",
    "not_needed": "заказов без писем — нет даты или работа уже прошла",
    "already_planned": "повторных заходов сделки — писать второй раз не стал",
    "question_dropped": "вопросов отменено — заказа больше нет",
    "cancel_notified": "отмен сообщено — написал клиенту, что заказ отменён",
    "not_ours": "заказов пропущено — не наша воронка или вы ведёте их сами",
    "deferred": "заказов отложено — жду, пока в CRM появится сделка",
    "deal_never_came": "заказов брошено — сделка в CRM так и не появилась",
    "error": "ошибок — повторю",
    "rehearsal_confirmation_sent": "репетиция: написал бы и спросил за сутки",
    "rehearsal_confirmation_only": "репетиция: написал бы только подтверждение",
}

CONFIRMATION_STATUS_WORDS: dict[str, str] = {
    "planned": "ждут ответа клиента",
    "confirmed": "клиентов подтвердили заказ",
    "refused": "клиентов отказались",
    "owner_notified": "раз позвал вас — отказ, непонятный ответ или молчание",
    "dropped": "ожиданий закрыто — вопрос не задавали",
}


async def build_client_messaging_daily_summary_text() -> str:
    """Что робот наговорил клиентам за сутки и чем это кончилось.

    Первая половина — по журналу событий (он переживает перезапуск службы),
    вторая — по самим ожиданиям. В репетиции второй половины не будет: ожидания
    там не заводятся, и это правильно.
    """
    if pool is None:
        return ""
    since = datetime.now(timezone.utc) - timedelta(days=1)
    async with pool.acquire() as conn:
        actions = await conn.fetch(
            """
            SELECT action, count(*) AS total
            FROM amocrm_api_events
            WHERE event_type IN ('confirmation_status', 'confirmation_rehearsal')
              AND processed_at >= $1
            GROUP BY action
            ORDER BY count(*) DESC
            """,
            since,
        )
        answers = await conn.fetch(
            """
            SELECT status, count(*) AS total
            FROM order_confirmations
            WHERE updated_at >= $1
            GROUP BY status
            ORDER BY count(*) DESC
            """,
            since,
        )

    if not actions and not answers:
        return "💬 Разговор с клиентами: за сутки оформленных заказов не было."

    lines = ["💬 Разговор с клиентами за сутки:"]
    for row in actions:
        word = CLIENT_MESSAGING_ACTION_WORDS.get(row["action"], row["action"])
        lines.append(f"   • {word}: {row['total']}")
    for row in answers:
        word = CONFIRMATION_STATUS_WORDS.get(row["status"], row["status"])
        lines.append(f"   • {word}: {row['total']}")
    return "\n".join(lines)


async def send_daily_reports() -> None:
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        if not await _should_run_daily_job(conn, "daily_reports", now_utc):
            logger.info("daily_reports already run today, skipping")
            return
    try:
        cash_text = await build_daily_cash_summary_text()
        profit_text = await build_profit_summary_text()
        # Что робот делает в amoCRM, в рабочий чат не идёт: мастерам это не нужно
        # (решение владельца 21.09). Отчёт роботов живёт в админ-боте, в вечерней сверке.
        orders_text = await build_daily_orders_admin_summary_text()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to build daily reports: %s", exc)
        return

    combined_finance = f"{cash_text}\n\n{profit_text}"
    if MONEY_FLOW_CHAT_ID:
        try:
            await bot.send_message(MONEY_FLOW_CHAT_ID, combined_finance, parse_mode=ParseMode.HTML)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send daily finance report: %s", exc)
    else:
        logger.warning("MONEY_FLOW_CHAT_ID is not set; skipping finance daily report")

    if ORDERS_CONFIRM_CHAT_ID:
        try:
            await bot.send_message(ORDERS_CONFIRM_CHAT_ID, orders_text, parse_mode=ParseMode.HTML)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send daily orders report: %s", exc)
    else:
        logger.warning("ORDERS_CONFIRM_CHAT_ID is not set; skipping orders daily report")

    async with pool.acquire() as conn:
        await _mark_daily_job_run(conn, "daily_reports", now_utc)


async def _mark_hung_channel(conn: asyncpg.Connection, client_id: int, channel_key: str) -> None:
    """Письмо по каналу 10 минут без «доставлено» (повтор): пометить канал.

    Правило основного канала (Р-32) выключено — `unavailable` со сбросом
    `priority_set_at`, как раньше. Правило включено: строка `priority` при первом
    зависании остаётся основной со своим `priority_set_at`, пишется только ошибка
    `sent_timeout`; второе зависание подряд — прошлое (`last_error_code = 'sent_timeout'`)
    позже последнего «доставлено» (`last_success_at`) и позже того, как канал стал
    основным (`priority_set_at`, его ставят и «доставлено», и сообщение клиента), —
    снимает основной, как раньше (Р-35 п. 2). Прочие строки — `unavailable`.
    Вместе с `unavailable` пишется время закрытия `closed_at` (Р-42).
    Решение «трогать ли строку» — условием в самих командах, без отдельного
    чтения: сообщение клиента между чтением и записью не затрёт основной.
    """
    unavailable_sql = """
        UPDATE client_channels
        SET status = 'unavailable',
            unavailable_set_at = NOW(),
            closed_at = NOW(),
            last_error_at = NOW(),
            last_error_code = 'sent_timeout',
            priority_set_at = NULL,
            updated_at = NOW()
        WHERE client_id = $1 AND channel = $2
        """
    if not wahelp_dispatcher.MAIN_CHANNEL_RULE_ENABLED:
        await conn.execute(unavailable_sql, client_id, channel_key)
        return
    dropped = await conn.fetchval(
        unavailable_sql
        + """
          AND (status <> 'priority'
               OR (last_error_code = 'sent_timeout'
                   AND (last_success_at IS NULL OR last_error_at > last_success_at)
                   AND (priority_set_at IS NULL OR last_error_at > priority_set_at)))
        RETURNING 1
        """,
        client_id,
        channel_key,
    )
    if dropped:
        return
    await conn.execute(
        """
        UPDATE client_channels
        SET last_error_at = NOW(),
            last_error_code = 'sent_timeout',
            updated_at = NOW()
        WHERE client_id = $1 AND channel = $2 AND status = 'priority'
        """,
        client_id,
        channel_key,
    )


async def retry_pending_sent_messages() -> None:
    if pool is None:
        return
    retry_delay = timedelta(minutes=10)
    poll_interval = 60
    while True:
        try:
            cutoff = datetime.now(timezone.utc) - retry_delay
            today_local = datetime.now(MOSCOW_TZ).date()
            today_start_local = datetime.combine(today_local, time.min, tzinfo=MOSCOW_TZ)
            today_start_utc = today_start_local.astimezone(timezone.utc)
            retry_channels = ["clients_wa", "clients_tg"]
            if wahelp_dispatcher.MAX2_CHANNEL_ENABLED:
                retry_channels.append("clients_max2")
            if WAHELP_CLIENTS_MAX_ENABLED:
                retry_channels.append("clients_max")
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    """
                    SELECT id, outbox_id, client_id, channel, message_text, event_key, sent_at
                    FROM notification_messages
                    WHERE status = 'sent'
                      AND retry_attempted = false
                      AND outbox_id IS NOT NULL
                      AND sent_at >= $1
                      AND sent_at < $2
                      AND channel = ANY($3::text[])
                      AND NOT EXISTS (
                          SELECT 1
                          FROM notification_messages nm2
                          WHERE nm2.outbox_id = notification_messages.outbox_id
                            AND nm2.status IN ('delivered','read')
                      )
                    ORDER BY sent_at
                    LIMIT 20
                    """,
                    today_start_utc,
                    cutoff,
                    retry_channels,
                )
            if not rows:
                await asyncio.sleep(poll_interval)
                continue
            for row in rows:
                async with pool.acquire() as conn:
                    # mark current channel as unavailable after long sent (основной при правиле Р-32 остаётся)
                    channel_key = wahelp_dispatcher.CHANNEL_TO_KEY.get(row["channel"])
                    if channel_key:
                        await _mark_hung_channel(conn, row["client_id"], channel_key)
                    await conn.execute(
                        "UPDATE notification_messages SET retry_attempted = true, updated_at = NOW() WHERE id = $1",
                        row["id"],
                    )
                    client = await conn.fetchrow(
                        """
                        SELECT id, full_name, phone, wahelp_user_id_wa, wahelp_user_id_tg, wahelp_user_id_max,
                               wahelp_preferred_channel, wahelp_requires_connection
                        FROM clients
                        WHERE id = $1
                        """,
                        row["client_id"],
                    )
                if not client or not client["phone"] or client["wahelp_requires_connection"]:
                    continue
                contact = ClientContact(
                    client_id=client["id"],
                    phone=client["phone"],
                    name=(client["full_name"] or "Клиент"),
                    preferred_channel=client["wahelp_preferred_channel"],
                    wa_user_id=client["wahelp_user_id_wa"],
                    tg_user_id=client["wahelp_user_id_tg"],
                    max_user_id=client["wahelp_user_id_max"],
                    recipient_kind="client",
                    requires_connection=bool(client["wahelp_requires_connection"]),
                )
                async with pool.acquire() as conn:
                    # build ordered empty channels (wa -> tg -> max2 -> max)
                    ch_rows = await conn.fetch(
                        """
                        SELECT channel, status, wahelp_user_id
                        FROM client_channels
                        WHERE client_id = $1
                        """,
                        row["client_id"],
                    )
                    status_map = {r["channel"]: (r["status"], r["wahelp_user_id"]) for r in ch_rows}
                    channel_order = [("wa", "clients_wa"), ("tg", "clients_tg")]
                    if wahelp_dispatcher.MAX2_CHANNEL_ENABLED and is_channel_allowed_for_event(
                        "clients_max2", row["event_key"]
                    ):
                        channel_order.append(("max2", "clients_max2"))
                    if WAHELP_CLIENTS_MAX_ENABLED and is_channel_allowed_for_event("clients_max", row["event_key"]):
                        channel_order.append(("max", "clients_max"))
                    candidate_channels = []
                    for key, ch in channel_order:
                        status = (status_map.get(key, ("empty", None))[0] or "empty").lower()
                        if status == "empty":
                            candidate_channels.append(ch)
                    logging.info(
                        "Retry candidate channels client=%s outbox=%s channels=%s",
                        row["client_id"],
                        row["outbox_id"],
                        ",".join(candidate_channels) if candidate_channels else "-",
                    )
                    if not candidate_channels:
                        continue
                    sent_ok = False
                    for ch in candidate_channels:
                        logging.info(
                            "Retry attempting client=%s outbox=%s via=%s",
                            row["client_id"],
                            row["outbox_id"],
                            ch,
                        )
                        try:
                            result = await send_via_channel(
                                conn,
                                contact,
                                ch,
                                text=row["message_text"],
                                event_key=row["event_key"],
                            )
                            logging.info(
                                "Retry send OK client=%s outbox=%s via=%s",
                                row["client_id"],
                                row["outbox_id"],
                                result.channel,
                            )
                            provider_payload = (
                                result.response if isinstance(result.response, Mapping) else None
                            )
                            provider_message_id = extract_provider_message_id(provider_payload)
                            await conn.execute(
                                """
                                INSERT INTO notification_messages (
                                    outbox_id,
                                    client_id,
                                    event_key,
                                    channel,
                                    message_text,
                                    wahelp_message_id,
                                    status,
                                    sent_at,
                                    created_at,
                                    updated_at,
                                    retry_attempted
                                )
                                VALUES ($1,$2,$3,$4,$5,$6,'sent',NOW(),NOW(),NOW(),false)
                                """,
                                row["outbox_id"],
                                row["client_id"],
                                row["event_key"],
                                result.channel,
                                row["message_text"],
                                provider_message_id,
                            )
                            sent_ok = True
                            break
                        except DailySendLimitReached as exc:
                            logging.warning("Daily limit reached during retry: %s", exc)
                            sent_ok = True
                            break
                        except WahelpAPIError as exc:
                            logging.warning(
                                "Retry send failed client=%s outbox=%s via=%s: %s",
                                row["client_id"],
                                row["outbox_id"],
                                ch,
                                exc,
                            )
                            continue
                        except Exception as exc:  # noqa: BLE001
                            logging.warning(
                                "Retry send unexpected error client=%s outbox=%s: %s",
                                row["client_id"],
                                row["outbox_id"],
                                exc,
                            )
                            continue
                    if not sent_ok:
                        logging.info(
                            "Retry cascade exhausted for client=%s outbox=%s",
                            row["client_id"],
                            row["outbox_id"],
                        )
                await asyncio.sleep(random.uniform(60, 3600))
        except Exception as exc:  # noqa: BLE001
            logging.exception("retry_pending_sent_messages failed: %s", exc)
        await asyncio.sleep(poll_interval)


async def wire_pending_reminder_job() -> None:
    return
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        if not await _should_run_daily_job(conn, "wire_pending_reminder", now_utc):
            logger.info("wire_pending_reminder already run today, skipping")
            return
    wire_entries = await _fetch_pending_wire_entries()
    wire_orders = await _fetch_orders_waiting_wire()
    if not wire_entries and not wire_orders:
        logger.info("wire_pending_reminder: nothing pending")
        async with pool.acquire() as conn:
            await _mark_daily_job_run(conn, "wire_pending_reminder", now_utc)
        return

    entry_total = sum(Decimal(row["amount"] or 0) for row in wire_entries)
    order_total = sum(Decimal(row["amount_total"] or 0) for row in wire_orders)

    lines: list[str] = ["💼 Непривязанные оплаты по р/с"]
    if wire_entries:
        lines.append(f"Количество: {len(wire_entries)}")
        lines.append(f"Сумма: {format_money(entry_total)}₽")
        for row in wire_entries:
            lines.append(_format_pending_wire_entry_line(row))
    else:
        lines.append("Нет непривязанных оплат.")

    lines.append("")
    lines.append("📋 Заказы, ожидающие оплату по р/с")
    if wire_orders:
        lines.append(f"Количество: {len(wire_orders)}")
        lines.append(f"Сумма: {format_money(order_total)}₽")
        for row in wire_orders:
            lines.append(_format_wire_order_line(row))
    else:
        lines.append("Нет заказов в ожидании оплаты.")

    lines.append("")
    lines.append("Нажмите «Привязать», чтобы выбрать оплату или заказ.")

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Привязать", callback_data="wire_nudge:link")],
            [InlineKeyboardButton(text="Напомнить завтра", callback_data="wire_nudge:later")],
        ]
    )
    if not ADMIN_TG_IDS:
        logger.warning("wire_pending_reminder: ADMIN_TG_IDS is empty")
    else:
        for admin_id in ADMIN_TG_IDS:
            try:
                await bot.send_message(admin_id, "\n".join(lines), reply_markup=kb)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to send wire reminder to %s: %s", admin_id, exc)
    async with pool.acquire() as conn:
        await _mark_daily_job_run(conn, "wire_pending_reminder", now_utc)


async def run_birthday_jobs() -> None:
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        if not await _should_run_daily_job(conn, "birthday_jobs", now_utc):
            logger.info("birthday_jobs already run today, skipping")
            return
        # Сгорание идёт ПЕРВЫМ, и менять порядок нельзя. Начисление подарка тут же
        # берёт баланс для поздравления, а сгорание меняет его через доли секунды:
        # при обратном порядке письмо уносило цифру, прожившую 80 миллисекунд.
        # Так 329 клиентов получили поздравления с завышенным балансом — Дарья
        # (клиент 1268) увидела в письме 560 вместо 300 и пришла спрашивать,
        # куда делись 260 бонусов (2026-08-29).
        expired, expire_errors = await _expire_old_bonuses(conn)
        accrued, accrual_errors, refresh_expired = await _accrue_birthday_bonuses(conn)
        yesterday = datetime.now(MOSCOW_TZ).date() - timedelta(days=1)
        start_local = datetime.combine(yesterday, time.min, tzinfo=MOSCOW_TZ)
        end_local = start_local + timedelta(days=1)
        start_utc = start_local.astimezone(timezone.utc)
        end_utc = end_local.astimezone(timezone.utc)
        event_keys = list(BDAY_TEMPLATE_KEYS) + [
            "promo_reengage_first",
            "promo_reengage_second",
        ]
        selected_clients = await conn.fetchval(
            """
            SELECT COUNT(*) FROM (
                SELECT DISTINCT client_id
                FROM notification_outbox
                WHERE event_key = ANY($1::text[])
                  AND status = 'sent'
                  AND sent_at >= $2
                  AND sent_at < $3
            ) t
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
        attempts_total = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM notification_messages
            WHERE event_key = ANY($1::text[])
              AND sent_at >= $2
              AND sent_at < $3
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
        delivered_read = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM notification_messages
            WHERE event_key = ANY($1::text[])
              AND status IN ('delivered','read')
              AND sent_at >= $2
              AND sent_at < $3
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
        unavailable_count = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM client_channels
            WHERE client_id IN (
                SELECT DISTINCT client_id
                FROM notification_outbox
                WHERE event_key = ANY($1::text[])
                  AND status = 'sent'
                  AND sent_at >= $2
                  AND sent_at < $3
            )
              AND unavailable_set_at >= $2
              AND unavailable_set_at < $3
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
        dead_count = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM client_channels
            WHERE client_id IN (
                SELECT DISTINCT client_id
                FROM notification_outbox
                WHERE event_key = ANY($1::text[])
                  AND status = 'sent'
                  AND sent_at >= $2
                  AND sent_at < $3
            )
              AND dead_set_at >= $2
              AND dead_set_at < $3
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
        promo_stops = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM promo_reengagements
            WHERE response_kind = 'stop'
              AND responded_at >= $1
              AND responded_at < $2
            """,
            start_utc,
            end_utc,
        ) or 0
        promo_interests = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM promo_reengagements
            WHERE response_kind = 'interest'
              AND responded_at >= $1
              AND responded_at < $2
            """,
            start_utc,
            end_utc,
        ) or 0
        priority_updated = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM client_channels
            WHERE client_id IN (
                SELECT DISTINCT client_id
                FROM notification_outbox
                WHERE event_key = ANY($1::text[])
                  AND status = 'sent'
                  AND sent_at >= $2
                  AND sent_at < $3
            )
              AND priority_set_at >= $2
              AND priority_set_at < $3
            """,
            event_keys,
            start_utc,
            end_utc,
        ) or 0
    total_expired = expired + refresh_expired

    lines = [
        "🎉 Итоги по бонусам:",
        f"Начислено именинникам: {accrued}",
        f"Списано по сроку: {total_expired}",
    ]
    lines.extend(
        [
            "",
            "📨 Отправки за вчера (ДР + промо):",
            f"Клиентов в выборке: {selected_clients}",
            f"Попыток отправок: {attempts_total}",
            f"Delivered/Read: {delivered_read}",
            f"Unavailable: {unavailable_count}",
            f"Dead: {dead_count}",
            f"Priority обновлён: {priority_updated}",
            f"STOP: {promo_stops}",
            f"Ответ 1: {promo_interests}",
        ]
    )
    errors = (accrual_errors + expire_errors)
    if errors:
        lines.append("\nОшибки:")
        for err in errors[:10]:
            lines.append(f"- {err}")
        if len(errors) > 10:
            lines.append(f"… ещё {len(errors) - 10} строк")

    async with pool.acquire() as conn:
        await _mark_daily_job_run(conn, "birthday_jobs", now_utc)

    if LOGS_CHAT_ID:
        try:
            await bot.send_message(LOGS_CHAT_ID, "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            logging.exception("Failed to send birthday bonus summary: %s", exc)


BONUS_CORRECTION_LETTERS_PER_DAY = 10
BONUS_CORRECTION_EVENT = "bonus_correction"
BONUS_CORRECTION_JOB = "bonus_correction_letters"
BONUS_BURN_WARNING_EVENT = "bonus_burn_warning"
BONUS_BURN_WARNING_JOB = "bonus_burn_warnings"


def _bonus_correction_payload(
    bonus: int, balance: int, burn: tuple[int, datetime] | None
) -> dict[str, str]:
    burn_line = ""
    if burn is not None:
        # Сгорит не больше, чем лежит на счёте.
        amount = min(burn[0], balance)
        burn_line = (
            f"\nБлижайшее сгорание: {_format_bonus_amount(amount)} — "
            f"{_format_expire_label(burn[1])}"
        )
    return {
        "bonus": _format_bonus_amount(bonus),
        "total_bonus": _format_bonus_amount(balance),
        "burn_line": burn_line,
    }


async def _send_bonus_correction_letters(
    conn: asyncpg.Connection, now_utc: datetime
) -> tuple[int, int] | None:
    """Письма «Корректировка бонусов» тем, кому исправление прошлого вернуло бонусы.

    Строки возврата (`correction`, `meta.kind='return'`) ждут письма с
    `meta.notify='pending'`. Общий дневной лимит писем клиентам — 70, обычных
    писем до 56 в день, поэтому возвратов — не больше десяти в день, первыми те,
    у кого бонусы сгорают раньше (без сгорания — в конце). Очередь и ближайшее
    сгорание — свежим расчётом по журналу. В транзакции клиента сначала
    дожигаем истёкшее (`settle_client`, Р-12 п. 3), потом остаток в письме —
    карточка клиента (не ниже 0): её клиент и видит. Карточка 0 — `skipped`,
    письма нет; иначе письмо в очередь и `sent` одной транзакцией; постановка
    упала — строка остаётся `pending` до другого дня, остальные клиенты идут дальше.
    Раз в день; `None` — сегодня уже отработано или правил писем нет.
    """
    if notification_rules is None:
        logger.warning("%s: правил писем нет, пропускаю", BONUS_CORRECTION_JOB)
        return None
    # События нет в правилах — падаем до отметок: иначе `sent` без письма.
    notification_rules.get_event(BONUS_CORRECTION_EVENT)
    if not await _should_run_daily_job(conn, BONUS_CORRECTION_JOB, now_utc):
        return None
    pending = await conn.fetch(
        """
        SELECT t.id, t.client_id, t.delta
        FROM bonus_transactions t
        WHERE t.reason = 'correction'
          AND t.client_id IS NOT NULL
          AND t.meta->>'kind' = 'return'
          AND t.meta->>'notify' = 'pending'
        """
    )
    queue = []
    for row in pending:
        try:
            rows = await load_ledger(conn, row["client_id"])
        except LedgerLoadError as exc:
            # Р-12 п. 6: клиента пропускаем, строка остаётся `pending`.
            logger.warning(
                "%s: клиент %s пропущен, строка %s осталась pending: %s",
                BONUS_CORRECTION_JOB,
                row["client_id"],
                row["id"],
                exc,
            )
            continue
        queue.append((row, next_burn(compute_state(rows, now_utc))))
    queue.sort(key=lambda item: (
        item[1] is None,
        item[1][1] if item[1] is not None else now_utc,
        item[0]["client_id"],
    ))
    sent = skipped = 0
    for row, burn in queue[:BONUS_CORRECTION_LETTERS_PER_DAY]:
        try:
            async with conn.transaction():
                await settle_client(conn, row["client_id"], now_utc)
                card = await conn.fetchval(
                    "SELECT COALESCE(bonus_balance, 0) FROM clients WHERE id = $1",
                    row["client_id"],
                )
                balance = max(int(card or 0), 0)
                status = "sent" if balance > 0 else "skipped"
                if status == "sent":
                    # Ошибку не глотаем: упала постановка — откатится и отметка.
                    await enqueue_notification(
                        conn,
                        notification_rules,
                        event_key=BONUS_CORRECTION_EVENT,
                        client_id=row["client_id"],
                        payload=_bonus_correction_payload(row["delta"], balance, burn),
                    )
                await conn.execute(
                    "UPDATE bonus_transactions "
                    "SET meta = meta || jsonb_build_object('notify', $2::text) WHERE id = $1",
                    row["id"],
                    status,
                )
        except Exception as exc:  # noqa: BLE001
            # Строка осталась `pending`: письмо уйдёт в другой день.
            logger.warning(
                "%s: клиент %s, строка %s осталась pending, повтор завтра: %s",
                BONUS_CORRECTION_JOB,
                row["client_id"],
                row["id"],
                exc,
            )
            continue
        if status == "sent":
            sent += 1
        else:
            skipped += 1
    await _mark_daily_job_run(conn, BONUS_CORRECTION_JOB, now_utc)
    return sent, skipped


async def run_bonus_correction_letters() -> None:
    if pool is None:
        return
    async with pool.acquire() as conn:
        result = await _send_bonus_correction_letters(conn, datetime.now(timezone.utc))
    if result is None:
        logger.info("%s already run today, skipping", BONUS_CORRECTION_JOB)
        return
    logger.info("%s: писем %s, остаток 0 — без письма %s", BONUS_CORRECTION_JOB, *result)


async def _send_bonus_burn_warnings(
    conn: asyncpg.Connection, now_utc: datetime, *, enabled: bool
) -> tuple[int, int] | None:
    """Письма «🔥 Бонусы сгорают» за 5 дней до сгорания (Р-15).

    Раз в день. Даты сгорания, о которых пора писать, — от последнего запуска
    (`warning_window`): обычный день и первый запуск — ровно «через 5 дней»,
    после простоя бота — догон пропущенных дат, но не прошедших. Выключено —
    запуск только отмечается: после включения окно идёт от вчерашнего дня.
    По каждому клиенту своя транзакция: дожигаем истёкшее (`settle_client`),
    порции к сгоранию — свежим расчётом журнала, «На счёте» — карточка (не ниже
    0), сумма в письме — не больше карточки; карточка 0 — без письма. Про одну
    дату пишем один раз: строка `bonus_burn_warnings` заводится вместе с письмом,
    упала постановка — откатывается и строка. `None` — правил писем нет или
    сегодня уже отработано; иначе (писем, клиентов без письма).
    """
    if notification_rules is None:
        logger.warning("%s: правил писем нет, пропускаю", BONUS_BURN_WARNING_JOB)
        return None
    # События нет в правилах — падаем до отметок: иначе запуск отмечен без писем.
    notification_rules.get_event(BONUS_BURN_WARNING_EVENT)
    today = now_utc.astimezone(MOSCOW_TZ).date()
    last_run = await conn.fetchval(
        "SELECT last_run FROM daily_job_runs WHERE job_name = $1", BONUS_BURN_WARNING_JOB
    )
    last_run_day = last_run.astimezone(MOSCOW_TZ).date() if last_run is not None else None
    if last_run_day is not None and last_run_day >= today:
        return None
    window = warning_window(last_run_day, today) if enabled else None
    if window is None:
        await _mark_daily_job_run(conn, BONUS_BURN_WARNING_JOB, now_utc)
        return 0, 0
    lo, hi = window
    candidates = await conn.fetch(
        """
        SELECT c.id, c.birthday IS NOT NULL AS has_birthday
        FROM clients c
        WHERE NOT COALESCE(c.promo_opt_out, false)
          AND COALESCE(c.notifications_enabled, true)
          AND EXISTS (
              SELECT 1 FROM bonus_transactions t
              WHERE t.client_id = c.id
                AND t.expires_at >= $1
                AND t.expires_at < $2
          )
        ORDER BY c.id
        """,
        datetime.combine(lo, time.min, tzinfo=MOSCOW_TZ),
        datetime.combine(hi + timedelta(days=1), time.min, tzinfo=MOSCOW_TZ),
    )
    sent = no_letter = 0
    for client in candidates:
        client_id = client["id"]
        letters = 0
        card_empty = False
        try:
            async with conn.transaction():
                await settle_client(conn, client_id, now_utc)
                rows = await load_ledger(conn, client_id)
                burns = due_burns(
                    rows, now_utc, window=window, has_birthday=client["has_birthday"]
                )
                card = await conn.fetchval(
                    "SELECT COALESCE(bonus_balance, 0) FROM clients WHERE id = $1", client_id
                )
                card = max(int(card or 0), 0)
                card_empty = bool(burns) and card == 0
                for burn in burns if card > 0 else ():
                    amount = min(burn.amount, card)
                    warning_id = await conn.fetchval(
                        """
                        INSERT INTO bonus_burn_warnings (client_id, burn_date, amount, balance)
                        VALUES ($1, $2, $3, $4)
                        ON CONFLICT (client_id, burn_date) DO NOTHING
                        RETURNING id
                        """,
                        client_id,
                        burn.burn_date,
                        amount,
                        card,
                    )
                    if warning_id is None:
                        continue  # про эту дату уже писали
                    # Ошибку не глотаем: упала постановка — откатится и строка.
                    outbox_id = await enqueue_notification(
                        conn,
                        notification_rules,
                        event_key=BONUS_BURN_WARNING_EVENT,
                        client_id=client_id,
                        payload={
                            "burn_date": burn.burn_date.strftime("%d.%m"),
                            "burn_amount": _format_bonus_amount(amount),
                            "total_bonus": _format_bonus_amount(card),
                        },
                    )
                    await conn.execute(
                        "UPDATE bonus_burn_warnings SET outbox_id = $2 WHERE id = $1",
                        warning_id,
                        outbox_id,
                    )
                    letters += 1
        except LedgerLoadError as exc:
            # Р-12 п. 6: журнал клиента не читается — клиента пропускаем.
            logger.warning("%s: клиент %s пропущен: %s", BONUS_BURN_WARNING_JOB, client_id, exc)
            continue
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "%s: клиент %s пропущен, письмо не поставлено: %s",
                BONUS_BURN_WARNING_JOB,
                client_id,
                exc,
            )
            continue
        sent += letters
        if card_empty:
            no_letter += 1
    await _mark_daily_job_run(conn, BONUS_BURN_WARNING_JOB, now_utc)
    return sent, no_letter


async def run_bonus_burn_warnings() -> None:
    if pool is None:
        return
    async with pool.acquire() as conn:
        result = await _send_bonus_burn_warnings(
            conn, datetime.now(timezone.utc), enabled=BONUS_BURN_WARNINGS_ENABLED
        )
    if result is None:
        logger.info("%s already run today, skipping", BONUS_BURN_WARNING_JOB)
        return
    logger.info(
        "%s: писем %s, карточка 0 — без письма %s", BONUS_BURN_WARNING_JOB, *result
    )


async def run_promo_reminders() -> None:
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        if not await _should_run_daily_job(conn, "promo_reminders", now_utc):
            logger.info("promo_reminders already run today, skipping")
            return
        # Второй этап отключён 2026-08-12, см. docstring _process_promo_stage.
        stage_one = await _process_promo_stage(conn, 1)
        await _mark_daily_job_run(conn, "promo_reminders", now_utc)
    logger.info("Promo reminders queued: first=%s", stage_one)


async def check_rewash_master_counter() -> None:
    """Проверяет счетчик перемывов мастеров и уведомляет админов при достижении 5 в месяц."""
    if pool is None:
        return
    
    async with pool.acquire() as conn:
        # Получаем текущий месяц
        now_msk = datetime.now(MOSCOW_TZ)
        month_start = now_msk.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_start_utc = month_start.astimezone(timezone.utc)
        
        # Находим мастеров с 5+ перемывами в текущем месяце
        masters_with_rewashes = await conn.fetch(
            """
            SELECT s.id AS master_id,
                   s.first_name,
                   s.last_name,
                   s.phone,
                   COUNT(o.id) AS rewash_count,
                   array_agg(o.id ORDER BY o.rewash_marked_at) AS order_ids
            FROM staff s
            JOIN orders o ON o.rewash_marked_by_master_id = s.id
            WHERE o.rewash_flag = true
              AND o.rewash_marked_at >= $1
            GROUP BY s.id, s.first_name, s.last_name, s.phone
            HAVING COUNT(o.id) >= 5
            """,
            month_start_utc
        )
        
        for master in masters_with_rewashes:
            master_id = master["master_id"]
            master_name = f"{master['first_name'] or ''} {master['last_name'] or ''}".strip() or f"Мастер #{master_id}"
            master_phone = master["phone"] or "не указан"
            rewash_count = master["rewash_count"]
            order_ids = master["order_ids"]
            
            # Проверяем, отправляли ли уже уведомление за этот месяц
            last_notification = await conn.fetchval(
                """
                SELECT MAX(rewash_marked_at)
                FROM orders
                WHERE rewash_marked_by_master_id = $1
                  AND rewash_flag = true
                  AND rewash_marked_at >= $2
                """,
                master_id,
                month_start_utc
            )
            
            # Отправляем уведомление админам
            admin_msg = (
                f"⚠️ <b>Мастер достиг 5 перемывов в месяц</b>\n"
                f"Мастер: {master_name}\n"
                f"Телефон: {master_phone}\n"
                f"Перемывов: {rewash_count}\n"
                f"Заказы: {', '.join(f'#{oid}' for oid in order_ids[:10])}"
                + (f" (и ещё {len(order_ids) - 10})" if len(order_ids) > 10 else "")
            )
            for admin_id in ADMIN_TG_IDS:
                try:
                    await bot.send_message(admin_id, admin_msg, parse_mode=ParseMode.HTML)
                except Exception as exc:
                    logging.warning("Failed to notify admin about master rewash counter: %s", exc)


async def _backfill_address_for_table(
    conn: asyncpg.Connection,
    *,
    orders_table: str,
    links_table: str,
    cutoff: datetime,
) -> None:
    """Один проход дозаполнения адреса для одной пары таблиц (заказы + связки)."""
    rows = await conn.fetch(
        f"""
        SELECT o.id AS order_id, o.client_id, l.deal_address
        FROM {orders_table} o
        JOIN {links_table} l ON l.order_id = o.id
        WHERE o.created_at >= $1
          AND (o.address IS NULL OR o.address = '')
          AND l.deal_address IS NOT NULL
        """,
        cutoff,
    )
    for row in rows:
        addr = (row["deal_address"] or "").strip()
        if not addr:
            continue  # связка есть, адреса в ней пока нет — пропускаем молча
        try:
            async with conn.transaction():
                await conn.execute(
                    f"UPDATE {orders_table} SET address=$1 WHERE id=$2 AND (address IS NULL OR address='')",
                    addr,
                    row["order_id"],
                )
                await conn.execute(
                    "UPDATE clients SET address=$1, last_order_addr=$1, last_updated=NOW() WHERE id=$2",
                    addr,
                    row["client_id"],
                )
        except Exception as exc:  # noqa: BLE001
            logging.warning(
                "address backfill failed for %s order_id=%s: %s",
                orders_table, row["order_id"], exc,
            )


async def run_address_backfill() -> None:
    """Дозаполняет адрес заказа и карточки клиента адресом сделки CRM.

    Мастера адрес больше не вводят и рабочий бот в amoCRM за ним не ходит
    (задача 3 ТЗ «адреса до конца», 2026-09-16). Адрес приезжает из сделки
    через связку, которую ведёт админ-бот (`adminbot.amo_links` для химчистки,
    `adminbot.cleaning_links` для уборок, колонка `deal_address` — задача 1
    того же ТЗ). Один проход обслуживает и обычный случай (связка появляется
    через минуту-две после заказа), и поздний (адрес дописан на следующий
    день после того, как владелец нажал «Я заполнил») — отдельного механизма
    для второго случая нет: проход просто видит тот же заказ на следующем
    круге, пока адрес заказа не заполнен.
    """
    if pool is None:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(days=ADDRESS_BACKFILL_LOOKBACK_DAYS)
    async with pool.acquire() as conn:
        await _backfill_address_for_table(
            conn, orders_table="orders", links_table="adminbot.amo_links", cutoff=cutoff,
        )
        await _backfill_address_for_table(
            conn, orders_table="cleaning_orders", links_table="adminbot.cleaning_links", cutoff=cutoff,
        )


# --- Автообзвон лидов: итоги звонков админ-бота (ТЗ docs/plans/2026-12-12-автообзвон-лидов.md, задача 4) ---

# Откуда брать итоги звонков, порцию и её кампанию (название, бонусы, срок;
# ТЗ docs/plans/2026-12-14-таблица-обзвона.md, задача 6). Константы, а не имена прямо в запросе:
# тесты подменяют их таблицами с теми же колонками в своей схеме.
LEADCALL_CALLS_SOURCE = "adminbot.leadcall_calls"
LEADCALL_DAYS_SOURCE = "adminbot.leadcall_days"
LEADCALL_CAMPAIGNS_SOURCE = "adminbot.leadcall_campaigns"


async def run_leadcall_apply(now: datetime | None = None) -> None:
    """Один проход по итогам автообзвона (фоновая задача, раз в минуту).

    Только при `LEADCALL_APPLY_ENABLED`. Берёт звонки с итогом `pressed_1`/`pressed_2`,
    которых ещё нет в `leadcall_applied`: «1» — карточка, бонусы и срок из кампании
    порции (`apply_leadcall_bonus`), «2» — «стоп» лиду (`apply_leadcall_stop`). Каждый звонок —
    своя транзакция вместе с отметкой; сбой одного — в журнал, остальные идут дальше.
    """
    if pool is None or not LEADCALL_APPLY_ENABLED:
        return
    moment = now or datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT c.id, c.phone10, c.lead_id, c.lead_name, c.outcome,
                   k.name, k.bonus, k.bonus_expires_at
            FROM {LEADCALL_CALLS_SOURCE} c
            JOIN {LEADCALL_DAYS_SOURCE} d ON d.id = c.day_id
            JOIN {LEADCALL_CAMPAIGNS_SOURCE} k ON k.id = d.campaign_id
            WHERE c.outcome IN ('pressed_1', 'pressed_2')
              AND NOT EXISTS (SELECT 1 FROM leadcall_applied a WHERE a.call_id = c.id)
            ORDER BY c.id
            """
        )
        for row in rows:
            phone = mask_phone_last4(row["phone10"])
            try:
                if row["outcome"] == "pressed_1":
                    client_id = await apply_leadcall_bonus(
                        conn,
                        call_id=row["id"],
                        phone10=row["phone10"],
                        name=row["lead_name"],
                        label=row["name"],
                        bonus=row["bonus"],
                        expires_at=row["bonus_expires_at"],
                        now=moment,
                    )
                    logger.info(
                        "Автообзвон: звонок №%s на %s — нажал «1», карточка %s, +%s бонусов",
                        row["id"], phone, client_id, row["bonus"],
                    )
                else:
                    action = await apply_leadcall_stop(conn, call_id=row["id"], lead_id=row["lead_id"])
                    logger.info(
                        "Автообзвон: звонок №%s на %s — нажал «2», %s",
                        row["id"], phone, "стоп лиду" if action == "stop" else "лида в таблице нет",
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Автообзвон: звонок №%s на %s не обработан: %s", row["id"], phone,
                               mask_phones_in_text(f"{type(exc).__name__}: {exc}"))


def _order_report_payload_from_db(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            loaded = json.loads(value)
        except Exception:
            return {}
        if isinstance(loaded, Mapping):
            return dict(loaded)
    return {}


async def _dispatch_order_report(
    conn: asyncpg.Connection,
    order_id: int,
    payload: Mapping[str, Any],
    resolved_address: str | None,
) -> None:
    """Отправляет отчёт в чат и сообщение о деньгах по одному заказу — с тем
    адресом, который уже известен (или без него)."""
    lines = _build_order_report_lines(payload, resolved_address)
    if ORDERS_CONFIRM_CHAT_ID:
        try:
            await bot.send_message(
                ORDERS_CONFIRM_CHAT_ID,
                "\n".join(lines),
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
        except Exception as exc:  # noqa: BLE001
            logging.warning("order confirm notify failed for order_id=%s: %s", order_id, exc)
    if payload.get("has_non_wire_income"):
        street = extract_street(resolved_address)
        notify_label = street or payload.get("client_display_masked")
        total_non_wire_amount = Decimal(str(payload.get("total_non_wire_amount", "0")))
        await _notify_order_income(conn, total_non_wire_amount, order_id, notify_label)


async def _dispatch_cleaning_order_report(
    order_id: int,
    payload: Mapping[str, Any],
    resolved_address: str | None,
) -> None:
    """Отправляет сообщение о проведённой уборке в кассу клининга — с адресом
    сделки CRM (adminbot.cleaning_links.deal_address), прочитанным заново
    непосредственно перед отправкой, или без него (задача 3 ТЗ «адреса
    в клининге», 2026-09-17). В отличие от химчистки, у уборки одно сообщение
    и один адресат — CLEANING_MONEY_FLOW_CHAT_ID (send_cleaning_money_flow)."""
    text = _format_cleaning_order_provided_alert(
        order_id=order_id,
        foreman_name=payload.get("foreman_name") or "Бригадир",
        client_phone=payload.get("client_phone") or "",
        client_name=payload.get("client_name") or "Клиент",
        address=resolved_address,
        comment=payload.get("comment"),
        total_amount=Decimal(str(payload.get("total_amount", "0"))),
        payments=[(p["method"], Decimal(p["amount"])) for p in payload.get("payments") or []],
        expenses=[(e["category"], Decimal(e["amount"])) for e in payload.get("expenses") or []],
        bonuses_used=Decimal(str(payload.get("bonuses_used", "0"))),
        bonuses_earned=Decimal(str(payload.get("bonuses_earned", "0"))),
        profit=Decimal(str(payload.get("profit", "0"))),
        balance_after=Decimal(str(payload.get("balance_after", "0"))),
        olya_balance=None if payload.get("olya_balance") is None else Decimal(str(payload["olya_balance"])),
        birthday_display=payload.get("birthday_display"),
    )
    await send_cleaning_money_flow(bot, text)


async def _alert_deal_created_without_address(
    order_id: int, phone: str | None, *, kind: str = "order",
) -> None:
    """Сигнал 1 задачи 6 ТЗ «адреса до конца» (химчистка) и задачи 4 ТЗ
    «адреса в клининге» (уборки, 2026-09-17): админ-бот отработал заказ, но
    сделку клиента в CRM не нашёл и завёл новую (`path == "C"`, create_new) —
    в ней ещё нет адреса. Частая причина — мастер ввёл не тот номер телефона.
    `kind` помечает контур в подписи — номера уборок и заказов пересекаются,
    молчать об этом в тексте сигнала нельзя."""
    if not LOGS_CHAT_ID:
        return
    label = "Уборка" if kind == "cleaning" else "Заказ"
    phone_text = _escape_html(phone) if phone else "не известен"
    text = (
        "⚠️ <b>Сделка создана без адреса</b>\n"
        f"{label} №{order_id}\n"
        f"Телефон: <code>{phone_text}</code>\n"
        "Админ-бот не нашёл сделку клиента в CRM и завёл новую — возможно, "
        "мастер ввёл не тот номер телефона. Проверьте телефон и сделку в CRM."
    )
    try:
        await bot.send_message(LOGS_CHAT_ID, text, parse_mode=ParseMode.HTML)
    except Exception as exc:  # noqa: BLE001
        logging.warning("deal-without-address alert failed for order_id=%s: %s", order_id, exc)


async def _alert_admin_bot_silent(order_id: int, *, kind: str = "order") -> None:
    """Сигнал 2 задачи 6 (химчистка) / задачи 4 (уборки, 2026-09-17): связка
    не появилась вовсе за DEAL_LINK_WAIT_TIMEOUT_SEC. Это авария (служба
    встала или CRM недоступна), а не обычное ожидание — поэтому текст и
    реакция на него другие, чем у сигнала 1. `kind` — см. сигнал 1."""
    if not LOGS_CHAT_ID:
        return
    label = "Уборка" if kind == "cleaning" else "Заказ"
    text = (
        "🚨 <b>Админ-бот не ответил за 30 минут</b>\n"
        f"{label} №{order_id}\n"
        "Связка с CRM не появилась. Похоже на аварию: служба встала или CRM недоступна."
    )
    try:
        await bot.send_message(LOGS_CHAT_ID, text, parse_mode=ParseMode.HTML)
    except Exception as exc:  # noqa: BLE001
        logging.warning("admin-bot-silent alert failed for order_id=%s: %s", order_id, exc)


async def run_pending_order_reports() -> None:
    """Досылает отчёт в чат и сообщение о деньгах, отложенные в `commit_order`
    (задача 5 ТЗ «адреса до конца», 2026-09-16), и сообщение о проведённой
    уборке, отложенное в `do_provesti` (задача 3 ТЗ «адреса в клининге»,
    2026-09-17). Тем же проходом ловит два сигнала в LOGS_CHAT_ID для
    владельца (задача 6 / задача 4): сделку без адреса и молчание админ-бота
    дольше получаса — для обоих контуров.

    Условие отправки — не адрес, а появление связки заказа со сделкой CRM:
    появилась — уходит с адресом или без него (если в сделке адреса ещё нет).
    Не появилась за DEAL_LINK_WAIT_TIMEOUT_SEC — уходит как есть, без адреса:
    это предохранитель, а не обычный путь.

    Контур различает колонка `kind` очереди ('order' — химчистка,
    `public.orders` + `adminbot.amo_links`; 'cleaning' — уборки,
    `public.cleaning_orders` + `adminbot.cleaning_links`) — номера уборок
    и заказов пересекаются, поэтому по одному только order_id контур не
    угадать.
    """
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    timeout_cutoff = now_utc - timedelta(seconds=DEAL_LINK_WAIT_TIMEOUT_SEC)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT kind, order_id, payload, created_at
            FROM pending_order_reports
            WHERE sent_at IS NULL
            ORDER BY created_at
            LIMIT 50
            """
        )
        for row in rows:
            kind = row.get("kind") or "order"
            order_id = row["order_id"]
            payload = _order_report_payload_from_db(row["payload"])
            links_table = "adminbot.cleaning_links" if kind == "cleaning" else "adminbot.amo_links"
            link = await conn.fetchrow(
                f"SELECT path, deal_address FROM {links_table} WHERE order_id=$1",
                order_id,
            )
            timed_out = row["created_at"] <= timeout_cutoff
            if link is None and not timed_out:
                continue  # связки ещё нет, и 30 минут ещё не прошло — ждём дальше
            resolved_address = (link["deal_address"] or "").strip() or None if link is not None else None
            # Сигнал 1: сделку завели с нуля, и адреса в ней как не было, так и нет.
            if link is not None and link["path"] == "C" and not resolved_address:
                await _alert_deal_created_without_address(order_id, payload.get("client_phone"), kind=kind)
            # Сигнал 2: связка не появилась вовсе — это уже авария, а не ожидание.
            if link is None and timed_out:
                await _alert_admin_bot_silent(order_id, kind=kind)
            try:
                if kind == "cleaning":
                    await _dispatch_cleaning_order_report(order_id, payload, resolved_address)
                else:
                    await _dispatch_order_report(conn, order_id, payload, resolved_address)
            except Exception as exc:  # noqa: BLE001
                logging.warning(
                    "pending order report dispatch failed for kind=%s order_id=%s: %s",
                    kind, order_id, exc,
                )
                continue
            await conn.execute(
                "UPDATE pending_order_reports SET sent_at=now() WHERE kind=$1 AND order_id=$2",
                kind, order_id,
            )


async def schedule_daily_job(hour_msk: int, minute_msk: int, job_coro, job_name: str) -> None:
    next_run: datetime | None = None
    while True:
        now_local = datetime.now(MOSCOW_TZ)
        if next_run is None:
            next_run = now_local.replace(hour=hour_msk, minute=minute_msk, second=0, microsecond=0)

        if next_run <= now_local:
            logging.info("Missed %s schedule, running immediately", job_name)
            try:
                await job_coro()
            except Exception as exc:  # noqa: BLE001
                logging.exception("Daily job %s failed: %s", job_name, exc)
                await asyncio.sleep(60)
            next_run = next_run + timedelta(days=1)
            continue

        wait_seconds = (next_run - now_local).total_seconds()
        logging.info("Next %s run scheduled in %.0f seconds", job_name, wait_seconds)
        await asyncio.sleep(wait_seconds)
        try:
            await job_coro()
        except Exception as exc:  # noqa: BLE001
            logging.exception("Daily job %s failed: %s", job_name, exc)
            await asyncio.sleep(60)
        next_run = next_run + timedelta(days=1)


async def schedule_periodic_job(interval_seconds: int, job_coro, job_name: str) -> None:
    """Запускает задачу периодически с заданным интервалом."""
    while True:
        try:
            await job_coro()
        except Exception as exc:  # noqa: BLE001
            logging.exception("Periodic job %s failed: %s", job_name, exc)
        await asyncio.sleep(interval_seconds)


def _format_health_dt(value: datetime | None) -> str:
    if value is None:
        return "нет"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y %H:%M:%S MSK")


async def _send_client_bot_health_alert(text: str) -> None:
    targets = set(ADMIN_TG_IDS)
    if LOGS_CHAT_ID:
        targets.add(LOGS_CHAT_ID)
    for chat_id in targets:
        try:
            await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send client bot health alert to %s: %s", chat_id, exc)


async def check_client_bot_health() -> None:
    if pool is None:
        return

    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT service_key,
                   display_name,
                   status,
                   last_seen_at,
                   last_ok_at,
                   last_error,
                   alert_open
            FROM service_heartbeats
            WHERE service_key = $1
            """,
            CLIENT_BOT_HEALTH_SERVICE_KEY,
        )

        degraded_reason: str | None = None
        display_name = CLIENT_BOT_HEALTH_DISPLAY_NAME

        if row is None:
            degraded_reason = "heartbeat не найден в БД"
        else:
            display_name = (row["display_name"] or CLIENT_BOT_HEALTH_DISPLAY_NAME).strip()
            status = (row["status"] or "starting").strip()
            last_seen_at = row["last_seen_at"]
            last_ok_at = row["last_ok_at"]
            last_error = (row["last_error"] or "").strip()

            if last_seen_at and last_seen_at.tzinfo is None:
                last_seen_at = last_seen_at.replace(tzinfo=timezone.utc)
            if last_ok_at and last_ok_at.tzinfo is None:
                last_ok_at = last_ok_at.replace(tzinfo=timezone.utc)

            if status != "ok":
                degraded_reason = f"status={html.escape(status)}"
                if last_error:
                    degraded_reason += f"; ошибка: {html.escape(last_error[:500])}"
            elif last_seen_at is None:
                degraded_reason = "нет last_seen_at"
            else:
                seen_age_sec = (now_utc - last_seen_at).total_seconds()
                ok_age_sec = (now_utc - last_ok_at).total_seconds() if last_ok_at else None
                if seen_age_sec > CLIENT_BOT_HEALTH_MAX_AGE_SEC:
                    degraded_reason = (
                        f"heartbeat устарел на {int(seen_age_sec)} сек "
                        f"(порог {CLIENT_BOT_HEALTH_MAX_AGE_SEC} сек)"
                    )
                elif last_ok_at is None:
                    degraded_reason = "ещё не было успешного Telegram health-check"
                elif ok_age_sec is not None and ok_age_sec > CLIENT_BOT_HEALTH_MAX_AGE_SEC:
                    degraded_reason = (
                        f"успешный Telegram health-check устарел на {int(ok_age_sec)} сек "
                        f"(порог {CLIENT_BOT_HEALTH_MAX_AGE_SEC} сек)"
                    )

        alert_open = bool(row["alert_open"]) if row is not None else False

        if degraded_reason and not alert_open:
            last_seen_at = row["last_seen_at"] if row is not None else None
            last_ok_at = row["last_ok_at"] if row is not None else None
            last_error = (row["last_error"] or "").strip() if row is not None and row["last_error"] else ""
            lines = [
                f"🚨 <b>{html.escape(display_name)} недоступен</b>",
                f"Причина: {degraded_reason}",
                f"Сервис: <code>{html.escape(CLIENT_BOT_HEALTH_SERVICE_KEY)}</code>",
                f"Последний heartbeat: {_format_health_dt(last_seen_at)}",
                f"Последний успешный Telegram check: {_format_health_dt(last_ok_at)}",
            ]
            if last_error:
                lines.append(f"Последняя ошибка: <code>{html.escape(last_error[:500])}</code>")
            await _send_client_bot_health_alert("\n".join(lines))
            await conn.execute(
                """
                UPDATE service_heartbeats
                SET alert_open = TRUE,
                    last_alerted_at = NOW(),
                    updated_at = NOW()
                WHERE service_key = $1
                """,
                CLIENT_BOT_HEALTH_SERVICE_KEY,
            )
            logger.warning("Client bot health alert opened: %s", degraded_reason)
        elif not degraded_reason and alert_open:
            await _send_client_bot_health_alert(
                "\n".join(
                    [
                        f"✅ <b>{html.escape(display_name)} снова отвечает</b>",
                        f"Сервис: <code>{html.escape(CLIENT_BOT_HEALTH_SERVICE_KEY)}</code>",
                        f"Heartbeat: {_format_health_dt(row['last_seen_at'])}",
                        f"Telegram check: {_format_health_dt(row['last_ok_at'])}",
                    ]
                )
            )
            await conn.execute(
                """
                UPDATE service_heartbeats
                SET alert_open = FALSE,
                    last_recovered_at = NOW(),
                    updated_at = NOW()
                WHERE service_key = $1
                """,
                CLIENT_BOT_HEALTH_SERVICE_KEY,
            )
            logger.info("Client bot health recovered")


async def write_own_heartbeat() -> None:
    """Отметить «я жив» в той же таблице, которую уже читает
    check_client_bot_health для клиентского бота (ТЗ 2026-09-18, задача 6).

    Без отдельного «глубокого» самотеста: сам факт успешного UPSERT в базу
    и есть проверка «я жив» — если процесс завис или потерял связь с базой,
    строка просто не обновится, и сторож (raketa-notify) увидит это по
    возрасту last_seen_at. last_ok_at ставится тем же значением, что и
    last_seen_at: отдельного «глубокого» health-чека, как у клиентского бота
    (там это настоящая проверка Telegram), здесь нет и не требуется задачей.
    """
    if pool is None:
        return
    now_utc = datetime.now(timezone.utc)
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO service_heartbeats
                (service_key, display_name, status, last_seen_at, last_ok_at, updated_at)
            VALUES ($1, $2, 'ok', $3, $3, $3)
            ON CONFLICT (service_key) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                status = 'ok',
                last_seen_at = EXCLUDED.last_seen_at,
                last_ok_at = EXCLUDED.last_ok_at,
                updated_at = EXCLUDED.updated_at
            """,
            SERVICE_HEARTBEAT_SERVICE_KEY,
            SERVICE_HEARTBEAT_DISPLAY_NAME,
            now_utc,
        )


async def clear_dead_channels_weekly() -> None:
    if pool is None:
        return
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE client_channels
            SET status = 'empty',
                dead_set_at = NULL,
                updated_at = NOW()
            WHERE status = 'dead'
              AND dead_set_at IS NOT NULL
              AND dead_set_at < NOW() - INTERVAL '30 days'
            """
        )
        await conn.execute(
            """
            UPDATE client_channels
            SET status = 'empty',
                unavailable_set_at = NULL,
                updated_at = NOW()
            WHERE status = 'unavailable'
              AND unavailable_set_at IS NOT NULL
              AND unavailable_set_at < NOW() - INTERVAL '7 days'
            """
        )

def withdraw_nav_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def withdraw_confirm_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Подтвердить", callback_data="withdraw_confirm:yes")
    kb.button(text="Отмена", callback_data="withdraw_confirm:cancel")
    kb.adjust(2)
    return kb.as_markup()


def confirm_inline_kb(prefix: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Подтвердить", callback_data=f"{prefix}:yes")
    kb.button(text="Отмена", callback_data=f"{prefix}:cancel")
    kb.adjust(2)
    return kb.as_markup()


def expense_category_suggestion_kb(category: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=f"✅ Оставить: {category}", callback_data="expense_category:keep")
    kb.button(text="Выбрать другую", callback_data="expense_category:change")
    kb.button(text="Отмена", callback_data="expense_category:cancel")
    kb.adjust(1)
    return kb.as_markup()


def expense_category_pick_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for idx, category in enumerate(EXPENSE_CATEGORIES):
        kb.button(text=category, callback_data=f"expense_category:pick:{idx}")
    kb.button(text="Отмена", callback_data="expense_category:cancel")
    kb.adjust(1)
    return kb.as_markup()


def _is_withdraw_entry(row) -> bool:
    if row["kind"] != "expense":
        return False
    if row.get("method") != "Наличные":
        return False
    if row.get("order_id") is not None:
        return False
    if row.get("master_id") is None:
        return False
    comment = (row.get("comment") or "").strip().lower()
    return comment.startswith("[wdr]") or comment.startswith("изъят")


def _tx_type_label(row) -> str:
    if _is_withdraw_entry(row):
        return "Изъятие"
    if row["kind"] == "income":
        return "Приход"
    return "Расход"


@dp.message(F.text == "Отчёты")
async def reports_root(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(StateFilter(None), F.text == "Касса")
@dp.message(ReportsFSM.waiting_root, F.text == "Касса")
@dp.message(AdminMenuFSM.root, F.text == "Касса")
async def reports_shortcut_cash(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        return await msg.answer("Только для администраторов.")
    cur_state = await state.get_state()
    logging.info("reports_shortcut_cash: state=%s text=%s", cur_state, msg.text)
    await state.clear()
    await state.update_data(report_kind="Касса")
    await state.set_state(ReportsFSM.waiting_period_start)
    await msg.answer("Касса: введите дату начала периода (ДД.ММ или ДД.ММ.ГГГГ).", reply_markup=period_input_kb())


@dp.message(StateFilter(None), F.text == "Прибыль")
@dp.message(ReportsFSM.waiting_root, F.text == "Прибыль")
@dp.message(AdminMenuFSM.root, F.text == "Прибыль")
async def reports_shortcut_profit(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_profit_reports"):
        return await msg.answer("Только для администраторов.")
    cur_state = await state.get_state()
    logging.info("reports_shortcut_profit: state=%s text=%s", cur_state, msg.text)
    await state.clear()
    await state.update_data(report_kind="Прибыль")
    await state.set_state(ReportsFSM.waiting_period_start)
    await msg.answer("Прибыль: введите дату начала периода (ДД.ММ или ДД.ММ.ГГГГ).", reply_markup=period_input_kb())


@dp.message(StateFilter(None), F.text == "Типы оплат")
@dp.message(ReportsFSM.waiting_root, F.text == "Типы оплат")
@dp.message(AdminMenuFSM.root, F.text == "Типы оплат")
async def reports_shortcut_payment_types(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_payments_by_method"):
        return await msg.answer("Только для администраторов.")
    cur_state = await state.get_state()
    logging.info("reports_shortcut_payment_types: state=%s text=%s", cur_state, msg.text)
    await state.clear()
    await state.update_data(report_kind="Типы оплат")
    await state.set_state(ReportsFSM.waiting_period_start)
    await msg.answer("Типы оплат: введите дату начала периода (ДД.ММ или ДД.ММ.ГГГГ).", reply_markup=period_input_kb())


@dp.message(ReportsFSM.waiting_pick_period, F.text == "День")
async def reports_run_period_day(msg: Message, state: FSMContext):
    data = await state.get_data()
    text = await _build_report_text(data.get("report_kind"), data, "day", state)
    await msg.answer(text, parse_mode=ParseMode.HTML, reply_markup=reports_period_kb())


@dp.message(ReportsFSM.waiting_pick_period, F.text == "Месяц")
async def reports_run_period_month(msg: Message, state: FSMContext):
    data = await state.get_data()
    text = await _build_report_text(data.get("report_kind"), data, "month", state)
    await msg.answer(text, parse_mode=ParseMode.HTML, reply_markup=reports_period_kb())


@dp.message(ReportsFSM.waiting_pick_period, F.text == "Год")
async def reports_run_period_year(msg: Message, state: FSMContext):
    data = await state.get_data()
    text = await _build_report_text(data.get("report_kind"), data, "year", state)
    await msg.answer(text, parse_mode=ParseMode.HTML, reply_markup=reports_period_kb())


@dp.message(ReportsFSM.waiting_period_start, F.text.casefold().in_({"отмена", "выйти"}))
async def reports_period_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(ReportsFSM.waiting_period_start, F.text.casefold() == "назад")
async def reports_period_back(msg: Message, state: FSMContext):
    """Обработка кнопки 'Назад' при вводе даты начала периода."""
    data = await state.get_data()
    report_kind = data.get("report_kind")
    if report_kind in {
        "Мастер/Заказы/Оплаты",
        "master_orders",
        "Мастер/Зарплата",
        "master_salary",
    }:
        async with pool.acquire() as conn:
            prompt, kb = await build_report_masters_kb(conn)
        await state.set_state(ReportsFSM.waiting_pick_master)
        return await msg.answer(prompt, reply_markup=kb)
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(ReportsFSM.waiting_period_start)
async def reports_period_start_input(msg: Message, state: FSMContext):
    start_date = _parse_user_date(msg.text)
    if not start_date:
        return await msg.answer("Введите дату в формате ДД.ММ (текущий год) или ДД.ММ.ГГГГ (например: 18.12 или 23.07.2023).", reply_markup=period_input_kb())
    await state.update_data(report_period_start=start_date.isoformat())
    await state.set_state(ReportsFSM.waiting_period_end)
    await msg.answer("Введите дату окончания периода (включительно). Формат: ДД.ММ или ДД.ММ.ГГГГ", reply_markup=period_input_kb())


@dp.message(ReportsFSM.waiting_period_end, F.text.casefold().in_({"отмена", "выйти"}))
async def reports_period_end_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(ReportsFSM.waiting_period_end, F.text.casefold() == "назад")
async def reports_period_end_back(msg: Message, state: FSMContext):
    await state.set_state(ReportsFSM.waiting_period_start)
    await msg.answer("Введите дату начала периода (ДД.ММ или ДД.ММ.ГГГГ).", reply_markup=period_input_kb())


@dp.message(ReportsFSM.waiting_period_end)
async def reports_period_end_input(msg: Message, state: FSMContext):
    end_date = _parse_user_date(msg.text)
    if not end_date:
        return await msg.answer("Введите дату окончания в формате ДД.ММ (текущий год) или ДД.ММ.ГГГГ (например: 18.12 или 23.07.2023).", reply_markup=period_input_kb())
    data = await state.get_data()
    start_iso = data.get("report_period_start")
    if not start_iso:
        await state.set_state(ReportsFSM.waiting_period_start)
        return await msg.answer("Сначала введите дату начала.", reply_markup=period_input_kb())
    start_date = date.fromisoformat(start_iso)
    if end_date < start_date:
        return await msg.answer("Дата окончания не может быть раньше даты начала.", reply_markup=period_input_kb())
    start_utc, end_utc = _dates_to_utc_bounds(start_date, end_date)
    label = _format_period_label(start_date, end_date)
    kind = data.get("report_kind")
    text = await _build_interval_report_text(
        kind,
        data,
        start_date,
        end_date,
        start_utc,
        end_utc,
        label,
        state,
    )
    await msg.answer(text, parse_mode=ParseMode.HTML)
    await state.clear()
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


async def _record_income(
    conn: asyncpg.Connection,
    method: str,
    amount: Decimal,
    comment: str,
    *,
    created_by: int | None = None,
):
    norm = norm_pay_method_py(method)
    tx = await conn.fetchrow(
        """
        INSERT INTO cashbook_entries(kind, method, amount, comment, order_id, master_id, happened_at)
        VALUES ('income', $1, $2, $3, NULL, NULL, now())
        RETURNING id, happened_at
        """,
        norm, amount, comment or "Приход",
    )
    if norm == "Карта Женя":
        try:
            await _record_jenya_card_entry(
                conn,
                kind="income",
                amount=amount,
                comment=comment or "Приход",
                created_by=created_by,
                happened_at=tx["happened_at"],
                cash_entry_id=tx["id"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to mirror Jenya card income for cash tx #%s: %s", tx["id"], exc)
    # notify money-flow chat
    try:
        if MONEY_FLOW_CHAT_ID:
            balance = await get_cash_balance_excluding_withdrawals(conn)
            line1 = f"✅-{format_money(Decimal(amount))}₽ {(comment or '').strip() or 'Приход'}"
            line2 = f"Касса - {format_money(balance)}₽"
            await bot.send_message(MONEY_FLOW_CHAT_ID, line1 + "\n" + line2)
    except Exception as _e:
        logging.warning("money-flow income notify failed: %s", _e)
    return tx


async def _record_expense(
    conn: asyncpg.Connection,
    amount: Decimal,
    comment: str,
    method: str = "прочее",
    *,
    category: str | None = None,
):
    stored_category = normalize_expense_category(category)
    tx = await conn.fetchrow(
        """
        INSERT INTO cashbook_entries(kind, method, amount, comment, category, order_id, master_id, happened_at)
        VALUES ('expense', $1, $2, $3, $4, NULL, NULL, now())
        RETURNING id, happened_at
        """,
        method, amount, comment or "Расход", stored_category,
    )
    # notify money-flow chat
    try:
        if MONEY_FLOW_CHAT_ID:
            balance = await get_cash_balance_excluding_withdrawals(conn)
            line1 = f"❎-{format_money(Decimal(amount))}₽ {(comment or '').strip() or 'Расход'}"
            line2 = f"Касса - {format_money(balance)}₽"
            await bot.send_message(MONEY_FLOW_CHAT_ID, line1 + "\n" + line2)
    except Exception as _e:
        logging.warning("money-flow expense notify failed: %s", _e)
    return tx


async def _notify_order_income(
    conn: asyncpg.Connection,
    total_amount: Decimal,
    order_id: int,
    notify_label: str | None = None,
) -> None:
    display = f"Поступление по заказу #{order_id}"
    if notify_label:
        display = f"{notify_label} / Заказ №{order_id}"
    try:
        if MONEY_FLOW_CHAT_ID:
            balance = await get_cash_balance_excluding_withdrawals(conn)
            line1 = f"✅-{format_money(Decimal(total_amount))}₽ {display}"
            line2 = f"Касса - {format_money(balance)}₽"
            await bot.send_message(MONEY_FLOW_CHAT_ID, line1 + "\n" + line2)
    except Exception as _e:
        logging.warning("money-flow order income notify failed: %s", _e)


async def _record_order_income(
    conn: asyncpg.Connection,
    method: str,
    amount: Decimal,
    order_id: int,
    master_id: int,
    notify_label: str | None = None,
):
    norm = norm_pay_method_py(method)
    comment = f"Поступление по заказу #{order_id}"
    tx = await conn.fetchrow(
        """
        INSERT INTO cashbook_entries(kind, method, amount, comment, order_id, master_id, happened_at)
        VALUES ('income', $1, $2, $3, $4, $5, now())
        RETURNING id, happened_at
        """,
        norm,
        amount,
        comment,
        order_id,
        master_id,
    )
    if tx and tx.get("id"):
        try:
            if norm == "Карта Женя":
                await _record_jenya_card_entry(
                    conn,
                    kind="income",
                    amount=amount,
                    comment=(f"{notify_label} / Заказ №{order_id}" if notify_label else comment),
                    created_by=None,
                    happened_at=tx["happened_at"],
                    cash_entry_id=tx["id"],
                )
            else:
                await _remove_jenya_card_entry(conn, tx["id"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to sync Jenya card for order income #%s: %s", tx["id"], exc)
    return tx


def _build_order_report_lines(payload: Mapping[str, Any], resolved_address: str | None) -> list[str]:
    """Текст отчёта о заказе для ORDERS_CONFIRM_CHAT_ID.

    `payload` собран в commit_order в момент проведения; `resolved_address` —
    адрес сделки CRM (adminbot.amo_links/cleaning_links.deal_address),
    прочитанный заново непосредственно перед отправкой (задача 5 ТЗ «адреса
    до конца», 2026-09-16): подпись с адресом формируется в момент отправки,
    а не в момент проведения.
    """
    order_id = payload["order_id"]
    client_display_masked = payload.get("client_display_masked") or "Клиент"
    birthday_display = payload.get("birthday_display") or "—"
    payment_parts_text = _format_payment_parts(payload.get("payment_parts") or [])
    cash_payment = Decimal(str(payload.get("cash_payment", "0")))
    amount_total = Decimal(str(payload.get("amount_total", "0")))
    bonus_spent = int(payload.get("bonus_spent") or 0)
    bonus_earned = int(payload.get("bonus_earned") or 0)
    upsell = Decimal(str(payload.get("upsell", "0")))
    payment_method = payload.get("payment_method")
    master_names = payload.get("master_names") or "—"

    lines = [
        f"🧾 <b>Заказ №{order_id}</b>",
        f"👤 Клиент: {_bold_html(client_display_masked)}",
    ]
    if resolved_address:
        lines.append(f"📍 Адрес: {_escape_html(resolved_address)}")
    lines.append(f"🎂 ДР: {_escape_html(birthday_display)}")
    payment_summary = f"{format_money(cash_payment)}₽"
    if payment_parts_text:
        lines.append(
            f"💳 Оплата: {_bold_html(payment_summary)} ({_escape_html(payment_parts_text)})"
        )
    else:
        lines.append(
            f"💳 Оплата: {_bold_html(f'{payment_method} — {payment_summary}')}"
        )
    lines.append(f"💰 Итоговый чек: {_bold_html(f'{format_money(amount_total)}₽')}")
    lines.append(
        f"🎁 Бонусы: списано {_bold_html(bonus_spent)} / начислено {_bold_html(bonus_earned)}"
    )
    lines.append(f"🧺 Доп. продажа: {_bold_html(f'{format_money(upsell)}₽')}")
    lines.append(f"👨‍🔧 Мастер: {_bold_html(master_names)}")
    if payment_method == "р/с":
        lines.append("💼 Оплата по р/с (ожидаем поступление)")
    return lines


async def _enqueue_order_report(
    pool_: asyncpg.Pool,
    *,
    order_id: int,
    client_display_masked: str | None,
    client_phone: str | None,
    birthday_display: str | None,
    payment_parts: list[dict[str, str]],
    payment_method: str | None,
    cash_payment: Decimal,
    amount_total: Decimal,
    bonus_spent: int,
    bonus_earned: int,
    upsell: Decimal,
    master_names: str | None,
    is_wire_payment: bool,
    has_non_wire_income: bool,
    total_non_wire_amount: Decimal,
) -> None:
    """Кладёт заказ в очередь `pending_order_reports`. Отчёт в чат и
    сообщение в «Ракета деньги» уйдут из `run_pending_order_reports`, когда
    появится связка с CRM или сработает предохранитель (задача 5).
    `client_phone` в отчёт не идёт — он нужен только сигналу задачи 6
    («сделка создана без адреса»), чтобы было что проверить."""
    payload = {
        "order_id": order_id,
        "client_display_masked": client_display_masked,
        "client_phone": client_phone,
        "birthday_display": birthday_display,
        "payment_parts": payment_parts,
        "payment_method": payment_method,
        "cash_payment": str(cash_payment),
        "amount_total": str(amount_total),
        "bonus_spent": int(bonus_spent),
        "bonus_earned": int(bonus_earned),
        "upsell": str(upsell),
        "master_names": master_names,
        "is_wire_payment": bool(is_wire_payment),
        "has_non_wire_income": bool(has_non_wire_income),
        "total_non_wire_amount": str(total_non_wire_amount),
    }
    async with pool_.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO pending_order_reports (kind, order_id, payload)
            VALUES ('order', $1, $2::jsonb)
            ON CONFLICT (kind, order_id) DO NOTHING
            """,
            order_id,
            json.dumps(payload, ensure_ascii=False),
        )


async def _record_withdrawal(
    conn: asyncpg.Connection,
    master_id: int,
    amount: Decimal,
    comment: str = "Изъятие",
    master_label: str | None = None,
):
    # Изъятие — внутреннее перемещение: уменьшает наличные у мастера, но не влияет на прибыль.
    # Храним в общей таблице cashbook_entries, помечаем [WDR], чтобы исключить из P&L-отчётов.
    note_parts = ["[WDR]"]
    if master_label:
        note_parts.append(master_label.strip())
    if comment:
        note_parts.append(comment.strip())
    final_comment = " — ".join(filter(None, note_parts))

    tx = await conn.fetchrow(
        """
        INSERT INTO cashbook_entries(kind, method, amount, comment, order_id, master_id, happened_at)
        VALUES ('expense', 'Наличные', $1, $2, NULL, $3, now())
        RETURNING id, happened_at
        """,
        amount,
        final_comment,
        master_id,
    )
    return tx


async def _get_jenya_card_balance(conn: asyncpg.Connection) -> Decimal:
    row = await conn.fetchrow(
        """
        SELECT
          COALESCE(SUM(CASE WHEN kind IN ('income','opening_balance') THEN amount ELSE 0 END),0) AS income_sum,
          COALESCE(SUM(CASE WHEN kind='expense' THEN amount ELSE 0 END),0) AS expense_sum
        FROM jenya_card_entries
        WHERE COALESCE(is_deleted,false)=FALSE
        """
    )
    inc = Decimal(row["income_sum"] or 0)
    exp = Decimal(row["expense_sum"] or 0)
    return inc - exp


async def _record_jenya_card_entry(
    conn: asyncpg.Connection,
    *,
    kind: str,
    amount: Decimal,
    comment: str,
    created_by: int | None,
    happened_at: datetime | None = None,
    cash_entry_id: int | None = None,
) -> tuple[asyncpg.Record, Decimal]:
    happened = happened_at or datetime.now(timezone.utc)
    entry: asyncpg.Record | None = None
    if cash_entry_id is not None:
        entry = await conn.fetchrow(
            """
            UPDATE jenya_card_entries
            SET kind=$2,
                amount=$3,
                comment=$4,
                happened_at=$5,
                created_by=$6,
                is_deleted=FALSE
            WHERE cash_entry_id=$1
            RETURNING id, happened_at, kind, amount, comment, cash_entry_id
            """,
            cash_entry_id,
            kind,
            amount,
            comment,
            happened,
            created_by,
        )
    if not entry:
        entry = await conn.fetchrow(
            """
            INSERT INTO jenya_card_entries(cash_entry_id, kind, amount, comment, happened_at, created_by)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, happened_at, kind, amount, comment, cash_entry_id
            """,
            cash_entry_id,
            kind,
            amount,
            comment,
            happened,
            created_by,
        )
    balance = await _get_jenya_card_balance(conn)
    if JENYA_CARD_CHAT_ID:
        try:
            prefix = "➕" if kind in ("income", "opening_balance") else "➖"
            ref = entry["cash_entry_id"]
            ref_label = f" (касса №{ref})" if ref else ""
            line1 = f"{prefix}{format_money(amount)}₽ Карта Жени{ref_label}"
            if comment:
                line1 += f" — {comment}"
            lines = [
                line1,
                f"Остаток: {format_money(balance)}₽",
            ]
            await bot.send_message(JENYA_CARD_CHAT_ID, "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send Jenya card log: %s", exc)
    return entry, balance


async def _remove_jenya_card_entry(conn: asyncpg.Connection, cash_entry_id: int | None) -> None:
    if not cash_entry_id:
        return
    entry = await conn.fetchrow(
        """
        SELECT id, kind, amount, cash_entry_id
        FROM jenya_card_entries
        WHERE cash_entry_id=$1 AND COALESCE(is_deleted,false)=FALSE
        """,
        cash_entry_id,
    )
    if not entry:
        return
    await conn.execute(
        """
        UPDATE jenya_card_entries
        SET is_deleted=TRUE
        WHERE cash_entry_id=$1 AND COALESCE(is_deleted,false)=FALSE
        """,
        cash_entry_id,
    )
    balance = await _get_jenya_card_balance(conn)
    if JENYA_CARD_CHAT_ID:
        try:
            kind_label = "Приход" if entry["kind"] in ("income", "opening_balance") else "Расход"
            amount = format_money(Decimal(entry["amount"] or 0))
            lines = [
                "Транзакция удалена",
                f"#{entry['cash_entry_id']} — {kind_label} Карта Женя {amount}₽",
                f"Остаток - {format_money(balance)}₽",
            ]
            await bot.send_message(JENYA_CARD_CHAT_ID, "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to send Jenya card delete log: %s", exc)


# Payment method normalizer (Python side to mirror SQL norm_pay_method)
def norm_pay_method_py(p: str | None) -> str:
    """
    Map user input to canonical labels in PAYMENT_METHODS or GIFT_CERT_LABEL.
    """
    if not p:
        return "прочее"
    x = (p or "").strip().lower()
    while "  " in x:
        x = x.replace("  ", " ")
    # gift certificate
    if "подароч" in x:
        return GIFT_CERT_LABEL
    # cash
    if "нал" in x:
        return "Наличные"
    # cards
    if x.startswith("карта дима") or x.startswith("дима"):
        return "Карта Дима"
    if x.startswith("карта женя") or x.startswith("женя"):
        return "Карта Женя"
    # settlement account
    if "р/с" in x or "р\с" in x or "расчет" in x or "расчёт" in x or "счет" in x or "счёт" in x:
        return "р/с"
    return x

async def set_commands():
    # Синее меню по ролям — решение владельца 3 (ТЗ меню админа 2026-10-05).
    # Остальные команды админов — на кнопках или в /help (help_cmd).
    default_cmds = [
        BotCommand(command="start", description="Открыть меню"),
        BotCommand(command="help",  description="Помощь"),
    ]
    admin_cmds = [
        *default_cmds,
        BotCommand(command="order", description="Добавить заказ"),
        BotCommand(command="dividend", description="Выплата дивидендов"),
        BotCommand(command="investment", description="Внесение инвестиций"),
        BotCommand(command="jenya_card", description="Баланс Карты Жени"),
        BotCommand(command="add_master", description="Добавить мастера"),
        BotCommand(command="list_masters", description="Список мастеров"),
        BotCommand(command="masters_all", description="Полный список мастеров"),
        BotCommand(command="remove_master", description="Деактивировать мастера"),
        BotCommand(command="cleaning_cash_withdrawal", description="Клининг: изъятие из кассы"),
        BotCommand(command="cleaning_move_delete", description="Клининг: удалить перемещение"),
        BotCommand(command="cleaning_olya", description="Клининг: Деньги Ольга"),
    ]
    superadmin_cmds = [
        *admin_cmds,
        BotCommand(command="order_remove", description="Удалить заказ"),
        BotCommand(command="tx_remove", description="Удалить транзакцию"),
        BotCommand(command="bonus_backfill", description="Пересчитать бонусы"),
        BotCommand(command="cleaning_cancel_order", description="Клининг: отменить уборку"),
        BotCommand(command="cleaning_dividend_cancel", description="Клининг: отменить выплату"),
    ]
    await bot.set_my_commands(default_cmds, scope=BotCommandScopeDefault())
    if pool is None:
        return
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT tg_user_id, role
            FROM staff
            WHERE tg_user_id IS NOT NULL AND is_active = true
            """
        )
    for row in rows:
        role = row["role"]
        if role == "superadmin":
            cmds = superadmin_cmds
        elif role == "admin":
            cmds = admin_cmds
        else:
            # Клинер, мастер и прочие роли — как без роли.
            cmds = default_cmds
        try:
            await bot.set_my_commands(cmds, scope=BotCommandScopeChat(chat_id=row["tg_user_id"]))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to set command menu for tg_user_id=%s role=%s: %s",
                row["tg_user_id"],
                role,
                exc,
            )

# ===== Admin commands (must be defined after dp is created) =====
@dp.message(Command("list_masters"))
async def list_masters(msg: Message):
    if not await has_permission(msg.from_user.id, "add_master"):
        return await msg.answer("Только для администраторов.")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT s.id,
                   s.tg_user_id,
                   COALESCE(s.first_name, '') AS fn,
                   COALESCE(s.last_name, '')  AS ln,
                   COALESCE(s.phone, '')      AS phone
            FROM staff s
            WHERE s.role = 'master'
              AND s.is_active = true
            ORDER BY fn, ln, id
            """
        )
    if not rows:
        return await msg.answer("Активных мастеров нет.")
    lines = [
        f"#{r['id']} {r['fn']} {r['ln']} | tg={r['tg_user_id']} | {r['phone'] or 'без телефона'}"
        for r in rows
    ]
    await msg.answer("Активные мастера:\n" + "\n".join(lines))


@dp.message(Command("masters_all"))
async def masters_all(msg: Message):
    if not await has_permission(msg.from_user.id, "add_master"):
        return await msg.answer("Только для администраторов.")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, tg_user_id, is_active, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln, COALESCE(phone,'') AS phone "
            "FROM staff WHERE role='master' ORDER BY is_active DESC, fn, ln, id"
        )
    if not rows:
        return await msg.answer("В базе мастеров не найдено.")
    active = [r for r in rows if r["is_active"]]
    inactive = [r for r in rows if not r["is_active"]]

    def fmt(r):
        return f"#{r['id']} {r['fn']} {r['ln']} | tg={r['tg_user_id']} | {r['phone'] or 'без телефона'}"

    parts: list[str] = []
    if active:
        parts.append("Активные:")
        parts.extend(fmt(r) for r in active)
    if inactive:
        if active:
            parts.append("")
        parts.append("Неактивные:")
        parts.extend(fmt(r) for r in inactive)
    await msg.answer("\n".join(parts))

@dp.message(Command("add_master"))
async def add_master(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "add_master"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=1)
    await state.clear()
    if len(parts) >= 2:
        try:
            tg_id = int(parts[1].lstrip("@"))
        except Exception:
            await state.set_state(AddMasterFSM.waiting_tg_id)
            return await msg.answer("Введите tg id мастера (число):", reply_markup=admin_cancel_kb())
        await state.update_data(tg_id=tg_id)
        await state.set_state(AddMasterFSM.waiting_phone)
        return await msg.answer("Введите телефон мастера (формат: +7XXXXXXXXXX или 8/9...):", reply_markup=admin_cancel_kb())

    await state.set_state(AddMasterFSM.waiting_tg_id)
    await msg.answer("Введите tg id мастера (число):", reply_markup=admin_cancel_kb())


@dp.message(AddMasterFSM.waiting_tg_id)
async def add_master_tg(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip()
    if raw.lower() == "отмена":
        return await add_master_cancel(msg, state)

    candidate = raw.lstrip("@")
    if not candidate.isdigit():
        return await msg.answer("tg id должен быть числом. Введите ещё раз или нажмите «Отмена».", reply_markup=admin_cancel_kb())
    tg_id = int(candidate)
    if tg_id <= 0:
        return await msg.answer("tg id должен быть положительным числом.", reply_markup=admin_cancel_kb())

    await state.update_data(tg_id=tg_id)
    await state.set_state(AddMasterFSM.waiting_phone)
    await msg.answer("Введите телефон мастера (формат: +7XXXXXXXXXX или 8/9...):", reply_markup=admin_cancel_kb())


@dp.message(AddMasterFSM.waiting_phone)
async def add_master_phone(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.lower() == "отмена":
        return await add_master_cancel(msg, state)

    phone_norm = normalize_phone_for_db(txt)
    if not phone_norm or not phone_norm.startswith("+7"):
        return await msg.answer("Не распознал телефон. Пример: +7XXXXXXXXXX. Введите ещё раз.", reply_markup=admin_cancel_kb())

    await state.update_data(phone=phone_norm)
    await state.set_state(AddMasterFSM.waiting_name)
    await msg.answer("Введите имя мастера:", reply_markup=admin_cancel_kb())


@dp.message(AddMasterFSM.waiting_name)
async def add_master_name(msg: Message, state: FSMContext):
    name_raw = (msg.text or "").strip()
    if name_raw.lower() == "отмена":
        return await add_master_cancel(msg, state)
    if len(name_raw) < 2:
        return await msg.answer("Имя должно содержать минимум 2 символа. Введите ещё раз.", reply_markup=admin_cancel_kb())

    data = await state.get_data()
    tg_id = data.get("tg_id")
    phone = data.get("phone")
    if tg_id is None or phone is None:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Сессия сброшена. Начните заново.", reply_markup=admin_root_kb())

    parts = name_raw.split(maxsplit=1)
    first_name = parts[0]
    last_name = parts[1] if len(parts) > 1 else ""

    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO staff(tg_user_id, role, is_active, first_name, last_name, phone) "
            "VALUES ($1,'master',true,$2,$3,$4) "
            "ON CONFLICT (tg_user_id) DO UPDATE SET role='master', is_active=true, first_name=$2, last_name=$3, phone=$4",
            int(tg_id), first_name, last_name, phone,
        )

    lines = [
        "✅ Мастер добавлен",
        f"Имя: {name_raw}",
        f"Телефон: {phone}",
        f"tg id: {tg_id}",
        f"tg_user: tg://user?id={tg_id}",
    ]

    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("\n".join(lines), reply_markup=admin_root_kb())


async def add_master_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Добавление мастера отменено.", reply_markup=admin_root_kb())


@dp.message(Command("remove_master"))
async def remove_master(msg: Message):
    if not await has_permission(msg.from_user.id, "add_master"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2:
        return await msg.answer("Формат: /remove_master <tg_user_id>")
    try:
        target_id = int(parts[1].lstrip("@"))
    except Exception:
        return await msg.answer("Нужно указать числовой tg_user_id.")
    async with pool.acquire() as conn:
        await conn.execute("UPDATE staff SET is_active=false WHERE tg_user_id=$1 AND role='master'", target_id)
    await msg.answer(f"Пользователь {target_id} деактивирован как мастер.")


@dp.message(Command("admin_menu"))
async def admin_menu_start(msg: Message, state: FSMContext):
    # пускаем и супер-админа, и обычного админа (где есть право отчётов по заказам)
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(F.text == "Изъятие", admin_menu_idle)
async def admin_withdraw_entry(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "record_cashflows"):
        return await msg.answer("Только для администраторов.")
    async with pool.acquire() as conn:
        kb = await build_masters_kb(conn)
    if kb is None:
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer(
            "Нет активных мастеров с наличными для изъятия.",
            reply_markup=admin_root_kb(),
        )
    await state.set_state(WithdrawFSM.waiting_master)
    await state.update_data(
        withdraw_master_id=None,
        withdraw_master_name=None,
        withdraw_amount=None,
        withdraw_available=None,
        withdraw_comment="",
    )
    return await msg.answer(
        "Выберите мастера, у которого нужно изъять наличные:",
        reply_markup=kb,
    )


@dp.message(F.text == "Клиенты", admin_menu_idle)
async def admin_clients_root(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    await state.clear()
    await state.set_state(AdminClientsFSM.find_wait_phone)
    await msg.answer("Введите номер телефона клиента (8/ +7/ 9...):", reply_markup=client_find_phone_kb())


@dp.message(AdminMenuFSM.clients, F.text == "Найти клиента")
async def client_find_start(msg: Message, state: FSMContext):
    await state.set_state(AdminClientsFSM.find_wait_phone)
    await msg.answer("Введите номер телефона клиента (8/ +7/ 9...):")


@dp.message(AdminMenuFSM.clients, F.text == "Редактировать клиента")
async def client_edit_start(msg: Message, state: FSMContext):
    await state.set_state(AdminClientsFSM.edit_wait_phone)
    await msg.answer("Введите номер телефона клиента для редактирования:")


@dp.message(AdminMenuFSM.clients, F.text == "Назад")
async def admin_clients_back(msg: Message, state: FSMContext):
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(AdminMenuFSM.clients, F.text == "Отмена")
async def admin_clients_cancel(msg: Message, state: FSMContext):
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


async def get_master_wallet(conn, master_id: int) -> tuple[Decimal, Decimal]:
    """
    Возвращает (cash_on_hand, withdrawn_total) по тем же правилам, что и в отчёте «Мастер/Заказы/Оплаты».
    cash_on_hand = «Наличных у мастера»
    withdrawn_total = «Изъято у мастера»
    """
    cash_on_orders = await get_master_cash_on_orders(conn, master_id)
    withdrawn = await conn.fetchval(
        """
        SELECT COALESCE(SUM(amount),0)
        FROM cashbook_entries
        WHERE kind='expense' AND method='Наличные'
          AND master_id=$1 AND order_id IS NULL
          AND COALESCE(is_deleted,false)=FALSE
          AND (comment ILIKE '[WDR]%' OR comment ILIKE 'изъят%')
        """,
        master_id,
    )

    return Decimal(cash_on_orders or 0), Decimal(withdrawn or 0)


def parse_amount_ru(text: str) -> tuple[Decimal | None, dict]:
    raw = (text or "").strip()
    dbg: dict[str, object] = {"raw": raw}

    normalized = raw.replace("\u00A0", " ")  # NBSP → space
    normalized = normalized.replace(" ", "")
    dbg["no_spaces"] = normalized

    normalized = normalized.replace(",", ".")
    dbg["comma_to_dot"] = normalized

    if normalized.count(".") > 1:
        dbg["error"] = "too_many_decimal_points"
        return None, dbg

    if not any(ch.isdigit() for ch in normalized):
        dbg["error"] = "no_digits"
        return None, dbg

    try:
        value = Decimal(normalized)
    except Exception as exc:  # noqa: BLE001
        dbg["error"] = f"decimal_error:{exc}"
        return None, dbg

    value = value.quantize(Decimal("0.1"))
    dbg["value"] = str(value)

    if value <= 0:
        dbg["error"] = "non_positive"
        return None, dbg

    return value, dbg


@dp.message(WithdrawFSM.waiting_amount, F.text.lower() == "отмена")
async def withdraw_amount_cancel(msg: Message, state: FSMContext):
    logging.info(f"[withdraw] step=amount_cancel user={msg.from_user.id} text={msg.text}")
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Операция отменена.", reply_markup=admin_root_kb())


@dp.message(WithdrawFSM.waiting_amount, F.text.lower() == "назад")
async def withdraw_amount_back(msg: Message, state: FSMContext):
    logging.info(f"[withdraw] step=amount_back user={msg.from_user.id} text={msg.text}")
    async with pool.acquire() as conn:
        kb = await build_masters_kb(conn)
    if kb is None:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Нет активных мастеров для изъятия.", reply_markup=admin_root_kb())
    await state.update_data(
        withdraw_master_id=None,
        withdraw_master_name=None,
        withdraw_amount=None,
        withdraw_available=None,
        withdraw_comment="",
    )
    await state.set_state(WithdrawFSM.waiting_master)
    return await msg.answer("Выберите мастера, у которого нужно изъять наличные:", reply_markup=kb)


@dp.message(WithdrawFSM.waiting_amount, F.content_type == ContentType.TEXT)
async def withdraw_amount_got(msg: Message, state: FSMContext):
    logger.debug(
        f"[withdraw amount] state={await state.get_state()} user={msg.from_user.id} text={msg.text!r}"
    )
    amount, dbg = parse_amount_ru(msg.text or "")
    logger.debug(f"[withdraw amount] parse_dbg={dbg}")
    if amount is None:
        return await msg.answer(
            "Не понял сумму. Пример: 2 500 или 2500,5",
            reply_markup=withdraw_nav_kb(),
        )

    async with pool.acquire() as conn:
        data = await state.get_data()
        master_id = data.get("withdraw_master_id")
        if not master_id:
            kb = await build_masters_kb(conn)
            await state.set_state(WithdrawFSM.waiting_master)
            if kb is None:
                await state.clear()
                await state.set_state(AdminMenuFSM.root)
                return await msg.answer("Нет активных мастеров для изъятия.", reply_markup=admin_root_kb())
            return await msg.answer("Сначала выберите мастера для изъятия.", reply_markup=kb)
        master_id = int(master_id)
        master_row = await conn.fetchrow(
            "SELECT COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln FROM staff WHERE id=$1",
            master_id,
        )
        if not master_row:
            kb = await build_masters_kb(conn)
            await state.update_data(
                withdraw_master_id=None,
                withdraw_master_name=None,
            )
            await state.set_state(WithdrawFSM.waiting_master)
            if kb is None:
                await state.clear()
                await state.set_state(AdminMenuFSM.root)
                return await msg.answer("Мастер не найден. Попробуйте снова из меню.", reply_markup=admin_root_kb())
            return await msg.answer("Мастер не найден. Выберите другого мастера.", reply_markup=kb)
        cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_id)
        available = cash_on_orders - withdrawn_total
        if available < Decimal(0):
            available = Decimal(0)
    if amount > available:
        return await msg.answer(
            f"Можно изъять не больше {format_money(available)}₽. Введите сумму снова:",
            reply_markup=withdraw_nav_kb(),
        )

    await state.update_data(
        withdraw_amount=str(amount),
        withdraw_available=str(available),
        withdraw_comment="",
    )
    amount_str = format_money(amount)
    left_after = format_money(available - amount)

    await state.set_state(WithdrawFSM.waiting_confirm)
    return await msg.answer(
        "\n".join([
            f"Мастер: {(master_row['fn'] or '').strip()} {(master_row['ln'] or '').strip()}".strip() or f'ID {master_id}',
            f"Сумма изъятия: {amount_str}₽",
            f"Осталось на руках: {left_after}₽",
        ]),
        reply_markup=withdraw_confirm_kb(),
    )


@dp.message(WithdrawFSM.waiting_master, F.text.lower() == "отмена")
async def withdraw_master_cancel(msg: Message, state: FSMContext):
    logging.info(f"[withdraw] step=master_cancel user={msg.from_user.id} text={msg.text}")
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Операция отменена.", reply_markup=admin_root_kb())


@dp.message(WithdrawFSM.waiting_master)
async def withdraw_master_pick(msg: Message, state: FSMContext):
    logging.info(f"[withdraw] step=master_pick user={msg.from_user.id} text={msg.text}")
    txt = (msg.text or "").strip()

    master_id: int | None = None
    match = re.search(r"#(\d+)", txt)
    if match:
        master_id = int(match.group(1))
    else:
        match = re.search(r"id:(\d+)", txt, re.IGNORECASE)
        if match:
            master_id = int(match.group(1))
        elif txt.isdigit():
            master_id = int(txt)

    async with pool.acquire() as conn:
        master_row = None
        if master_id is not None:
            master_row = await conn.fetchrow(
                """
                SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln, is_active
                FROM staff
                WHERE id=$1
                """,
                master_id,
            )
        else:
            match = re.search(r"tg[:\s]*(\d+)", txt, re.IGNORECASE)
            if match:
                tg_id = int(match.group(1))
                master_row = await conn.fetchrow(
                    """
                    SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln, is_active
                    FROM staff
                    WHERE tg_user_id=$1 AND role='master'
                    """,
                    tg_id,
                )

        if not master_row or not master_row["is_active"]:
            kb = await build_masters_kb(conn)
            if kb is None:
                await state.clear()
                await state.set_state(AdminMenuFSM.root)
                return await msg.answer("Нет активных мастеров для изъятия.", reply_markup=admin_root_kb())
            return await msg.answer("Мастер недоступен или не выбран. Выберите другого мастера.", reply_markup=kb)

        cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_row["id"])

    available = cash_on_orders - withdrawn_total
    if available <= 0:
        return await msg.answer("У этого мастера нет наличных для изъятия. Выберите другого мастера.")

    display_name = f"{(master_row['fn'] or '').strip()} {(master_row['ln'] or '').strip()}".strip() or f"Мастер {master_row['id']}"

    await state.update_data(
        withdraw_master_id=master_row["id"],
        withdraw_master_name=display_name,
        withdraw_available=str(available),
        withdraw_amount=None,
        withdraw_comment="",
    )
    await state.set_state(WithdrawFSM.waiting_amount)
    available_str = format_money(available)
    return await msg.answer(
        f"{display_name}: на руках {available_str}₽.\nВведите сумму изъятия:",
        reply_markup=withdraw_nav_kb(),
    )


@dp.callback_query(WithdrawFSM.waiting_confirm)
async def withdraw_confirm_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()

    if data == "withdraw_confirm:cancel":
        await query.answer()
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Операция отменена.", reply_markup=admin_root_kb())
        return

    if data == "withdraw_confirm:yes":
        await query.answer()

        s = await state.get_data()
        try:
            master_id = int(s.get("withdraw_master_id"))
            amount = Decimal(str(s.get("withdraw_amount") or "0"))
        except Exception:
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer("Сессия изъятия потеряна. Попробуйте снова.", reply_markup=admin_root_kb())
            return

        comment = (s.get("withdraw_comment") or "").strip() or "Без комментария"
        master_name = s.get("withdraw_master_name") or "—"

        async with pool.acquire() as conn:
            cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_id)
            current_available = cash_on_orders - withdrawn_total
            if current_available < Decimal(0):
                current_available = Decimal(0)

            if amount > current_available:
                await state.set_state(WithdrawFSM.waiting_amount)
                await query.message.answer(
                    f"Сейчас у мастера доступно только {format_money(current_available)}₽. Введите сумму снова:",
                    reply_markup=withdraw_nav_kb(),
                )
                return

            master_label = f"{master_name} (id:{master_id})"
            tx = await _record_withdrawal(conn, master_id, amount, comment, master_label)

            cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_id)

        available_after = cash_on_orders - withdrawn_total
        if available_after < Decimal(0):
            available_after = Decimal(0)

        tx_id = tx["id"]
        dt_str = tx["happened_at"].strftime("%d.%m.%Y %H:%M")
        amount_str = format_money(amount)
        avail_str = format_money(available_after)

        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer(
            "\n".join([
                f"Изъятие №{tx_id}",
                dt_str,
                f"Мастер: {master_name}",
                f"Изъято: {amount_str}₽",
                f"Осталось на руках: {avail_str}₽",
            ]),
            reply_markup=admin_root_kb(),
        )
        # notify orders-confirm chat (З/П = «Заказы подтверждения»)
        try:
            if ORDERS_CONFIRM_CHAT_ID:
                lines = [
                    "Изъятие наличных:",
                    f"{master_name}",
                    f"Сумма {amount_str}₽",
                    f"Осталось на руках {avail_str}₽",
                ]
                await bot.send_message(ORDERS_CONFIRM_CHAT_ID, "\n".join(lines))
        except Exception as _e:
            logging.warning("withdrawal notify failed: %s", _e)
        return

    else:
        await query.answer("Неизвестное действие", show_alert=True)
        return


@dp.message(
    StateFilter(
        AdminClientsFSM.find_wait_phone,
        AdminClientsFSM.view_client,
        AdminClientsFSM.edit_wait_phone,
        AdminClientsFSM.edit_pick_field,
        AdminClientsFSM.edit_wait_value,
    ),
    F.text == "Назад",
)
async def admin_clients_states_back(msg: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state == AdminClientsFSM.edit_wait_value.state:
        await state.set_state(AdminClientsFSM.edit_pick_field)
        await msg.answer("Что изменить?", reply_markup=client_edit_fields_kb())
        return

    if current_state == AdminClientsFSM.edit_pick_field.state:
        data = await state.get_data()
        client_id = data.get("client_id")
        if client_id:
            async with pool.acquire() as conn:
                rec = await conn.fetchrow(
                    "SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1",
                    client_id,
                )
            if rec:
                await state.set_state(AdminClientsFSM.view_client)
                await msg.answer(_fmt_client_row(rec), reply_markup=client_view_kb())
                return
        await state.set_state(AdminClientsFSM.find_wait_phone)
        await msg.answer("Введите номер телефона клиента (8/ +7/ 9...):", reply_markup=client_find_phone_kb())
        return

    if current_state == AdminClientsFSM.view_client.state:
        await state.update_data(client_id=None, edit_field=None)
        await state.set_state(AdminClientsFSM.find_wait_phone)
        await msg.answer("Введите номер телефона клиента (8/ +7/ 9...):", reply_markup=client_find_phone_kb())
        return

    if current_state == AdminClientsFSM.edit_wait_phone.state:
        await state.set_state(AdminClientsFSM.find_wait_phone)
        await msg.answer("Введите номер телефона клиента (8/ +7/ 9...):", reply_markup=client_find_phone_kb())
        return

    # find_wait_phone or fallback — выходим в меню администратора
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("\u2060", reply_markup=admin_root_kb())


@dp.message(
    StateFilter(
        AdminClientsFSM.find_wait_phone,
        AdminClientsFSM.view_client,
        AdminClientsFSM.edit_wait_phone,
        AdminClientsFSM.edit_pick_field,
        AdminClientsFSM.edit_wait_value,
    ),
    F.text == "Отмена",
)
async def admin_clients_states_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("\u2060", reply_markup=admin_root_kb())


@dp.message(AdminClientsFSM.find_wait_phone)
async def client_find_got_phone(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, msg.text)
    if not rec:
        return await msg.answer("Клиент не найден. Попробуйте ещё раз.", reply_markup=client_find_phone_kb())
    await state.update_data(client_id=rec["id"], edit_field=None)
    await state.set_state(AdminClientsFSM.view_client)
    await msg.answer(f"Клиент найден:\n{_fmt_client_row(rec)}", reply_markup=client_view_kb())


@dp.message(AdminClientsFSM.view_client, F.text.casefold() == "редактировать")
async def client_view_edit(msg: Message, state: FSMContext):
    data = await state.get_data()
    client_id = data.get("client_id")
    if not client_id:
        await state.set_state(AdminClientsFSM.find_wait_phone)
        return await msg.answer(
            "Сессия сброшена. Введите номер телефона клиента (8/ +7/ 9...):",
            reply_markup=client_find_phone_kb(),
        )
    await state.update_data(edit_field=None)
    await state.set_state(AdminClientsFSM.edit_pick_field)
    await msg.answer("Что изменить?", reply_markup=client_edit_fields_kb())


@dp.message(AdminClientsFSM.edit_wait_phone)
async def client_edit_got_phone(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, msg.text)
    if not rec:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Клиент не найден.", reply_markup=admin_root_kb())
    await state.update_data(client_id=rec["id"])
    await state.set_state(AdminClientsFSM.edit_pick_field)
    await msg.answer("Что изменить?", reply_markup=client_edit_fields_kb())


@dp.message(AdminClientsFSM.edit_pick_field, F.text.in_({"Имя", "Телефон", "ДР", "Бонусы установить", "Бонусы добавить/убавить"}))
async def client_edit_pick_field(msg: Message, state: FSMContext):
    await state.update_data(edit_field=msg.text)
    prompt = {
        "Имя": "Введите новое имя:",
        "Телефон": "Введите новый телефон (+7 / 8 / 9...):",
        "ДР": "Введите дату (DD.MM.YYYY или YYYY-MM-DD):",
        "Бонусы установить": "Введите новое количество бонусов (целое число):",
        "Бонусы добавить/убавить": "Введите дельту бонусов (целое число, можно со знаком -/+):",
    }[msg.text]
    await state.set_state(AdminClientsFSM.edit_wait_value)
    await msg.answer(prompt)


@dp.message(AdminClientsFSM.edit_wait_value)
async def client_edit_apply(msg: Message, state: FSMContext):
    data = await state.get_data()
    client_id = data.get("client_id")
    field = data.get("edit_field")
    if not client_id or not field:
        await state.clear()
        return await msg.answer("Сессия сброшена, попробуйте заново.", reply_markup=admin_root_kb())

    async with pool.acquire() as conn:
        if field == "Имя":
            await conn.execute(
                "UPDATE clients SET full_name=$1, last_updated=NOW() WHERE id=$2",
                (msg.text or "").strip(),
                client_id,
            )
        elif field == "Телефон":
            new_phone = normalize_phone_for_db(msg.text)
            if not new_phone or not new_phone.startswith("+7"):
                return await msg.answer("Неверный телефон. Пример: +7XXXXXXXXXX. Введите ещё раз.")
            await conn.execute(
                "UPDATE clients SET phone=$1, last_updated=NOW() WHERE id=$2",
                new_phone,
                client_id,
            )
        elif field == "ДР":
            b = parse_birthday_str(msg.text)
            if not b:
                return await msg.answer("Неверная дата. Форматы: DD.MM.YYYY / YYYY-MM-DD. Введите ещё раз.")
            await conn.execute(
                "UPDATE clients SET birthday=$1, last_updated=NOW() WHERE id=$2",
                b,
                client_id,
            )
        elif field == "Бонусы установить":
            try:
                val = int((msg.text or "0").strip())
            except Exception:
                return await msg.answer("Нужно целое число. Введите ещё раз.")
            if not await _manual_bonus_or_refuse(
                msg, conn, client_id, new_balance=val, source="client_edit_set"
            ):
                return
        elif field == "Бонусы добавить/убавить":
            try:
                delta = int((msg.text or "0").strip())
            except Exception:
                return await msg.answer("Нужно целое число (можно со знаком). Введите ещё раз.")
            if not await _manual_bonus_or_refuse(
                msg, conn, client_id, add=delta, source="client_edit_add"
            ):
                return
        updated_rec = await conn.fetchrow(
            "SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1",
            client_id,
        )
    if not updated_rec:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Клиент не найден.", reply_markup=admin_root_kb())

    await state.update_data(client_id=client_id, edit_field=None)
    await state.set_state(AdminClientsFSM.edit_pick_field)
    await msg.answer(f"Клиент обновлён:\n{_fmt_client_row(updated_rec)}")
    await msg.answer("Что изменить?", reply_markup=client_edit_fields_kb())


@dp.message(Command("admin_panel"))
async def admin_panel_alias(msg: Message, state: FSMContext):
    await admin_menu_start(msg, state)


@dp.message(Command("help"))
async def help_cmd(msg: Message):
    global pool
    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            "SELECT role, is_active FROM staff WHERE tg_user_id=$1 LIMIT 1",
            msg.from_user.id,
        )
    role = rec["role"] if rec else None

    # /help по ролям — решение владельца 4 и «Состав /help админов» (ТЗ меню админа
    # 2026-10-05): админу — команды, которых нет ни на кнопках, ни в его синем меню.
    if role in ("admin", "superadmin"):
        dry_cleaning_lines = [
            "/whoami — кто я, мои права",
            "/orders [day|month|year|ГГГГ-ММ|ГГГГ-ММ-ДД] [master:<tg_id>|master_id:<id>] — "
            "заказы за период, по умолчанию за сегодня",
            "/tx_last [N] — последние N транзакций, по умолчанию 30",
            "/cash_balance — текущий остаток кассы",
            "/daily_cash — сводка по кассе за сегодня",
            "/daily_profit — сводка по прибыли за сегодня и за всё время",
            "/daily_orders — сводка по заказам мастеров за сегодня",
        ]
        cleaning_lines = [
            "/cleaning_cash [day|month|year] — касса клининга за период, по умолчанию за день",
            "/cleaning_orders [day|month] — уборки за период, по умолчанию за день",
        ]
        if role == "superadmin":
            dry_cleaning_lines.append("/tx_delete <id> — удалить транзакцию по номеру")
        else:
            # Решение владельца 05.10 (1б): у суперадмина обе отмены в синем меню,
            # Дима видит их здесь.
            cleaning_lines += [
                "/cleaning_cancel_order N — отменить уборку по номеру",
                "/cleaning_dividend_cancel [N] — отменить выплату прибыли; без номера — последние выплаты",
            ]
        text = (
            "Химчистка:\n"
            + "\n".join(dry_cleaning_lines)
            + "\n\nКлининг:\n"
            + "\n".join(cleaning_lines)
        )
    else:
        text = "Если возникли проблемы, напишите @pastushenko12"

    await msg.answer(text)


@dp.message(Command("order"))
async def order_open_master_flow(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(
        "Мастер: оформление заказа.\nНажми «🧾 Я ВЫПОЛНИЛ ЗАКАЗ» и следуй шагам.",
        reply_markup=master_main_kb()
    )


@dp.message(Command("whoami"))
async def whoami(msg: Message):
    global pool
    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            "SELECT role, is_active, first_name, last_name FROM staff WHERE tg_user_id=$1 LIMIT 1",
            msg.from_user.id,
        )
        role = rec["role"] if rec else None
        is_active = bool(rec["is_active"]) if rec else False
        first = rec["first_name"] if rec else None
        last = rec["last_name"] if rec else None
        perms = []
        if role:
            rows = await conn.fetch(
                """
                SELECT p.name
                FROM role_permissions rp
                JOIN permissions p ON p.id = rp.permission_id
                WHERE rp.role = $1
                ORDER BY p.name
                """,
                role,
            )
            perms = [r["name"] for r in rows]
    await msg.answer(
        "\n".join([
            f"Ваш id: {msg.from_user.id}",
            f"Роль: {role or '—'}",
            f"Активен: {'✅' if is_active else '⛔️'}",
            f"Имя: {((first or '').strip() + (' ' + (last or '').strip() if (last or '').strip() else '')).strip() or '—'}",
            f"ADMIN_TG_IDS={sorted(ADMIN_TG_IDS)}",
            ("Права: " + (", ".join(perms) if perms else "—"))
        ])
    )

# ===== Client admin edit commands =====
@dp.message(Command("client_info"))
async def client_info(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2:
        return await msg.answer("Формат: /client_info <телефон>")
    phone_q = parts[1].strip()
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, phone_q)
    if not rec:
        return await msg.answer("Клиент не найден по этому номеру.")
    return await msg.answer(_fmt_client_row(rec))

@dp.message(Command("client_set_name"))
async def client_set_name(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=2)
    if len(parts) < 3:
        return await msg.answer("Формат: /client_set_name <телефон> <новое_имя>")
    phone_q = parts[1].strip()
    new_name = parts[2].strip()
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, phone_q)
        if not rec:
            return await msg.answer("Клиент не найден по этому номеру.")
        await conn.execute("UPDATE clients SET full_name=$1, last_updated=NOW() WHERE id=$2", new_name, rec["id"])
        rec2 = await conn.fetchrow("SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1", rec["id"])
    return await msg.answer("Имя обновлено:\n" + _fmt_client_row(rec2))

@dp.message(Command("client_set_birthday"))
async def client_set_birthday(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    try:
        parts = msg.text.split(maxsplit=2)
        if len(parts) < 3:
            return await msg.answer("Формат: /client_set_birthday <телефон> <ДР: DD.MM.YYYY или YYYY-MM-DD>")
        phone_q = parts[1].strip()
        bday_raw = parts[2].strip()

        # 1) нормализация даты → Python date
        bday_date = parse_birthday_str(bday_raw)
        if not bday_date:
            return await msg.answer("Не распознал дату. Форматы: DD.MM.YYYY (допускаются 1-2 цифры) или YYYY-MM-DD.")

        # 2) поиск клиента и обновление
        async with pool.acquire() as conn:
            rec = await _find_client_by_phone(conn, phone_q)
            if not rec:
                norm = normalize_phone_for_db(phone_q)
                digits = re.sub(r"[^0-9]", "", norm or phone_q)
                return await msg.answer(f"Клиент не найден по номеру.\nИскали: {phone_q}\nНормализовано: {norm}\nЦифры: {digits}")

            await conn.execute(
                "UPDATE clients SET birthday=$1, last_updated=NOW() WHERE id=$2",
                bday_date, rec["id"]
            )
            rec2 = await conn.fetchrow(
                "SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1",
                rec["id"]
            )

        return await msg.answer("ДР обновлён:\n" + _fmt_client_row(rec2))

    except Exception as e:
        logging.exception("client_set_birthday failed")
        return await msg.answer(f"Ошибка при обновлении ДР: {e}")

MANUAL_BONUS_REFUSAL = "Журнал бонусов клиента повреждён, правка не сделана — напишите разработчику."


async def _manual_bonus_or_refuse(msg: Message, conn, client_id: int, *, source: str, **change) -> bool:
    """Ручная правка бонусов (`new_balance=` или `add=`). Журнал клиента не читается —
    понятный отказ админу вместо молчания (Р-13 п. 1); False — правка не сделана."""
    try:
        await apply_manual_bonus(
            conn,
            client_id,
            actor_id=msg.from_user.id,
            source=source,
            now=datetime.now(timezone.utc),
            **change,
        )
    except LedgerLoadError as exc:
        logger.warning("Ручная правка бонусов не сделана: %s", exc)
        await msg.answer(MANUAL_BONUS_REFUSAL)
        return False
    return True


@dp.message(Command("client_set_bonus"))
async def client_set_bonus(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=2)
    if len(parts) < 3:
        return await msg.answer("Формат: /client_set_bonus <телефон> <сумма_баллов>")
    phone_q = parts[1].strip()
    try:
        amount = int(parts[2].strip())
    except Exception:
        return await msg.answer("Сумма должна быть целым числом.")
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, phone_q)
        if not rec:
            return await msg.answer("Клиент не найден по этому номеру.")
        if not await _manual_bonus_or_refuse(
            msg, conn, rec["id"], new_balance=amount, source="client_set_bonus"
        ):
            return
        rec2 = await conn.fetchrow("SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1", rec["id"])
    return await msg.answer("Бонусы установлены:\n" + _fmt_client_row(rec2))

@dp.message(Command("client_add_bonus"))
async def client_add_bonus(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=2)
    if len(parts) < 3:
        return await msg.answer("Формат: /client_add_bonus <телефон> <дельта>")
    phone_q = parts[1].strip()
    try:
        delta = int(parts[2].strip())
    except Exception:
        return await msg.answer("Дельта должна быть целым числом (можно со знаком -/+).")
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, phone_q)
        if not rec:
            return await msg.answer("Клиент не найден по этому номеру.")
        if not await _manual_bonus_or_refuse(
            msg, conn, rec["id"], add=delta, source="client_add_bonus"
        ):
            return
        rec2 = await conn.fetchrow("SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1", rec["id"])
    return await msg.answer("Бонусы обновлены:\n" + _fmt_client_row(rec2))

@dp.message(Command("client_set_phone"))
async def client_set_phone(msg: Message):
    if not await has_permission(msg.from_user.id, "edit_client"):
        return await msg.answer("Только для администраторов.")
    parts = msg.text.split(maxsplit=2)
    if len(parts) < 3:
        return await msg.answer("Формат: /client_set_phone <старый_телефон> <новый_телефон>")
    phone_q = parts[1].strip()
    new_phone_raw = parts[2].strip()
    new_phone_norm = normalize_phone_for_db(new_phone_raw)
    if not new_phone_norm or not new_phone_norm.startswith("+7") or len(re.sub(r"[^0-9]", "", new_phone_norm)) != 11:
        return await msg.answer("Не распознал новый телефон. Пример: +7XXXXXXXXXX")
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, phone_q)
        if not rec:
            return await msg.answer("Клиент не найден по этому номеру.")
        try:
            await conn.execute("UPDATE clients SET phone=$1, last_updated=NOW() WHERE id=$2", new_phone_norm, rec["id"])
        except asyncpg.exceptions.UniqueViolationError:
            # конфликт по уникальному phone/phone_digits
            other = await conn.fetchrow(
                "SELECT id, full_name FROM clients WHERE phone_digits = regexp_replace($1,'[^0-9]','','g') AND id <> $2",
                new_phone_norm, rec["id"]
            )
            if other:
                return await msg.answer(f"Номер уже используется клиентом id={other['id']} ({other['full_name'] or '—'}).")
            return await msg.answer("Номер уже используется другим клиентом.")
        rec2 = await conn.fetchrow("SELECT id, full_name, phone, birthday, bonus_balance, status FROM clients WHERE id=$1", rec["id"])
    return await msg.answer("Телефон обновлён:\n" + _fmt_client_row(rec2))

# ===== /payroll admin command =====
@dp.message(Command("payroll"))
async def payroll_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_salary_reports"):
        return await msg.answer("Только для администраторов.")
    # формат: /payroll 2025-09
    parts = msg.text.split(maxsplit=1)
    period = (parts[1] if len(parts) > 1 else "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", period):
        return await msg.answer("Формат: /payroll YYYY-MM")
    year, month = map(int, period.split("-"))
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT s.tg_user_id,
                   SUM(pi.base_pay) AS base_pay,
                   SUM(pi.fuel_pay) AS fuel_pay,
                   SUM(pi.upsell_pay) AS upsell_pay,
                   SUM(pi.total_pay) AS total_pay,
                   COUNT(*) as orders
            FROM payroll_items pi
            JOIN staff s ON s.id = pi.master_id
            WHERE date_trunc('month', (SELECT o.created_at FROM orders o WHERE o.id = pi.order_id)) = $1::date
            GROUP BY s.tg_user_id
            ORDER BY total_pay DESC
            """,
            f"{year:04d}-{month:02d}-01"
        )
    if not rows:
        return await msg.answer("Нет данных за указанный период.")
    lines = [
        f"tg={r['tg_user_id']} | заказы: {r['orders']} | оплата: {r['total_pay']} (база {r['base_pay']} + бенз {r['fuel_pay']} + доп {r['upsell_pay']})"
        for r in rows
    ]
    await msg.answer(f"ЗП за {period}:\n" + "\n".join(lines))

async def build_master_orders_report_text(master_id: int, start_utc: datetime, end_utc: datetime, label: str) -> str:
    async with pool.acquire() as conn:
        master = await conn.fetchrow(
            "SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln FROM staff WHERE id=$1",
            master_id,
        )
        if not master:
            return "Мастер не найден."
        totals = await conn.fetchrow(
            """
            SELECT COUNT(*) AS orders_cnt,
                   COALESCE(SUM(o.amount_total),0)::numeric(12,2) AS total_sum,
                   COALESCE(SUM(o.amount_cash),0)::numeric(12,2) AS cash_sum,
                   COALESCE(SUM(o.amount_upsell),0)::numeric(12,2) AS upsell_sum,
                   COALESCE(SUM(o.bonus_spent),0)::numeric(12,2) AS bonus_spent
            FROM orders o
            WHERE o.master_id=$1
              AND o.created_at >= $2
              AND o.created_at < $3
            """,
            master_id,
            start_utc,
            end_utc,
        )
        pay_rows = await conn.fetch(
            """
            SELECT COALESCE(op.method,'прочее') AS method,
                   COALESCE(SUM(op.amount),0)::numeric(12,2) AS total
            FROM order_payments op
            JOIN orders o ON o.id = op.order_id
            WHERE o.master_id=$1
              AND o.created_at >= $2
              AND o.created_at < $3
            GROUP BY method
            ORDER BY total DESC
            """,
            master_id,
            start_utc,
            end_utc,
        )
        recent_orders = await conn.fetch(
            """
            SELECT o.id,
                   o.created_at AT TIME ZONE 'Europe/Moscow' AS created_local,
                   COALESCE(c.full_name,'—') AS client_name,
                   COALESCE(o.payment_method,'—') AS payment_method,
                   o.amount_total::numeric(12,2) AS amount_total,
                   o.amount_cash::numeric(12,2) AS amount_cash
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.master_id=$1
              AND o.created_at >= $2
              AND o.created_at < $3
            ORDER BY o.created_at DESC
            LIMIT 10
            """,
            master_id,
            start_utc,
            end_utc,
        )
        cash_on_orders, withdrawn_total = await get_master_wallet(conn, master_id)

    orders_cnt = int(totals["orders_cnt"] or 0) if totals else 0
    total_sum = Decimal(totals["total_sum"] or 0) if totals else Decimal(0)
    cash_sum = Decimal(totals["cash_sum"] or 0) if totals else Decimal(0)
    upsell_sum = Decimal(totals["upsell_sum"] or 0) if totals else Decimal(0)
    bonus_spent = Decimal(totals["bonus_spent"] or 0) if totals else Decimal(0)
    master_name = f"{master['fn']} {master['ln']}".strip() or f"Мастер #{master_id}"
    on_hand = cash_on_orders - withdrawn_total
    if on_hand < Decimal(0):
        on_hand = Decimal(0)

    lines = [
        f"👷 <b>{master_name}</b> — {label}",
        f"Заказов: {orders_cnt}",
        f"Сумма чеков: {format_money(total_sum)}₽",
        f"Наличными: {format_money(cash_sum)}₽",
        f"Доп. продажи: {format_money(upsell_sum)}₽",
        f"Списано бонусов: {format_money(bonus_spent)}₽",
        "",
        "Наличные у мастера (всего):",
        f"• На руках: {format_money(on_hand)}₽",
        f"• Изъято: {format_money(withdrawn_total)}₽",
    ]
    if pay_rows:
        lines.append("")
        lines.append("Оплаты по методам:")
        for row in pay_rows:
            method = row["method"] or "прочее"
            amount = Decimal(row["total"] or 0)
            lines.append(f"• {method}: {format_money(amount)}₽")
    if recent_orders:
        lines.append("")
        lines.append("Последние заказы:")
        for row in recent_orders:
            dt = row["created_local"].strftime("%d.%m %H:%M")
            amount_total = format_money(Decimal(row["amount_total"] or 0))
            amount_cash = format_money(Decimal(row["amount_cash"] or 0))
            client = row["client_name"]
            method = row["payment_method"]
            lines.append(f"#{row['id']} • {dt} • {client} • {amount_total}₽ (нал: {amount_cash}₽, {method})")
    return "\n".join(lines)

# ---- helper for /cash (aggregates; year -> monthly details)
async def build_cash_report_text_for_period(start_utc: datetime, end_utc: datetime, label: str) -> str:
    async with pool.acquire() as conn:
        totals = await conn.fetchrow(
            f"""
            SELECT
              COALESCE(SUM(CASE WHEN c.kind='income' THEN c.amount ELSE 0 END),0)::numeric(12,2) AS income,
              COALESCE(SUM(CASE WHEN c.kind='expense' AND NOT ({_non_profit_expense_filter("c")}) THEN c.amount ELSE 0 END),0)::numeric(12,2) AS expense
            FROM cashbook_entries c
            WHERE c.happened_at >= $1
              AND c.happened_at < $2
              AND {_cashbook_active_filter("c")}
            """,
            start_utc,
            end_utc,
        )
        pay_rows = await conn.fetch(
            f"""
            SELECT COALESCE(c.method,'прочее') AS method,
                   COALESCE(SUM(c.amount),0)::numeric(12,2) AS total
            FROM cashbook_entries c
            WHERE c.happened_at >= $1
              AND c.happened_at < $2
              AND c.kind = 'income'
              AND {_cashbook_active_filter("c")}
            GROUP BY method
            ORDER BY total DESC
            """,
            start_utc,
            end_utc,
        )
        pending_wire_entries = await conn.fetch(
            """
            SELECT id,
                   amount,
                   method,
                   comment,
                   happened_at
            FROM cashbook_entries
            WHERE kind = 'income'
              AND method = 'р/с'
              AND order_id IS NULL
              AND awaiting_order
              AND NOT COALESCE(is_deleted,false)
            ORDER BY happened_at
            """
        )
        pending_orders = await conn.fetch(
            """
            SELECT o.id,
                   o.client_id,
                   o.amount_total,
                   o.created_at,
                   o.awaiting_wire_payment,
                   COALESCE(c.full_name,'') AS client_name,
                   COALESCE(c.phone,'') AS phone,
                   COALESCE(c.address,'') AS address
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.awaiting_wire_payment
            ORDER BY o.created_at
            """
        )
        balance = await get_cash_balance_excluding_withdrawals(conn)

    income = Decimal(totals["income"] or 0)
    expense = Decimal(totals["expense"] or 0)
    delta = income - expense
    lines = [
        f"📊 <b>Касса — {label}</b>",
        "",
        f"➕ Приход: {_bold_html(f'{format_money(income)}₽')}",
        f"➖ Расход: {_bold_html(f'{format_money(expense)}₽')}",
        f"= Дельта: {_bold_html(f'{format_money(delta)}₽')}",
        f"💰 Остаток: {_bold_html(f'{format_money(balance)}₽')}",
    ]
    if pay_rows:
        method_totals = {row["method"] or "прочее": Decimal(row["total"] or 0) for row in pay_rows}
        lines.append("")
        lines.append("💳 Типы оплат:")
        lines.append(_format_payment_summary(method_totals, multiline=True, html_mode=True))
    lines.append("")
    lines.append("Оплаты ожидающие заказа:")
    if pending_wire_entries:
        for row in pending_wire_entries:
            when_local = row["happened_at"].astimezone(MOSCOW_TZ)
            amount = format_money(Decimal(row["amount"] or 0))
            method = row["method"] or "прочее"
            comment = (row["comment"] or "").strip()
            comment_part = f" — {comment}" if comment else ""
            lines.append(f"#{row['id']}: {amount}₽ — {method} — {when_local:%d.%m %H:%M}{comment_part}")
    else:
        lines.append("—")
    lines.append("")
    lines.append("Заказы ожидающие оплаты:")
    if pending_orders:
        for row in pending_orders:
            lines.append(_format_wire_order_line(row))
    else:
        lines.append("—")
    return "\n".join(lines)


async def build_profit_report_text_for_period(start_utc: datetime, end_utc: datetime, label: str) -> str:
    async with pool.acquire() as conn:
        totals = await conn.fetchrow(
            f"""
            SELECT
              COALESCE(SUM(CASE WHEN c.kind='income' THEN c.amount ELSE 0 END),0)::numeric(12,2) AS income,
              COALESCE(SUM(CASE WHEN c.kind='expense' AND NOT ({_non_profit_expense_filter("c")}) THEN c.amount ELSE 0 END),0)::numeric(12,2) AS expense
            FROM cashbook_entries c
            WHERE c.happened_at >= $1
              AND c.happened_at < $2
              AND {_cashbook_active_filter("c")}
            """,
            start_utc,
            end_utc,
        )
    income = Decimal(totals["income"] or 0)
    expense = Decimal(totals["expense"] or 0)
    profit = income - expense
    lines = [
        f"📈 <b>Прибыль — {label}</b>",
        "",
        f"Выручка: {_bold_html(f'{format_money(income)}₽')}",
        f"Расходы: {_bold_html(f'{format_money(expense)}₽')}",
        f"Прибыль: {_bold_html(f'{_format_money_signed(profit)}₽')}",
    ]
    return "\n".join(lines)


async def build_payment_methods_report_text(start_utc: datetime, end_utc: datetime, label: str) -> str:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT COALESCE(op.method,'прочее') AS method,
                   COALESCE(SUM(op.amount),0)::numeric(12,2) AS total
            FROM order_payments op
            JOIN orders o ON o.id = op.order_id
            WHERE o.created_at >= $1
              AND o.created_at < $2
            GROUP BY method
            ORDER BY total DESC
            """,
            start_utc,
            end_utc,
        )
    if not rows:
        return f"Типы оплат за {label}: данных нет."
    total_income = sum(Decimal(r["total"] or 0) for r in rows)
    lines = [f"💳 Типы оплат — {label}", ""]
    for row in rows:
        method = row["method"] or "прочее"
        amount = Decimal(row["total"] or 0)
        share = Decimal("0")
        if total_income:
            share = (amount / total_income * 100).quantize(Decimal("0.1"))
        lines.append(f"• {method}: {format_money(amount)}₽ ({share}%)")
    lines.append("")
    lines.append(f"Итого: {format_money(total_income)}₽")
    return "\n".join(lines)


def _today_period_bounds() -> tuple[datetime, datetime, str]:
    today_local = datetime.now(MOSCOW_TZ).date()
    start_local = datetime.combine(today_local, time.min, tzinfo=MOSCOW_TZ)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)
    label = today_local.strftime("%d.%m.%Y")
    return start_utc, end_utc, label


async def build_daily_cash_summary_text() -> str:
    start_utc, end_utc, label = _today_period_bounds()
    return await build_cash_report_text_for_period(start_utc, end_utc, label)


async def build_profit_summary_text() -> str:
    start_utc, end_utc, label = _today_period_bounds()
    return await build_profit_report_text_for_period(start_utc, end_utc, label)


async def build_daily_orders_admin_summary_text() -> str:
    if pool is None:
        return "Нет подключения к базе."
    start_utc, end_utc, label = _today_period_bounds()
    async with pool.acquire() as conn:
        totals = await conn.fetchrow(
            """
            SELECT COUNT(*) AS orders_cnt,
                   COALESCE(SUM(o.amount_total),0)::numeric(12,2) AS total_sum,
                   COALESCE(SUM(op.amount),0)::numeric(12,2) AS money_cash
            FROM orders o
            LEFT JOIN order_payments op ON op.order_id = o.id
            WHERE o.created_at >= $1 AND o.created_at < $2
            """,
            start_utc,
            end_utc,
        )
        rows = await conn.fetch(
            """
            SELECT o.id,
                   o.created_at AT TIME ZONE 'UTC' AS created_utc,
                   COALESCE(c.full_name,'—') AS client_name,
                   COALESCE(o.payment_method,'—') AS payment_method,
                   o.amount_cash::numeric(12,2) AS cash,
                   o.amount_total::numeric(12,2) AS total
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.created_at >= $1 AND o.created_at < $2
            ORDER BY o.created_at DESC
            LIMIT 10
            """,
            start_utc,
            end_utc,
        )
    count = totals["orders_cnt"] or 0
    total_sum = Decimal(totals["total_sum"] or 0)
    money_cash = Decimal(totals["money_cash"] or 0)
    lines = [
        f"📋 Заказы за {label}",
        f"Всего заказов: {count}",
        f"Сумма чеков: {format_money(total_sum)}₽",
        f"Оплачено деньгами: {format_money(money_cash)}₽",
    ]
    if rows:
        lines.append("")
        lines.append("Последние заказы:")
        for row in rows:
            dt = row["created_utc"].astimezone(MOSCOW_TZ).strftime("%H:%M")
            client = row["client_name"]
            payment = f"{row['payment_method']} — {format_money(Decimal(row['cash'] or 0))}₽"
            lines.append(
                f"#{row['id']} {dt} | {client} | {payment} | {format_money(Decimal(row['total'] or 0))}₽"
            )
    else:
        lines.append("")
        lines.append("За сегодня заказов не было.")
    return "\n".join(lines)

# ===== /cash admin command =====
@dp.message(Command("cash"))
async def cash_report(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        return await msg.answer("Только для администраторов.")
    args = (msg.text or "").split()[1:]
    if not args:
        await state.clear()
        await state.update_data(report_kind="Касса")
        await state.set_state(ReportsFSM.waiting_period_start)
        return await msg.answer("Касса: введите дату начала периода (ДД.ММ.ГГГГ).", reply_markup=period_input_kb())
    parsed = _parse_range_tokens(args)
    if not parsed:
        return await msg.answer("Формат: /cash ДД.ММ.ГГГГ [ДД.ММ.ГГГГ]")
    start_date, end_date = parsed
    start_utc, end_utc = _dates_to_utc_bounds(start_date, end_date)
    label = _format_period_label(start_date, end_date)
    text_block = await build_cash_report_text_for_period(start_utc, end_utc, label)
    await msg.answer(text_block, parse_mode=ParseMode.HTML)

@dp.message(Command("cash_balance"))
async def cash_balance_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        return await msg.answer("Только для администраторов.")
    async with pool.acquire() as conn:
        balance = await get_cash_balance_excluding_withdrawals(conn)
    await msg.answer(f"Текущий остаток кассы: {format_money(balance)}₽", parse_mode=ParseMode.HTML)

@dp.message(Command("profit"))
async def profit_report(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_profit_reports"):
        return await msg.answer("Только для администраторов.")
    args = (msg.text or "").split()[1:]
    if not args:
        await state.clear()
        await state.update_data(report_kind="Прибыль")
        await state.set_state(ReportsFSM.waiting_period_start)
        return await msg.answer("Прибыль: введите дату начала периода.", reply_markup=period_input_kb())
    parsed = _parse_range_tokens(args)
    if not parsed:
        return await msg.answer("Формат: /profit ДД.ММ.ГГГГ [ДД.ММ.ГГГГ]")
    start_date, end_date = parsed
    start_utc, end_utc = _dates_to_utc_bounds(start_date, end_date)
    label = _format_period_label(start_date, end_date)
    text_block = await build_profit_report_text_for_period(start_utc, end_utc, label)
    await msg.answer(text_block, parse_mode=ParseMode.HTML)

@dp.message(Command("payments"))
async def payments_report(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_payments_by_method"):
        return await msg.answer("Только для администраторов.")
    args = (msg.text or "").split()[1:]
    if not args:
        await state.clear()
        await state.update_data(report_kind="Типы оплат")
        await state.set_state(ReportsFSM.waiting_period_start)
        return await msg.answer("Типы оплат: введите дату начала периода.", reply_markup=period_input_kb())
    parsed = _parse_range_tokens(args)
    if not parsed:
        return await msg.answer("Формат: /payments ДД.ММ.ГГГГ [ДД.ММ.ГГГГ]")
    start_date, end_date = parsed
    start_utc, end_utc = _dates_to_utc_bounds(start_date, end_date)
    label = _format_period_label(start_date, end_date)
    text_block = await build_payment_methods_report_text(start_utc, end_utc, label)
    await msg.answer(text_block)

@dp.message(Command("daily_cash"))
async def daily_cash_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        return await msg.answer("Только для администраторов.")
    text = await build_daily_cash_summary_text()
    await msg.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("daily_profit"))
async def daily_profit_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_profit_reports"):
        return await msg.answer("Только для администраторов.")
    text = await build_profit_summary_text()
    await msg.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("daily_orders"))
async def daily_orders_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    text = await build_daily_orders_admin_summary_text()
    await msg.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("orders"))
async def orders_report(msg: Message):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")

    # Форматы:
    # /orders                         -> сегодня
    # /orders day|month|year          -> текущий период
    # /orders YYYY-MM                 -> конкретный месяц
    # /orders YYYY-MM-DD              -> конкретный день
    # Дополнительно: master:<tg_id>   -> фильтр по мастеру (tg_user_id)
    #                master_id:<id>   -> фильтр по staff.id
    # /orders 2025-10 master:123456

    txt = (msg.text or "")
    parts = txt.split()
    # parts[0] = '/orders'
    args = parts[1:] if len(parts) > 1 else []

    # разбор периода
    period_arg = args[0].lower() if args else "day"
    mday = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", period_arg)
    mmon = re.fullmatch(r"(\d{4})-(\d{2})", period_arg)

    def trunc(unit: str) -> str:
        return f"date_trunc('{unit}', NOW())"

    if period_arg in ("day","month","year"):
        period_label = {"day":"сегодня", "month":"текущий месяц", "year":"текущий год"}[period_arg]
        unit = period_arg
        start_sql = trunc(unit)
        end_sql   = f"{trunc(unit)} + interval '1 {unit}'"
        rest_args = args[1:]
    elif mday:
        y,m,d = map(int, mday.groups())
        period_label = f"{y:04d}-{m:02d}-{d:02d}"
        start_sql = f"TIMESTAMP WITH TIME ZONE '{y:04d}-{m:02d}-{d:02d} 00:00:00+00'"
        end_sql   = f"{start_sql} + interval '1 day'"
        rest_args = args[1:]
    elif mmon:
        y,m = map(int, mmon.groups())
        period_label = f"{y:04d}-{m:02d}"
        start_sql = f"TIMESTAMP WITH TIME ZONE '{y:04d}-{m:02d}-01 00:00:00+00'"
        end_sql   = f"{start_sql} + interval '1 month'"
        rest_args = args[1:]
    else:
        # периода нет в начале — считаем, что period=day, а все args — дальше
        period_label = "сегодня"
        start_sql = trunc("day")
        end_sql   = f"{trunc('day')} + interval '1 day'"
        rest_args = args

    # фильтры по мастеру
    master_tg = None
    master_id = None
    for a in rest_args:
        a = a.strip()
        if a.startswith("master:"):
            try:
                master_tg = int(a.split(":",1)[1])
            except Exception:
                pass
        elif a.startswith("master_id:"):
            try:
                master_id = int(a.split(":",1)[1])
            except Exception:
                pass

    where_master = "TRUE"
    params = []
    if master_id is not None:
        where_master = "o.master_id = $1"
        params.append(master_id)
    elif master_tg is not None:
        where_master = "o.master_id = (SELECT id FROM staff WHERE tg_user_id = $1)"
        params.append(master_tg)

    # ограничение на список последних заказов
    limit = 20

    async with pool.acquire() as conn:
        # итоги по периоду
        totals = await conn.fetchrow(
            f"""
            WITH pay AS (
                SELECT o.master_id,
                       COALESCE(SUM(op.amount),0)::numeric(12,2) AS money_cash
                FROM order_payments op
                JOIN orders o ON o.id = op.order_id
                WHERE o.created_at >= {start_sql}
                  AND o.created_at <  {end_sql}
                  AND {where_master}
                GROUP BY o.master_id
            )
            SELECT
              COUNT(*) AS orders_cnt,
              COALESCE(SUM(pay.money_cash),0)::numeric(12,2) AS money_cash,
              COALESCE(SUM(CASE WHEN o.payment_method='Подарочный сертификат' THEN o.amount_total ELSE 0 END), 0)::numeric(12,2) AS gift_total
            FROM orders o
            LEFT JOIN pay ON pay.master_id = o.master_id
            WHERE o.created_at >= {start_sql}
              AND o.created_at <  {end_sql}
              AND {where_master};
            """,
            *params
        )

        # последние N заказов
        rows = await conn.fetch(
            f"""
            SELECT
              o.id,
              o.created_at AT TIME ZONE 'UTC' AS created_utc,
              COALESCE(c.full_name,'—') AS client_name,
              s.tg_user_id               AS master_tg,
              o.payment_method,
              o.amount_cash::numeric(12,2)  AS cash,
              o.amount_total::numeric(12,2) AS total
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            LEFT JOIN staff   s ON s.id = o.master_id
            WHERE o.created_at >= {start_sql}
              AND o.created_at <  {end_sql}
              AND {where_master}
            ORDER BY o.created_at DESC
            LIMIT {limit};
            """,
            *params
        )
        parts_map = await _fetch_order_payment_parts(conn, [row["id"] for row in rows])

    cnt   = totals["orders_cnt"] or 0
    money = totals["money_cash"] or 0
    gift  = totals["gift_total"] or 0

    header = [f"Заказы за {period_label}:"]
    if master_id is not None:
        header.append(f"(фильтр: master_id={master_id})")
    elif master_tg is not None:
        header.append(f"(фильтр: master={master_tg})")
    header.append(f"Всего: {cnt} | Деньги: {money}₽")
    if gift and gift > 0:
        header.append(f"(сертификатами: {gift}₽)")

    lines = [" ".join(header)]
    if rows:
        lines.append("\nПоследние заказы:")
        for r in rows:
            dt = r["created_utc"].strftime("%Y-%m-%d %H:%M")
            breakdown = _format_payment_parts(parts_map.get(r["id"]), with_currency=True)
            if breakdown:
                payment_display = breakdown
            else:
                payment_display = f"{r['payment_method']} — {format_money(Decimal(r['cash']))}₽"
            lines.append(
                f"#{r['id']} | {dt} | {r['client_name']} | m:{r['master_tg']} | {payment_display} | {format_money(Decimal(r['total']))}₽"
            )
    else:
        lines.append("Данных нет.")

    await msg.answer("\n".join(lines))


@dp.message(Command("reports"))
async def reports_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await msg.answer("Выберите отчёт:", reply_markup=reports_root_kb())
    await state.set_state(ReportsFSM.waiting_root)

@dp.message(ReportsFSM.waiting_root, F.text.casefold() == "мастер/заказы/оплаты")
async def rep_master_orders_entry(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        prompt, kb = await build_report_masters_kb(conn)
    await state.clear()
    await state.set_state(ReportsFSM.waiting_pick_master)
    await state.update_data(
        report_kind="Мастер/Заказы/Оплаты",
        report_master_id=None,
        report_master_tg=None,
        report_master_name=None,
    )
    await msg.answer(prompt, reply_markup=kb)


@dp.message(ReportsFSM.waiting_root, F.text.casefold() == "мастер/зарплата")
async def rep_master_salary_entry(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        prompt, kb = await build_report_masters_kb(conn)
    await state.clear()
    await state.set_state(ReportsFSM.waiting_pick_master)
    await state.update_data(
        report_kind="Мастер/Зарплата",
        report_master_id=None,
        report_master_tg=None,
        report_master_name=None,
    )
    await msg.answer(prompt, reply_markup=kb)


@dp.message(ReportsFSM.waiting_root, F.text.in_({"Касса", "Прибыль"}))
async def reports_pick_period(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    kind = msg.text
    await state.update_data(report_kind=kind)
    await state.set_state(ReportsFSM.waiting_pick_period)
    await msg.answer(f"{kind}: выбери период.", reply_markup=reports_period_kb())


# Stub: "Типы оплат" → пока только выбор периода
@dp.message(ReportsFSM.waiting_root, F.text == "Типы оплат")
async def reports_payment_methods(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_payments_by_method"):
        return await msg.answer("Только для администраторов.")
    await state.update_data(report_kind="Типы оплат")
    await state.set_state(ReportsFSM.waiting_pick_period)
    await msg.answer("Типы оплат: выбери период.", reply_markup=reports_period_kb())


@dp.message(ReportsFSM.waiting_pick_period, F.text == "Назад")
async def rep_period_back(msg: Message, state: FSMContext):
    data = await state.get_data()
    report_kind = data.get("report_kind")
    if report_kind in {
        "Мастер/Заказы/Оплаты",
        "master_orders",
        "Мастер/Зарплата",
        "master_salary",
    }:
        async with pool.acquire() as conn:
            prompt, kb = await build_report_masters_kb(conn)
        await state.set_state(ReportsFSM.waiting_pick_master)
        return await msg.answer(prompt, reply_markup=kb)

    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(ReportsFSM.waiting_pick_period, F.text == "Выйти")
async def reports_exit_to_admin(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(ReportsFSM.waiting_pick_master, F.text.in_({"Назад", "Отмена"}))
async def reports_pick_master_cancel_or_back(msg: Message, state: FSMContext):
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())
    return


@dp.message(ReportsFSM.waiting_pick_master, F.text.casefold() == "назад")
async def rep_master_back(msg: Message, state: FSMContext):
    await state.set_state(ReportsFSM.waiting_root)
    return await msg.answer("Выберите отчёт:", reply_markup=reports_root_kb())


@dp.message(ReportsFSM.waiting_root, F.text == "Назад")
async def reports_root_back(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(ReportsFSM.waiting_root, F.text == "Отмена")
@dp.message(ReportsFSM.waiting_pick_period, F.text == "Отмена")
async def reports_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Отменено. Возврат в меню администратора.", reply_markup=admin_root_kb())


@dp.message(F.text == "Рассчитать ЗП", admin_menu_idle)
async def admin_salary_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    prompt, kb = await build_salary_master_kb()
    await state.set_state(AdminPayrollFSM.waiting_master)
    await msg.answer(prompt, reply_markup=kb)


@dp.message(AdminPayrollFSM.waiting_master)
async def admin_salary_pick_master(msg: Message, state: FSMContext):
    text = (msg.text or "").strip()
    low = text.lower()
    if low == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Меню администратора:", reply_markup=admin_root_kb())
    if low == "назад":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Меню администратора:", reply_markup=admin_root_kb())

    match = re.search(r"(\d+)$", text)
    if not match:
        prompt, kb = await build_salary_master_kb()
        return await msg.answer("Укажите мастера из списка или нажмите «Отмена».", reply_markup=kb)

    master_id = int(match.group(1))
    async with pool.acquire() as conn:
        master = await conn.fetchrow(
            "SELECT id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln "
            "FROM staff WHERE id=$1 AND role='master' AND is_active",
            master_id,
        )
    if not master:
        prompt, kb = await build_salary_master_kb()
        return await msg.answer("Мастер не найден или неактивен. Выберите другого.", reply_markup=kb)

    name = f"{master['fn']} {master['ln']}".strip() or f"Мастер #{master_id}"
    await state.update_data(salary_master_id=master_id, salary_master_name=name)
    await state.set_state(AdminPayrollFSM.waiting_start)
    await msg.answer(
        f"Мастер: {name}\nВведите дату начала периода (ДД.ММ.ГГГГ):",
        reply_markup=back_cancel_kb,
    )


@dp.message(AdminPayrollFSM.waiting_start)
async def admin_salary_pick_start(msg: Message, state: FSMContext):
    text = (msg.text or "").strip()
    low = text.lower()
    if low == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Меню администратора:", reply_markup=admin_root_kb())
    if low == "назад":
        prompt, kb = await build_salary_master_kb()
        await state.set_state(AdminPayrollFSM.waiting_master)
        return await msg.answer(prompt, reply_markup=kb)

    start_date = parse_birthday_str(text)
    if not start_date:
        return await msg.answer("Дата должна быть в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.", reply_markup=back_cancel_kb)

    await state.update_data(salary_start_date=start_date.isoformat())
    await state.set_state(AdminPayrollFSM.waiting_end)
    await msg.answer("Введите дату окончания периода (ДД.ММ.ГГГГ, включительно):", reply_markup=back_cancel_kb)


@dp.message(AdminPayrollFSM.waiting_end)
async def admin_salary_pick_end(msg: Message, state: FSMContext):
    text = (msg.text or "").strip()
    low = text.lower()
    if low == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Меню администратора:", reply_markup=admin_root_kb())
    if low == "назад":
        await state.set_state(AdminPayrollFSM.waiting_start)
        return await msg.answer("Введите дату начала периода (ДД.ММ.ГГГГ):", reply_markup=back_cancel_kb)

    data = await state.get_data()
    master_id = data.get("salary_master_id")
    if not master_id:
        prompt, kb = await build_salary_master_kb()
        await state.set_state(AdminPayrollFSM.waiting_master)
        return await msg.answer("Сначала выберите мастера.", reply_markup=kb)

    start_iso = data.get("salary_start_date")
    if not start_iso:
        await state.set_state(AdminPayrollFSM.waiting_start)
        return await msg.answer("Сначала введите дату начала периода.", reply_markup=back_cancel_kb)

    start_date = date.fromisoformat(start_iso)
    end_date = parse_birthday_str(text)
    if not end_date:
        return await msg.answer("Дата должна быть в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.", reply_markup=back_cancel_kb)
    if end_date < start_date:
        return await msg.answer("Дата окончания не может быть раньше начала. Укажите корректную дату.", reply_markup=back_cancel_kb)

    summary = await build_salary_summary_text(int(master_id), start_date, end_date)
    await msg.answer(summary)

    await state.update_data(salary_start_date=None)
    await state.set_state(AdminPayrollFSM.waiting_start)
    await msg.answer(
        "Введите дату начала следующего периода или нажмите «Назад», чтобы выбрать другого мастера.",
        reply_markup=back_cancel_kb,
    )


@dp.message(AdminMenuFSM.root, F.text == "Отчёты")
async def adm_root_reports(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(ReportsFSM.waiting_root)
    await msg.answer("Отчёты: выбери раздел.", reply_markup=reports_root_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "касса")
async def adm_root_cash(msg: Message, state: FSMContext):
    await msg.answer("Период для кассы: /cash day | /cash month | /cash year", reply_markup=admin_root_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "прибыль")
async def adm_root_profit(msg: Message, state: FSMContext):
    await msg.answer("Период для прибыли: /profit day | /profit month | /profit year", reply_markup=admin_root_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "tx последние")
async def adm_root_tx_last(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_cash_reports"):
        return await msg.answer("Только для администраторов.")
    await msg.answer("Выберите, сколько показать:", reply_markup=tx_last_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "назад")
@dp.message(StateFilter(AdminMenuFSM.operations, AdminMenuFSM.cleaning), F.text == "Назад")
async def admin_root_back(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "выйти")
async def admin_root_exit(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Меню администратора:", reply_markup=admin_root_kb())


@dp.message(AdminMenuFSM.root, F.text.casefold() == "кто я")
async def adm_root_whoami(msg: Message, state: FSMContext):
    return await whoami(msg)


@dp.message(AdminMenuFSM.operations, F.text == "Приход")
async def income_wizard_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(IncomeFSM.waiting_method)
    await msg.answer("Выберите способ оплаты:", reply_markup=admin_payment_method_kb())


@dp.message(IncomeFSM.waiting_method, F.text.casefold() == "отмена")
@dp.message(IncomeFSM.waiting_amount, F.text.casefold() == "отмена")
@dp.message(IncomeFSM.waiting_comment, F.text.casefold() == "отмена")
async def income_cancel_any(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Операция отменена.", reply_markup=admin_root_kb())


@dp.message(IncomeFSM.waiting_amount, F.text.casefold() == "назад")
async def income_back_to_method(msg: Message, state: FSMContext):
    await state.set_state(IncomeFSM.waiting_method)
    await msg.answer("Выберите способ оплаты:", reply_markup=admin_payment_method_kb())


@dp.message(IncomeFSM.waiting_comment, F.text.casefold() == "назад")
async def income_back_to_amount(msg: Message, state: FSMContext):
    await state.set_state(IncomeFSM.waiting_amount)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите сумму прихода (например 2500 или 2 500,5):", reply_markup=kb)


@dp.message(IncomeFSM.waiting_method)
async def income_wizard_pick_method(msg: Message, state: FSMContext):
    method = norm_pay_method_py(msg.text)
    if method not in PAYMENT_METHODS + [GIFT_CERT_LABEL]:
        kb = admin_payment_method_kb()
        return await msg.answer("Используйте кнопки для выбора способа оплаты.", reply_markup=kb)
    await state.update_data(method=method)
    await state.set_state(IncomeFSM.waiting_amount)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите сумму прихода:", reply_markup=kb)


@dp.message(IncomeFSM.waiting_amount)
async def income_wizard_amount(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        amount = Decimal(txt)
    except Exception:
        return await msg.answer("Сумма должна быть числом. Повторите ввод или «Отмена».")
    if amount <= 0:
        return await msg.answer("Сумма должна быть > 0. Повторите ввод или «Отмена».")
    await state.update_data(amount=str(amount))
    await state.set_state(IncomeFSM.waiting_comment)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Без комментария")],
            [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Комментарий? (введите текст или нажмите «Без комментария»)", reply_markup=kb)


async def _fetch_pending_wire_entries(limit: int = 30) -> list[asyncpg.Record]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id,
                   amount,
                   happened_at,
                   comment,
                   awaiting_order
            FROM cashbook_entries
            WHERE kind = 'income'
              AND method = 'р/с'
              AND order_id IS NULL
              AND awaiting_order
              AND NOT COALESCE(is_deleted, false)
            ORDER BY happened_at
            LIMIT $1
            """,
            limit,
        )
    return rows


def _format_pending_wire_entry_line(row: Mapping[str, Any]) -> str:
    when_local = row["happened_at"].astimezone(MOSCOW_TZ)
    amount = format_money(Decimal(row["amount"] or 0))
    flag = " (ожидаем заказ)" if row.get("awaiting_order") else ""
    return f"#{row['id']}: {amount}₽ — {when_local:%d.%m %H:%M}{flag}"


def _format_pending_wire_entry_label(row: Mapping[str, Any]) -> str:
    when_local = row["happened_at"].astimezone(MOSCOW_TZ)
    amount = format_money(Decimal(row["amount"] or 0))
    return f"#{row['id']} · {amount}₽ · {when_local:%d.%m}"


def _format_pending_order_label(row: Mapping[str, Any]) -> str:
    amount = format_money(Decimal(row["amount_total"] or 0))
    name = (row.get("client_name") or "Клиент").strip() or "Клиент"
    return f"#{row['id']} · {amount}₽ · {name}"


def _link_mode_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="Оплата", callback_data="link:mode:payment")
    builder.button(text="Заказ", callback_data="link:mode:order")
    builder.adjust(2)
    builder.row(InlineKeyboardButton(text="✖️ Отмена", callback_data="link:cancel"))
    return builder.as_markup()


def _link_confirm_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Подтвердить", callback_data="link:confirm")
    builder.button(text="✖️ Отмена", callback_data="link:cancel")
    builder.adjust(2)
    return builder.as_markup()


def _link_list_kb(rows: Sequence[Mapping[str, Any]], *, kind: str, back_to: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in rows:
        if kind == "payments":
            label = _format_pending_wire_entry_label(row)
            cb = f"link:pick_payment:{row['id']}"
        else:
            label = _format_pending_order_label(row)
            cb = f"link:pick_order:{row['id']}"
        builder.button(text=label, callback_data=cb)
    builder.adjust(1)
    if kind == "payments":
        refresh_cb = "link:refresh:payments"
    else:
        refresh_cb = "link:refresh:orders"
    back_cb = "link:back:mode"
    if back_to == "payments":
        back_cb = "link:back:payments"
    elif back_to == "orders":
        back_cb = "link:back:orders"
    builder.row(
        InlineKeyboardButton(text="🔄 Обновить", callback_data=refresh_cb),
        InlineKeyboardButton(text="↩️ Назад", callback_data=back_cb),
        InlineKeyboardButton(text="✖️ Отмена", callback_data="link:cancel"),
    )
    return builder.as_markup()


async def _link_store_message(state: FSMContext, message: Message) -> None:
    await state.update_data(link_message={"chat_id": message.chat.id, "message_id": message.message_id})


async def _link_edit(state: FSMContext, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    data = await state.get_data()
    msg_info = data.get("link_message") or {}
    chat_id = msg_info.get("chat_id")
    message_id = msg_info.get("message_id")
    if not chat_id or not message_id:
        return
    await bot.edit_message_text(
        text,
        chat_id=chat_id,
        message_id=message_id,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
    )


async def _link_cancel_flow(state: FSMContext, *, note: str = "Операция отменена.") -> None:
    await _link_edit(state, note, reply_markup=None)
    data = await state.get_data()
    msg_info = data.get("link_message") or {}
    chat_id = msg_info.get("chat_id")
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    if chat_id:
        await bot.send_message(chat_id, "Выберите действие:", reply_markup=admin_root_kb())


async def _link_show_mode(state: FSMContext) -> None:
    await state.set_state(WireLinkFSM.waiting_mode)
    await _link_edit(state, "Что привязываем?", reply_markup=_link_mode_kb())


async def _link_show_payments(state: FSMContext, *, back_to: str) -> None:
    rows = await _fetch_pending_wire_entries()
    await state.set_state(WireLinkFSM.waiting_entry)
    if not rows:
        kb = _link_list_kb([], kind="payments", back_to=back_to)
        return await _link_edit(state, "Непривязанных оплат нет.", reply_markup=kb)
    await _link_edit(state, "Выберите оплату:", reply_markup=_link_list_kb(rows, kind="payments", back_to=back_to))


async def _link_show_orders(state: FSMContext, *, back_to: str) -> None:
    rows = await _fetch_orders_waiting_wire()
    await state.set_state(WireLinkFSM.waiting_order)
    if not rows:
        kb = _link_list_kb([], kind="orders", back_to=back_to)
        return await _link_edit(state, "Нет заказов, ожидающих оплату по р/с.", reply_markup=kb)
    await _link_edit(state, "Выберите заказ:", reply_markup=_link_list_kb(rows, kind="orders", back_to=back_to))


async def _link_prompt_master(state: FSMContext) -> None:
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    masters = ctx.get("masters") or []
    idx = ctx.get("master_index", 0)
    if idx >= len(masters):
        return await _link_show_summary(state)
    master = masters[idx]
    await state.set_state(WireLinkFSM.waiting_master_amount)
    await _link_edit(
        state,
        f"Введите оплату (база) для {master['name']} (руб):\n"
        "Можно написать число или «Отмена».",
        reply_markup=None,
    )


def _link_build_summary(ctx: Mapping[str, Any]) -> str:
    entry_id = ctx.get("entry_id")
    order_id = ctx.get("order_id")
    amount = format_money(Decimal(str(ctx.get("amount") or 0)))
    order_amount = format_money(Decimal(str(ctx.get("order_amount") or 0)))
    comment = (ctx.get("comment") or "").strip()
    order_comment = (ctx.get("order_comment") or "").strip()
    parts = [
        "Сводка привязки:",
        f"Оплата: #{entry_id} — {amount}₽" + (f" — {comment}" if comment else ""),
        f"Заказ: #{order_id} — {order_amount}₽" + (f" — {order_comment}" if order_comment else ""),
        "",
        "ЗП мастерам:",
    ]
    masters = ctx.get("masters") or []
    payments = ctx.get("master_payments") or []
    for master, pay in zip(masters, payments):
        parts.append(f"• {master['name']}: {format_money(Decimal(str(pay)))}₽")
    return "\n".join(parts)


async def _link_show_summary(state: FSMContext) -> None:
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    await state.set_state(WireLinkFSM.waiting_confirm)
    await _link_edit(state, _link_build_summary(ctx), reply_markup=_link_confirm_kb())


async def _begin_wire_entry_selection(target_msg: Message, state: FSMContext) -> bool:
    rows = await _fetch_pending_wire_entries()
    if not rows:
        await state.set_state(AdminMenuFSM.root)
        await target_msg.answer("Непривязанных оплат нет.", reply_markup=admin_root_kb())
        return False
    lines = ["Непривязанные оплаты:"]
    for row in rows:
        lines.append(_format_pending_wire_entry_line(row))
    await target_msg.answer("\n".join(lines))
    await state.set_state(WireLinkFSM.waiting_entry)
    await target_msg.answer(
        "Введите ID оплаты для привязки или «Отмена»:",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Отмена")]],
            resize_keyboard=True,
            one_time_keyboard=True,
        ),
    )
    return True


@dp.message(Command("link_payment"))
async def link_payment_cmd(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    await _ensure_pending_wire_on_abort(state)
    await state.clear()
    await state.set_state(WireLinkFSM.waiting_mode)
    sent = await msg.answer("Что привязываем?", reply_markup=_link_mode_kb())
    await _link_store_message(state, sent)
    await state.update_data(wire_link_context={})


@dp.message(F.text.casefold() == "привязать", admin_menu_idle)
async def link_payment_menu(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    await _ensure_pending_wire_on_abort(state)
    await state.clear()
    await state.set_state(WireLinkFSM.waiting_mode)
    sent = await msg.answer("Что привязываем?", reply_markup=_link_mode_kb())
    await _link_store_message(state, sent)
    await state.update_data(wire_link_context={})


@dp.callback_query(F.data.startswith("link:mode:"))
async def link_pick_mode(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    mode = (cb.data or "").split(":")[-1]
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    ctx.update({"mode": mode, "entry_id": None, "order_id": None, "masters": [], "master_payments": [], "master_index": 0})
    await state.update_data(wire_link_context=ctx)
    if mode == "payment":
        return await _link_show_payments(state, back_to="mode")
    return await _link_show_orders(state, back_to="mode")


@dp.callback_query(F.data == "link:back:mode")
async def link_back_mode(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    await _link_show_mode(state)


@dp.callback_query(F.data == "link:back:payments")
async def link_back_payments(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    await _link_show_payments(state, back_to="mode")


@dp.callback_query(F.data == "link:back:orders")
async def link_back_orders(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    await _link_show_orders(state, back_to="mode")


@dp.callback_query(F.data == "link:refresh:payments")
async def link_refresh_payments(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    mode = ctx.get("mode")
    back_to = "orders" if (mode == "order" and ctx.get("order_id")) else "mode"
    await _link_show_payments(state, back_to=back_to)


@dp.callback_query(F.data == "link:refresh:orders")
async def link_refresh_orders(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    mode = ctx.get("mode")
    back_to = "payments" if (mode == "payment" and ctx.get("entry_id")) else "mode"
    await _link_show_orders(state, back_to=back_to)


@dp.callback_query(F.data == "link:cancel")
async def link_cancel(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    await _link_cancel_flow(state)


@dp.callback_query(F.data.startswith("link:pick_payment:"))
async def link_pick_payment(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    try:
        entry_id = int((cb.data or "").split(":")[-1])
    except ValueError:
        return await _link_show_payments(state, back_to="mode")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, amount, comment
            FROM cashbook_entries
            WHERE id=$1
              AND kind='income'
              AND method='р/с'
              AND order_id IS NULL
              AND awaiting_order
              AND NOT COALESCE(is_deleted, false)
            """,
            entry_id,
        )
    if not row:
        data = await state.get_data()
        ctx = data.get("wire_link_context") or {}
        back_to = "orders" if (ctx.get("mode") == "order" and ctx.get("order_id")) else "mode"
        return await _link_show_payments(state, back_to=back_to)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    ctx.update({"entry_id": row["id"], "amount": str(row["amount"]), "comment": row["comment"] or ""})
    await state.update_data(wire_link_context=ctx)
    if ctx.get("order_id"):
        return await _link_prepare_masters(state)
    back_to = "payments" if ctx.get("mode") == "payment" else "mode"
    await _link_show_orders(state, back_to=back_to)


@dp.callback_query(F.data.startswith("link:pick_order:"))
async def link_pick_order(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    try:
        order_id = int((cb.data or "").split(":")[-1])
    except ValueError:
        return await _link_show_orders(state, back_to="mode")
    async with pool.acquire() as conn:
        order = await conn.fetchrow(
            """
            SELECT o.id,
                   o.client_id,
                   o.amount_total,
                   o.awaiting_wire_payment,
                   o.created_at,
                   COALESCE(c.full_name,'') AS client_name,
                   COALESCE(c.phone,'') AS phone
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.id = $1
            """,
            order_id,
        )
    if not order or not order["awaiting_wire_payment"]:
        data = await state.get_data()
        ctx = data.get("wire_link_context") or {}
        back_to = "payments" if (ctx.get("mode") == "payment" and ctx.get("entry_id")) else "mode"
        return await _link_show_orders(state, back_to=back_to)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    ctx.update(
        {
            "order_id": order_id,
            "order_amount": str(order["amount_total"] or 0),
            "order_comment": f"{(order['client_name'] or 'Клиент').strip()} {mask_phone_last4(order['phone'])}",
            "client_id": order["client_id"],
        }
    )
    await state.update_data(wire_link_context=ctx)
    if ctx.get("entry_id"):
        return await _link_prepare_masters(state)
    back_to = "orders" if ctx.get("mode") == "order" else "mode"
    await _link_show_payments(state, back_to=back_to)


async def _link_prepare_masters(state: FSMContext) -> None:
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    order_id = ctx.get("order_id")
    if not order_id:
        return await _link_show_mode(state)
    async with pool.acquire() as conn:
        masters = await _load_order_masters(conn, order_id)
    if not masters:
        back_to = "payments" if ctx.get("mode") == "payment" else "mode"
        return await _link_show_orders(state, back_to=back_to)
    ctx.update({"masters": masters, "master_index": 0, "master_payments": []})
    await state.update_data(wire_link_context=ctx)
    await _link_prompt_master(state)


@dp.message(WireLinkFSM.waiting_master_amount, F.text)
async def link_master_amount_input(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip().lower()
    if raw in {"отмена", "cancel"}:
        return await _link_cancel_flow(state)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    masters = ctx.get("masters") or []
    idx = ctx.get("master_index", 0)
    if raw == "назад":
        if idx > 0 and ctx.get("master_payments"):
            ctx["master_index"] = idx - 1
            ctx["master_payments"] = ctx.get("master_payments")[:-1]
            await state.update_data(wire_link_context=ctx)
        return await _link_prompt_master(state)
    try:
        amount = Decimal(raw.replace(" ", "").replace(",", "."))
    except Exception:
        return await _link_edit(state, "Введите сумму числом (например 1500).")
    if amount < 0:
        return await _link_edit(state, "Сумма не может быть отрицательной.")
    if idx >= len(masters):
        return await _link_show_summary(state)
    payments = ctx.get("master_payments") or []
    payments.append(str(amount))
    ctx["master_payments"] = payments
    ctx["master_index"] = idx + 1
    await state.update_data(wire_link_context=ctx)
    await _link_prompt_master(state)


@dp.callback_query(F.data == "link:confirm")
async def link_confirm(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await _link_store_message(state, cb.message)
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    entry_id = ctx.get("entry_id")
    order_id = ctx.get("order_id")
    masters = ctx.get("masters") or []
    payments = ctx.get("master_payments") or []
    amount = ctx.get("amount")
    comment = ctx.get("comment") or ""
    if not entry_id or not order_id or not masters or len(masters) != len(payments):
        await _link_edit(state, "Не удалось привязать оплату: неполные данные.", reply_markup=None)
        return await _link_cancel_flow(state)
    async with pool.acquire() as conn:
        amount_dec = await _apply_wire_link(
            conn,
            entry_id=entry_id,
            order_id=order_id,
            masters=masters,
            payments=payments,
            amount=amount,
            comment=comment,
        )
    summary = _link_build_summary(ctx)
    await _link_edit(state, "Готово ✅", reply_markup=None)
    msg_info = (await state.get_data()).get("link_message") or {}
    chat_id = msg_info.get("chat_id")
    if chat_id:
        await bot.send_message(
            chat_id,
            summary + f"\n\n✅ Оплата #{entry_id} привязана к заказу #{order_id} на сумму {format_money(amount_dec)}₽.",
            reply_markup=admin_root_kb(),
        )
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


@dp.message(IncomeFSM.waiting_comment)
async def income_wizard_comment(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.casefold() == "без комментария" or not txt:
        txt = "поступление денег в кассу"
    data = await state.get_data()
    method = data.get("method")
    amount = Decimal(data.get("amount"))
    await state.update_data(comment=txt)
    await _send_income_confirm(msg, state, amount, method, txt)


async def _send_income_confirm(msg: Message, state: FSMContext, amount: Decimal | None = None, method: str | None = None, comment: str | None = None):
    data = await state.get_data()
    amount = amount if amount is not None else Decimal(data.get("amount"))
    method = method or data.get("method")
    comment = comment or data.get("comment") or "поступление денег в кассу"
    await state.set_state(IncomeFSM.waiting_confirm)
    lines = [
        "Подтвердите приход:",
        f"Сумма: {format_money(amount)}₽",
        f"Метод: {method}",
        f"Комментарий: {comment}",
    ]
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("income_confirm"))


@dp.message(WireLinkFSM.waiting_entry, F.text)
async def wire_link_pick_entry(msg: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("link_message"):
        return
    raw = (msg.text or "").strip()
    if raw.lower() == "отмена":
        await _exit_wire_link_pending(msg, state)
        return
    if raw.lower() in {"список", "обновить"}:
        return await _begin_wire_entry_selection(msg, state)
    try:
        entry_id = int(raw)
    except ValueError:
        return await msg.answer("Введите числовой ID оплаты или «Отмена».")
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, amount, comment
            FROM cashbook_entries
            WHERE id=$1
              AND kind='income'
              AND method='р/с'
              AND order_id IS NULL
              AND awaiting_order
              AND NOT COALESCE(is_deleted, false)
            """,
            entry_id,
        )
    if not row:
        return await msg.answer("Оплата с таким ID не найдена или уже привязана. Введите другой ID.")
    context = {
        "entry_id": row["id"],
        "amount": str(row["amount"]),
        "comment": row["comment"] or "",
    }
    await state.update_data(wire_link_context=context)
    if not await _prompt_wire_order_selection(msg, state):
        await _exit_wire_link_pending(
            msg,
            state,
            custom_text="Нет заказов, ожидающих оплату по р/с. Оплата помечена как ожидающая заказа.",
        )


@dp.message(AdminMenuFSM.operations, F.text.casefold() == "расход")
async def expense_wizard_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "record_cashflows"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(ExpenseFSM.waiting_amount)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите сумму расхода:", reply_markup=kb)


@dp.message(ExpenseFSM.waiting_amount)
async def expense_wizard_amount(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip().replace(" ", "").replace(",", ".")
    if txt.casefold() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())
    try:
        amount = Decimal(txt)
    except Exception:
        return await msg.answer("Сумма должна быть числом. Повторите ввод или «Отмена».")
    if amount <= 0:
        return await msg.answer("Сумма должна быть > 0. Повторите ввод или «Отмена».")
    await state.update_data(amount=str(amount))
    await state.set_state(ExpenseFSM.waiting_comment)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Без комментария")], [KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer(
        "Комментарий? (введите текст или нажмите «Без комментария»)",
        reply_markup=kb,
    )


@dp.message(Command("investment"))
async def investment_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(InvestmentFSM.waiting_amount)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите сумму инвестиций:", reply_markup=kb)


@dp.message(InvestmentFSM.waiting_amount, F.text)
async def investment_amount_input(msg: Message, state: FSMContext):
    if (msg.text or "").strip().lower() == "отмена":
        await cancel_any(msg, state)
        return
    amount = parse_money(msg.text)
    if amount is None or amount <= 0:
        return await msg.answer("Введите положительную сумму в рублях.", reply_markup=cancel_kb)
    await state.update_data(investment_amount=str(amount))
    await state.set_state(InvestmentFSM.waiting_owner)
    await msg.answer(
        "Куда вносим? Выберите «Дима» (обычная касса) или «Женя» (карта).",
        reply_markup=expense_owner_kb,
    )


@dp.message(InvestmentFSM.waiting_owner, F.text)
async def investment_owner_input(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice == "отмена":
        await cancel_any(msg, state)
        return
    owner_map = {
        "дима": "dima",
        "dima": "dima",
        "женя": "jenya",
        "jenya": "jenya",
    }
    owner = owner_map.get(choice)
    if not owner:
        return await msg.answer("Выберите «Дима» или «Женя» кнопками ниже.", reply_markup=expense_owner_kb)
    await state.update_data(investment_owner=owner)
    await state.set_state(InvestmentFSM.waiting_comment)
    await msg.answer("Комментарий? (или «Без комментария»)", reply_markup=dividend_comment_kb)


@dp.message(InvestmentFSM.waiting_comment, F.text)
async def investment_comment_input(msg: Message, state: FSMContext):
    if (msg.text or "").strip().lower() == "отмена":
        await cancel_any(msg, state)
        return
    text = (msg.text or "").strip()
    if text.lower() == "без комментария" or not text:
        text = "Инвестиции"
    await state.update_data(investment_comment=text)
    data = await state.get_data()
    amount = Decimal(data.get("investment_amount") or "0")
    owner = (data.get("investment_owner") or "dima").lower()
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    lines = [
        "Подтвердите внесение инвестиций:",
        f"Сумма: {format_money(amount)}₽",
        f"Комментарий: {text}",
        f"Источник: {owner_label}",
    ]
    await state.set_state(InvestmentFSM.waiting_confirm)
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("investment_confirm"))


@dp.message(ExpenseFSM.waiting_comment)
async def expense_wizard_comment(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.casefold() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())
    if txt.casefold() == "без комментария":
        txt = "Расход"
    category = suggest_expense_category(comment=txt)
    await state.update_data(comment=txt, category=category)
    await state.set_state(ExpenseFSM.waiting_category)
    await msg.answer(
        f"Категория по комментарию: {category}",
        reply_markup=expense_category_suggestion_kb(category),
    )


@dp.callback_query(ExpenseFSM.waiting_category)
async def expense_category_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if not data.startswith("expense_category:"):
        await query.answer()
        return

    await query.answer()

    if data == "expense_category:cancel":
        await query.message.edit_reply_markup(None)
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Расход отменён.", reply_markup=admin_root_kb())
        return

    if data == "expense_category:change":
        await query.message.edit_text("Выберите категорию расхода:", reply_markup=expense_category_pick_kb())
        return

    if data.startswith("expense_category:pick:"):
        try:
            idx = int(data.rsplit(":", 1)[-1])
            category = EXPENSE_CATEGORIES[idx]
        except Exception:
            return await query.message.answer("Не удалось выбрать категорию. Попробуйте ещё раз.")
        await state.update_data(category=category)
        await query.message.edit_reply_markup(None)
    elif data == "expense_category:keep":
        await query.message.edit_reply_markup(None)
    else:
        return

    await state.set_state(ExpenseFSM.waiting_owner)
    await query.message.answer(
        "Кто оплачивает расход? Выберите «Дима» (обычная касса) или «Женя» (карта).",
        reply_markup=expense_owner_kb,
    )


@dp.message(ExpenseFSM.waiting_owner)
async def expense_wizard_owner(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())
    owner_map = {
        "дима": "dima",
        "dima": "dima",
        "женя": "jenya",
        "jenya": "jenya",
    }
    owner = owner_map.get(choice)
    if not owner:
        return await msg.answer("Выберите «Дима» или «Женя» кнопками ниже.", reply_markup=expense_owner_kb)
    await state.update_data(expense_owner=owner)
    data = await state.get_data()
    amount = Decimal(data.get("amount"))
    comment = data.get("comment") or "Расход"
    category = normalize_expense_category(data.get("category")) or suggest_expense_category(comment=comment)
    await state.update_data(category=category)
    await state.set_state(ExpenseFSM.waiting_confirm)
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    lines = [
        "Подтвердите расход:",
        f"Сумма: {format_money(amount)}₽",
        f"Комментарий: {comment}",
        f"Категория: {category}",
        f"Источник: {owner_label}",
    ]
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("expense_confirm"))


@dp.message(ReportsFSM.waiting_pick_master, ~F.text.startswith("/"))
async def rep_master_pick(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    m = re.search(r"tg:(\d+)", txt)
    tg_id = None
    if m:
        tg_id = int(m.group(1))
    elif txt.isdigit():
        tg_id = int(txt)
    if not tg_id:
        return await msg.answer("Укажи tg id мастера (число).")
    async with pool.acquire() as conn:
        master_row = await conn.fetchrow(
            "SELECT id, tg_user_id, COALESCE(first_name,'') AS fn, COALESCE(last_name,'') AS ln "
            "FROM staff WHERE tg_user_id=$1 AND role IN ('master','admin') AND is_active",
            tg_id,
        )
    if not master_row:
        return await msg.answer("Мастер с таким tg id не найден.")

    master_name = f"{master_row['fn']} {master_row['ln']}".strip() or f"Мастер #{master_row['id']}"
    await state.update_data(
        master_tg=tg_id,
        report_master_tg=tg_id,
        report_master_id=master_row["id"],
        report_master_name=master_name,
    )
    await state.set_state(ReportsFSM.waiting_period_start)
    await msg.answer(
        f"Мастер выбран: {master_name} (tg:{tg_id}).\nВведите дату начала периода (ДД.ММ или ДД.ММ.ГГГГ):",
        reply_markup=period_input_kb(),
    )


# Старый обработчик периода для мастеров удален - теперь используется ввод дат начала и конца


@dp.message(Command("tx_remove"))
async def tx_remove_start(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role != "superadmin":
        return await msg.answer("Команда доступна только суперадмину.")
    await state.set_state(TxDeleteFSM.waiting_date)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите дату транзакций (ДД.ММ.ГГГГ):", reply_markup=kb)


@dp.message(TxDeleteFSM.waiting_date)
async def tx_remove_pick_date(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.lower() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())

    dt = parse_birthday_str(txt)
    if not dt:
        return await msg.answer("Дата должна быть в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД. Попробуйте снова или нажмите Отмена.")

    start_local = datetime.combine(dt, time.min, tzinfo=MOSCOW_TZ)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, happened_at, kind, method, amount, comment, master_id, order_id
            FROM cashbook_entries
            WHERE happened_at >= $1 AND happened_at < $2
              AND COALESCE(is_deleted,false)=FALSE
            ORDER BY happened_at, id
            """,
            start_utc,
            end_utc,
        )

    if not rows:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("За указанную дату активных транзакций не найдено.", reply_markup=admin_root_kb())

    candidates = []
    lines = [f"Транзакции за {dt:%d.%m.%Y}:"]
    for row in rows:
        tx_type = _tx_type_label(row)
        dt_local = row["happened_at"].astimezone(MOSCOW_TZ)
        amount_str = format_money(Decimal(row["amount"] or 0))
        comment = (row["comment"] or "").strip()
        if len(comment) > 80:
            comment = comment[:77] + "…"
        lines.append(
            f"#{row['id']} {dt_local:%H:%M} {tx_type} {amount_str}₽ — {row['method']}" + (f" — {comment}" if comment else "")
        )
        candidates.append(row["id"])

    await state.update_data(
        tx_period={"start": start_utc.isoformat(), "end": end_utc.isoformat()},
        tx_candidates=candidates,
    )
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    lines.append("\nВведите ID транзакции для удаления или нажмите Отмена.")
    await state.set_state(TxDeleteFSM.waiting_pick)
    await msg.answer("\n".join(lines), reply_markup=kb)


@dp.message(TxDeleteFSM.waiting_pick)
async def tx_remove_choose(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.lower() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())

    if not txt.isdigit():
        return await msg.answer("Введите числовой ID из списка или нажмите Отмена.")
    target_id = int(txt)
    data = await state.get_data()
    candidates = set(data.get("tx_candidates") or [])
    if target_id not in candidates:
        return await msg.answer("Этот ID не в списке. Укажите ID из перечня или Отмена.")

    period = data.get("tx_period") or {}
    start = datetime.fromisoformat(period.get("start"))
    end = datetime.fromisoformat(period.get("end"))

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, happened_at, kind, method, amount, comment, master_id, order_id
            FROM cashbook_entries
            WHERE id=$1 AND COALESCE(is_deleted,false)=FALSE
              AND happened_at >= $2 AND happened_at < $3
            """,
            target_id,
            start,
            end,
        )

    if not row:
        return await msg.answer("Транзакция уже удалена или не принадлежит выбранной дате.")

    tx_type = _tx_type_label(row)
    dt_local = row["happened_at"].astimezone(MOSCOW_TZ)
    amount_str = format_money(Decimal(row["amount"] or 0))
    comment = (row["comment"] or "").strip() or "—"

    await state.update_data(tx_target_id=target_id)
    await state.set_state(TxDeleteFSM.waiting_confirm)

    lines = [
        "Удалить транзакцию?",
        f"ID: {target_id}",
        f"Дата: {dt_local:%d.%m.%Y %H:%M}",
        f"Тип: {tx_type}",
        f"Метод: {row['method']}",
        f"Сумма: {amount_str}₽",
        f"Комментарий: {comment}",
    ]
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("tx_remove"))


@dp.callback_query(TxDeleteFSM.waiting_confirm)
async def tx_remove_confirm(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"tx_remove:yes", "tx_remove:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Удаление отменено.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    target_id = payload.get("tx_target_id")
    if not target_id:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось получить ID транзакции. Попробуйте снова.", reply_markup=admin_root_kb())
        return

    row: asyncpg.Record | None = None
    balance_after: Decimal | None = None
    unlinked_order_id: int | None = None
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE cashbook_entries
                SET is_deleted=TRUE, deleted_at=NOW()
                WHERE id=$1 AND COALESCE(is_deleted,false)=FALSE
                RETURNING id, kind, method, amount, comment
                """,
                target_id,
            )
            if row:
                await _remove_jenya_card_entry(conn, row["id"])
                # Ошибочно привязанный перевод: заказ снова ждёт оплату по счёту
                # (решение владельца 2026-10-05), иначе правильную оплату к нему
                # не привязать — только удалить заказ.
                unlinked_order_id = await _unlink_wire_entry(conn, entry_id=row["id"])
                balance_after = await get_cash_balance_excluding_withdrawals(conn)

    if not row:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Транзакция уже была удалена ранее.", reply_markup=admin_root_kb())
        return

    await state.clear()
    await state.set_state(AdminMenuFSM.root)

    amount = Decimal(row["amount"] or 0)
    amount_display = format_money(amount)
    method = row["method"] or "—"
    kind = _tx_type_label(row)
    comment = (row["comment"] or "").strip() or "—"
    balance_line = format_money(balance_after or Decimal(0))

    lines = [
        f"Транзакция #{target_id} удалена.",
        f"Тип: {kind}",
        f"Метод: {method}",
        f"Сумма: {amount_display}₽",
        f"Комментарий: {comment}",
        f"Остаток кассы: {balance_line}₽",
    ]
    unlink_line = (
        f"Оплата была привязана к заказу №{unlinked_order_id} — заказ снова ждёт оплату "
        "по счёту, сумма 1 ₽, зарплата мастера по заказу обнулена (бензин оставлен)."
        if unlinked_order_id else None
    )
    if unlink_line:
        lines.append(unlink_line)
    await query.message.answer("\n".join(lines), reply_markup=admin_root_kb())

    if MONEY_FLOW_CHAT_ID:
        try:
            notify_lines = [
                "Транзакция удалена",
                f"#{target_id} — {kind} {method} {amount_display}₽",
                f"Касса - {balance_line}₽",
            ]
            if unlink_line:
                notify_lines.append(unlink_line)
            await bot.send_message(MONEY_FLOW_CHAT_ID, "\n".join(notify_lines))
        except Exception as exc:  # noqa: BLE001
            logging.warning("tx_remove notify failed for entry_id=%s: %s", target_id, exc)


@dp.message(Command("order_remove"))
async def order_remove_start(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role != "superadmin":
        return await msg.answer("Команда доступна только суперадмину.")
    await state.set_state(OrderDeleteFSM.waiting_date)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите дату заказов (ДД.ММ.ГГГГ):", reply_markup=kb)


@dp.message(OrderDeleteFSM.waiting_date)
async def order_remove_pick_date(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.lower() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())

    dt = parse_birthday_str(txt)
    if not dt:
        return await msg.answer("Дата должна быть в формате ДД.ММ.ГГГГ или ГГГГ-ММ-ДД. Попробуйте снова или нажмите Отмена.")

    start_local = datetime.combine(dt, time.min, tzinfo=MOSCOW_TZ)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT o.id,
                   o.created_at,
                   o.amount_total,
                   o.amount_cash,
                   o.payment_method,
                   o.bonus_spent,
                   o.bonus_earned,
                   COALESCE(c.full_name, '') AS client_name,
                   c.phone AS client_phone
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.created_at >= $1 AND o.created_at < $2
            ORDER BY o.created_at, o.id
            """,
            start_utc,
            end_utc,
        )

    if not rows:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("За указанную дату заказы не найдены.", reply_markup=admin_root_kb())

    candidates: list[int] = []
    lines = [f"Заказы за {dt:%d.%m.%Y}:"]
    for row in rows:
        created_at = row["created_at"]
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        created_local = created_at.astimezone(MOSCOW_TZ)
        client_label = (row["client_name"] or "Без имени").strip() or "Без имени"
        phone_mask = mask_phone_last4(row["client_phone"])
        method = row["payment_method"] or "—"
        cash_amount = format_money(Decimal(row["amount_cash"] or 0))
        total_amount = format_money(Decimal(row["amount_total"] or 0))
        lines.append(
            f"#{row['id']} {created_local:%H:%M} {client_label} {phone_mask} — "
            f"{method} {cash_amount}₽ (итого {total_amount}₽)"
        )
        candidates.append(row["id"])

    await state.update_data(
        order_period={"start": start_utc.isoformat(), "end": end_utc.isoformat()},
        order_candidates=candidates,
    )
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    lines.append("\nВведите ID заказа для удаления или нажмите Отмена.")
    await state.set_state(OrderDeleteFSM.waiting_pick)
    await msg.answer("\n".join(lines), reply_markup=kb)


@dp.message(OrderDeleteFSM.waiting_pick)
async def order_remove_choose(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    if txt.lower() == "отмена":
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())

    if not txt.isdigit():
        return await msg.answer("Введите числовой ID из списка или нажмите Отмена.")
    target_id = int(txt)
    data = await state.get_data()
    candidates = set(data.get("order_candidates") or [])
    if target_id not in candidates:
        return await msg.answer("Этот ID не в списке. Укажите ID из перечня или Отмена.")

    period = data.get("order_period") or {}
    start_raw = period.get("start")
    end_raw = period.get("end")
    if not start_raw or not end_raw:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Не удалось определить период. Попробуйте снова.", reply_markup=admin_root_kb())
    start = datetime.fromisoformat(start_raw)
    end = datetime.fromisoformat(end_raw)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT o.id,
                   o.created_at,
                   o.amount_total,
                   o.amount_cash,
                   o.payment_method,
                   o.bonus_spent,
                   o.bonus_earned,
                   o.client_id,
                   COALESCE(c.full_name, '') AS client_name,
                   c.phone AS client_phone,
                   COALESCE(c.address, '') AS client_address,
                   COALESCE(s.first_name, '') AS master_fn,
                   COALESCE(s.last_name, '')  AS master_ln
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            LEFT JOIN staff s ON s.id = o.master_id
            WHERE o.id = $1
              AND o.created_at >= $2
              AND o.created_at < $3
            """,
            target_id,
            start,
            end,
        )

    if not row:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Заказ не найден (возможно, уже удалён).", reply_markup=admin_root_kb())

    created_at = row["created_at"]
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    created_local = created_at.astimezone(MOSCOW_TZ)
    client_label = (row["client_name"] or "Без имени").strip() or "Без имени"
    phone_mask = mask_phone_last4(row["client_phone"])
    address = (row["client_address"] or "").strip()
    master_name = f"{row['master_fn']} {row['master_ln']}".strip() or "—"
    payment_method = row["payment_method"] or "—"
    cash_amount = format_money(Decimal(row["amount_cash"] or 0))
    total_amount = format_money(Decimal(row["amount_total"] or 0))
    bonus_spent = int(row["bonus_spent"] or 0)
    bonus_earned = int(row["bonus_earned"] or 0)

    await state.update_data(order_target_id=target_id)
    await state.set_state(OrderDeleteFSM.waiting_confirm)

    lines = [
        "Удалить заказ?",
        f"ID: {target_id}",
        f"Дата: {created_local:%d.%m.%Y %H:%M}",
        f"Клиент: {client_label} {phone_mask}",
        f"Адрес: {address or '—'}",
        f"Мастер: {master_name}",
        f"Оплата: {payment_method}",
        f"Наличными в кассе: {cash_amount}₽",
        f"Итого чек: {total_amount}₽",
        f"Списано бонусов: {bonus_spent}",
        f"Начислено бонусов: {bonus_earned}",
        "",
        "Подтвердите удаление — касса и бонусы будут пересчитаны.",
    ]
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("order_remove"))


async def _record_deleted_order(
    conn: asyncpg.Connection,
    *,
    order_id: int,
    phone_digits: str | None,
    client_id: int | None,
    amount_total: Decimal | None,
    deleted_by: int | None,
) -> None:
    """Кладёт строку в `deleted_orders` (app/migrations/0012_deleted_orders.sql).

    Вызывается из `order_remove_confirm` внутри уже открытой транзакции —
    своей транзакции не открывает, поэтому откат удаления заказа откатывает
    и эту запись. `ON CONFLICT DO NOTHING`: номер заказа не переиспользуется
    (счётчик Postgres не отматывается), но обработчик мог сработать повторно.
    """
    await conn.execute(
        """
        INSERT INTO deleted_orders
            (order_id, phone_digits, client_id, amount_total, deleted_by)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (order_id) DO NOTHING
        """,
        order_id,
        phone_digits,
        client_id,
        amount_total,
        deleted_by,
    )


@dp.callback_query(OrderDeleteFSM.waiting_confirm)
async def order_remove_confirm(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"order_remove:yes", "order_remove:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Удаление заказа отменено.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    target_id = payload.get("order_target_id")
    if not target_id:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось получить ID заказа. Попробуйте снова.", reply_markup=admin_root_kb())
        return

    order_info: dict | None = None
    status = "ok"
    error_text: str | None = None

    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    SELECT o.id,
                           o.created_at,
                           o.amount_total,
                           o.amount_cash,
                           o.payment_method,
                           o.bonus_spent,
                           o.bonus_earned,
                           o.client_id,
                           COALESCE(c.full_name, '') AS client_name,
                           c.phone AS client_phone
                    FROM orders o
                    LEFT JOIN clients c ON c.id = o.client_id
                    WHERE o.id = $1
                    FOR UPDATE OF o
                    """,
                    target_id,
                )

                if not row:
                    status = "missing"
                else:
                    client_id = row["client_id"]
                    client_name = (row["client_name"] or "Без имени").strip() or "Без имени"
                    phone_mask = mask_phone_last4(row["client_phone"])
                    payment_method = row["payment_method"] or "—"
                    amount_cash = Decimal(row["amount_cash"] or 0)
                    amount_total = Decimal(row["amount_total"] or 0)
                    bonus_spent = Decimal(row["bonus_spent"] or 0)
                    bonus_earned = Decimal(row["bonus_earned"] or 0)
                    bonus_delta = bonus_earned - bonus_spent

                    cash_rows = await conn.fetch(
                        """
                        UPDATE cashbook_entries
                        SET is_deleted = TRUE,
                            deleted_at = NOW(),
                            order_id = NULL
                        WHERE order_id = $1 AND COALESCE(is_deleted, FALSE) = FALSE
                        RETURNING id, amount, method, comment
                        """,
                        target_id,
                    )
                    for cash_row in cash_rows:
                        await _remove_jenya_card_entry(conn, cash_row["id"])
                    cash_removed = sum(Decimal(r["amount"] or 0) for r in cash_rows) if cash_rows else Decimal(0)
                    cash_methods = sorted({r["method"] for r in cash_rows if r["method"]})

                    payroll_delete_res = await conn.execute(
                        "DELETE FROM payroll_items WHERE order_id = $1",
                        target_id,
                    )
                    payroll_deleted = int(payroll_delete_res.split()[-1])

                    bonus_delete_res = await conn.execute(
                        "DELETE FROM bonus_transactions WHERE order_id = $1",
                        target_id,
                    )
                    bonus_deleted = int(bonus_delete_res.split()[-1])

                    bonus_adjusted = False
                    if client_id and bonus_delta != 0:
                        await conn.execute(
                            """
                            UPDATE clients
                            SET bonus_balance = GREATEST(COALESCE(bonus_balance,0) - $1, 0),
                                last_updated = NOW()
                            WHERE id = $2
                            """,
                            bonus_delta,
                            client_id,
                        )
                        bonus_adjusted = True

                    await conn.execute(
                        "DELETE FROM orders WHERE id = $1",
                        target_id,
                    )

                    # Регистр для админ-бота (ТЗ 2026-09-17 «удаление заказа
                    # освобождает сделку в amoCRM», задача 2): без него связка
                    # с CRM не узнает, что заказ пропал, и сделка останется
                    # закрытой как успешная. Пишем в той же транзакции, что и
                    # DELETE — откат удаления не должен оставить запись в
                    # регистре.
                    await _record_deleted_order(
                        conn,
                        order_id=target_id,
                        phone_digits=only_digits(normalize_phone_for_db(row["client_phone"] or "")) or None,
                        client_id=client_id,
                        amount_total=amount_total,
                        deleted_by=query.from_user.id,
                    )

                    balance = await get_cash_balance_excluding_withdrawals(conn)

                    order_info = {
                        "order_id": target_id,
                        "client_name": client_name,
                        "phone_mask": phone_mask,
                        "payment_method": payment_method,
                        "cash_removed": cash_removed,
                        "cash_methods": cash_methods,
                        "amount_total": amount_total,
                        "bonus_delta": bonus_delta,
                        "bonus_adjusted": bonus_adjusted,
                        "bonus_deleted": bonus_deleted,
                        "payroll_deleted": payroll_deleted,
                        "cash_entry_ids": [r["id"] for r in cash_rows],
                        "balance": balance,
                    }
    except Exception as exc:  # noqa: BLE001
        logging.exception("order_remove failed for order_id=%s", target_id)
        error_text = str(exc)
    finally:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)

    if error_text:
        await query.message.answer(f"Не удалось удалить заказ: {error_text}", reply_markup=admin_root_kb())
        return

    if status == "missing":
        await query.message.answer("Заказ уже был удалён ранее.", reply_markup=admin_root_kb())
        return

    if not order_info:
        await query.message.answer("Не удалось удалить заказ. Проверьте журналы.", reply_markup=admin_root_kb())
        return

    cash_methods = order_info["cash_methods"]
    method_display = ", ".join(cash_methods) if cash_methods else order_info["payment_method"]
    cash_removed = order_info["cash_removed"]
    cash_adjustment = -cash_removed
    client_label = f"{order_info['client_name']} {order_info['phone_mask']}".strip()
    bonus_delta = order_info["bonus_delta"]
    bonus_adjustment = -bonus_delta

    lines = [
        f"Заказ #{order_info['order_id']} удалён.",
        f"Клиент: {client_label}",
        f"Оплата: {order_info['payment_method']} (касса: {method_display})",
    ]

    if order_info["cash_entry_ids"]:
        lines.append(f"Касса скорректирована на {format_money(cash_adjustment)}₽")
        ids_str = ", ".join(f"#{cid}" for cid in order_info["cash_entry_ids"])
        lines.append(f"Помечены кассовые записи: {ids_str}")
    else:
        lines.append("Кассовых записей для заказа не найдено.")

    if order_info["payroll_deleted"]:
        lines.append(f"Удалено записей payroll: {order_info['payroll_deleted']}")
    if order_info["bonus_deleted"]:
        lines.append(f"Удалено бонусных транзакций: {order_info['bonus_deleted']}")
    if order_info["bonus_adjusted"]:
        adj_str = f"{int(bonus_adjustment)}"
        lines.append(f"Бонусы клиента скорректированы на {adj_str}")

    lines.append(f"Остаток кассы: {format_money(order_info['balance'])}₽")

    await query.message.answer("\n".join(lines), reply_markup=admin_root_kb())

    # Уведомление в чат заказов
    if ORDERS_CONFIRM_CHAT_ID:
        try:
            await bot.send_message(ORDERS_CONFIRM_CHAT_ID, "\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            logging.warning("order_remove notify to ORDERS_CONFIRM_CHAT_ID failed for order_id=%s: %s", order_info["order_id"], exc)

    # Уведомление в чат кассы
    if MONEY_FLOW_CHAT_ID:
        try:
            cash_line = format_money(cash_adjustment)
            balance_line = format_money(order_info["balance"])
            msg_lines = [
                "Транзакция удалена",
                f"Заказ №{order_info['order_id']} — {method_display} {cash_line}₽",
                f"Касса - {balance_line}₽",
            ]
            await bot.send_message(MONEY_FLOW_CHAT_ID, "\n".join(msg_lines))
        except Exception as exc:  # noqa: BLE001
            logging.warning("order_remove notify to MONEY_FLOW_CHAT_ID failed for order_id=%s: %s", order_info["order_id"], exc)


@dp.message(Command("bonus_backfill"))
async def bonus_backfill(msg: Message):
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role != "superadmin":
        return await msg.answer("Команда доступна только суперадмину.")

    await msg.answer("Пересчитываю историю бонусов…")

    today_local = datetime.now(MOSCOW_TZ).date()

    async with pool.acquire() as conn:
        client_rows = await conn.fetch(
            """
            SELECT id, COALESCE(bonus_balance,0) AS balance, birthday
            FROM clients
            WHERE COALESCE(bonus_balance,0) > 0
            ORDER BY id
            """
        )
        existing = await conn.fetch(
            "SELECT DISTINCT client_id FROM bonus_transactions WHERE delta > 0"
        )
        existing_ids = {row["client_id"] for row in existing if row["client_id"] is not None}

        processed = 0
        skipped_existing = 0
        birthday_used = 0
        records_created = 0
        errors: list[str] = []

        async with conn.transaction():
            for row in client_rows:
                client_id = row["id"]
                balance = int(row["balance"] or 0)
                if balance <= 0:
                    continue
                if client_id in existing_ids:
                    skipped_existing += 1
                    continue

                remaining = balance
                birthday = row["birthday"]

                try:
                    if birthday and remaining > 0:
                        last_bd = _last_birthday_date(birthday, today_local)
                        amount_bd = min(int(BONUS_BIRTHDAY_VALUE), remaining)
                        if amount_bd > 0:
                            bd_local = datetime.combine(last_bd, time(hour=12, minute=0), tzinfo=MOSCOW_TZ)
                            bd_utc = bd_local.astimezone(timezone.utc)
                            expires_bd = (bd_local + timedelta(days=365)).astimezone(timezone.utc)
                            await conn.execute(
                                """
                                INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at, expires_at, meta)
                                VALUES ($1, $2, 'birthday', $3, $3, $4::timestamptz, jsonb_build_object('backfill', true))
                                """,
                                client_id,
                                amount_bd,
                                bd_utc,
                                expires_bd,
                            )
                            remaining -= amount_bd
                            birthday_used += 1
                            records_created += 1

                    if remaining > 0:
                        now_local = datetime.now(MOSCOW_TZ)
                        now_utc = now_local.astimezone(timezone.utc)
                        expires = (now_local + timedelta(days=365)).astimezone(timezone.utc)
                        await conn.execute(
                            """
                            INSERT INTO bonus_transactions (client_id, delta, reason, created_at, happened_at, expires_at, meta)
                            VALUES ($1, $2, 'accrual', $3, $3, $4::timestamptz, jsonb_build_object('backfill', true))
                            """,
                            client_id,
                            remaining,
                            now_utc,
                            expires,
                        )
                        records_created += 1

                    processed += 1
                except Exception as exc:  # noqa: BLE001
                    logging.exception("bonus backfill failed for client %s: %s", client_id, exc)
                    errors.append(f"client {client_id}: {exc}")

    lines = [
        "Бонусы перерасчитаны:",
        f"Клиентов обработано: {processed}",
        f"Пропущено (уже есть история): {skipped_existing}",
        f"Создано записей: {records_created}",
        f"Использован день рождения: {birthday_used}",
    ]
    if errors:
        lines.append("\nОшибки:")
        for err in errors[:10]:
            lines.append(f"- {err}")
        if len(errors) > 10:
            lines.append(f"… ещё {len(errors) - 10} строк")
    await msg.answer("\n".join(lines), reply_markup=admin_root_kb())
@dp.callback_query(IncomeFSM.waiting_confirm)
async def income_confirm_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"income_confirm:yes", "income_confirm:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Приход отменён.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    try:
        method = payload.get("method") or "прочее"
        amount = Decimal(payload.get("amount") or "0")
        comment = payload.get("comment") or "поступление денег в кассу"
    except Exception as exc:  # noqa: BLE001
        logging.exception("income confirm payload error: %s", exc)
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось прочитать данные прихода. Попробуйте оформить заново.", reply_markup=admin_root_kb())
        return

    async with pool.acquire() as conn:
        try:
            tx = await _record_income(conn, method, amount, comment, created_by=query.from_user.id)
        except Exception as exc:  # noqa: BLE001
            logging.exception("income confirm failed: %s", exc)
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer(f"Ошибка при проведении прихода: {exc}", reply_markup=admin_root_kb())
            return

    when = tx["happened_at"].strftime("%Y-%m-%d %H:%M")
    await query.message.answer(
        f"Приход №{tx['id']}: {format_money(amount)}₽ | {method} — {when}\nКомментарий: {comment}",
        reply_markup=admin_root_kb(),
    )
    if method == "р/с":
        wire_pref = (payload.get("wire_link_preference") or "later").lower()
        context = {
            "entry_id": tx["id"],
            "amount": str(amount),
            "comment": comment,
        }
        if wire_pref == "now":
            await _mark_wire_entry_pending(context["entry_id"], context["comment"])
            await state.update_data(wire_link_context=context)
            if not await _prompt_wire_order_selection(query.message, state):
                await _exit_wire_link_pending(
                    query.message,
                    state,
                    custom_text="Нет заказов, ожидающих оплату по р/с. Оплата помечена как ожидающая заказа.",
                )
            return
        await _mark_wire_entry_pending(context["entry_id"], context["comment"])
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Оплата по р/с зарегистрирована. Привяжите её позже через «Привязать».", reply_markup=admin_root_kb())
        return
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


@dp.callback_query(ExpenseFSM.waiting_confirm)
async def expense_confirm_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"expense_confirm:yes", "expense_confirm:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Расход отменён.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    try:
        amount = Decimal(payload.get("amount") or "0")
        comment = payload.get("comment") or "Расход"
        owner = (payload.get("expense_owner") or "dima").lower()
        category = normalize_expense_category(payload.get("category")) or suggest_expense_category(comment=comment)
    except Exception as exc:  # noqa: BLE001
        logging.exception("expense confirm payload error: %s", exc)
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось прочитать данные расхода. Попробуйте оформить заново.", reply_markup=admin_root_kb())
        return

    async with pool.acquire() as conn:
        try:
            tx = await _record_expense(conn, amount, comment, method="прочее", category=category)
            if owner == "jenya":
                try:
                    await _record_jenya_card_entry(
                        conn,
                        kind="expense",
                        amount=amount,
                        comment=comment,
                        created_by=query.from_user.id,
                        happened_at=tx["happened_at"],
                        cash_entry_id=tx["id"],
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to mirror Jenya card expense for tx #%s: %s", tx["id"], exc)
        except Exception as exc:  # noqa: BLE001
            logging.exception("expense confirm failed: %s", exc)
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer(f"Ошибка при проведении расхода: {exc}", reply_markup=admin_root_kb())
            return

    when = tx["happened_at"].strftime("%Y-%m-%d %H:%M")
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    await query.message.answer(
        f"Расход №{tx['id']}: {format_money(amount)}₽ — {when}\nКомментарий: {comment}\nКатегория: {category}\nИсточник: {owner_label}",
        reply_markup=admin_root_kb(),
    )
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


@dp.callback_query(InvestmentFSM.waiting_confirm)
async def investment_confirm_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"investment_confirm:yes", "investment_confirm:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Внесение инвестиций отменено.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    try:
        amount = Decimal(payload.get("investment_amount") or "0")
        comment = payload.get("investment_comment") or "Инвестиции"
        owner = (payload.get("investment_owner") or "dima").lower()
    except Exception as exc:  # noqa: BLE001
        logging.exception("investment confirm payload error: %s", exc)
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось прочитать данные инвестиций. Попробуйте снова.", reply_markup=admin_root_kb())
        return

    async with pool.acquire() as conn:
        try:
            tx = await _record_income(conn, "Наличные", amount, comment, created_by=query.from_user.id)
            if owner == "jenya":
                try:
                    await _record_jenya_card_entry(
                        conn,
                        kind="income",
                        amount=amount,
                        comment=comment,
                        created_by=query.from_user.id,
                        happened_at=tx["happened_at"],
                        cash_entry_id=tx["id"],
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to mirror Jenya card investment for tx #%s: %s", tx["id"], exc)
            balance = await get_cash_balance_excluding_withdrawals(conn)
        except Exception as exc:  # noqa: BLE001
            logging.exception("investment confirm failed: %s", exc)
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer(f"Ошибка при внесении инвестиций: {exc}", reply_markup=admin_root_kb())
            return

    when = tx["happened_at"].astimezone(MOSCOW_TZ).strftime("%Y-%m-%d %H:%M")
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    await query.message.answer(
        f"Инвестиция №{tx['id']} внесена: {format_money(amount)}₽ ({when})\n"
        f"Комментарий: {comment}\n"
        f"Источник: {owner_label}\n"
        f"Остаток кассы: {format_money(balance)}₽",
        reply_markup=admin_root_kb(),
    )
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


@dp.message(IncomeFSM.waiting_wire_choice, F.text)
async def income_wire_choice(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice in {"отмена", "cancel"}:
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Операция отменена.", reply_markup=admin_root_kb())
    if choice in {"назад"}:
        await state.set_state(IncomeFSM.waiting_comment)
        kb = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Без комментария")],
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        return await msg.answer("Комментарий? (введите текст или нажмите «Без комментария»)", reply_markup=kb)
    data = await state.get_data()
    method = data.get("method")
    amount = Decimal(data.get("amount"))
    comment = data.get("comment") or "поступление денег в кассу"
    if "прив" in choice or choice in {"да", "давай"}:
        await state.update_data(wire_link_preference="now")
        return await _send_income_confirm(msg, state, amount, method, comment)
    if choice in {"нет", "не", "потом"}:
        await state.update_data(wire_link_preference="later")
        return await _send_income_confirm(msg, state, amount, method, comment)
    return await msg.answer(
        "Ответьте «Привязать» или «Нет».",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Привязать")],
                [KeyboardButton(text="Нет")],
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        ),
    )


@dp.callback_query(F.data == "wire_nudge:link")
async def wire_nudge_link_cb(query: CallbackQuery, state: FSMContext):
    if not await has_permission(query.from_user.id, "manage_income"):
        await query.answer("Недостаточно прав.")
        return
    await query.answer("Открываю выбор.")
    await state.clear()
    await state.set_state(WireLinkFSM.waiting_mode)
    await _link_store_message(state, query.message)
    await state.update_data(wire_link_context={})
    await _link_show_mode(state)


@dp.callback_query(F.data == "wire_nudge:later")
async def wire_nudge_later_cb(query: CallbackQuery):
    await query.answer("Хорошо, напомним завтра.")
    try:
        await query.message.edit_reply_markup(None)
    except Exception:
        pass


@dp.message(Command("income"))
async def add_income(msg: Message):
    if not await has_permission(msg.from_user.id, "record_cashflows"):
        return await msg.answer("Только для администраторов.")

    # Разбор аргументов из текста: /income <сумма> <метод> <комментарий>
    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2:
        return await msg.answer("Формат: /income <сумма> <метод> <комментарий>\nНапр.: /income 1500 нал Оплата заказа #123")

    tail = parts[1].strip()
    # Пытаемся выделить сумму (первый токен), метод (следующий токен или две лексемы для 'карта дима' / 'карта женя'), и комментарий
    tokens = tail.split()
    if len(tokens) < 2:
        return await msg.answer("Нужно указать сумму и метод. Формат: /income <сумма> <метод> <комментарий>")

    amount_str = tokens[0]
    # метод может быть из двух слов: 'карта дима' / 'карта женя'
    if len(tokens) >= 3 and (tokens[1].lower() == 'карта' and tokens[2].lower() in ('дима','женя')):
        method_raw = tokens[1] + ' ' + tokens[2]
        comment = ' '.join(tokens[3:]) if len(tokens) > 3 else ''
    else:
        method_raw = tokens[1]
        comment = ' '.join(tokens[2:]) if len(tokens) > 2 else ''

    if not comment:
        return await msg.answer("Не указан комментарий. Формат: /income <сумма> <метод> <комментарий>")

    try:
        amount = Decimal(amount_str)
        if amount <= 0:
            return await msg.answer("Сумма должна быть положительным числом.")
    except Exception:
        return await msg.answer(f"Ошибка: '{amount_str}' не является корректной суммой.")

    method = norm_pay_method_py(method_raw)

    async with pool.acquire() as conn:
        rec = await _record_income(conn, method, amount, comment, created_by=msg.from_user.id)

    lines = [
        f"✅ Приход №{rec['id']}",
        f"Сумма: {amount}₽",
        f"Тип оплаты: {method}",
        f"Когда: {rec['happened_at']:%Y-%m-%d %H:%M}",
        f"Комментарий: {comment}",
    ]
    await msg.answer("\n".join(lines))

# ===== /expense admin command =====
@dp.message(Command("expense"))
async def add_expense(msg: Message, command: CommandObject):
    if not await has_permission(msg.from_user.id, "record_cashflows"):
        return await msg.answer("Только для администраторов.")

    # command.args — всё после /expense, например: "123 Тест расхода"
    if not command.args:
        return await msg.answer("Формат: /expense <сумма> [дима|женя] <комментарий>")

    tokens = command.args.split()
    if len(tokens) < 2:
        return await msg.answer("Не указан комментарий. Формат: /expense <сумма> [дима|женя] <комментарий>")

    amount_str = tokens[0]
    owner = "dima"
    comment_tokens = tokens[1:]
    if comment_tokens:
        first = comment_tokens[0].lower()
        if first in {"дима", "dima"}:
            owner = "dima"
            comment_tokens = comment_tokens[1:]
        elif first in {"женя", "jenya"}:
            owner = "jenya"
            comment_tokens = comment_tokens[1:]
    if not comment_tokens:
        return await msg.answer("Не указан комментарий. После суммы добавьте текст описания расхода.")
    comment = " ".join(comment_tokens)

    try:
        amount = Decimal(amount_str)
        if amount <= 0:
            return await msg.answer("Сумма должна быть положительным числом.")
    except Exception:
        return await msg.answer(f"Ошибка: '{amount_str}' не является корректной суммой.")

    category = suggest_expense_category(comment=comment)
    async with pool.acquire() as conn:
        rec = await _record_expense(conn, amount, comment, method="прочее", category=category)
        if owner == "jenya":
            try:
                await _record_jenya_card_entry(
                    conn,
                    kind="expense",
                    amount=amount,
                    comment=comment,
                    created_by=msg.from_user.id,
                    happened_at=rec["happened_at"],
                    cash_entry_id=rec["id"],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to mirror Jenya card expense for tx #%s: %s", rec["id"], exc)
        owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    await msg.answer(
        "\n".join([
            f"✅ Расход №{rec['id']}",
            f"Сумма: {amount}₽",
            f"Когда: {rec['happened_at']:%Y-%m-%d %H:%M}",
            f"Комментарий: {comment}",
            f"Категория: {category}",
            f"Источник: {owner_label}",
        ])
    )

# ===== /tx_last admin command =====
@dp.message(Command("tx_last"))
async def tx_last_cmd(msg: Message, command: CommandObject | None = None):
    limit = 30
    try:
        if command and command.args:
            n = int((command.args or "30").strip())
            if 1 <= n <= 200:
                limit = n
    except Exception:
        pass
    await _send_tx_last(msg, limit)


@dp.message(F.text.in_({"/tx_last 10", "/tx_last 30", "/tx_last 50"}))
async def tx_last_presets(msg: Message):
    try:
        limit = int(msg.text.split()[1])
    except Exception:
        limit = 30
    await _send_tx_last(msg, limit)

# ===== /tx_delete superadmin command =====
@dp.message(Command("tx_delete"))
async def tx_delete(msg: Message):
    # only superadmin can delete transactions
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role != 'superadmin':
        return await msg.answer("Удаление транзакций доступно только суперадмину.")

    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        return await msg.answer("Формат: /tx_delete <id>")
    tx_id = int(parts[1].strip())

    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            "UPDATE cashbook_entries SET is_deleted = TRUE, deleted_at = NOW() "
            "WHERE id = $1 AND COALESCE(is_deleted, FALSE) = FALSE RETURNING id",
            tx_id
        )
        if rec:
            await _remove_jenya_card_entry(conn, tx_id)
    if not rec:
        return await msg.answer("Транзакция не найдена или уже удалена.")
    await msg.answer(f"🗑️ Транзакция №{tx_id} помечена как удалённая.")


@dp.message(Command("withdraw"))
async def withdraw_start(msg: Message, state: FSMContext):
    return await admin_withdraw_entry(msg, state)


@dp.message(Command("dividend"))
async def dividend_start(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    await state.clear()
    await state.set_state(DividendFSM.waiting_amount)
    async with pool.acquire() as conn:
        balance = await get_cash_balance_excluding_withdrawals(conn)
    await msg.answer(
        f"Введите сумму дивидендов (₽). Доступно: {format_money(balance)}₽",
        reply_markup=cancel_kb,
    )


@dp.message(DividendFSM.waiting_amount, F.text)
async def dividend_amount_input(msg: Message, state: FSMContext):
    if (msg.text or "").strip().lower() == "отмена":
        await cancel_any(msg, state)
        return
    amount = parse_money(msg.text)
    if amount is None or amount <= 0:
        return await msg.answer("Введите положительную сумму в рублях.", reply_markup=cancel_kb)
    async with pool.acquire() as conn:
        balance = await get_cash_balance_excluding_withdrawals(conn)
    if amount > balance:
        return await msg.answer(
            f"В кассе сейчас {format_money(balance)}₽. Нельзя изъять больше остатка.",
            reply_markup=cancel_kb,
        )
    await state.update_data(dividend_amount=str(amount))
    await state.set_state(DividendFSM.waiting_owner)
    await msg.answer(
        "Кто оплачивает дивиденды? Выберите «Дима» (обычная касса) или «Женя» (карта).",
        reply_markup=expense_owner_kb,
    )


@dp.message(DividendFSM.waiting_owner, F.text)
async def dividend_owner_input(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice == "отмена":
        await cancel_any(msg, state)
        return
    owner_map = {
        "дима": "dima",
        "dima": "dima",
        "женя": "jenya",
        "jenya": "jenya",
    }
    owner = owner_map.get(choice)
    if not owner:
        return await msg.answer("Выберите «Дима» или «Женя» кнопками ниже.", reply_markup=expense_owner_kb)
    await state.update_data(dividend_owner=owner)
    await state.set_state(DividendFSM.waiting_comment)
    await msg.answer("Комментарий к выплате? (или «Без комментария»)", reply_markup=dividend_comment_kb)


@dp.message(DividendFSM.waiting_comment, F.text)
async def dividend_comment_input(msg: Message, state: FSMContext):
    if (msg.text or "").strip().lower() == "отмена":
        await cancel_any(msg, state)
        return
    text = (msg.text or "").strip()
    if text.lower() == "без комментария":
        text = "Дивиденды"
    await state.update_data(dividend_comment=text or "Дивиденды")
    data = await state.get_data()
    amount = Decimal(data.get("dividend_amount") or "0")
    owner = (data.get("dividend_owner") or "dima").lower()
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    lines = [
        "Подтвердите выплату дивидендов:",
        f"Сумма: {format_money(amount)}₽",
        f"Комментарий: {text or 'Дивиденды'}",
        f"Источник: {owner_label}",
    ]
    await state.set_state(DividendFSM.waiting_confirm)
    await msg.answer("\n".join(lines), reply_markup=confirm_inline_kb("dividend_confirm"))


@dp.callback_query(DividendFSM.waiting_confirm)
async def dividend_confirm_handler(query: CallbackQuery, state: FSMContext):
    data = (query.data or "").strip()
    if data not in {"dividend_confirm:yes", "dividend_confirm:cancel"}:
        await query.answer()
        return

    await query.answer()
    await query.message.edit_reply_markup(None)

    if data.endswith("cancel"):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Выплата дивидендов отменена.", reply_markup=admin_root_kb())
        return

    payload = await state.get_data()
    try:
        amount = Decimal(payload.get("dividend_amount") or "0")
        comment = payload.get("dividend_comment") or "Дивиденды"
        owner = (payload.get("dividend_owner") or "dima").lower()
    except Exception as exc:  # noqa: BLE001
        logging.exception("dividend confirm payload error: %s", exc)
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        await query.message.answer("Не удалось прочитать данные выплаты. Попробуйте снова.", reply_markup=admin_root_kb())
        return

    async with pool.acquire() as conn:
        balance = await get_cash_balance_excluding_withdrawals(conn)
        if amount > balance:
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer(
                f"В кассе сейчас {format_money(balance)}₽. Нельзя изъять больше остатка.",
                reply_markup=admin_root_kb(),
            )
            return
        formatted_comment = _format_dividend_comment(comment)
        try:
            tx = await _record_expense(conn, amount, formatted_comment, method=DIVIDEND_METHOD)
            if owner == "jenya":
                try:
                    await _record_jenya_card_entry(
                        conn,
                        kind="expense",
                        amount=amount,
                        comment=formatted_comment,
                        created_by=query.from_user.id,
                        happened_at=tx["happened_at"],
                        cash_entry_id=tx["id"],
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to mirror Jenya card dividend for tx #%s: %s", tx["id"], exc)
            new_balance = await get_cash_balance_excluding_withdrawals(conn)
        except Exception as exc:  # noqa: BLE001
            logging.exception("dividend confirm failed: %s", exc)
            await state.clear()
            await state.set_state(AdminMenuFSM.root)
            await query.message.answer(f"Ошибка при проведении выплаты: {exc}", reply_markup=admin_root_kb())
            return

    when = tx["happened_at"].astimezone(MOSCOW_TZ).strftime("%Y-%m-%d %H:%M")
    owner_label = "Карта Женя" if owner == "jenya" else "Касса (Дима)"
    await query.message.answer(
        f"Дивиденды #{tx['id']} проведены: {format_money(amount)}₽ ({when})\n"
        f"Комментарий: {formatted_comment}\n"
        f"Источник: {owner_label}\n"
        f"Остаток кассы: {format_money(new_balance)}₽",
        reply_markup=admin_root_kb(),
    )
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


@dp.message(Command("jenya_card"))
async def jenya_card_status(msg: Message):
    if not await has_permission(msg.from_user.id, "manage_income"):
        return await msg.answer("Только для администраторов.")
    async with pool.acquire() as conn:
        balance = await _get_jenya_card_balance(conn)
        rows = await conn.fetch(
            """
            SELECT id, kind, amount, comment, happened_at, cash_entry_id
            FROM jenya_card_entries
            WHERE COALESCE(is_deleted,false)=FALSE
            ORDER BY happened_at DESC, id DESC
            LIMIT 10
            """
        )
    lines = [f"Карта Жени: {format_money(balance)}₽"]
    if rows:
        lines.append("")
        lines.append("Последние операции:")
        for row in rows:
            dt = row["happened_at"].astimezone(MOSCOW_TZ).strftime("%d.%m %H:%M")
            amt = format_money(Decimal(row["amount"] or 0))
            prefix = "+" if row["kind"] in ("income","opening_balance") else "-"
            comment = (row["comment"] or "—").strip()
            ref = row["cash_entry_id"] or "—"
            lines.append(f"{dt} | {prefix}{amt}₽ | касса №{ref} | {comment}")
    else:
        lines.append("Операций пока нет.")
    await msg.answer("\n".join(lines), reply_markup=admin_root_kb())


@dp.message(Command("mysalary"))
async def my_salary(msg: Message):
    # доступ только для мастеров
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    parts = msg.text.split(maxsplit=1)
    period = parts[1].strip().lower() if len(parts) > 1 else "month"
    period_map = {
        "day": "day",
        "week": "week",
        "month": "month",
        "year": "year",
    }
    if period not in period_map:
        return await msg.answer("Формат: /mysalary [day|week|month|year]")
    period_key = period_map[period]
    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(pi.base_pay), 0) AS base_pay,
                COALESCE(SUM(pi.fuel_pay), 0) AS fuel_pay,
                COALESCE(SUM(pi.upsell_pay), 0) AS upsell_pay,
                COALESCE(SUM(pi.total_pay), 0) AS total_pay
            FROM payroll_items pi
            JOIN orders o ON o.id = pi.order_id
            WHERE pi.master_id = (
                SELECT id FROM staff WHERE tg_user_id = $1 AND is_active LIMIT 1
            )
              AND o.created_at >= date_trunc('{period_key}', NOW())
            """,
            msg.from_user.id,
        )
    if not rec:
        return await msg.answer("Нет данных для указанного периода.")
    base_pay = rec["base_pay"]
    fuel_pay = rec["fuel_pay"]
    upsell_pay = rec["upsell_pay"]
    total_pay = rec["total_pay"]
    text = (
        f"Зарплата за {period}:\n"
        f"Базовая оплата: {base_pay}₽\n"
        f"Оплата за бензин: {fuel_pay}₽\n"
        f"Оплата за доп. продажи: {upsell_pay}₽\n"
        f"Итого: {total_pay}₽"
    )
    await msg.answer(text)

### 2. Добавить обработчик `/myincome` (дневная выручка по типу оплаты)

@dp.message(Command("myincome"))
async def my_income(msg: Message):
    # доступ только для мастеров
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT o.payment_method AS method,
                   SUM(o.amount_cash) AS total
            FROM orders o
            WHERE o.master_id = (
                SELECT id FROM staff WHERE tg_user_id = $1 AND is_active LIMIT 1
            )
              AND date_trunc('day', o.created_at) = date_trunc('day', NOW())
            GROUP BY o.payment_method
            """,
            msg.from_user.id,
        )
    if not rows:
        return await msg.answer("Нет данных за сегодня.")
    lines = [f"{row['method']}: {row['total']}₽" for row in rows]
    await msg.answer("Сегодняшний приход по типам оплаты:\n" + "\n".join(lines))


MASTER_SALARY_LABEL = "💼 Зарплата"
MASTER_INCOME_LABEL = "💰 Приход"
MASTER_REWASH_LABEL = "🔄 Перемыв"

master_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🧾 Заказ"), KeyboardButton(text="🔍 Клиент")],
        [KeyboardButton(text=MASTER_SALARY_LABEL), KeyboardButton(text=MASTER_INCOME_LABEL)],
        [KeyboardButton(text=MASTER_REWASH_LABEL)],
    ],
    resize_keyboard=True
)


def master_main_kb() -> ReplyKeyboardMarkup:
    return master_kb
master_salary_period_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="День"), KeyboardButton(text="Неделя")],
        [KeyboardButton(text="Месяц"), KeyboardButton(text="Год")],
    ],
    resize_keyboard=True
)

cancel_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Отмена")]],
    resize_keyboard=True
)

back_cancel_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]],
    resize_keyboard=True,
    one_time_keyboard=True,
)

dividend_comment_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Без комментария")],
        [KeyboardButton(text="Отмена")],
    ],
    resize_keyboard=True,
    one_time_keyboard=True,
)

expense_owner_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="Дима"), KeyboardButton(text="Женя")],
        [KeyboardButton(text="Отмена")],
    ],
    resize_keyboard=True,
    one_time_keyboard=True,
)


@dp.message(F.text.lower() == "отмена")
async def cancel_any(msg: Message, state: FSMContext):
    current_state = await state.get_state()
    await state.clear()

    admin_prefixes = {
        "AdminMenuFSM",
        "AdminClientsFSM",
        "AddMasterFSM",
        "WithdrawFSM",
        "IncomeFSM",
        "ExpenseFSM",
        "ReportsFSM",
    }
    cleaning_prefixes = {
        "CleaningOrderFSM",
        "CleaningDividendFSM",
        "CleaningCashAddFSM",
        "CleaningCashWithdrawalFSM",
        "CleaningCancelOrderFSM",
        "CleaningClientLookupFSM",
        "CleaningForemanExpenseFSM",
        "CleaningCashMoveFSM",
        "CleaningCashMoveDeleteFSM",
    }
    prefix = current_state.split(":")[0] if current_state else ""
    if prefix in admin_prefixes or await has_permission(msg.from_user.id, "view_orders_reports"):
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Отменено.", reply_markup=admin_root_kb())

    if prefix in cleaning_prefixes:
        return await msg.answer("Отменено.", reply_markup=cleaning_main_kb())

    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role == "cleaner":
        return await msg.answer("Отменено.", reply_markup=cleaning_main_kb())

    if await ensure_master(msg.from_user.id):
        return await msg.answer("Отменено.", reply_markup=master_kb)

    return await msg.answer("Отменено.", reply_markup=main_kb)


# ===== Меню админа: разделы «Операции» и «Клининг» (ТЗ 2026-10-05-admin-menu, задача 3) =====
# Кнопки с уникальным текстом срабатывают без /start (фильтр `admin_menu_idle`).
# «Приход» и «Расход» есть в обоих подменю — их различает состояние подменю;
# обработчики подменю «Операции» — `income_wizard_start`, `expense_wizard_start`.


@dp.message(F.text == "Операции", admin_menu_idle)
async def admin_operations_root(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(AdminMenuFSM.operations)
    await msg.answer("Операции: выбери действие.", reply_markup=admin_operations_kb())


@dp.message(F.text == "Клининг", admin_menu_idle)
async def admin_cleaning_root(msg: Message, state: FSMContext):
    if not await has_permission(msg.from_user.id, "view_orders_reports"):
        return await msg.answer("Только для администраторов.")
    await state.set_state(AdminMenuFSM.cleaning)
    await msg.answer("Клининг: выбери действие.", reply_markup=admin_cleaning_kb())


# Кнопки подменю «Клининг» ведут в сценарии роутера клининга; право каждый
# сценарий проверяет сам.
@dp.message(AdminMenuFSM.cleaning, F.text == "Приход")
async def admin_cleaning_income(msg: Message, state: FSMContext, **kw):
    await start_cash_add(msg, state, **kw)


@dp.message(AdminMenuFSM.cleaning, F.text == "Расход")
async def admin_cleaning_expense(msg: Message, state: FSMContext, **kw):
    await foreman_expense_start(msg, state, **kw)


@dp.message(F.text == "Баланс", admin_menu_idle)
async def admin_cleaning_balance(msg: Message, state: FSMContext, **kw):
    # Баланс — разовый ответ: админ сразу возвращается в главное меню.
    await state.set_state(AdminMenuFSM.root)
    await cleaning_balance_cmd(msg, **kw, menu_kb=admin_root_kb())


@dp.message(F.text == "Перемещение", admin_menu_idle)
async def admin_cleaning_move(msg: Message, state: FSMContext, **kw):
    await start_cash_move(msg, state, **kw)


# Уборку админ проводит сценарием Оли с шагом «Оля / Дима»
# (ТЗ docs/plans/2026-10-30-admin-cleaning-order.md, задача 4).
@dp.message(F.text == "Провести уборку", admin_menu_idle)
async def admin_cleaning_order(msg: Message, state: FSMContext, **kw):
    await start_cleaning_order(msg, state, **kw)


@dp.message(F.text == "Выплата прибыли", admin_menu_idle)
async def admin_cleaning_dividend(msg: Message, state: FSMContext, **kw):
    await start_cleaning_dividend(msg, state, **kw)


@dp.message(F.text.in_({"Приход", "Расход"}), admin_menu_idle)
async def admin_pick_section(msg: Message, state: FSMContext):
    # «Приход»/«Расход» вне подменю (перезапуск бота, главное меню): раздел неизвестен.
    await state.set_state(AdminMenuFSM.root)
    await msg.answer("Выберите раздел:", reply_markup=admin_root_kb())


@dp.message(
    StateFilter(AdminMenuFSM.root, AdminMenuFSM.operations, AdminMenuFSM.cleaning),
    F.text,
    ~F.text.startswith("/"),
)
async def admin_root_fallback(msg: Message, state: FSMContext):
    current = await state.get_state()
    if current == AdminMenuFSM.operations.state:
        kb = admin_operations_kb()
    elif current == AdminMenuFSM.cleaning.state:
        kb = admin_cleaning_kb()
    else:
        kb = admin_root_kb()
    await msg.answer("Выберите действие на клавиатуре ниже.", reply_markup=kb)

# Legacy env-based admin check kept for backward compatibility
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_TG_IDS

async def ensure_master(user_id: int) -> bool:
    # Master access is defined by permission to create orders/clients
    return await has_permission(user_id, "create_orders_clients")


async def keyboard_for_user(user_id: int) -> ReplyKeyboardMarkup:
    global pool
    async with pool.acquire() as conn:
        role = await get_user_role(conn, user_id)
    if role in ("admin", "superadmin"):
        return admin_root_kb()
    if role == "cleaner":
        return cleaning_main_kb()
    if role == "master":
        return master_kb
    return main_kb

@dp.message(CommandStart())
async def start_handler(msg: Message, state: FSMContext):
    await _ensure_pending_wire_on_abort(state)
    await state.clear()
    global pool
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)

    if role in ("admin", "superadmin"):
        await admin_menu_start(msg, state)
        return
    if role == "cleaner":
        await msg.answer(
            "Привет! Это внутренний бот клининга. Нажми нужную кнопку.",
            reply_markup=cleaning_main_kb(),
        )
        return
    if role == "master":
        await msg.answer(
            "Привет! Это внутренний бот. Нажми нужную кнопку.",
            reply_markup=master_main_kb()
        )
        return

    await msg.answer(
        "Привет! Это внутренний бот.",
        reply_markup=main_kb
    )

# ---- /find ----
@dp.message(Command("find"))
async def find_cmd(msg: Message):
    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2:
        return await msg.answer("Формат: /find +7XXXXXXXXXX, 8XXXXXXXXXX или 9XXXXXXXXX")
    user_input = parts[1].strip()  # берем введённый аргумент
    # проверяем формат номера
    if not is_valid_phone_format(user_input):
        return await msg.answer("Формат: /find +7XXXXXXXXXX, 8XXXXXXXXXX или 9XXXXXXXXX")
    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, user_input)
    if not rec:
        return await msg.answer("Не найдено.")
    bd = rec["birthday"].isoformat() if rec["birthday"] else "—"
    status = rec["status"] or "—"
    text = (
        f"👤 {rec['full_name'] or 'Без имени'}\n"
        f"📞 {rec['phone']}\n"
        f"💳 {rec['bonus_balance']}\n"
        f"🎂 {bd}\n"
        f"🏷️ {status}"
    )
    if status == 'lead':
        text += "\n\nЭто лид. Нажмите «🧾 Заказ», чтобы оформить первый заказ и обновить имя."
    kb = await keyboard_for_user(msg.from_user.id)
    await msg.answer(text, reply_markup=kb)

# ===== FSM: Я ВЫПОЛНИЛ ЗАКАЗ =====
class OrderFSM(StatesGroup):
    phone = State()
    pick_job = State()
    name = State()
    amount = State()
    upsell_flag = State()
    upsell_amount = State()
    bonus_spend = State()
    bonus_custom = State()
    waiting_payment_method = State()
    payment_split_prompt = State()
    payment_split_amount = State()
    payment_split_method = State()
    add_more_masters = State()
    pick_extra_master = State()
    maybe_bday = State()
    name_fix = State()
    confirm = State()

main_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="🧾 Заказ")]],
    resize_keyboard=True
)

# ---- Master menu states ----
class MasterFSM(StatesGroup):
    waiting_phone = State()
    waiting_salary_period = State()
    rewash_waiting_date = State()
    rewash_waiting_order = State()

@dp.message(F.text.in_(["🧾 Я ВЫПОЛНИЛ ЗАКАЗ", "🧾 Заказ"]))
async def start_order(msg: Message, state: FSMContext):
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("У вас нет прав мастера. Обратитесь к администратору.")
    await state.clear()
    await state.set_state(OrderFSM.phone)
    await msg.answer(
    "Введите номер клиента (9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX):",
    reply_markup=cancel_kb
)

async def _order_continue_after_phone(msg: Message, state: FSMContext) -> None:
    """Продолжение сценария заказа сразу после того, как телефон клиента
    известен: имя/исправление имени/сумма чека — ровно то же самое, что шло
    после телефона до задачи 9 ТЗ «цепочка заказа» (2026-09-22). Вынесено в
    отдельную функцию, чтобы не дублировать её для обычного пути и для пути
    после выбора записи календаря (`got_calendar_job_pick`)."""
    data = await state.get_data()
    if data.get("client_id"):
        full_name = data.get("client_name") or ""
        # Если имя некорректное ИЛИ запись помечена как lead — попросим мастера исправить
        if is_bad_name(full_name) or data.get("client_status") == "lead":
            await state.set_state(OrderFSM.name_fix)
            return await msg.answer(
                "Найден лид/некорректное имя.\n"
                "Введите правильное имя клиента (или нажмите «Отмена»):",
                reply_markup=cancel_kb
            )

        await state.set_state(OrderFSM.amount)
        return await msg.answer(
            f"Клиент найден: {full_name or 'Без имени'}\n"
            f"Бонусов: {int(data.get('bonus_balance') or 0)}\n"
            "Введите сумму чека (руб):",
            reply_markup=cancel_kb
        )
    else:
        await state.set_state(OrderFSM.name)
        return await msg.answer("Клиент не найден. Введите имя клиента:", reply_markup=cancel_kb)


async def _order_pick_calendar_job(msg: Message, state: FSMContext, phone_in: str) -> None:
    """Задача 9 ТЗ «цепочка заказа» (2026-09-22): если на этот номер в
    представлении `adminbot.calendar_jobs` есть ещё не заведённые заказом
    записи за сегодня/вчера по Москве — мастер выбирает, какую проводит, и
    заказ уезжает в базу со связкой на запись и сделку. Выключено по
    умолчанию (`ORDER_CALENDAR_PICK`); сбой запроса к представлению
    (нет таблицы, нет прав, обрыв) не должен ронять сценарий заказа — тогда
    просто идём дальше как раньше."""
    if not ORDER_CALENDAR_PICK:
        return await _order_continue_after_phone(msg, state)

    phone10 = only_digits(phone_in)[-10:]
    jobs: list[Any] = []
    try:
        now_msk = datetime.now(MOSCOW_TZ)
        today = now_msk.date()
        yesterday = today - timedelta(days=1)
        async with pool.acquire() as conn:
            jobs = await conn.fetch(
                "SELECT event_id, order_date, address, real_lead_id "
                "FROM adminbot.calendar_jobs "
                "WHERE $1 = ANY(phones) AND order_date BETWEEN $2 AND $3 "
                "  AND order_id IS NULL "
                "ORDER BY order_date, address",
                phone10, yesterday, today,
            )
        jobs = list(jobs)
    except Exception as exc:  # noqa: BLE001
        logging.warning("order calendar pick query failed, falling back: %s", exc)
        jobs = []

    if not jobs:
        return await _order_continue_after_phone(msg, state)

    if len(jobs) == 1:
        job = jobs[0]
        await state.update_data(
            calendar_event_id=job["event_id"],
            deal_lead_id=job["real_lead_id"],
            calendar_address=job["address"],
        )
        return await _order_continue_after_phone(msg, state)

    choices = [
        {
            "event_id": job["event_id"],
            "deal_lead_id": job["real_lead_id"],
            "address": job["address"],
            "order_date": job["order_date"].isoformat() if job["order_date"] else None,
        }
        for job in jobs
    ]
    await state.update_data(calendar_job_choices=choices)
    lines = [
        "{}) {} · {}".format(
            idx,
            job["order_date"].strftime("%d.%m") if job["order_date"] else "?",
            job["address"] or "адрес не указан",
        )
        for idx, job in enumerate(jobs, start=1)
    ]
    kb_rows = [[KeyboardButton(text=str(idx))] for idx in range(1, len(jobs) + 1)]
    kb_rows.append([KeyboardButton(text="Не из списка")])
    await state.set_state(OrderFSM.pick_job)
    return await msg.answer(
        f"Записей в календаре на этот номер: {len(jobs)}. Какую проводите?\n" + "\n".join(lines),
        reply_markup=ReplyKeyboardMarkup(keyboard=kb_rows, resize_keyboard=True),
    )


@dp.message(OrderFSM.pick_job, F.text)
async def got_calendar_job_pick(msg: Message, state: FSMContext):
    choice = msg.text.strip()
    if choice == "Не из списка":
        return await _order_continue_after_phone(msg, state)
    data = await state.get_data()
    choices = data.get("calendar_job_choices") or []
    if choice.isdigit() and 1 <= int(choice) <= len(choices):
        job = choices[int(choice) - 1]
        await state.update_data(
            calendar_event_id=job["event_id"],
            deal_lead_id=job["deal_lead_id"],
            calendar_address=job["address"],
        )
        return await _order_continue_after_phone(msg, state)
    return await msg.answer("Выберите номер записи из списка или «Не из списка».")


@dp.message(OrderFSM.phone, F.text)
async def got_phone(msg: Message, state: FSMContext):
    user_input = msg.text.strip()
    # если формат неправильный — вернуть сообщение об ошибке и сбросить состояние
    if not is_valid_phone_format(user_input):
        return await msg.answer(
            "Формат номера: 9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX",
            reply_markup=cancel_kb
        )
    # если всё хорошо — нормализуем номер
    phone_in = normalize_phone_for_db(user_input)
    async with pool.acquire() as conn:
        client = await _find_client_by_phone(conn, user_input)
    data = {"phone_in": phone_in}
    if client:
        data["client_id"] = client["id"]
        data["client_name"] = client["full_name"]
        data["client_status"] = client["status"]
        data["bonus_balance"] = int(client["bonus_balance"] or 0)
        data["birthday"] = client["birthday"]
        data["client_address"] = (client.get("address") or "").strip()
    else:
        data["client_id"] = None
        data["bonus_balance"] = 0
        data["client_address"] = ""
    await state.update_data(**data)
    return await _order_pick_calendar_job(msg, state, phone_in)


# Новый обработчик для исправления некорректного имени клиента
@dp.message(OrderFSM.name_fix, F.text)
async def fix_name(msg: Message, state: FSMContext):
    new_name = msg.text.strip()
    if not new_name:
        return await msg.answer("Имя не может быть пустым. Введите имя или нажмите «Отмена».", reply_markup=cancel_kb)
    if is_bad_name(new_name):
        return await msg.answer("Имя похоже на номер/метку. Введите корректное имя.", reply_markup=cancel_kb)

    await state.update_data(client_name=new_name)
    await state.set_state(OrderFSM.amount)
    await msg.answer("Имя обновлено. Введите сумму чека (руб):", reply_markup=cancel_kb)

def parse_money(s: str) -> Decimal | None:
    s = s.replace(",", ".").strip()
    try:
        v = Decimal(s)
        if v < 0: return None
        return v.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    except Exception:
        return None

@dp.message(OrderFSM.name, F.text)
async def got_name(msg: Message, state: FSMContext):
    await state.update_data(client_name=msg.text.strip())
    await state.set_state(OrderFSM.amount)
    await msg.answer("Введите сумму чека (руб):", reply_markup=cancel_kb)

@dp.message(OrderFSM.amount, F.text)
async def got_amount(msg: Message, state: FSMContext):
    amount = parse_money(msg.text)
    if amount is None:
        return await msg.answer(
            "Нужно число ≥ 0. Введите сумму чека ещё раз:",
            reply_markup=cancel_kb
        )
    await state.update_data(amount_total=amount)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Да"), KeyboardButton(text="Нет")],
                  [KeyboardButton(text="Отмена")]],
        resize_keyboard=True
    )
    await state.set_state(OrderFSM.upsell_flag)
    await msg.answer("Была доп. продажа? (Да/Нет)", reply_markup=kb)

@dp.message(OrderFSM.upsell_flag, F.text.lower().in_(["да","нет"]))
async def got_upsell_flag(msg: Message, state: FSMContext):
    if msg.text.lower() == "да":
        await state.set_state(OrderFSM.upsell_amount)
        return await msg.answer("Введите сумму доп. продажи (руб):", reply_markup=cancel_kb)
    else:
        await state.update_data(upsell_amount=Decimal("0"))
        return await ask_bonus(msg, state)

@dp.message(OrderFSM.upsell_amount, F.text)
async def got_upsell_amount(msg: Message, state: FSMContext):
    v = parse_money(msg.text)
    if v is None:
        return await msg.answer(
            "Нужно число ≥ 0. Введите сумму доп. продажи ещё раз:",
            reply_markup=cancel_kb
        )
    await state.update_data(upsell_amount=v)
    return await ask_bonus(msg, state)

async def ask_bonus(msg: Message, state: FSMContext):
    data = await state.get_data()
    amount = Decimal(str(data["amount_total"]))
    balance = Decimal(str(data.get("bonus_balance", 0)))

    # считаем ограничения
    max_by_rate = (amount * MAX_BONUS_RATE).quantize(Decimal("1"), rounding=ROUND_DOWN)
    max_by_min_cash = (amount - MIN_CASH).quantize(Decimal("1"), rounding=ROUND_DOWN)
    bonus_max = max(Decimal("0"), min(max_by_rate, balance, max_by_min_cash))

    # === Если бонусов нет к списанию — пропускаем шаг ===
    if balance <= 0 or bonus_max <= 0:
        await state.update_data(bonus_max=Decimal("0"), bonus_spent=Decimal("0"), amount_cash=amount)
        await state.set_state(OrderFSM.waiting_payment_method)
        return await msg.answer(
            "Бонусов нет — пропускаем списание.\n"
            f"Оплата деньгами: {amount}\nВыберите способ оплаты:",
            reply_markup=payment_method_kb()
        )

    # иначе — задаём выбор списания
    await state.update_data(bonus_max=bonus_max)
    await state.set_state(OrderFSM.bonus_spend)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Списать 0"), KeyboardButton(text="Списать 50%"), KeyboardButton(text="Списать MAX")],
            [KeyboardButton(text="Другая сумма")],
            [KeyboardButton(text="Отмена")]
        ],
        resize_keyboard=True
    )
    return await msg.answer(f"Можно списать до {bonus_max} бонусов.\nВыберите:", reply_markup=kb)

@dp.message(OrderFSM.bonus_spend, F.text)
async def got_bonus_spend(msg: Message, state: FSMContext):
    data = await state.get_data()
    amount = Decimal(str(data["amount_total"]))
    bonus_max = Decimal(str(data["bonus_max"]))
    choice = msg.text.lower()
    if "50%" in choice:
        spend = (amount * Decimal("0.5")).quantize(Decimal("1"), rounding=ROUND_DOWN)
    elif "max" in choice:
        spend = bonus_max
    elif "0" in choice:
        spend = Decimal("0")
    else:
        await state.set_state(OrderFSM.bonus_custom)
        return await msg.answer(
            "Введите целую сумму бонусов для списания (в рублях), например 300.\n"
            f"Максимум доступно: {bonus_max}.",
            reply_markup=cancel_kb
        )
    if spend > bonus_max:
        return await msg.answer(f"Нельзя списать больше {bonus_max}. Введите сумму не превышающую лимит.")
    cash_payment = amount - spend
    if cash_payment < MIN_CASH:
        return await msg.answer(f"Минимальная оплата деньгами {MIN_CASH}. Уменьшите списание бонусов.")
    await state.update_data(bonus_spent=spend, amount_cash=cash_payment)
    await state.set_state(OrderFSM.waiting_payment_method)
    return await msg.answer(
        f"Оплата деньгами: {cash_payment}\nВыберите способ оплаты:",
        reply_markup=payment_method_kb()
    )


@dp.message(OrderFSM.bonus_custom, F.text)
async def bonus_custom_amount(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip()
    digits = re.sub(r"[^\d]", "", raw)
    if not digits:
        return await msg.answer("Введите целую сумму бонусов (например 300) или нажмите «Отмена».", reply_markup=cancel_kb)
    try:
        spend = Decimal(digits)
    except Exception:
        return await msg.answer("Не удалось распознать сумму. Введите число, например 300.", reply_markup=cancel_kb)

    data = await state.get_data()
    amount = Decimal(str(data["amount_total"]))
    bonus_max = Decimal(str(data["bonus_max"]))
    if spend > bonus_max:
        return await msg.answer(f"Нельзя списать больше {bonus_max}. Введите сумму не превышающую лимит.", reply_markup=cancel_kb)
    cash_payment = amount - spend
    if cash_payment < MIN_CASH:
        return await msg.answer(f"Минимальная оплата деньгами {MIN_CASH}. Уменьшите списание бонусов.", reply_markup=cancel_kb)

    await state.update_data(bonus_spent=spend, amount_cash=cash_payment)
    await state.set_state(OrderFSM.waiting_payment_method)
    return await msg.answer(
        f"Оплата деньгами: {cash_payment}\nВыберите способ оплаты:",
        reply_markup=payment_method_kb()
    )

@dp.message(OrderFSM.waiting_payment_method, F.text)
async def order_pick_method(msg: Message, state: FSMContext):
    method_raw = (msg.text or "").strip()
    method = norm_pay_method_py(method_raw)
    allowed_methods = PAYMENT_METHODS + [GIFT_CERT_LABEL]
    if method not in allowed_methods:
        return await msg.answer("Выберите способ оплаты с клавиатуры.")

    if method == GIFT_CERT_LABEL:
        data = await state.get_data()
        amt_cash = data.get("amount_cash")
        if amt_cash is None:
            return await msg.answer("Сначала введите сумму чека, затем выберите способ оплаты.")
        data["amount_total"] = amt_cash
        data["amount_cash"] = Decimal(0)
        data["payment_method"] = GIFT_CERT_LABEL
        await state.update_data(**data, payment_parts=[{"method": GIFT_CERT_LABEL, "amount": str(amt_cash or Decimal(0))}])
        await msg.answer(
            "Выбран Подарочный сертификат. Сумма чека будет использована как номинал, в кассу поступит 0₽.",
            reply_markup=ReplyKeyboardRemove()
        )
        return await ask_extra_master(msg, state)

    data = await state.get_data()
    amount_cash = Decimal(str(data.get("amount_cash", 0)))
    if data.get("amount_total") is None and data.get("amount_cash") is not None:
        data["amount_total"] = data["amount_cash"]
    data["payment_method"] = method
    payment_parts = [{"method": method, "amount": str(amount_cash)}]
    await state.update_data(payment_method=method, amount_total=data.get("amount_total"), payment_parts=payment_parts)

    await msg.answer("Метод оплаты сохранён.", reply_markup=ReplyKeyboardRemove())

    if method == "р/с":
        return await ask_extra_master(msg, state)
    return await _prompt_payment_split(msg, state)


async def _prompt_payment_split(msg: Message, state: FSMContext):
    data = await state.get_data()
    parts = data.get("payment_parts") or []
    if not parts:
        return await ask_extra_master(msg, state)
    try:
        primary_amount = Decimal(str(parts[0].get("amount", "0")))
    except Exception:
        primary_amount = Decimal(0)
    if primary_amount <= 0:
        return await ask_extra_master(msg, state)
    await state.set_state(OrderFSM.payment_split_prompt)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Да"), KeyboardButton(text="Нет")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer(
        f"Добавить способ оплаты?\nОстаток по первому способу: {format_money(primary_amount)}₽",
        reply_markup=kb,
    )


def _payment_parts_from_state(data: Mapping[str, Any]) -> list[dict[str, str]]:
    parts = data.get("payment_parts") or []
    if not isinstance(parts, list):
        return []
    normalized: list[dict[str, str]] = []
    for entry in parts:
        if not isinstance(entry, Mapping):
            continue
        method = entry.get("method")
        amount = str(entry.get("amount", "0"))
        normalized.append({"method": method, "amount": amount})
    return normalized


async def _fetch_order_payment_parts(conn: asyncpg.Connection, order_ids: Sequence[int]) -> dict[int, list[dict[str, str]]]:
    if not order_ids:
        return {}
    rows = await conn.fetch(
        """
        SELECT order_id, method, amount
        FROM order_payments
        WHERE order_id = ANY($1::int[])
        ORDER BY order_id, id
        """,
        order_ids,
    )
    result: dict[int, list[dict[str, str]]] = {}
    for row in rows:
        result.setdefault(row["order_id"], []).append(
            {"method": row["method"], "amount": str(row["amount"] or "0")}
        )
    return result


@dp.message(OrderFSM.payment_split_prompt, F.text)
async def order_payment_split_prompt(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice == "отмена":
        return await cancel_order(msg, state)
    if choice in {"нет", "не"}:
        return await ask_extra_master(msg, state)
    if choice in {"да", "добавить", "ага", "+"}:
        data = await state.get_data()
        parts = _payment_parts_from_state(data)
        if not parts:
            return await ask_extra_master(msg, state)
        available = Decimal(str(parts[0].get("amount", "0")))
        if available <= 0:
            return await ask_extra_master(msg, state)
        await state.set_state(OrderFSM.payment_split_amount)
        kb = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        return await msg.answer(
            f"Введите сумму второго способа (не более {format_money(available)}₽):",
            reply_markup=kb,
        )
    return await msg.answer("Ответьте «Да» или «Нет».", reply_markup=ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Да"), KeyboardButton(text="Нет")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    ))


@dp.message(OrderFSM.payment_split_amount, F.text)
async def order_payment_split_amount(msg: Message, state: FSMContext):
    txt = (msg.text or "").strip()
    lower = txt.lower()
    if lower == "отмена":
        return await cancel_order(msg, state)
    if lower == "назад":
        return await _prompt_payment_split(msg, state)
    amount = parse_money(txt)
    if amount is None or amount <= 0:
        return await msg.answer("Введите положительную сумму (например 1500).")
    data = await state.get_data()
    parts = _payment_parts_from_state(data)
    if not parts:
        return await ask_extra_master(msg, state)
    available = Decimal(str(parts[0].get("amount", "0")))
    if amount > available:
        return await msg.answer(f"Нельзя указать больше {format_money(available)}₽.")
    await state.update_data(pending_payment_amount=str(amount))
    await state.set_state(OrderFSM.payment_split_method)
    method_kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=label)] for label in PAYMENT_METHODS if label != "р/с"
        ] + [[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Выберите способ оплаты для указанной суммы:", reply_markup=method_kb)


@dp.message(OrderFSM.payment_split_method, F.text)
async def order_payment_split_method(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip()
    lower = choice.lower()
    if lower == "отмена":
        return await cancel_order(msg, state)
    if lower == "назад":
        await state.set_state(OrderFSM.payment_split_amount)
        return await msg.answer("Введите сумму второго способа:", reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        ))
    method = norm_pay_method_py(choice)
    if method not in PAYMENT_METHODS or method == "р/с":
        return await msg.answer("Можно выбрать только наличные или карту.", reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text=m)] for m in PAYMENT_METHODS if m != "р/с"
            ] + [[KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")]],
            resize_keyboard=True,
            one_time_keyboard=True,
        ))
    data = await state.get_data()
    pending_amount = Decimal(str(data.get("pending_payment_amount") or "0"))
    if pending_amount <= 0:
        return await _prompt_payment_split(msg, state)
    parts = _payment_parts_from_state(data)
    if not parts:
        parts = [{"method": method, "amount": str(pending_amount)}]
    else:
        base_amount = Decimal(str(parts[0].get("amount", "0")))
        new_base = base_amount - pending_amount
        if new_base < Decimal("0"):
            return await msg.answer("Сумма превышает доступный остаток. Введите значение заново.")
        parts[0]["amount"] = str(new_base)
        parts.append({"method": method, "amount": str(pending_amount)})
    await state.update_data(payment_parts=parts, pending_payment_amount=None)
    try:
        remainder = Decimal(str(parts[0].get("amount", "0")))
    except Exception:
        remainder = Decimal(0)
    if remainder <= 0:
        return await ask_extra_master(msg, state)
    return await _prompt_payment_split(msg, state)


async def ensure_primary_master_info(state: FSMContext, tg_user_id: int) -> tuple[int, str]:
    data = await state.get_data()
    master_id = data.get("primary_master_id")
    master_name = data.get("primary_master_name")
    if master_id and master_name:
        return master_id, master_name
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, COALESCE(first_name,'') AS first_name, COALESCE(last_name,'') AS last_name "
            "FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1",
            tg_user_id,
        )
    if not row:
        raise RuntimeError("Не удалось определить мастера в таблице staff.")
    name = _format_staff_name(row)
    await state.update_data(primary_master_id=row["id"], primary_master_name=name)
    return int(row["id"]), name


async def ask_extra_master(msg: Message, state: FSMContext):
    primary_id, primary_name = await ensure_primary_master_info(state, msg.from_user.id)
    data = await state.get_data()
    extras = data.get("extra_masters") or []
    await state.update_data(extra_masters=extras)
    current_total = 1 + len(extras)
    if current_total >= MAX_ORDER_MASTERS:
        await msg.answer("Достигнуто максимальное число мастеров для заказа.", reply_markup=ReplyKeyboardRemove())
        return await proceed_order_finalize(msg, state)
    selected_names = ", ".join([primary_name] + [m["name"] for m in extras])
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Добавить мастера")],
            [KeyboardButton(text="Нет")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
    )
    await state.set_state(OrderFSM.add_more_masters)
    return await msg.answer(
        "Добавить ещё мастера? (максимум 5 на заказ)\n"
        f"Текущие: {selected_names}",
        reply_markup=kb,
    )


async def _prompt_pick_extra_master(msg: Message, state: FSMContext):
    data = await state.get_data()
    extras = data.get("extra_masters") or []
    primary_id, _ = await ensure_primary_master_info(state, msg.from_user.id)
    exclude_ids = [primary_id] + [m["id"] for m in extras]
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, COALESCE(first_name,'') AS first_name, COALESCE(last_name,'') AS last_name
            FROM staff
            WHERE role='master' AND is_active
              AND NOT (id = ANY($1::int[]))
            ORDER BY first_name, last_name, id
            """,
            exclude_ids if exclude_ids else [0],
        )
    if not rows:
        await msg.answer("Нет доступных мастеров для добавления.", reply_markup=ReplyKeyboardRemove())
        return await ask_extra_master(msg, state)
    lines = ["Доступные мастера (введите ID из списка):"]
    for row in rows[:40]:
        lines.append(f"{row['id']}: {_format_staff_name(row)}")
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="-")], [KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
    )
    await state.set_state(OrderFSM.pick_extra_master)
    return await msg.answer("\n".join(lines), reply_markup=kb)


@dp.message(OrderFSM.add_more_masters, F.text)
async def handle_add_more_masters(msg: Message, state: FSMContext):
    choice = (msg.text or "").strip().lower()
    if choice in {"нет", "дальше", "далее", "продолжить"}:
        await msg.answer("Ок, оставляем текущий состав мастеров.", reply_markup=ReplyKeyboardRemove())
        return await proceed_order_finalize(msg, state)
    if "добав" in choice:
        return await _prompt_pick_extra_master(msg, state)
    if choice == "отмена":
        return await cancel_order(msg, state)
    return await msg.answer("Ответьте «Добавить мастера» или «Нет».")


@dp.message(OrderFSM.pick_extra_master, F.text)
async def pick_extra_master(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip()
    if raw.lower() == "отмена":
        return await cancel_order(msg, state)
    if raw in {"-", "нет"}:
        return await ask_extra_master(msg, state)
    try:
        master_id = int(raw)
    except ValueError:
        return await msg.answer("Введите ID мастера числом или '-' чтобы пропустить.")

    data = await state.get_data()
    extras = data.get("extra_masters") or []
    existing_ids = {m["id"] for m in extras}
    primary_id, _ = await ensure_primary_master_info(state, msg.from_user.id)
    if master_id == primary_id or master_id in existing_ids:
        return await msg.answer("Этот мастер уже добавлен. Введите другой ID.")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, COALESCE(first_name,'') AS first_name, COALESCE(last_name,'') AS last_name
            FROM staff
            WHERE id=$1 AND role='master' AND is_active
            """,
            master_id,
        )
    if not row:
        return await msg.answer("Мастер с таким ID не найден или не активен.")
    extras.append({"id": row["id"], "name": _format_staff_name(row)})
    await state.update_data(extra_masters=extras)
    await msg.answer(f"Добавлен мастер: {_format_staff_name(row)}", reply_markup=ReplyKeyboardRemove())
    return await ask_extra_master(msg, state)


def _format_pending_wire_comment(comment: str | None) -> str:
    base = (comment or "").strip()
    marker = "ожидаем заказ"
    if marker in base.lower():
        return base or "Ожидаем заказ"
    return f"{base} (ожидаем заказ)" if base else "Ожидаем заказ"


async def _mark_wire_entry_pending(entry_id: int | None, comment: str | None) -> None:
    if not entry_id:
        return
    await pool.execute(
        """
        UPDATE cashbook_entries
        SET awaiting_order = TRUE,
            comment = $2
        WHERE id = $1
        """,
        entry_id,
        _format_pending_wire_comment(comment),
    )


async def _ensure_pending_wire_on_abort(state: FSMContext) -> None:
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    entry_id = ctx.get("entry_id")
    if entry_id:
        await _mark_wire_entry_pending(entry_id, ctx.get("comment"))


async def _exit_wire_link_pending(msg: Message, state: FSMContext, custom_text: str | None = None):
    ctx = (await state.get_data()).get("wire_link_context") or {}
    await _mark_wire_entry_pending(ctx.get("entry_id"), ctx.get("comment"))
    await state.clear()
    await state.set_state(AdminMenuFSM.root)
    await msg.answer(
        custom_text
        or "Оплата помечена как ожидающая заказа. Привяжите её позже через «Привязать» или /link_payment.",
        reply_markup=admin_root_kb(),
    )


async def _fetch_orders_waiting_wire(limit: int = 30) -> list[asyncpg.Record]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT o.id,
                   o.client_id,
                   o.amount_total,
                   o.created_at,
                   o.awaiting_wire_payment,
                   COALESCE(c.full_name,'') AS client_name,
                   COALESCE(c.phone,'') AS phone,
                   COALESCE(c.address,'') AS address
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.awaiting_wire_payment
            ORDER BY o.created_at DESC
            LIMIT $1
            """,
            limit,
        )
    return rows


def _format_wire_order_line(row: Mapping[str, Any], *, reveal_phone: bool = False, include_address: bool = False) -> str:
    created_local = row["created_at"].astimezone(MOSCOW_TZ)
    amount = format_money(Decimal(row["amount_total"] or 0))
    name = (row.get("client_name") or "Клиент").strip() or "Клиент"
    phone = (row.get("phone") or "").strip()
    phone_part = phone if (reveal_phone and phone) else mask_phone_last4(phone) if phone else ""
    address = (row.get("address") or "").strip()
    base = f"#{row['id']}: {created_local:%d.%m %H:%M} — {amount}₽ — {name}"
    if phone_part:
        base += f" ({phone_part})"
    if include_address and address:
        base += f" — {address}"
    return base


async def _prompt_wire_order_selection(msg: Message, state: FSMContext) -> bool:
    rows = await _fetch_orders_waiting_wire()
    if not rows:
        return False
    lines = ["Заказы, ожидающие оплату по р/с:"]
    for row in rows:
        lines.append(_format_wire_order_line(row))
    await msg.answer("\n".join(lines))
    await state.set_state(WireLinkFSM.waiting_order)
    kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Обновить список")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await msg.answer("Введите номер заказа из списка (или «Отмена»):", reply_markup=kb)
    return True


async def _load_order_masters(conn: asyncpg.Connection, order_id: int) -> list[dict]:
    rows = await conn.fetch(
        """
        SELECT om.master_id,
               COALESCE(s.first_name,'') AS first_name,
               COALESCE(s.last_name,'') AS last_name
        FROM order_masters om
        JOIN staff s ON s.id = om.master_id
        WHERE om.order_id = $1
        ORDER BY om.master_id
        """,
        order_id,
    )
    if not rows:
        row = await conn.fetchrow("SELECT master_id FROM orders WHERE id=$1", order_id)
        if not row or row["master_id"] is None:
            return []
        staff = await conn.fetchrow(
            "SELECT id, COALESCE(first_name,'') AS first_name, COALESCE(last_name,'') AS last_name "
            "FROM staff WHERE id=$1",
            row["master_id"],
        )
        if not staff:
            return []
        return [{"id": staff["id"], "name": _format_staff_name(staff)}]
    return [{"id": r["master_id"], "name": _format_staff_name(r)} for r in rows]


@dp.message(WireLinkFSM.waiting_order, F.text)
async def wire_link_pick_order(msg: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("link_message"):
        return
    raw = (msg.text or "").strip().lower()
    if raw in {"отмена", "cancel"}:
        return await _exit_wire_link_pending(msg, state)
    if raw in {"обновить список", "обновить", "список"}:
        if not await _prompt_wire_order_selection(msg, state):
            await _exit_wire_link_pending(
                msg,
                state,
                custom_text="Нет заказов, ожидающих оплату. Оплата помечена как ожидающая заказа.",
            )
        return
    try:
        order_id = int((msg.text or "").strip())
    except ValueError:
        return await msg.answer("Номер заказа должен быть числом. Введите корректный номер или «Обновить список».")

    async with pool.acquire() as conn:
        order = await conn.fetchrow(
            """
            SELECT o.id,
                   o.client_id,
                   o.amount_total,
                   o.awaiting_wire_payment,
                   o.created_at,
                   COALESCE(c.full_name,'') AS client_name,
                   COALESCE(c.phone,'') AS phone
            FROM orders o
            LEFT JOIN clients c ON c.id = o.client_id
            WHERE o.id = $1
            """,
            order_id,
        )
        if not order or not order["awaiting_wire_payment"]:
            return await msg.answer("Этот заказ уже оплачен или недоступен для привязки. Введите другой номер или «Обновить список».")
        masters = await _load_order_masters(conn, order_id)
    if not masters:
        return await msg.answer("У заказа нет мастеров. Добавьте их в заказ и попробуйте снова.")

    ctx = (await state.get_data()).get("wire_link_context") or {}
    ctx.update(
        {
            "order_id": order_id,
            "masters": masters,
            "master_index": 0,
            "master_payments": [],
            "order_amount": str(order["amount_total"] or 0),
            "order_comment": f"{(order['client_name'] or 'Клиент').strip()} {mask_phone_last4(order['phone'])}",
            "client_id": order["client_id"],
        }
    )
    await state.update_data(wire_link_context=ctx)
    await state.set_state(WireLinkFSM.waiting_master_amount)
    created_local = order["created_at"].astimezone(MOSCOW_TZ)
    await msg.answer(
        f"Заказ #{order_id} от {created_local:%d.%m %H:%M}. Клиент: {ctx['order_comment'].strip()}.\n"
        f"Сумма по заказу: {format_money(Decimal(order['amount_total'] or 0))}₽.\n"
        "Введите базовую оплату для каждого мастера.",
    )
    await _prompt_next_wire_master(msg, state)


@dp.message(WireLinkFSM.waiting_master_amount, F.text)
async def wire_link_master_amount(msg: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("link_message"):
        return
    raw = (msg.text or "").strip().lower()
    if raw == "отмена":
        await _exit_wire_link_pending(msg, state)
        return
    if raw == "назад":
        ctx = (await state.get_data()).get("wire_link_context") or {}
        ctx.pop("order_id", None)
        ctx.pop("masters", None)
        ctx.pop("master_payments", None)
        ctx.pop("master_index", None)
        await state.update_data(wire_link_context=ctx)
        if not await _prompt_wire_order_selection(msg, state):
            await _exit_wire_link_pending(
                msg,
                state,
                custom_text="Нет заказов для привязки. Оплата помечена как ожидающая заказа.",
            )
        return
    txt = (msg.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        amount = Decimal(txt)
    except Exception:
        return await msg.answer("Введите сумму числом (например 1500).")
    if amount < 0:
        return await msg.answer("Сумма не может быть отрицательной.")
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    masters = ctx.get("masters") or []
    idx = ctx.get("master_index", 0)
    if idx >= len(masters):
        return await msg.answer("Все мастера уже обработаны. Ожидайте завершения.")
    payments = ctx.get("master_payments") or []
    payments.append(str(amount))
    ctx["master_payments"] = payments
    ctx["master_index"] = idx + 1
    await state.update_data(wire_link_context=ctx)
    await _prompt_next_wire_master(msg, state)


async def _prompt_next_wire_master(msg: Message, state: FSMContext):
    ctx = (await state.get_data()).get("wire_link_context") or {}
    masters = ctx.get("masters") or []
    idx = ctx.get("master_index", 0)
    if idx >= len(masters):
        return await _finalize_wire_link_flow(msg, state)
    master = masters[idx]
    await msg.answer(
        f"Введите оплату (база) для {master['name']} (руб):",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Назад"), KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        ),
    )


async def _finalize_wire_link_flow(msg: Message, state: FSMContext):
    data = await state.get_data()
    ctx = data.get("wire_link_context") or {}
    entry_id = ctx.get("entry_id")
    order_id = ctx.get("order_id")
    masters = ctx.get("masters") or []
    payments = ctx.get("master_payments") or []
    amount = ctx.get("amount")
    comment = ctx.get("comment") or ""
    if not entry_id or not order_id or not masters or len(masters) != len(payments):
        await state.clear()
        await state.set_state(AdminMenuFSM.root)
        return await msg.answer("Не удалось привязать оплату: неполные данные.", reply_markup=admin_root_kb())
    async with pool.acquire() as conn:
        amount_dec = await _apply_wire_link(
            conn,
            entry_id=entry_id,
            order_id=order_id,
            masters=masters,
            payments=payments,
            amount=amount,
            comment=comment,
        )
    await msg.answer(
        f"Оплата по заказу #{order_id} на сумму {format_money(amount_dec)}₽ привязана. Зарплата мастерам обновлена.",
        reply_markup=admin_root_kb(),
    )
    await state.clear()
    await state.set_state(AdminMenuFSM.root)


async def _apply_wire_link(
    conn: asyncpg.Connection,
    *,
    entry_id: int,
    order_id: int,
    masters: list[dict],
    payments: list[str],
    amount: Decimal | str | None,
    comment: str | None = None,
) -> Decimal:
    try:
        amount_dec = Decimal(str(amount))
    except Exception:
        amount_dec = Decimal("0")
    order_row = await conn.fetchrow(
        "SELECT client_id FROM orders WHERE id=$1",
        order_id,
    )
    await conn.execute(
        """
        DELETE FROM cashbook_entries
        WHERE order_id = $1
          AND kind = 'income'
          AND method = 'р/с'
          AND id <> $2
        """,
        order_id,
        entry_id,
    )
    await conn.execute(
        """
        UPDATE cashbook_entries
        SET order_id = $1,
            comment = $2,
            awaiting_order = FALSE
        WHERE id = $3
        """,
        order_id,
        f"Поступление по заказу #{order_id}",
        entry_id,
    )
    await conn.execute(
        """
        UPDATE orders
        SET amount_total=$1,
            amount_cash=0,
            awaiting_wire_payment = FALSE
        WHERE id=$2
        """,
        amount_dec,
        order_id,
    )
    for master, base_amount in zip(masters, payments):
        base_dec = Decimal(str(base_amount))
        await conn.execute(
            """
            UPDATE payroll_items
            SET base_pay = $1,
                upsell_pay = 0,
                total_pay = $1 + fuel_pay,
                calc_info = COALESCE(calc_info, '{}'::jsonb) || jsonb_build_object('wire_manual', true)
            WHERE order_id = $2 AND master_id = $3
            """,
            base_dec,
            order_id,
            master["id"],
        )
    if order_row and order_row["client_id"]:
        await _enqueue_wire_payment_received(conn, client_id=int(order_row["client_id"]), amount=amount_dec)
    return amount_dec


async def _unlink_wire_entry(conn: asyncpg.Connection, *, entry_id: int) -> int | None:
    """Откатить привязку перевода, когда её транзакцию удалили (решение владельца 2026-10-05).

    Обратная сторона `_apply_wire_link`: заказ снова «ждёт оплату по счёту»,
    сумма и наличные — как до привязки, у мастеров база и доплата 0, бензин
    остаётся. Прежние значения лежат в `calc_info` зарплаты (`base_amount`,
    `cash_payment`), их и возвращаем; нет их — 1 ₽, так заводится любой заказ
    по счёту. Вызывать внутри транзакции удаления, после пометки записи.
    Возвращает номер откатанного заказа или None, если откатывать нечего:
    запись не поступление по р/с, не привязана, заказ не по счёту либо у него
    есть ещё одна живая привязанная оплата.
    """
    entry = await conn.fetchrow(
        "SELECT order_id, kind, method FROM cashbook_entries WHERE id=$1", entry_id)
    if not entry or entry["order_id"] is None:
        return None
    if entry["kind"] != "income" or entry["method"] != "р/с":
        return None
    order_id = int(entry["order_id"])
    order = await conn.fetchrow("SELECT payment_method FROM orders WHERE id=$1", order_id)
    if not order or (order["payment_method"] or "").strip().lower() not in {"р/с", "расчетный", "расчётный"}:
        return None
    other_live = await conn.fetchval(
        """
        SELECT 1 FROM cashbook_entries
        WHERE order_id=$1 AND kind='income' AND method='р/с'
          AND COALESCE(is_deleted, false)=FALSE AND id<>$2
        LIMIT 1
        """,
        order_id, entry_id,
    )
    if other_live:
        return None

    before = await conn.fetchrow(
        """
        SELECT calc_info->>'base_amount' AS base_amount,
               calc_info->>'cash_payment' AS cash_payment
        FROM payroll_items WHERE order_id=$1 AND calc_info ? 'base_amount'
        ORDER BY id LIMIT 1
        """,
        order_id,
    )
    amount_total = Decimal(before["base_amount"]) if before and before["base_amount"] else Decimal("1")
    amount_cash = Decimal(before["cash_payment"]) if before and before["cash_payment"] else amount_total
    await conn.execute(
        """
        UPDATE orders
        SET amount_total=$1, amount_cash=$2, awaiting_wire_payment=TRUE
        WHERE id=$3
        """,
        amount_total, amount_cash, order_id,
    )
    await conn.execute(
        """
        UPDATE payroll_items
        SET base_pay=0, upsell_pay=0, total_pay=fuel_pay,
            calc_info=COALESCE(calc_info, '{}'::jsonb) - 'wire_manual'
        WHERE order_id=$1
        """,
        order_id,
    )
    return order_id


async def _ensure_address_before_confirm(msg: Message, state: FSMContext):
    await state.set_state(OrderFSM.confirm)
    return await show_confirm(msg, state)


async def proceed_order_finalize(msg: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("birthday"):
        return await _ensure_address_before_confirm(msg, state)

    await state.set_state(OrderFSM.maybe_bday)
    return await msg.answer(
        "Если знаете ДР клиента, введите ДД.ММ (или '-' чтобы пропустить):",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="-")], [KeyboardButton(text="Отмена")]],
            resize_keyboard=True
        )
    )


@dp.message(OrderFSM.maybe_bday, F.text)
async def got_bday(msg: Message, state: FSMContext):
    val = msg.text.strip()
    if val != "-" and not re.fullmatch(r"\d{2}\.\d{2}", val):
        return await msg.answer("Формат ДР: ДД.MM (например 05.11) или '-' чтобы пропустить")
    if val != "-":
        d, m = map(int, val.split("."))
        await state.update_data(new_birthday=date(2000, m, d))
    return await _ensure_address_before_confirm(msg, state)


async def show_confirm(msg: Message, state: FSMContext):
    data = await state.get_data()
    amount = Decimal(str(data["amount_total"]))
    upsell = Decimal(str(data.get("upsell_amount", 0)))
    bonus_spent = Decimal(str(data.get("bonus_spent", 0)))
    cash_payment = Decimal(str(data["amount_cash"]))
    payment_method = data.get("payment_method")
    base_calc_amount = amount
    payment_method = data.get("payment_method")
    bonus_earned = Decimal("0")
    if payment_method != "р/с":
        bonus_earned = qround_ruble(cash_payment * BONUS_RATE)
    base_pay = Decimal("0")
    upsell_pay = Decimal("0")
    total_pay = FUEL_PAY
    if payment_method != "р/с":
        base_pay = qround_ruble(base_calc_amount * (MASTER_PER_3000 / Decimal(3000)))
        if base_pay < Decimal("1000"):
            base_pay = Decimal("1000")
        upsell_pay = qround_ruble(upsell * (UPSELL_PER_3000 / Decimal(3000)))
        total_pay = base_pay + FUEL_PAY + upsell_pay
    await state.update_data(bonus_earned=int(bonus_earned), base_pay=base_pay, upsell_pay=upsell_pay, fuel_pay=FUEL_PAY, total_pay=total_pay)
    primary_master_id, primary_master_name = await ensure_primary_master_info(state, msg.from_user.id)
    master_entries: list[dict[str, Any]] = [{"id": primary_master_id, "name": primary_master_name}]
    for extra in data.get("extra_masters") or []:
        master_entries.append({"id": extra["id"], "name": extra["name"]})
    share_count = len(master_entries)
    if share_count <= 0:
        share_count = 1
    base_shares = _split_amount(base_pay, share_count)
    upsell_shares = _split_amount(upsell_pay, share_count)
    share_fraction = Decimal("1") / share_count
    for idx, entry in enumerate(master_entries):
        entry["base_pay"] = base_shares[idx]
        entry["upsell_pay"] = upsell_shares[idx]
        entry["fuel_pay"] = FUEL_PAY
        entry["total_pay"] = base_shares[idx] + upsell_shares[idx] + FUEL_PAY
        entry["share_fraction"] = share_fraction
    await state.update_data(master_shares=master_entries)
    name = data.get("client_name") or "Без имени"
    bday_text = data.get("birthday") or data.get("new_birthday") or "—"
    masters_summary = "\n".join(
        [
            f"👷 {entry['name']}: {entry['total_pay']} (база {entry['base_pay']} + бензин {entry['fuel_pay']} + доп {entry['upsell_pay']})"
            for entry in master_entries
        ]
    )
    payment_parts = _payment_parts_from_state(data)
    payment_breakdown = _format_payment_parts(payment_parts)
    payment_line = f"💳 Оплата деньгами: {format_money(cash_payment)}₽"
    if payment_breakdown:
        payment_line += f" ({payment_breakdown})"
    text = (
        f"Проверьте:\n"
        f"👤 {name}\n"
        f"📞 {data['phone_in']}\n"
    )
    if data.get("calendar_event_id"):
        # Задача 9 ТЗ «цепочка заказа» (2026-09-22): запись выбрана — мастер
        # видит, к какому адресу привязывается заказ.
        text += f"📍 из календаря: {data.get('calendar_address') or '—'}\n"
    text += (
        f"💈 Чек: {amount} (доп: {upsell})\n"
        f"{payment_line}\n"
        f"🎁 Списано бонусов: {bonus_spent}\n"
        f"➕ Начислить бонусов: {int(bonus_earned)}\n"
        f"🎂 ДР: {bday_text}\n"
        f"{masters_summary}\n\n"
    )
    if payment_method == "р/с":
        text += "💼 Оплата по р/с — зарплата будет начислена после поступления средств.\n\n"
    text += "Отправьте 'подтвердить' или 'отмена'"
    await msg.answer(
        text,
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="подтвердить")],
                [KeyboardButton(text="отмена")],
            ],
            resize_keyboard=True,
        ),
    )

@dp.message(OrderFSM.confirm, F.text.lower() == "отмена")
async def cancel_order(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("Отменено.", reply_markup=master_kb)


@dp.message(OrderFSM.confirm, F.text.lower() == "подтвердить")
async def commit_order(msg: Message, state: FSMContext):
    data = await state.get_data()
    phone_in = data["phone_in"]
    amount_cash = Decimal(str(data.get("amount_cash") or 0))
    raw_total = data.get("amount_total")
    if raw_total is None:
        raw_total = amount_cash
    amount_total = Decimal(str(raw_total))
    payment_method = data.get("payment_method")
    is_wire_payment = payment_method == "р/с"
    upsell = Decimal(str(data.get("upsell_amount", 0)))
    bonus_spent = int(Decimal(str(data.get("bonus_spent", 0))))
    cash_payment = amount_cash
    bonus_earned = int(Decimal(str(data["bonus_earned"])))
    base_pay = Decimal(str(data["base_pay"]))
    upsell_pay = Decimal(str(data["upsell_pay"]))
    fuel_pay = Decimal(str(data["fuel_pay"]))
    total_pay = Decimal(str(data["total_pay"]))
    order_created_local = datetime.now(MOSCOW_TZ)
    order_created_utc = order_created_local.astimezone(timezone.utc)
    order_bonus_expires_utc = (order_created_local + timedelta(days=365)).astimezone(timezone.utc)
    name = data.get("client_name")
    new_bday = data.get("new_birthday")  # date|None
    # Задача 9 ТЗ «цепочка заказа» (2026-09-22): связка со стороны записи
    # календаря, если мастер её выбрал (или она была одна).
    calendar_event_id = data.get("calendar_event_id")
    deal_lead_id = data.get("deal_lead_id")
    client_birthday_val: date | None = data.get("birthday")
    if isinstance(client_birthday_val, str):
        client_birthday_val = parse_birthday_str(client_birthday_val)
    payment_parts_data = _payment_parts_from_state(data)
    if not payment_parts_data:
        payment_parts_data = [{"method": payment_method, "amount": str(cash_payment)}]

    order_id: int | None = None
    master_display_name: str | None = None
    master_db_id: int | None = None
    client_full_name_val: str | None = None
    client_phone_val: str | None = phone_in
    order_address_val: str | None = None
    client_display_masked: str | None = None
    notify_label: str | None = None
    street_label: str | None = None

    await msg.answer("⏳ Провожу заказ…")

    async with pool.acquire() as conn:
        async with conn.transaction():
            client = await conn.fetchrow(
                "INSERT INTO clients (full_name, phone, bonus_balance, birthday, status) "
                "VALUES ($1, $2, 0, $3, 'client') "
                "ON CONFLICT (phone) DO UPDATE SET "
                "  full_name = COALESCE(EXCLUDED.full_name, clients.full_name), "
                "  birthday  = COALESCE(EXCLUDED.birthday, clients.birthday), "
                "  status='client' "
                "RETURNING id, bonus_balance, full_name, phone, birthday",
                name, phone_in, new_bday
            )
            client_id = client["id"]
            client_full_name_val = (client["full_name"] or name or "").strip() or None
            client_phone_val = client["phone"] or phone_in
            client_birthday_val = client.get("birthday") or client_birthday_val or new_bday
            current_bonus_balance = int(client.get("bonus_balance") or 0)

            order = await conn.fetchrow(
                "INSERT INTO orders (client_id, master_id, phone_digits, amount_total, amount_cash, amount_upsell, "
                " bonus_spent, bonus_earned, payment_method, address, calendar_event_id, deal_lead_id) "
                "VALUES ($1, "
                "       (SELECT id FROM staff WHERE tg_user_id=$2 AND is_active LIMIT 1), "
                "       regexp_replace($3,'[^0-9]+','','g'), $4, $5, $6, $7, $8, $9, $10, $11, $12) "
                "RETURNING id, master_id",
                client_id, msg.from_user.id, phone_in, amount_total, cash_payment, upsell,
                bonus_spent, bonus_earned, payment_method, order_address_val,
                calendar_event_id, deal_lead_id,
            )
            order_id = order["id"]
            master_db_id = order["master_id"]
            if is_wire_payment:
                await conn.execute(
                    "UPDATE orders SET awaiting_wire_payment = TRUE WHERE id=$1",
                    order_id,
                )

            await conn.execute(
                "INSERT INTO staff(tg_user_id, role, is_active) "
                "VALUES ($1,'master',true) ON CONFLICT (tg_user_id) DO UPDATE SET is_active=true",
                msg.from_user.id
            )

            if master_db_id is None:
                master_db_id = await conn.fetchval(
                    "SELECT id FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1",
                    msg.from_user.id,
                )
                if master_db_id is not None:
                    await conn.execute(
                        "UPDATE orders SET master_id=$1 WHERE id=$2",
                        master_db_id,
                        order_id,
                    )

            if master_db_id is not None:
                master_row = await conn.fetchrow(
                    "SELECT COALESCE(first_name,'') AS first_name, COALESCE(last_name,'') AS last_name "
                    "FROM staff WHERE id=$1",
                    master_db_id,
                )
                if master_row:
                    master_display_name = f"{master_row['first_name']} {master_row['last_name']}".strip() or None

            if bonus_spent > 0:
                await conn.execute(
                    """
                    INSERT INTO bonus_transactions (client_id, delta, reason, order_id, created_at, happened_at)
                    VALUES ($1, $2, 'spend', $3, $4, $4)
                    """,
                    client_id,
                    -bonus_spent,
                    order_id,
                    order_created_utc,
                )
                current_bonus_balance -= bonus_spent
                await _enqueue_bonus_change(
                    conn,
                    client_id=client_id,
                    delta=-bonus_spent,
                    balance_after=current_bonus_balance,
                )
            if bonus_earned > 0 and not is_wire_payment:
                await conn.execute(
                    """
                    INSERT INTO bonus_transactions (client_id, delta, reason, order_id, created_at, happened_at, expires_at)
                    VALUES ($1, $2, 'accrual', $3, $4, $4, $5)
                    """,
                    client_id,
                    bonus_earned,
                    order_id,
                    order_created_utc,
                    order_bonus_expires_utc,
                )
                current_bonus_balance += bonus_earned
                await _enqueue_bonus_change(
                    conn,
                    client_id=client_id,
                    delta=bonus_earned,
                    balance_after=current_bonus_balance,
                )

            master_shares = data.get("master_shares")
            if not master_shares:
                master_shares = [{
                    "id": int(master_db_id),
                    "name": master_display_name or "Мастер",
                    "base_pay": base_pay,
                    "upsell_pay": upsell_pay,
                    "fuel_pay": fuel_pay,
                    "total_pay": total_pay,
                    "share_fraction": Decimal("1"),
                }]
            for entry in master_shares:
                share_fraction = Decimal(str(entry.get("share_fraction", Decimal("1"))))
                entry_base = Decimal(str(entry.get("base_pay", 0)))
                entry_upsell = Decimal(str(entry.get("upsell_pay", 0)))
                entry_fuel = Decimal(str(entry.get("fuel_pay", FUEL_PAY)))
                entry_total = Decimal(str(entry.get("total_pay", entry_base + entry_fuel + entry_upsell)))
                await conn.execute(
                    """
                    INSERT INTO order_masters (order_id, master_id, share_fraction, fuel_pay)
                    VALUES ($1, $2, $3, $4)
                    """,
                    order_id,
                    int(entry["id"]),
                    share_fraction,
                    entry_fuel,
                )
                await conn.execute(
                    "INSERT INTO payroll_items (order_id, master_id, base_pay, fuel_pay, upsell_pay, total_pay, calc_info) "
                    "VALUES ($1, $2, $3, $4, $5, $6, "
                    "        jsonb_build_object('base_amount', to_jsonb(($7)::numeric), 'cash_payment', to_jsonb(($8)::numeric), 'share', to_jsonb(($9)::numeric), 'rules', '1000/3000 + 150 + 500/3000'))",
                    order_id,
                    int(entry["id"]),
                    entry_base,
                    entry_fuel,
                    entry_upsell,
                    entry_total,
                    amount_total,
                    cash_payment,
                    share_fraction,
                )
            payment_rows: list[tuple[str, Decimal]] = []
            total_parts_amount = Decimal("0")
            for entry in payment_parts_data:
                method_label = norm_pay_method_py(entry.get("method") or payment_method)
                try:
                    amount_value = Decimal(str(entry.get("amount", "0")))
                except Exception:
                    amount_value = Decimal(0)
                if amount_value <= 0:
                    continue
                payment_rows.append((method_label, amount_value))
                total_parts_amount += amount_value
            if not payment_rows:
                payment_rows.append((payment_method, cash_payment))
                total_parts_amount = cash_payment
            if total_parts_amount != cash_payment:
                diff = (cash_payment - total_parts_amount).quantize(Decimal("0.01"))
                method_label, amount_value = payment_rows[0]
                payment_rows[0] = (method_label, amount_value + diff)
            for method_label, amount_value in payment_rows:
                await conn.execute(
                    """
                    INSERT INTO order_payments (order_id, method, amount, created_at)
                    VALUES ($1, $2, $3, NOW())
                    """,
                    order_id,
                    method_label,
                    amount_value,
                )
            non_wire_entries = [(label, amount_value) for label, amount_value in payment_rows if label != "р/с" and amount_value > 0]

            street_label = extract_street(order_address_val)
            base_name_for_label = (client_full_name_val or name or "Клиент").strip() or "Клиент"
            masked_phone = mask_phone_last4(client_phone_val)
            client_display_masked = f"{base_name_for_label} {masked_phone}".strip()
            if street_label:
                notify_label = street_label
            else:
                notify_label = client_display_masked

            effective_master_id = master_db_id
            if master_shares and master_shares[0].get("id"):
                effective_master_id = int(master_shares[0]["id"])
            if effective_master_id is None:
                raise RuntimeError("Не удалось определить master_id для записи кассы.")
            # Записываем каждую часть оплаты отдельно — деньги в кассу пишутся
            # сразу и ничего не ждут (задача 5 ТЗ «адреса до конца»: не трогать).
            total_non_wire_amount = Decimal("0")
            if non_wire_entries:
                for income_method, income_amount in non_wire_entries:
                    await _record_order_income(
                        conn,
                        income_method,
                        income_amount,
                        order_id,
                        int(effective_master_id),
                        notify_label,
                    )
                total_non_wire_amount = sum((income_amount for _, income_amount in non_wire_entries), Decimal("0"))
                # Сообщение в «Ракета деньги» отсюда убрано: оно ставится в очередь
                # ниже и уходит из run_pending_order_reports, когда появится связка
                # с CRM (или по предохранителю в 30 минут) — задача 5.
            await _enqueue_order_completed_notification(
                conn,
                order_id=order_id,
                client_id=client_id,
                total_sum=amount_total,
                used_bonus=bonus_spent,
                earned_bonus=bonus_earned,
                bonus_balance=current_bonus_balance,
                cash_payment=cash_payment,
                bonus_expires_at=order_bonus_expires_utc,
                wire_pending=is_wire_payment,
            )
        if not is_wire_payment:
            try:
                await post_order_bonus_delta(conn, order_id)
            except Exception as e:  # noqa: BLE001
                logging.warning("post_order_bonus_delta failed for order_id=%s: %s", order_id, e)

    master_display_name = master_display_name or (msg.from_user.full_name or msg.from_user.username or f"tg:{msg.from_user.id}")
    client_display_masked = client_display_masked or f"{(name or 'Клиент').strip() or 'Клиент'} {mask_phone_last4(client_phone_val)}".strip()
    birthday_display = "—"
    if isinstance(client_birthday_val, date):
        birthday_display = client_birthday_val.strftime("%d.%m")

    # Отчёт в чат и сообщение в «Ракета деньги» не уходят отсюда напрямую:
    # оба ставятся в очередь и ждут связку заказа со сделкой CRM (адрес
    # приезжает вместе с ней), максимум DEAL_LINK_WAIT_TIMEOUT_SEC — задача 5
    # ТЗ «адреса до конца» (2026-09-16). Отправка — в run_pending_order_reports.
    master_names_for_report = (
        ", ".join(entry["name"] for entry in master_shares) if master_shares else master_display_name
    )
    try:
        await _enqueue_order_report(
            pool,
            order_id=order_id,
            client_display_masked=client_display_masked,
            client_phone=client_phone_val,
            birthday_display=birthday_display,
            payment_parts=payment_parts_data,
            payment_method=payment_method,
            cash_payment=cash_payment,
            amount_total=amount_total,
            bonus_spent=bonus_spent,
            bonus_earned=bonus_earned,
            upsell=upsell,
            master_names=master_names_for_report,
            is_wire_payment=is_wire_payment,
            has_non_wire_income=bool(non_wire_entries),
            total_non_wire_amount=total_non_wire_amount,
        )
    except Exception as e:  # noqa: BLE001
        logging.warning("order report enqueue failed for order_id=%s: %s", order_id, e)

    await state.clear()
    await msg.answer("Готово ✅ Заказ сохранён.\nСпасибо!", reply_markup=master_kb)

# ---- Master menu handlers ----

# 🔍 Клиент — поиск клиента по номеру
@dp.message(F.text == "🔍 Клиент")
async def master_find_start(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role == "cleaner":
        return await cleaning_client_lookup_start(msg, state, pool=pool)
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    await state.set_state(MasterFSM.waiting_phone)
    await msg.answer("Введите номер телефона клиента:", reply_markup=cancel_kb)

@dp.message(MasterFSM.waiting_phone, F.text)
async def master_find_phone(msg: Message, state: FSMContext):
    user_input = msg.text.strip()
    # если формат неправильный — вернуть сообщение об ошибке
    if not is_valid_phone_format(user_input):
        return await msg.answer(
            "Формат номера: 9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX",
            reply_markup=cancel_kb
        )

    async with pool.acquire() as conn:
        rec = await _find_client_by_phone(conn, user_input)
    await state.clear()
    if not rec:
        return await msg.answer("Не найдено.", reply_markup=master_kb)
    bd = rec["birthday"].isoformat() if rec["birthday"] else "—"
    status = rec["status"] or "—"
    text = (
        f"👤 {rec['full_name'] or 'Без имени'}\n"
        f"📞 {rec['phone']}\n"
        f"💳 {rec['bonus_balance']}\n"
        f"🎂 {bd}\n"
        f"🏷️ {status}"
    )
    if status == 'lead':
        text += "\n\nЭто лид. Нажмите «🧾 Заказ», чтобы оформить первый заказ и обновить имя."
    await msg.answer(text, reply_markup=master_kb)

# 💼 Зарплата — запрос периода
@dp.message(F.text == MASTER_SALARY_LABEL)
async def master_salary_prompt(msg: Message, state: FSMContext):
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    await state.set_state(MasterFSM.waiting_salary_period)
    await msg.answer(
        "Выберите период:",
        reply_markup=master_salary_period_kb
    )

@dp.message(MasterFSM.waiting_salary_period, F.text)
async def master_salary_calc(msg: Message, state: FSMContext):
    mapping = {
        "День": "day",
        "Неделя": "week",
        "Месяц": "month",
        "Год": "year",
    }
    period_label = msg.text.strip().capitalize()
    period = mapping.get(period_label)
    if not period:
        return await msg.answer(
            "Период должен быть одним из: День, Неделя, Месяц, Год.",
            reply_markup=master_salary_period_kb
        )
    async with pool.acquire() as conn:
        rec = await conn.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(pi.base_pay),0) AS base_pay,
                COALESCE(SUM(pi.fuel_pay),0) AS fuel_pay,
                COALESCE(SUM(pi.upsell_pay),0) AS upsell_pay,
                COALESCE(SUM(pi.total_pay),0) AS total_pay
            FROM payroll_items pi
            JOIN orders o ON o.id = pi.order_id
            WHERE pi.master_id = (
                SELECT id FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1
            )
              AND o.created_at >= date_trunc('{period}', NOW())
            """,
            msg.from_user.id
        )
    await state.clear()
    if not rec:
        return await msg.answer("Нет данных для указанного периода.", reply_markup=master_kb)
    base_pay, fuel_pay, upsell_pay, total_pay = rec["base_pay"], rec["fuel_pay"], rec["upsell_pay"], rec["total_pay"]
    await msg.answer(
        f"Зарплата за {period_label}:\n"
        f"Базовая оплата: {base_pay}₽\n"
        f"Оплата за бензин: {fuel_pay}₽\n"
        f"Оплата за доп. продажи: {upsell_pay}₽\n"
        f"Итого: {total_pay}₽",
        reply_markup=master_kb
    )

# 💰 Приход — выручка за сегодня
@dp.message(F.text == MASTER_INCOME_LABEL)
async def master_income(msg: Message):
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT op.method,
                   COALESCE(SUM(op.amount),0)::numeric(12,2) AS total
            FROM orders o
            JOIN order_payments op ON op.order_id = o.id
            WHERE o.master_id = (
                SELECT id FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1
            )
              AND date_trunc('day', o.created_at) = date_trunc('day', NOW())
            GROUP BY op.method
            """,
            msg.from_user.id,
        )
    if not rows:
        return await msg.answer("Нет данных за сегодня.", reply_markup=master_kb)
    lines = [
        f"{_format_payment_label(row['method'])}: {format_money(Decimal(row['total'] or 0))}₽"
        for row in rows
    ]
    await msg.answer("Сегодняшний приход по типам оплаты:\n" + "\n".join(lines), reply_markup=master_kb)

# 🔄 Перемыв — отметка перемыва заказа
@dp.message(F.text == MASTER_REWASH_LABEL)
async def master_rewash_start(msg: Message, state: FSMContext):
    if not await ensure_master(msg.from_user.id):
        return await msg.answer("Доступно только мастерам.")
    await state.set_state(MasterFSM.rewash_waiting_date)
    await msg.answer(
        "Введите дату заказа в формате дд.мм (например, 18.12):",
        reply_markup=cancel_kb
    )

@dp.message(MasterFSM.rewash_waiting_date, F.text)
async def master_rewash_date(msg: Message, state: FSMContext):
    date_input = msg.text.strip()
    # Парсим формат дд.мм (год = текущий)
    import re
    match = re.match(r"^(\d{1,2})\.(\d{1,2})$", date_input)
    if not match:
        return await msg.answer(
            "Неверный формат. Введите дату в формате дд.мм (например, 18.12):",
            reply_markup=cancel_kb
        )
    
    day, month = int(match.group(1)), int(match.group(2))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return await msg.answer(
            "Неверная дата. Введите дату в формате дд.мм (например, 18.12):",
            reply_markup=cancel_kb
        )
    
    # Получаем текущий год
    now_msk = datetime.now(MOSCOW_TZ)
    year = now_msk.year
    
    try:
        # Создаем дату в МСК timezone
        target_date_local = datetime(year, month, day, tzinfo=MOSCOW_TZ)
        date_start_local = target_date_local.replace(hour=0, minute=0, second=0, microsecond=0)
        date_end_local = date_start_local + timedelta(days=1)
        # Конвертируем в UTC для сравнения с БД (как в order_remove_pick_date)
        date_start_utc = date_start_local.astimezone(timezone.utc)
        date_end_utc = date_end_local.astimezone(timezone.utc)
    except ValueError:
        return await msg.answer(
            "Неверная дата. Введите дату в формате дд.мм (например, 18.12):",
            reply_markup=cancel_kb
        )
    
    # Получаем заказы мастера за эту дату
    async with pool.acquire() as conn:
        master_row = await conn.fetchrow(
            "SELECT id FROM staff WHERE tg_user_id=$1 AND is_active LIMIT 1",
            msg.from_user.id
        )
        if not master_row:
            await state.clear()
            return await msg.answer("Мастер не найден.", reply_markup=master_kb)
        
        master_id = master_row["id"]
        orders = await conn.fetch(
            """
            SELECT id, created_at, amount_total, payment_method
            FROM orders
            WHERE master_id = $1
              AND created_at >= $2
              AND created_at < $3
            ORDER BY created_at DESC
            """,
            master_id,
            date_start_utc,
            date_end_utc
        )
    
    if not orders:
        await state.clear()
        return await msg.answer(
            f"Заказов за {day:02d}.{month:02d}.{year} не найдено.",
            reply_markup=master_kb
        )
    
    # Формируем список заказов
    lines = [f"Заказы за {day:02d}.{month:02d}.{year}:"]
    for o in orders:
        order_id = o["id"]
        created = o["created_at"]
        # Конвертируем в МСК для отображения (как в order_remove_pick_date)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        created_local = created.astimezone(MOSCOW_TZ)
        amount = o["amount_total"]
        method = o["payment_method"] or "-"
        time_str = created_local.strftime("%H:%M")
        lines.append(f"  #{order_id} | {time_str} | {amount} ₽ | {method}")
    
    lines.append("\nВведите номер заказа (только цифры, например: 168):")
    
    await state.update_data(
        target_date_start=date_start_utc.isoformat(),
        target_date_end=date_end_utc.isoformat(),
        master_id=master_id
    )
    await state.set_state(MasterFSM.rewash_waiting_order)
    await msg.answer("\n".join(lines), reply_markup=cancel_kb)

@dp.message(MasterFSM.rewash_waiting_order, F.text)
async def master_rewash_order(msg: Message, state: FSMContext):
    order_input = msg.text.strip()
    try:
        order_id = int(order_input)
    except ValueError:
        return await msg.answer(
            "Введите номер заказа (только цифры, например: 168):",
            reply_markup=cancel_kb
        )
    
    data = await state.get_data()
    master_id = data.get("master_id")
    date_start_str = data.get("target_date_start")
    date_end_str = data.get("target_date_end")
    
    if not master_id or not date_start_str:
        await state.clear()
        return await msg.answer("Ошибка: данные сессии потеряны. Начните заново.", reply_markup=master_kb)
    
    # Восстанавливаем UTC даты из state
    date_start_utc = datetime.fromisoformat(date_start_str)
    date_end_utc = datetime.fromisoformat(date_end_str)
    # Убеждаемся, что timezone установлен
    if date_start_utc.tzinfo is None:
        date_start_utc = date_start_utc.replace(tzinfo=timezone.utc)
    if date_end_utc.tzinfo is None:
        date_end_utc = date_end_utc.replace(tzinfo=timezone.utc)
    
    async with pool.acquire() as conn:
        # Проверяем, что заказ принадлежит мастеру и за эту дату
        order = await conn.fetchrow(
            """
            SELECT id, created_at, amount_total
            FROM orders
            WHERE id = $1
              AND master_id = $2
              AND created_at >= $3
              AND created_at < $4
            """,
            order_id,
            master_id,
            date_start_utc,
            date_end_utc
        )
        
        if not order:
            return await msg.answer(
                f"Заказ #{order_id} не найден или не принадлежит вам за указанную дату.",
                reply_markup=cancel_kb
            )
        
        # Отмечаем перемыв. Follow-up клиенту не планируется — удалён 2026-08-12.
        await conn.execute(
            """
            UPDATE orders
            SET rewash_flag = true,
                rewash_marked_at = NOW(),
                rewash_marked_by_master_id = $1,
                rewash_cycle = COALESCE(rewash_cycle, 1)
            WHERE id = $2
            """,
            master_id,
            order_id
        )
        
        # Получаем имя мастера для уведомления
        master_info = await conn.fetchrow(
            "SELECT first_name, last_name FROM staff WHERE id=$1",
            master_id
        )
        master_name = f"{master_info['first_name'] or ''} {master_info['last_name'] or ''}".strip() or f"Мастер #{master_id}"
    
    await state.clear()
    
    # Уведомление в чат заказов
    if ORDERS_CONFIRM_CHAT_ID:
        try:
            # Используем дату заказа для отображения
            order_created = order["created_at"]
            if order_created.tzinfo is None:
                order_created = order_created.replace(tzinfo=timezone.utc)
            order_created_local = order_created.astimezone(MOSCOW_TZ)
            date_str = order_created_local.strftime("%d.%m.%Y")
            time_str = order_created_local.strftime("%H:%M")
            notification_text = (
                f"🔄 <b>Перемыв отмечен</b>\n"
                f"Мастер: {master_name}\n"
                f"Заказ: #{order_id}\n"
                f"Дата заказа: {date_str} {time_str}\n"
                f"Сумма: {order['amount_total']} ₽"
            )
            await bot.send_message(ORDERS_CONFIRM_CHAT_ID, notification_text, parse_mode=ParseMode.HTML)
        except Exception as exc:
            logging.warning("Failed to send rewash notification to ORDERS_CONFIRM_CHAT_ID: %s", exc)
    
    await msg.answer(
        f"✅ Перемыв заказа #{order_id} отмечен.\nУведомление отправлено в чат заказов.",
        reply_markup=master_kb
    )

# fallback

@dp.message(F.text.in_({"🧹 Провести уборку", "💰 Баланс", "➖ Добавить расход", "🔍 Клиент"}), StateFilter(None))
async def cleaner_button_bridge(msg: Message, state: FSMContext):
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    if role != "cleaner":
        return await msg.answer(
            "Команда не распознана. Выберите действие на клавиатуре ниже.",
            reply_markup=await keyboard_for_user(msg.from_user.id),
        )
    if msg.text == "🧹 Провести уборку":
        return await start_cleaning_order(msg, state, pool=pool)
    if msg.text == "💰 Баланс":
        return await cleaning_balance_cmd(msg, pool=pool)
    if msg.text == "➖ Добавить расход":
        return await foreman_expense_start(msg, state, pool=pool)
    if msg.text == "🔍 Клиент":
        return await cleaning_client_lookup_start(msg, state, pool=pool)


@dp.message(F.text, ~F.text.startswith("/"), StateFilter(None))
async def unknown(msg: Message, state: FSMContext):
    # StateFilter(None) гарантирует, что fallback не ловит сообщения
    # пользователей, находящихся в любом FSM (включая cleaning_router).
    cur = await state.get_state()
    if cur is not None:
        return
    if await has_permission(msg.from_user.id, "view_orders_reports"):
        kb = admin_root_kb()
        await state.set_state(AdminMenuFSM.root)
        if msg.text == "Назад":
            # Бот перезапустился, пока админ был в подменю: «Назад» и есть путь
            # в главное меню, «не распознана» здесь лишнее (итоговое ревью 05.10).
            return await msg.answer("Меню администратора:", reply_markup=kb)
    else:
        async with pool.acquire() as conn:
            role = await get_user_role(conn, msg.from_user.id)
        if role == "cleaner":
            kb = cleaning_main_kb()
        elif await ensure_master(msg.from_user.id):
            kb = master_kb
        else:
            kb = main_kb
    await msg.answer("Команда не распознана. Выберите действие на клавиатуре ниже.", reply_markup=kb)

async def main():
    global pool, daily_reports_task, birthday_task, bonus_correction_task, bonus_burn_warning_task, promo_task,wire_reminder_task, notification_rules, notification_worker, last_channel_client, wahelp_webhook, leads_promo_task, rewash_counter_task, sent_retry_task, dead_channels_cleanup_task, client_bot_health_task, amocrm_api_task, exchange_task, weekly_leads_task, client_messaging_task, confirmation_watch_task, reschedule_watch_task, unasked_watch_task, deferred_retry_task, address_backfill_task, pending_order_reports_task, own_heartbeat_task, unsorted_cards_task, order_close_task, leadcall_apply_task
    notification_rules = _load_notification_rules()
    pool = await asyncpg.create_pool(dsn=DB_DSN, min_size=1, max_size=5)
    dp["pool"] = pool
    dp["notification_rules"] = notification_rules
    async with pool.acquire() as _conn:
        await ensure_staff_role_schema(_conn)
        await init_permissions(_conn)
        await _ensure_bonus_posted_column(_conn)
        await ensure_notification_schema(_conn)
        await ensure_promo_schema(_conn)
        await ensure_daily_job_schema(_conn)
        await ensure_service_heartbeat_schema(_conn)
        await ensure_order_masters_schema(_conn)
        await ensure_orders_wire_schema(_conn)
        await ensure_orders_address_schema(_conn)
        await ensure_pending_order_reports_schema(_conn)
        await ensure_cashbook_wire_schema(_conn)
        await ensure_orders_rating_schema(_conn)
        await ensure_order_payments_schema(_conn)
        await ensure_jenya_card_schema(_conn)
        await ensure_client_channels_schema(_conn)
        await ensure_amocrm_api_schema(_conn)
        await ensure_client_messaging_schema(_conn)
        await ensure_cleaning_schema(_conn)
    await set_commands()
    if daily_reports_task is None:
        daily_reports_task = asyncio.create_task(
            schedule_daily_job(22, 0, send_daily_reports, "reports")
        )
    if birthday_task is None:
        birthday_task = asyncio.create_task(
            schedule_daily_job(12, 0, run_birthday_jobs, "birthday_bonuses")
        )
    if bonus_correction_task is None:
        bonus_correction_task = asyncio.create_task(
            schedule_daily_job(11, 0, run_bonus_correction_letters, "bonus_correction_letters")
        )
    if bonus_burn_warning_task is None:
        bonus_burn_warning_task = asyncio.create_task(
            schedule_daily_job(15, 0, run_bonus_burn_warnings, "bonus_burn_warnings")
        )
    if promo_task is None:
        promo_task = asyncio.create_task(
            schedule_daily_job(11, 0, run_promo_reminders, "promo_reminders")
        )
    if leads_promo_task is None:
        leads_promo_task = asyncio.create_task(
            schedule_daily_job(LEADS_SEND_START_HOUR, 0, _send_leads_campaign_batch, "leads_promo")
        )
    if wire_reminder_task is None:
        wire_reminder_task = asyncio.create_task(
            schedule_daily_job(20, 0, wire_pending_reminder_job, "wire_pending_reminder")
        )
    if sent_retry_task is None:
        sent_retry_task = asyncio.create_task(
            retry_pending_sent_messages()
        )
    # Клиентский follow-up по перемывам удалён 2026-08-12 (отключён был 2026-07-07):
    # клиенты на него не реагировали, приёма ответа «1/2» в проекте не было.
    # Отметка перемыва мастером и счётчик rewash_counter_task ниже продолжают работать.
    if rewash_counter_task is None:
        # Проверяем счетчик перемывов раз в день в 10:00
        rewash_counter_task = asyncio.create_task(
            schedule_daily_job(10, 0, check_rewash_master_counter, "rewash_counter")
        )
    if dead_channels_cleanup_task is None:
        dead_channels_cleanup_task = asyncio.create_task(
            schedule_periodic_job(7 * 24 * 3600, clear_dead_channels_weekly, "dead_channels_cleanup")
        )
    if address_backfill_task is None:
        address_backfill_task = asyncio.create_task(
            schedule_periodic_job(ADDRESS_BACKFILL_INTERVAL_SEC, run_address_backfill, "address_backfill")
        )
    if leadcall_apply_task is None and LEADCALL_APPLY_ENABLED:
        leadcall_apply_task = asyncio.create_task(
            schedule_periodic_job(LEADCALL_APPLY_INTERVAL_SEC, run_leadcall_apply, "leadcall_apply")
        )
    if pending_order_reports_task is None:
        pending_order_reports_task = asyncio.create_task(
            schedule_periodic_job(
                PENDING_ORDER_REPORTS_INTERVAL_SEC, run_pending_order_reports, "pending_order_reports"
            )
        )
    if exchange_task is None and AMOCRM_EXCHANGE_ENABLED:
        exchange_task = asyncio.create_task(
            schedule_periodic_job(AMOCRM_EXCHANGE_INTERVAL_SEC, run_exchange_cycle,
                                  "amo_exchange")
        )
    if weekly_leads_task is None and AMOCRM_EXCHANGE_ENABLED:
        # Планируем ежедневно, а внутри задача сама пропускает всё, кроме
        # понедельника: так расписание остаётся в одном месте с остальными.
        weekly_leads_task = asyncio.create_task(
            schedule_daily_job(10, 0, run_weekly_leads_exchange, "weekly_leads")
        )
    if client_messaging_task is None and CLIENT_MESSAGING_ENABLED:
        client_messaging_task = asyncio.create_task(
            schedule_periodic_job(CLIENT_MESSAGING_INTERVAL_SEC,
                                  run_client_messaging_cycle, "client_messaging")
        )
    if confirmation_watch_task is None and CLIENT_MESSAGING_ENABLED:
        # Тем же ритмом, что и опрос: сигнал о молчуне опаздывает максимум
        # на десять минут, и это дешевле отдельного расписания.
        confirmation_watch_task = asyncio.create_task(
            schedule_periodic_job(CLIENT_MESSAGING_INTERVAL_SEC,
                                  run_confirmation_silence_watch,
                                  "confirmation_silence")
        )
    if reschedule_watch_task is None and CLIENT_MESSAGING_ENABLED:
        # Тем же ритмом: перенос ловится не позже чем через десять минут,
        # задолго до вопроса за сутки до работы.
        reschedule_watch_task = asyncio.create_task(
            schedule_periodic_job(CLIENT_MESSAGING_INTERVAL_SEC,
                                  run_confirmation_reschedule_watch,
                                  "confirmation_reschedule")
        )
    if unasked_watch_task is None and CLIENT_MESSAGING_ENABLED:
        unasked_watch_task = asyncio.create_task(
            schedule_periodic_job(CLIENT_MESSAGING_INTERVAL_SEC,
                                  run_unasked_question_watch,
                                  "confirmation_unasked")
        )
    if deferred_retry_task is None and CLIENT_MESSAGING_ENABLED:
        # Тем же ритмом, что и опрос: дочерняя сделка появляется за секунды,
        # так что за час ожидания набирается около шести попыток.
        deferred_retry_task = asyncio.create_task(
            schedule_periodic_job(CLIENT_MESSAGING_INTERVAL_SEC,
                                  run_confirmation_deferred_retry,
                                  "confirmation_deferred")
        )
    if client_bot_health_task is None:
        client_bot_health_task = asyncio.create_task(
            schedule_periodic_job(
                CLIENT_BOT_HEALTHCHECK_INTERVAL_SEC,
                check_client_bot_health,
                "client_bot_health",
            )
        )
    if amocrm_api_task is None and _amocrm_api_enabled():
        amocrm_api_task = asyncio.create_task(amocrm_api_polling_loop())
    if unsorted_cards_task is None and AMOCRM_UNSORTED_CARDS:
        # Отдельно от цикла опроса amoCRM: тот выходит навсегда при сбое
        # авторизации, а напоминания по заведённым делам вставать не должны.
        unsorted_cards_task = asyncio.create_task(
            schedule_periodic_job(
                UNSORTED_CARDS_DISPATCH_INTERVAL_SEC,
                run_unsorted_cards_dispatch,
                "unsorted_cards",
            )
        )
    if order_close_task is None and ORDER_CLOSE_REMINDER_ENABLED:
        order_close_task = asyncio.create_task(
            schedule_periodic_job(
                ORDER_CLOSE_REMINDER_INTERVAL_SEC,
                run_order_close_reminders,
                "order_close_reminders",
            )
        )
    if own_heartbeat_task is None and SERVICE_HEARTBEAT_ENABLED:
        own_heartbeat_task = asyncio.create_task(
            schedule_periodic_job(
                SERVICE_HEARTBEAT_INTERVAL_SEC,
                write_own_heartbeat,
                "own_heartbeat",
            )
        )
    if notification_rules is not None:
        last_channel_client = _make_last_channel_client()
        notification_worker = NotificationWorker(
            pool,
            notification_rules,
            promo_texts_fn=get_promo_texts,
            birthday_texts_fn=get_birthday_texts,
            logs_chat_id=LOGS_CHAT_ID,
            before_send=_confirmation_before_send,
            after_send=_confirmation_after_send,
            refresh_channel=_refresh_client_channel,
            client_quiet_hours=CLIENT_QUIET_HOURS_ENABLED,
        )
        notification_worker.start()
    if WAHELP_WEBHOOK_PORT > 0:
        try:
            wahelp_webhook = await start_wahelp_webhook(
                pool,
                host=WAHELP_WEBHOOK_HOST,
                port=WAHELP_WEBHOOK_PORT,
                token=WAHELP_WEBHOOK_TOKEN,
                inbound_handler=handle_wahelp_inbound,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to start Wahelp webhook server: %s", exc)
    else:
        logger.info("Wahelp webhook server disabled (WAHELP_WEBHOOK_PORT not set)")
    try:
        await dp.start_polling(bot)
    finally:
        if notification_worker is not None:
            await notification_worker.stop()
        if wahelp_webhook is not None:
            await wahelp_webhook.stop()
        if amocrm_api_task is not None:
            amocrm_api_task.cancel()
            try:
                await amocrm_api_task
            except asyncio.CancelledError:
                pass
        if unsorted_cards_task is not None:
            unsorted_cards_task.cancel()
            try:
                await unsorted_cards_task
            except asyncio.CancelledError:
                pass
        if order_close_task is not None:
            order_close_task.cancel()
            try:
                await order_close_task
            except asyncio.CancelledError:
                pass

if __name__ == "__main__":
    asyncio.run(main())

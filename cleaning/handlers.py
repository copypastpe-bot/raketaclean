"""aiogram Router with cleaning-order and cleaning-dividend handlers.

Регистрируется в bot.py через dp.include_router(cleaning_router).
"""

from __future__ import annotations

import json
import logging
import uuid
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import asyncpg
from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove
from notifications import NotificationRules, enqueue_notification

from .access import (
    admin_foreman_name,
    can_create_cleaning_order,
    ensure_admin_foreman,
    get_active_foreman_by_id,
    get_user_role,
    has_permission,
    is_cleaning_admin,
)
from .admin_ops import (
    CashMoveDeleteGoesNegative,
    CashMoveExceedsBalance,
    add_cash_expense,
    add_cash_income,
    add_cash_withdrawal,
    cancel_dividend,
    cancel_order,
    cash_holder_label,
    cash_move_route,
    check_cash_move_delete,
    delete_cash_move,
    list_recent_cash_moves,
    list_recent_dividends,
    record_cash_move,
)
from .cashbook import (
    get_cleaning_balance,
    get_cleaning_cash_report,
    get_cleaning_orders_list,
    get_dima_balance,
    get_holder_balance,
    get_olya_balance,
    list_olya_entries,
    record_dividend,
    record_expense,
    record_income,
)
from .client import find_client_by_phone, normalize_phone, upsert_client
from .constants import (
    CASH_HOLDER_DIMA,
    CASH_HOLDER_DIMA_LABEL,
    CASH_HOLDER_OLYA,
    CASH_HOLDER_OLYA_LABEL,
    CLEANING_ALL_PAYMENT_LABELS,
    CLEANING_EXPENSE_CATEGORIES,
    CLEANING_GIFT_CERT_LABEL,
    CLEANING_OLYA_PAYMENT_METHODS,
    CLEANING_PAYMENT_METHODS,
    ZERO,
)
from .format import (
    format_cancel_order_alert,
    format_cash_move_alert,
    format_cash_move_delete_alert,
    format_cash_op_alert,
    format_cash_report,
    format_dividend_cancel_alert,
    format_dividend_payout_alert,
    format_dividend_payout_confirm,
    format_olya_register,
    format_orders_list,
)

MOSCOW_TZ = ZoneInfo("Europe/Moscow")


def _bonus_expire_label(value: datetime | None) -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(MOSCOW_TZ).strftime("%d.%m.%Y")


def _period_bounds(kind: str) -> tuple[datetime, datetime, str]:
    """day|month|year → (start_utc, end_utc, human_label).

    Все вычисления через MSK, потом конвертация в UTC для SQL.
    """
    now_msk = datetime.now(MOSCOW_TZ)
    if kind == "day":
        start_msk = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
        end_msk = start_msk + timedelta(days=1)
        label = "день " + start_msk.strftime("%d.%m.%Y")
    elif kind == "month":
        start_msk = now_msk.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if start_msk.month == 12:
            end_msk = start_msk.replace(year=start_msk.year + 1, month=1)
        else:
            end_msk = start_msk.replace(month=start_msk.month + 1)
        label = "месяц " + start_msk.strftime("%m.%Y")
    elif kind == "year":
        start_msk = now_msk.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end_msk = start_msk.replace(year=start_msk.year + 1)
        label = "год " + start_msk.strftime("%Y")
    else:
        raise ValueError(f"unknown period: {kind}")
    return start_msk.astimezone(timezone.utc), end_msk.astimezone(timezone.utc), label
from .dividend import (
    PAYOUT_BAD_AMOUNT,
    PAYOUT_NOT_DIVISIBLE,
    PAYOUT_NOT_ENOUGH,
    PAYOUT_OK,
    check_payout,
    configured_recipients,
    dividend_comment,
    largest_divisible_not_above,
)
from .fsm import (
    CleaningCancelOrderFSM,
    CleaningCashAddFSM,
    CleaningCashMoveDeleteFSM,
    CleaningCashMoveFSM,
    CleaningCashWithdrawalFSM,
    CleaningClientLookupFSM,
    CleaningDividendCancelFSM,
    CleaningDividendFSM,
    CleaningForemanExpenseFSM,
    CleaningOrderFSM,
)
from .notify import send_cleaning_money_flow
from .orders import (
    PaymentPart,
    calculate_bonus_earned,
    calculate_bonus_max,
    cashbook_rows_from_payments,
    get_min_order_amount,
    get_olya_foreman_id,
    is_wire_payment_method,
    parse_amount,
    validate_payment_parts,
)

logger = logging.getLogger(__name__)

router = Router(name="cleaning")

cancel_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Отмена")]], resize_keyboard=True
)


def _pay_method_kb(*, allow_wire: bool = True) -> ReplyKeyboardMarkup:
    methods = CLEANING_PAYMENT_METHODS if allow_wire else [
        m for m in CLEANING_PAYMENT_METHODS if not is_wire_payment_method(m)
    ]
    rows = [[KeyboardButton(text=m) for m in methods]]
    rows.append([KeyboardButton(text=CLEANING_GIFT_CERT_LABEL)])
    rows.append([KeyboardButton(text="Отмена")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _comment_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Без комментария")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
    )


def _expense_category_kb() -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=c) for c in CLEANING_EXPENSE_CATEGORIES[:2]],
        [KeyboardButton(text=c) for c in CLEANING_EXPENSE_CATEGORIES[2:]],
        [KeyboardButton(text="Готово"), KeyboardButton(text="Отмена")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _yes_no_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Да"), KeyboardButton(text="Нет")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
    )


def _confirm_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Провести")],
            [KeyboardButton(text="Отменить")],
        ],
        resize_keyboard=True,
    )


# ---------- шаг «Оля / Дима»: из чьих денег операция ----------
# Деньги Оли — наличные компании на руках у бригадира клининга; «Дима» — обычная
# касса. Админские операции с кассой спрашивают, чьи деньги (решение владельца
# 05.10, ТЗ docs/plans/2026-10-05-olya-money-register.md, задача 3). Кнопки —
# как у выбора «Дима / Женя» в bot.py (`expense_owner_kb`).

CASH_HOLDER_QUESTION_SPEND = (
    f"Источник? «Оля» — {CASH_HOLDER_OLYA_LABEL}, «Дима» — обычная касса."
)
CASH_HOLDER_QUESTION_INCOME = (
    f"Куда вносим? «Оля» — {CASH_HOLDER_OLYA_LABEL}, «Дима» — обычная касса."
)
_CASH_HOLDER_ANSWERS = {
    "оля": CASH_HOLDER_OLYA,
    "olya": CASH_HOLDER_OLYA,
    "дима": CASH_HOLDER_DIMA,
    "dima": CASH_HOLDER_DIMA,
}


def _cash_holder_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Оля"), KeyboardButton(text="Дима")],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def _parse_cash_holder(text: str | None) -> str | None:
    """«Оля» → 'olya', «Дима» → 'dima', прочее → None."""
    return _CASH_HOLDER_ANSWERS.get((text or "").strip().lower())


def _cash_holder_line(cash_holder: str, *, income: bool = False) -> str:
    """Строка подтверждения: из чьих денег (или куда, для прихода)."""
    label = CASH_HOLDER_OLYA_LABEL if cash_holder == CASH_HOLDER_OLYA else "касса (Дима)"
    return f"{'Куда' if income else 'Источник'}: {label}"


async def _ask_cash_holder(msg: Message, *, income: bool = False) -> None:
    await msg.answer(
        CASH_HOLDER_QUESTION_INCOME if income else CASH_HOLDER_QUESTION_SPEND,
        reply_markup=_cash_holder_kb(),
    )


async def _reask_cash_holder(msg: Message) -> None:
    await msg.answer(
        "Выберите «Оля» или «Дима» кнопками ниже.", reply_markup=_cash_holder_kb()
    )


def cleaning_main_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🧹 Провести уборку")],
            [KeyboardButton(text="🔍 Клиент"), KeyboardButton(text="💰 Баланс")],
            [KeyboardButton(text="➖ Добавить расход")],
        ],
        resize_keyboard=True,
    )


async def _order_access(pool: asyncpg.Pool, tg_user_id: int) -> str | None:
    """Кто проводит уборку: 'admin' | 'foreman' | None (нет доступа).

    Путь решает роль, а не запись в cleaning_foremen: у админа она появится
    после первой уборки «Дима», и путь Оли он получать не должен
    (ТЗ 2026-10-30-admin-cleaning-order, задача 1).
    """
    async with pool.acquire() as conn:
        if await is_cleaning_admin(conn, tg_user_id):
            if await has_permission(conn, tg_user_id, "cleaning_create_orders"):
                return "admin"
            return None
        if await can_create_cleaning_order(conn, tg_user_id):
            return "foreman"
    return None


async def _has_permission(pool: asyncpg.Pool, tg_user_id: int, permission: str) -> bool:
    async with pool.acquire() as conn:
        return await has_permission(conn, tg_user_id, permission)


async def _after_op_kb(msg: Message, state: FSMContext, kw: dict, default):
    """Клавиатура в конце клининговой операции: админу — его главное меню.

    Админ (роль admin/superadmin) после операции возвращается в главное меню
    админа с состоянием `AdminMenuFSM.root` (ТЗ 2026-10-05-admin-menu, задача 3).
    Меню живёт в bot.py; бот передаёт его роутеру данными диспетчера
    (`dp["admin_menu_return"]`, как `dp["pool"]`), без импорта bot.py.
    Остальным (Оля) и при вызове без бота — `default`, как было.
    Вызывать после `state.clear()`: функция бота ставит состояние сама.
    """
    admin_menu_return = kw.get("admin_menu_return")
    if admin_menu_return is not None:
        async with kw["pool"].acquire() as conn:
            is_admin = await is_cleaning_admin(conn, msg.from_user.id)
        if is_admin:
            return await admin_menu_return(state)
    return default


def _is_valid_phone(s: str) -> bool:
    digits = [c for c in s if c.isdigit()]
    return 10 <= len(digits) <= 11


def _money_str(value: Decimal) -> str:
    quant = value.quantize(Decimal("0.01"))
    if quant == quant.to_integral_value():
        return f"{int(quant):,}".replace(",", " ")
    return f"{quant:,.2f}".replace(",", " ")


async def _enqueue_cleaning_completed_notifications(
    conn: asyncpg.Connection,
    rules: NotificationRules | None,
    *,
    order_id: int,
    client_id: int,
    total: Decimal,
    bonuses_used: int,
    bonuses_earned: int,
    bonus_balance: int,
    amount_due: Decimal,
    bonus_expires_at: datetime | None,
    is_wire_payment: bool,
) -> None:
    if rules is None:
        return
    if is_wire_payment:
        # Обычное письмо о выполненном заказе без бонусов: при «Расчётном» их нет,
        # а уведомления о поступлении оплаты в клининге нет (решение владельца 30.10).
        await enqueue_notification(
            conn,
            rules,
            event_key="cleaning_order_completed_wire",
            client_id=client_id,
            payload={"total_sum": _money_str(total)},
        )
    else:
        await enqueue_notification(
            conn,
            rules,
            event_key="cleaning_order_completed_summary",
            client_id=client_id,
            payload={
                "total_sum": _money_str(total),
                "used_bonus": bonuses_used,
                "earned_bonus": bonuses_earned,
                "bonus_balance": bonus_balance,
                "amount_due": _money_str(amount_due),
                "bonus_expire_date": _bonus_expire_label(bonus_expires_at),
            },
        )
    await enqueue_notification(
        conn,
        rules,
        event_key="cleaning_order_rating_reminder",
        client_id=client_id,
        payload={"order_id": order_id},
    )
    # Отметка «попросили оценить» — зеркало химчистки
    # (bot.py _enqueue_order_completed_notification, ТЗ 2026-09-30).
    await conn.execute(
        """
        UPDATE cleaning_orders
        SET rating_requested_at = NOW(),
            rating_replied_at = NULL,
            rating_score = NULL,
            rating_comment = NULL
        WHERE id = $1
        """,
        order_id,
    )


# ---------- /cleaning_order ----------


@router.message(Command("cleaning_order"))
@router.message(F.text == "🧹 Провести уборку")
async def start_cleaning_order(msg: Message, state: FSMContext, **data) -> None:
    pool: asyncpg.Pool = data["pool"]
    access = await _order_access(pool, msg.from_user.id)
    if access is None:
        await msg.answer("Команда доступна только клининг-бригадирам.")
        return
    await state.clear()
    await state.update_data(client_op_id=uuid.uuid4().hex, by_admin=access == "admin")
    await state.set_state(CleaningOrderFSM.phone)
    await msg.answer(
        "Введите номер клиента (9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX):",
        reply_markup=cancel_kb,
    )


@router.message(
    StateFilter(
        CleaningOrderFSM,
        CleaningDividendFSM,
        CleaningCashAddFSM,
        CleaningCashWithdrawalFSM,
        CleaningCancelOrderFSM,
        CleaningClientLookupFSM,
        CleaningForemanExpenseFSM,
        CleaningDividendCancelFSM,
        CleaningCashMoveFSM,
        CleaningCashMoveDeleteFSM,
    ),
    F.text.in_({"Отмена", "Отменить"}),
)
async def cancel(msg: Message, state: FSMContext, **kw) -> None:
    await state.clear()
    kb = await _after_op_kb(msg, state, kw, cleaning_main_kb())
    await msg.answer("Отменено.", reply_markup=kb)


@router.message(CleaningOrderFSM.phone, F.text)
async def got_phone(msg: Message, state: FSMContext, **data) -> None:
    pool: asyncpg.Pool = data["pool"]
    raw = msg.text.strip()
    if not _is_valid_phone(raw):
        await msg.answer(
            "Формат номера: 9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX",
            reply_markup=cancel_kb,
        )
        return
    phone_norm = normalize_phone(raw)
    async with pool.acquire() as conn:
        client = await find_client_by_phone(conn, raw)
    payload = {"phone_norm": phone_norm}
    if client:
        payload["client_id"] = client["id"]
        payload["client_name"] = client["full_name"] or ""
        payload["client_phone"] = client["phone"] or phone_norm
        payload["bonus_balance"] = int(client["bonus_balance"] or 0)
        payload["client_has_birthday"] = client["birthday"] is not None
        await state.update_data(**payload)
        await state.set_state(CleaningOrderFSM.comment)
        await msg.answer(
            f"Клиент: {client['full_name'] or 'Без имени'}\n"
            f"Бонусов: {payload['bonus_balance']}\n"
            "Введите комментарий, например адрес",
            reply_markup=_comment_kb(),
        )
    else:
        payload["client_id"] = None
        payload["client_phone"] = phone_norm
        payload["bonus_balance"] = 0
        payload["client_has_birthday"] = False
        await state.update_data(**payload)
        await state.set_state(CleaningOrderFSM.name)
        await msg.answer("Клиент не найден. Введите имя клиента:", reply_markup=cancel_kb)


@router.message(CleaningOrderFSM.name, F.text)
async def got_name(msg: Message, state: FSMContext) -> None:
    name = msg.text.strip()
    if not name:
        await msg.answer("Имя не может быть пустым.", reply_markup=cancel_kb)
        return
    await state.update_data(client_name=name)
    await state.set_state(CleaningOrderFSM.comment)
    await msg.answer("Введите комментарий, например адрес", reply_markup=_comment_kb())


@router.message(CleaningOrderFSM.comment, F.text)
async def got_comment(msg: Message, state: FSMContext) -> None:
    comment = msg.text.strip()
    if comment.casefold() == "без комментария" or not comment:
        comment = None
    await state.update_data(comment=comment)
    await state.set_state(CleaningOrderFSM.amount)
    await msg.answer("Введите сумму чека (руб):", reply_markup=cancel_kb)


@router.message(CleaningOrderFSM.amount, F.text)
async def got_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0. Повторите.", reply_markup=cancel_kb)
        return
    min_amount = get_min_order_amount()
    if amount < min_amount:
        await msg.answer(
            f"Минимальный чек уборки: {_money_str(min_amount)}₽. Повторите.",
            reply_markup=cancel_kb,
        )
        return
    await state.update_data(total_amount=str(amount))
    await state.set_state(CleaningOrderFSM.pay_method)
    await msg.answer("Выберите способ оплаты:", reply_markup=_pay_method_kb(allow_wire=True))


@router.message(CleaningOrderFSM.bonus_spend, F.text)
async def got_bonus_spend(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    text = msg.text.strip()
    if text == "Не списывать":
        spend_value = Decimal("0")
    elif text.lower().startswith("списать"):
        spend_value = Decimal(data.get("bonus_max") or 0)
    else:
        parsed = parse_amount(text)
        if parsed is None:
            await msg.answer("Нужно число ≥ 0.", reply_markup=cancel_kb)
            return
        spend_value = parsed
    max_spend = Decimal(data.get("bonus_max") or 0)
    if spend_value > max_spend:
        await msg.answer(f"Максимум к списанию: {_money_str(max_spend)}.", reply_markup=cancel_kb)
        return
    method = data.get("pending_pay_method")
    await state.update_data(bonus_spend=int(spend_value), bonus_step_done=True)
    await state.set_state(CleaningOrderFSM.pay_amount)
    await msg.answer(f"Сумма по «{method}»:", reply_markup=cancel_kb)


@router.message(CleaningOrderFSM.pay_method, F.text)
async def got_pay_method(msg: Message, state: FSMContext) -> None:
    method = msg.text.strip()
    data = await state.get_data()
    payments = list(data.get("payments") or [])
    allow_wire = not payments and not data.get("bonus_step_done")
    if method not in CLEANING_ALL_PAYMENT_LABELS:
        await msg.answer("Выберите метод кнопкой.", reply_markup=_pay_method_kb(allow_wire=allow_wire))
        return
    if is_wire_payment_method(method):
        if not allow_wire:
            await msg.answer(
                "Расчётный нельзя смешивать с другими способами оплаты.",
                reply_markup=_pay_method_kb(allow_wire=False),
            )
            return
        total = Decimal(data["total_amount"])
        await state.update_data(
            payments=[{"method": method, "amount": str(total)}],
            bonus_spend=0,
            bonus_earned=0,
            is_wire_payment=True,
            bonus_step_done=True,
        )
        await state.set_state(CleaningOrderFSM.expense_category)
        await msg.answer(
            "Оплата по расчётному счёту принята. Бонусы не списываем и не начисляем.\n"
            "Теперь расходы по заказу. Выберите категорию или «Готово»:",
            reply_markup=_expense_category_kb(),
        )
        return
    await state.update_data(pending_pay_method=method)
    if not data.get("bonus_step_done"):
        total = Decimal(data["total_amount"])
        balance = int(data.get("bonus_balance") or 0)
        bonus_max = calculate_bonus_max(total, balance)
        if balance > 0 and bonus_max > 0:
            await state.update_data(bonus_max=str(bonus_max), payments=[])
            await state.set_state(CleaningOrderFSM.bonus_spend)
            kb = ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text=f"Списать {int(bonus_max)} бонусов")],
                    [KeyboardButton(text="Не списывать")],
                    [KeyboardButton(text="Отмена")],
                ],
                resize_keyboard=True,
            )
            await msg.answer(
                f"Бонусов у клиента: {balance}. Максимум к списанию: {int(bonus_max)}.\n"
                "Выберите списание:",
                reply_markup=kb,
            )
            return
        await state.update_data(bonus_spend=0, bonus_step_done=True, payments=[])
    await state.set_state(CleaningOrderFSM.pay_amount)
    await msg.answer(f"Сумма по «{method}»:", reply_markup=cancel_kb)


@router.message(CleaningOrderFSM.pay_amount, F.text)
async def got_pay_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    data = await state.get_data()
    payments = list(data.get("payments") or [])
    method = data.get("pending_pay_method")
    payments.append({"method": method, "amount": str(amount)})
    await state.update_data(payments=payments, pending_pay_method=None)
    parts = [PaymentPart(p["method"], Decimal(p["amount"])) for p in payments]
    total = Decimal(data["total_amount"])
    used = Decimal(int(data.get("bonus_spend") or 0))
    ok, error = validate_payment_parts(parts, total, used)
    diff = sum((p.amount for p in parts), ZERO) - (total - used)
    if ok:
        await state.set_state(CleaningOrderFSM.expense_category)
        await msg.answer(
            "Оплата сошлась. Теперь расходы по заказу.\nВыберите категорию или «Готово»:",
            reply_markup=_expense_category_kb(),
        )
        return
    if diff > 0:
        await msg.answer(
            f"{error} Удалите лишнюю часть или начните заново /cleaning_order.",
            reply_markup=cancel_kb,
        )
        return
    remaining = -diff
    await state.set_state(CleaningOrderFSM.pay_method)
    await msg.answer(
        f"Принято. Осталось: {_money_str(remaining)}₽.\nВыберите следующий метод:",
        reply_markup=_pay_method_kb(allow_wire=False),
    )


@router.message(CleaningOrderFSM.expense_category, F.text)
async def got_expense_category(msg: Message, state: FSMContext) -> None:
    text = msg.text.strip()
    if text == "Готово":
        data = await state.get_data()
        if data.get("by_admin"):
            await state.set_state(CleaningOrderFSM.cash_holder)
            await msg.answer(ORDER_CASH_HOLDER_QUESTION, reply_markup=_cash_holder_kb())
            return
        await _ask_bday_or_confirm(msg, state)
        return
    if text not in CLEANING_EXPENSE_CATEGORIES:
        await msg.answer("Выберите категорию кнопкой или «Готово».", reply_markup=_expense_category_kb())
        return
    await state.update_data(pending_expense=text)
    await state.set_state(CleaningOrderFSM.expense_amount)
    await msg.answer(f"Сумма расхода по «{text}»:", reply_markup=cancel_kb)


@router.message(CleaningOrderFSM.expense_amount, F.text)
async def got_expense_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    data = await state.get_data()
    expenses = list(data.get("expenses") or [])
    category = data.get("pending_expense")
    expenses.append({"category": category, "amount": str(amount)})
    await state.update_data(expenses=expenses, pending_expense=None)
    await state.set_state(CleaningOrderFSM.expense_category)
    await msg.answer(
        f"Добавлено: {category} {_money_str(amount)}₽.\nЕщё расход? Или «Готово».",
        reply_markup=_expense_category_kb(),
    )


# ---------- шаг «Оля / Дима» уборки, которую проводит админ ----------
# Один ответ решает три вещи: куда наличные и карта, откуда расходы уборки и
# чья уборка (ТЗ docs/plans/2026-10-30-admin-cleaning-order.md, задача 2).

ORDER_CASH_HOLDER_QUESTION = (
    f"Чья уборка? «Оля» — деньги и расходы в «{CASH_HOLDER_OLYA_LABEL}», бригадир Ольга. "
    f"«Дима» — в «{CASH_HOLDER_DIMA_LABEL}», бригадир — вы."
)
OLYA_FOREMAN_NOT_CONFIGURED = (
    "Запись Оли не настроена (CLEANING_OLYA_FOREMAN_ID). Выберите «Дима» или «Отмена»."
)


def _foreman_display(fn: str | None, ln: str | None) -> str:
    return ((fn or "") + (" " + ln if ln else "")).strip()


async def _olya_foreman(conn: asyncpg.Connection) -> asyncpg.Record | None:
    foreman_id = get_olya_foreman_id()
    if foreman_id is None:
        return None
    return await get_active_foreman_by_id(conn, foreman_id)


@router.message(CleaningOrderFSM.cash_holder, F.text)
async def got_order_cash_holder(msg: Message, state: FSMContext, **kw) -> None:
    holder = _parse_cash_holder(msg.text)
    if holder is None:
        await _reask_cash_holder(msg)
        return
    pool: asyncpg.Pool = kw["pool"]
    async with pool.acquire() as conn:
        if holder == CASH_HOLDER_OLYA:
            foreman = await _olya_foreman(conn)
            if foreman is None:
                await msg.answer(OLYA_FOREMAN_NOT_CONFIGURED, reply_markup=_cash_holder_kb())
                return
            name = _foreman_display(foreman["fn"], foreman["ln"])
        else:
            fn, ln = await admin_foreman_name(conn, msg.from_user.id, msg.from_user.full_name)
            name = _foreman_display(fn, ln)
    await state.update_data(order_cash_holder=holder, order_foreman_name=name)
    await _ask_bday_or_confirm(msg, state)


BDAY_QUESTION = "Если знаете ДР клиента, введите ДД.ММ (или '-' чтобы пропустить):"
BDAY_FORMAT_ERROR = "Формат ДР: ДД.MM (например 05.11) или '-' чтобы пропустить"


def _bday_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="-")], [KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
    )


def parse_bday_ddmm(text: str | None) -> date | None:
    """«ДД.ММ» → дата с условным 2000 годом (как в химчистке, bot.py got_bday);
    2000 — високосный, поэтому 29.02 проходит. Иначе None."""
    m = re.fullmatch(r"(\d{2})\.(\d{2})", (text or "").strip())
    if not m:
        return None
    try:
        return date(2000, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


async def _ask_bday_or_confirm(msg: Message, state: FSMContext) -> None:
    """Перед подтверждением уборки спросить ДР клиента — только если в базе
    его нет и в этом проведении ещё не спрашивали (повторный заход на шаг
    «Оля / Дима» вопрос не повторяет). ДР нужен для поздравления и бонусов
    ко дню рождения: их начисляет общий `run_birthday_jobs` (bot.py) всем
    клиентам с `clients.birthday`, и химчисткой, и уборкой."""
    data = await state.get_data()
    if data.get("client_has_birthday") or data.get("bday_asked"):
        await _show_confirm(msg, state)
        return
    await state.update_data(bday_asked=True)
    await state.set_state(CleaningOrderFSM.maybe_bday)
    await msg.answer(BDAY_QUESTION, reply_markup=_bday_kb())


@router.message(CleaningOrderFSM.maybe_bday, F.text)
async def got_order_bday(msg: Message, state: FSMContext) -> None:
    text = (msg.text or "").strip()
    if text == "-":
        await state.update_data(new_birthday=None)
        await _show_confirm(msg, state)
        return
    bday = parse_bday_ddmm(text)
    if bday is None:
        await msg.answer(BDAY_FORMAT_ERROR, reply_markup=_bday_kb())
        return
    # В состоянии — строкой ISO, не date: так данные FSM остаются простыми.
    await state.update_data(new_birthday=bday.isoformat())
    await _show_confirm(msg, state)


def _bday_display(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        return date.fromisoformat(iso).strftime("%d.%m")
    except ValueError:
        return None


async def _show_confirm(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    total = Decimal(data["total_amount"])
    used = Decimal(int(data.get("bonus_spend") or 0))
    payments = data.get("payments") or []
    expenses = data.get("expenses") or []
    primary_method = payments[0]["method"] if payments else ""
    earned = calculate_bonus_earned(primary_method, total - used)
    lines = [
        "Подтвердите проведение уборки:",
        f"Клиент: {data.get('client_name') or '—'} ({data.get('phone_norm')})",
        f"Комментарий: {data.get('comment') or '—'}",
        f"Сумма чека: {_money_str(total)}₽",
        f"Бонусы: списано {int(used)}, начислено {earned}",
        "Оплата:",
    ]
    bday_text = _bday_display(data.get("new_birthday"))
    if bday_text:
        lines.insert(2, f"ДР: {bday_text}")
    for p in payments:
        lines.append(f"  • {p['method']}: {_money_str(Decimal(p['amount']))}₽")
    if expenses:
        lines.append("Расходы:")
        for e in expenses:
            lines.append(f"  • {e['category']}: {_money_str(Decimal(e['amount']))}₽")
    else:
        lines.append("Расходов нет.")
    if data.get("by_admin"):
        holder_label = (
            CASH_HOLDER_OLYA_LABEL
            if data.get("order_cash_holder") == CASH_HOLDER_OLYA
            else CASH_HOLDER_DIMA_LABEL
        )
        lines.append(f"Деньги и расходы: {holder_label}")
        lines.append(f"Бригадир: {data.get('order_foreman_name') or '—'}")
    await state.set_state(CleaningOrderFSM.confirm)
    await msg.answer("\n".join(lines), reply_markup=_confirm_kb())


async def _enqueue_cleaning_order_report(
    conn: asyncpg.Connection,
    *,
    order_id: int,
    foreman_name: str,
    client_phone: str,
    client_name: str,
    comment: str | None,
    total_amount: Decimal,
    payments: list[dict],
    expenses: list[dict],
    bonuses_used: Decimal,
    bonuses_earned: Decimal,
    profit: Decimal,
    balance_after: Decimal,
    olya_balance: Decimal | None = None,
    birthday_display: str | None = None,
) -> None:
    """Кладёт проведённую уборку в очередь `pending_order_reports`
    (`kind='cleaning'`). Сообщение в кассу клининга уйдёт из
    `run_pending_order_reports` (bot.py), когда у уборки появится связка в
    `adminbot.cleaning_links` — с адресом или без него, — либо по
    предохранителю в 30 минут. Номера уборок и заказов пересекаются, поэтому
    контур в очереди различает явный признак `kind`, а не догадка по
    `order_id` (задача 3 ТЗ «адреса в клининге», 2026-09-17).

    `olya_balance` — остаток денег Оли после уборки, None — уборка их не
    задела; едет в payload, строку «Деньги Оли» добавит отправка
    (реестр денег Оли, ТЗ 2026-10-05, задача 2)."""
    payload = {
        "order_id": order_id,
        "foreman_name": foreman_name,
        "client_phone": client_phone,
        "client_name": client_name,
        "comment": comment,
        "total_amount": str(total_amount),
        "payments": payments,
        "expenses": expenses,
        "bonuses_used": str(bonuses_used),
        "bonuses_earned": str(bonuses_earned),
        "profit": str(profit),
        "balance_after": str(balance_after),
        "olya_balance": str(olya_balance) if olya_balance is not None else None,
        "birthday_display": birthday_display,
    }
    await conn.execute(
        """
        INSERT INTO pending_order_reports (kind, order_id, payload)
        VALUES ('cleaning', $1, $2::jsonb)
        ON CONFLICT (kind, order_id) DO NOTHING
        """,
        order_id,
        json.dumps(payload, ensure_ascii=False),
    )


def _income_cash_holder(method: str) -> str:
    """Чьи деньги приход по уборке: «Наличные»/«Карта» — к Оле, остальное
    («Расчётный») — касса (решение владельца 05.10, п.1)."""
    if method in CLEANING_OLYA_PAYMENT_METHODS:
        return CASH_HOLDER_OLYA
    return CASH_HOLDER_DIMA


@router.message(CleaningOrderFSM.confirm, F.text == "Провести")
async def do_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    notification_rules: NotificationRules | None = kw.get("notification_rules")
    data = await state.get_data()
    foreman_tg = msg.from_user.id
    by_admin = bool(data.get("by_admin"))
    # Чьи наличные, карта и расходы уборки: у Оли всегда её деньги, у админа —
    # его ответ «Оля / Дима» (ТЗ 2026-10-30-admin-cleaning-order, задача 3).
    order_holder = CASH_HOLDER_OLYA

    async with pool.acquire() as conn:
        if by_admin:
            if not await is_cleaning_admin(conn, foreman_tg):
                await msg.answer("Доступ отозван.")
                await state.clear()
                return
            order_holder = data.get("order_cash_holder")
            foreman = None  # «Дима» — запись админа заводится в транзакции
            if order_holder == CASH_HOLDER_OLYA:
                foreman = await _olya_foreman(conn)
                if foreman is None:
                    await state.set_state(CleaningOrderFSM.cash_holder)
                    await msg.answer(OLYA_FOREMAN_NOT_CONFIGURED, reply_markup=_cash_holder_kb())
                    return
            elif order_holder != CASH_HOLDER_DIMA:
                await state.set_state(CleaningOrderFSM.cash_holder)
                await msg.answer(ORDER_CASH_HOLDER_QUESTION, reply_markup=_cash_holder_kb())
                return
        else:
            foreman = await conn.fetchrow(
                "SELECT id, fn, ln FROM cleaning_foremen WHERE tg_user_id=$1 AND is_active",
                foreman_tg,
            )
            if not foreman:
                await msg.answer("Доступ отозван.")
                await state.clear()
                return

        async with conn.transaction():
            if foreman is None:
                foreman = await ensure_admin_foreman(
                    conn, foreman_tg, msg.from_user.full_name
                )
            # клиент (upsert)
            if data.get("client_id"):
                client_row = await conn.fetchrow(
                    "SELECT id, full_name, phone, address, bonus_balance FROM clients WHERE id=$1",
                    data["client_id"],
                )
                if client_row is None:
                    await msg.answer("Клиент исчез из БД, отмените и повторите.")
                    return
            else:
                client_row = await upsert_client(
                    conn,
                    full_name=data.get("client_name") or "Клиент",
                    phone_norm=data["phone_norm"],
                )

            client_id = client_row["id"]
            # Адрес при проведении не заполняется — его позже допишет фоновый
            # проход `_backfill_address_for_table` из связки amoCRM (bot.py).
            total = Decimal(data["total_amount"])
            bonus_spend = int(data.get("bonus_spend") or 0)
            payments = data.get("payments") or []
            primary_method = payments[0]["method"] if payments else ""
            bonus_earned = calculate_bonus_earned(
                primary_method,
                total - Decimal(bonus_spend),
            )

            client_op_id = data.get("client_op_id")
            comment = data.get("comment")
            order_row = await conn.fetchrow(
                """
                INSERT INTO cleaning_orders
                    (client_id, foreman_id, address, comment, total_amount,
                     bonuses_used, bonuses_earned, client_op_id)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                ON CONFLICT (client_op_id) DO NOTHING
                RETURNING id
                """,
                client_id,
                foreman["id"],
                data.get("address"),
                comment,
                total,
                bonus_spend,
                bonus_earned,
                client_op_id,
            )
            if order_row is None:
                # уже было проведено по этому client_op_id — выходим тихо
                if by_admin:
                    await state.clear()
                    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
                    await msg.answer("Заказ уже проведён ранее.", reply_markup=kb)
                    return
                await msg.answer("Заказ уже проведён ранее.", reply_markup=ReplyKeyboardRemove())
                await state.clear()
                return
            order_id = order_row["id"]

            new_bday_iso = data.get("new_birthday")
            if new_bday_iso:
                # Известный ДР не перезаписываем: его могли ввести раньше,
                # в химчистке или админом.
                await conn.execute(
                    "UPDATE clients SET birthday=$1, last_updated=NOW() "
                    "WHERE id=$2 AND birthday IS NULL",
                    date.fromisoformat(new_bday_iso),
                    client_id,
                )

            for p in payments:
                method = p["method"]
                amount = Decimal(p["amount"])
                await conn.execute(
                    """
                    INSERT INTO cleaning_order_payments (order_id, method, amount)
                    VALUES ($1,$2,$3)
                    """,
                    order_id,
                    method,
                    amount,
                )
            parts = [PaymentPart(p["method"], Decimal(p["amount"])) for p in payments]
            touches_olya = False  # задела ли уборка деньги Оли
            for method, amount in cashbook_rows_from_payments(parts):
                holder = _income_cash_holder(method)
                if holder == CASH_HOLDER_OLYA:
                    holder = order_holder  # админ мог выбрать «Дима»
                touches_olya = touches_olya or holder == CASH_HOLDER_OLYA
                await record_income(
                    conn,
                    method=method,
                    amount=amount,
                    order_id=order_id,
                    cash_holder=holder,
                    comment=f"Заказ #{order_id}",
                )

            expenses = data.get("expenses") or []
            touches_olya = touches_olya or (bool(expenses) and order_holder == CASH_HOLDER_OLYA)
            for e in expenses:
                await record_expense(
                    conn,
                    category=e["category"],
                    amount=Decimal(e["amount"]),
                    order_id=order_id,
                    comment=e["category"],
                    # у Оли — всегда её деньги, у админа — его выбор «Оля / Дима»
                    cash_holder=order_holder,
                )

            # Бонусы клиента — обновляем общий баланс и пишем в bonus_transactions
            now_utc = datetime.now(timezone.utc)
            bonus_expires_at = (datetime.now(MOSCOW_TZ) + timedelta(days=365)).astimezone(timezone.utc)
            if bonus_spend > 0:
                await conn.execute(
                    """
                    INSERT INTO bonus_transactions
                        (client_id, delta, reason, created_at, happened_at, meta)
                    VALUES ($1, $2, 'spend', $3, $3,
                            jsonb_build_object('source','cleaning','order_id',$4::int))
                    """,
                    client_id,
                    -bonus_spend,
                    now_utc,
                    order_id,
                )
            if bonus_earned > 0:
                await conn.execute(
                    """
                    INSERT INTO bonus_transactions
                        (client_id, delta, reason, created_at, happened_at, expires_at, meta)
                    VALUES ($1, $2, 'accrual', $3, $3, $5,
                            jsonb_build_object('source','cleaning','order_id',$4::int))
                    """,
                    client_id,
                    bonus_earned,
                    now_utc,
                    order_id,
                    bonus_expires_at,
                )
            # Прибавляем и вычитаем, а не ставим прочитанное в начале: сгорание
            # между чтением клиента и этой записью иначе пропадёт из карточки.
            new_balance = int(await conn.fetchval(
                "UPDATE clients SET bonus_balance = COALESCE(bonus_balance, 0) - $1 + $2 "
                "WHERE id = $3 RETURNING bonus_balance",
                bonus_spend,
                bonus_earned,
                client_id,
            ))
            await _enqueue_cleaning_completed_notifications(
                conn,
                notification_rules,
                order_id=order_id,
                client_id=client_id,
                total=total,
                bonuses_used=bonus_spend,
                bonuses_earned=bonus_earned,
                bonus_balance=new_balance,
                amount_due=total - Decimal(bonus_spend),
                bonus_expires_at=bonus_expires_at if bonus_earned > 0 else None,
                is_wire_payment=bool(data.get("is_wire_payment")),
            )

            balance_after = await get_cleaning_balance(conn)
            # остаток Оли — в той же транзакции, что и запись; не задела — строки нет
            olya_balance = await get_olya_balance(conn) if touches_olya else None
            income_sum = sum(
                (a for _, a in cashbook_rows_from_payments(parts)), ZERO
            )
            expense_sum = sum(
                (Decimal(e["amount"]) for e in expenses), ZERO
            )
            profit = income_sum - expense_sum

        # Сообщение в кассу клининга не уходит отсюда напрямую: оно ставится
        # в очередь и уходит из run_pending_order_reports (bot.py), когда у
        # уборки появится связка в adminbot.cleaning_links — с адресом или
        # без него, — либо по предохранителю в 30 минут (задача 3 ТЗ «адреса
        # в клининге», 2026-09-17). Деньги в кассу клининга уже записаны выше
        # и ничего не ждут.
        foreman_name = (foreman["fn"] or "") + (" " + foreman["ln"] if foreman["ln"] else "")
        try:
            await _enqueue_cleaning_order_report(
                conn,
                order_id=order_id,
                foreman_name=foreman_name.strip() or "Бригадир",
                client_phone=data["phone_norm"],
                client_name=client_row["full_name"] or data.get("client_name") or "Клиент",
                comment=comment,
                total_amount=total,
                payments=payments,
                expenses=expenses,
                bonuses_used=Decimal(bonus_spend),
                bonuses_earned=Decimal(bonus_earned),
                profit=profit,
                balance_after=balance_after,
                olya_balance=olya_balance,
                birthday_display=_bday_display(data.get("new_birthday")),
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("cleaning order report enqueue failed for order_id=%s: %s", order_id, e)

    if by_admin:
        await state.clear()
        kb = await _after_op_kb(msg, state, kw, cleaning_main_kb())
        await msg.answer(
            f"Заказ #{order_id} проведён. Касса клининга: {_money_str(balance_after)}₽.",
            reply_markup=kb,
        )
        return
    await msg.answer(
        f"Заказ #{order_id} проведён. Касса клининга: {_money_str(balance_after)}₽.",
        reply_markup=cleaning_main_kb(),
    )
    await state.clear()


# ---------- /cleaning_balance ----------


@router.message(Command("cleaning_balance"))
@router.message(F.text.in_({"💰 Баланс", "💰 Баланс кассы клининга"}))
async def cleaning_balance_cmd(msg: Message, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_view_balance"):
        await msg.answer("Команда доступна только клинерам и администраторам.")
        return
    async with pool.acquire() as conn:
        balance = await get_cleaning_balance(conn)
        olya_balance = await get_olya_balance(conn)
        role = await get_user_role(conn, msg.from_user.id)
    # Деньги компании на руках у Оли (реестр денег Оли, ТЗ 2026-10-05, задача 4):
    # клинеру — «у вас на руках», остальным — «Деньги Оли».
    olya_label = "У вас на руках" if role == "cleaner" else CASH_HOLDER_OLYA_LABEL
    # `menu_kb` передаёт только кнопка «Баланс» меню админа (bot.py): с ответом
    # админ получает своё главное меню. Команда и кнопка Оли — без клавиатуры, как раньше.
    await msg.answer(
        f"Касса клининга: {_money_str(balance)}₽\n"
        f"{olya_label}: {_money_str(olya_balance)}₽",
        reply_markup=kw.get("menu_kb"),
    )


# ---------- /cleaning_olya ----------


@router.message(Command("cleaning_olya"))
async def cleaning_olya_cmd(msg: Message, **kw) -> None:
    """Деньги Оли для админов: остаток и последние 10 операций."""
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    async with pool.acquire() as conn:
        balance = await get_olya_balance(conn)
        entries = await list_olya_entries(conn, limit=10)
    await msg.answer(format_olya_register(balance=balance, entries=entries))


# ---------- cleaner client lookup ----------


@router.message(F.text == "🔍 Клиент")
async def cleaning_client_lookup_start(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_view_clients"):
        await msg.answer("Команда доступна только клинерам и администраторам.")
        return
    await state.clear()
    await state.set_state(CleaningClientLookupFSM.phone)
    await msg.answer("Введите номер телефона клиента:", reply_markup=cancel_kb)


@router.message(CleaningClientLookupFSM.phone, F.text)
async def cleaning_client_lookup_phone(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    raw = msg.text.strip()
    if not _is_valid_phone(raw):
        await msg.answer(
            "Формат номера: 9XXXXXXXXX, 8XXXXXXXXXX или +7XXXXXXXXXX",
            reply_markup=cancel_kb,
        )
        return
    async with pool.acquire() as conn:
        rec = await find_client_by_phone(conn, raw)
    await state.clear()
    if rec is None:
        await msg.answer("Не найдено.", reply_markup=cleaning_main_kb())
        return
    birthday = rec["birthday"].isoformat() if rec["birthday"] else "—"
    status = rec["status"] or "—"
    text = (
        f"👤 {rec['full_name'] or 'Без имени'}\n"
        f"📞 {rec['phone']}\n"
        f"💳 {rec['bonus_balance']}\n"
        f"🎂 {birthday}\n"
        f"🏷️ {status}"
    )
    await msg.answer(text, reply_markup=cleaning_main_kb())


# ---------- cleaner manual expense ----------


@router.message(Command("cleaning_expense"))
@router.message(F.text == "➖ Добавить расход")
async def foreman_expense_start(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_record_expense"):
        await msg.answer("Команда доступна только клинерам и администраторам.")
        return
    async with pool.acquire() as conn:
        role = await get_user_role(conn, msg.from_user.id)
    await state.clear()
    if role == "cleaner":
        # Расход кнопкой Оли — всегда из её денег, без вопроса (решение 05.10, п.3).
        await state.update_data(cash_holder=CASH_HOLDER_OLYA)
    else:
        # Админ ведёт этот сценарий — спросим «Оля / Дима», как в остальных
        # админских операциях с кассой (решение координатора к задаче 3).
        await state.update_data(ask_cash_holder=True)
    await state.set_state(CleaningForemanExpenseFSM.amount)
    await msg.answer("Введите сумму расхода:", reply_markup=cancel_kb)


@router.message(CleaningForemanExpenseFSM.amount, F.text)
async def foreman_expense_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    await state.update_data(amount=str(amount))
    await state.set_state(CleaningForemanExpenseFSM.category)
    await msg.answer("Выберите категорию расхода:", reply_markup=_expense_category_kb())


@router.message(CleaningForemanExpenseFSM.category, F.text)
async def foreman_expense_category(msg: Message, state: FSMContext) -> None:
    category = msg.text.strip()
    if category == "Готово":
        await msg.answer("Категория обязательна.", reply_markup=_expense_category_kb())
        return
    if category not in CLEANING_EXPENSE_CATEGORIES:
        await msg.answer("Выберите категорию кнопкой.", reply_markup=_expense_category_kb())
        return
    await state.update_data(category=category)
    data = await state.get_data()
    if data.get("ask_cash_holder"):
        await state.set_state(CleaningForemanExpenseFSM.cash_holder)
        await _ask_cash_holder(msg)
        return
    await state.set_state(CleaningForemanExpenseFSM.comment)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Без комментария")], [KeyboardButton(text="Отмена")]],
        resize_keyboard=True,
    )
    await msg.answer("Комментарий? (введите текст или нажмите «Без комментария»)", reply_markup=kb)


@router.message(CleaningForemanExpenseFSM.cash_holder, F.text)
async def foreman_expense_cash_holder(msg: Message, state: FSMContext) -> None:
    cash_holder = _parse_cash_holder(msg.text)
    if cash_holder is None:
        await _reask_cash_holder(msg)
        return
    await state.update_data(cash_holder=cash_holder)
    await state.set_state(CleaningForemanExpenseFSM.comment)
    await msg.answer(
        "Комментарий? (введите текст или нажмите «Без комментария»)",
        reply_markup=_comment_kb(),
    )


@router.message(CleaningForemanExpenseFSM.comment, F.text)
async def foreman_expense_comment(msg: Message, state: FSMContext) -> None:
    comment = msg.text.strip()
    if comment.casefold() == "без комментария" or not comment:
        comment = "Расход"
    await state.update_data(comment=comment)
    data = await state.get_data()
    amount = Decimal(data["amount"])
    await state.set_state(CleaningForemanExpenseFSM.confirm)
    lines = [
        "Подтвердите расход:",
        f"Категория: {data['category']}",
        f"Сумма: {_money_str(amount)}₽",
    ]
    if data.get("ask_cash_holder"):
        lines.append(_cash_holder_line(data["cash_holder"]))
    lines.append(f"Комментарий: {comment}")
    await msg.answer("\n".join(lines), reply_markup=_confirm_kb())


@router.message(CleaningForemanExpenseFSM.confirm, F.text == "Провести")
async def foreman_expense_confirm(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    amount = Decimal(data["amount"])
    category = data["category"]
    comment = data.get("comment") or "Расход"
    # Клинер — всегда деньги Оли (решение 05.10, п.3); админ выбрал на шаге
    # «Оля / Дима». Без отметки в данных — как раньше, деньги Оли.
    cash_holder = data.get("cash_holder") or CASH_HOLDER_OLYA
    async with pool.acquire() as conn:
        async with conn.transaction():
            await add_cash_expense(
                conn, category=category, amount=amount, comment=comment,
                cash_holder=cash_holder,
            )
            balance_after = await get_cleaning_balance(conn)
            olya_balance = (
                await get_olya_balance(conn) if cash_holder == CASH_HOLDER_OLYA else None
            )
    await send_cleaning_money_flow(
        bot,
        format_cash_op_alert(
            op_label="Расход",
            bucket=category,
            amount=amount,
            comment=comment,
            balance_after=balance_after,
            olya_balance=olya_balance,
        ),
    )
    await state.clear()
    kb = await _after_op_kb(msg, state, kw, cleaning_main_kb())
    await msg.answer(
        f"Расход списан. Касса: {_money_str(balance_after)}₽",
        reply_markup=kb,
    )


# ---------- выплата прибыли ----------
# Деньги делятся между получателями поровну. С 2026-10-05 выплату проводят
# только администраторы, командой (решение владельца): у клинера ни кнопки,
# ни права. Обработчик текста «💸 Выплата» остался — право он проверяет сам.


async def _start_dividend(msg: Message, state: FSMContext, pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        balance = await get_cleaning_balance(conn)
    await state.clear()
    await state.set_state(CleaningDividendFSM.amount)
    await msg.answer(
        f"Выплата прибыли. В кассе {_money_str(balance)}₽.\n"
        "Какую сумму хотите выдать?",
        reply_markup=cancel_kb,
    )


@router.message(Command("cleaning_dividend"))
async def start_cleaning_dividend(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    await _start_dividend(msg, state, pool)


@router.message(F.text == "💸 Выплата")
async def start_cleaning_payout_button(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_pay_dividend"):
        await msg.answer("Команда доступна только клинерам и администраторам.")
        return
    await _start_dividend(msg, state, pool)


@router.message(CleaningDividendFSM.amount, F.text)
async def div_amount(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    amount = parse_amount(msg.text)
    if amount is None:
        await msg.answer("Нужно число. Введите сумму или нажмите «Отмена».", reply_markup=cancel_kb)
        return

    recipients = configured_recipients()
    async with pool.acquire() as conn:
        balance = await get_cleaning_balance(conn)
    status, shares = check_payout(amount=amount, balance=balance, recipients=recipients)

    if status == PAYOUT_BAD_AMOUNT:
        await msg.answer("Сумма должна быть больше нуля.", reply_markup=cancel_kb)
        return
    if status == PAYOUT_NOT_ENOUGH:
        await msg.answer(
            f"В кассе {_money_str(balance)}₽ — на {_money_str(amount)}₽ не хватает.\n"
            "Введите другую сумму или нажмите «Отмена».",
            reply_markup=cancel_kb,
        )
        return
    if status == PAYOUT_NOT_DIVISIBLE:
        hint = largest_divisible_not_above(amount, len(recipients))
        text = f"{_money_str(amount)}₽ не делится поровну на {len(recipients)}."
        if hint > 0:
            text += f"\nБлижайшая подходящая сумма: {_money_str(hint)}₽."
        text += "\nВведите другую сумму или нажмите «Отмена»."
        await msg.answer(text, reply_markup=cancel_kb)
        return

    # Касса на момент ввода суммы — для текста подтверждения после шага
    # «Оля / Дима»; проведение всё равно перепроверит кассу в своей транзакции.
    await state.update_data(
        amount=str(amount),
        balance=str(balance),
        shares=[str(share) for share in shares],
    )
    await state.set_state(CleaningDividendFSM.cash_holder)
    await _ask_cash_holder(msg)


@router.message(CleaningDividendFSM.cash_holder, F.text)
async def div_cash_holder(msg: Message, state: FSMContext) -> None:
    cash_holder = _parse_cash_holder(msg.text)
    if cash_holder is None:
        await _reask_cash_holder(msg)
        return
    await state.update_data(cash_holder=cash_holder)
    data = await state.get_data()
    await state.set_state(CleaningDividendFSM.confirm)
    await msg.answer(
        format_dividend_payout_confirm(
            total=Decimal(data["amount"]),
            recipients=configured_recipients(),
            shares=[Decimal(share) for share in data["shares"]],
            balance=Decimal(data["balance"]),
            source_line=_cash_holder_line(cash_holder),
        ),
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningDividendFSM.confirm, F.text == "Провести")
async def div_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    amount = Decimal(data["amount"])
    cash_holder = data["cash_holder"]
    recipients = configured_recipients()
    olya_balance = None

    async with pool.acquire() as conn:
        async with conn.transaction():
            # Между вводом суммы и подтверждением касса могла измениться:
            # клинер мог провести заказ или расход с другого устройства.
            balance = await get_cleaning_balance(conn)
            status, shares = check_payout(
                amount=amount, balance=balance, recipients=recipients
            )
            if status != PAYOUT_OK:
                payout_id = None
            else:
                payout_id = await record_dividend(
                    conn, amount=amount, comment=dividend_comment(),
                    cash_holder=cash_holder,
                )
                balance = await get_cleaning_balance(conn)
                if cash_holder == CASH_HOLDER_OLYA:
                    olya_balance = await get_olya_balance(conn)

    await state.clear()
    if payout_id is None:
        kb = await _after_op_kb(msg, state, kw, cleaning_main_kb())
        await msg.answer(
            f"Касса изменилась, выплата не проведена. Сейчас в кассе {_money_str(balance)}₽.\n"
            "Начните заново.",
            reply_markup=kb,
        )
        return

    await send_cleaning_money_flow(
        bot,
        format_dividend_payout_alert(
            recipients=recipients, shares=shares, balance_after=balance,
            olya_balance=olya_balance,
        ),
    )
    # Запрос роли (П1, task-3-fixes.md) — после отправки в чат, чтобы её сбой
    # не помешал уведомлению о уже проведённой выплате.
    kb = await _after_op_kb(msg, state, kw, cleaning_main_kb())
    await msg.answer(
        f"Выплата #{payout_id} проведена. Касса клининга: {_money_str(balance)}₽",
        reply_markup=kb,
    )


# ---------- /cleaning_dividend_cancel N ----------


@router.message(Command("cleaning_dividend_cancel"))
async def start_dividend_cancel(
    msg: Message, state: FSMContext, command: CommandObject = None, **kw
) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    arg = ((command.args if command else "") or "").strip()
    if not arg.isdigit():
        async with pool.acquire() as conn:
            rows = await list_recent_dividends(conn)
        if not rows:
            await msg.answer("Выплат пока не было.")
            return
        lines = ["Последние выплаты:"]
        lines += [
            f"#{r['id']} — {_money_str(Decimal(r['amount']))}₽, "
            f"{r['happened_at'].astimezone(MOSCOW_TZ):%d.%m %H:%M}"
            for r in rows
        ]
        lines.append("Отмена: /cleaning_dividend_cancel N")
        await msg.answer("\n".join(lines))
        return

    await state.clear()
    await state.update_data(cancel_payout_id=int(arg))
    await state.set_state(CleaningDividendCancelFSM.confirm)
    await msg.answer(
        f"Отменить выплату #{arg}? Деньги вернутся в кассу.",
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningDividendCancelFSM.confirm, F.text == "Провести")
async def dividend_cancel_confirmed(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    payout_id = int(data["cancel_payout_id"])
    async with pool.acquire() as conn:
        async with conn.transaction():
            cancelled = await cancel_dividend(conn, payout_id=payout_id)
            balance_after = await get_cleaning_balance(conn)
            # Решение 05.10, п.6: выплата из денег Оли — её остаток после отмены в чат.
            olya_balance = (
                await get_olya_balance(conn)
                if cancelled is not None and cancelled["cash_holder"] == CASH_HOLDER_OLYA
                else None
            )
    await state.clear()
    if cancelled is None:
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(
            f"Выплата #{payout_id} не найдена или уже отменена.",
            reply_markup=kb,
        )
        return
    await send_cleaning_money_flow(
        bot,
        format_dividend_cancel_alert(
            payout_id=payout_id,
            amount=Decimal(cancelled["amount"]),
            balance_after=balance_after,
            olya_balance=olya_balance,
        ),
    )
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(
        f"Выплата #{payout_id} отменена. Касса клининга: {_money_str(balance_after)}₽",
        reply_markup=kb,
    )


# ---------- /cleaning_cash_add (manual income / deposit) ----------


@router.message(Command("cleaning_cash_add"))
async def start_cash_add(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    await state.clear()
    await state.set_state(CleaningCashAddFSM.method)
    await msg.answer(
        "Ручной приход в кассу клининга.\nВыберите метод:",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text=m) for m in CLEANING_PAYMENT_METHODS],
                [KeyboardButton(text="Отмена")],
            ],
            resize_keyboard=True,
        ),
    )


@router.message(CleaningCashAddFSM.method, F.text)
async def cash_add_method(msg: Message, state: FSMContext) -> None:
    if msg.text not in CLEANING_PAYMENT_METHODS:
        await msg.answer("Выберите метод кнопкой.", reply_markup=cancel_kb)
        return
    await state.update_data(method=msg.text)
    await state.set_state(CleaningCashAddFSM.amount)
    await msg.answer("Сумма (руб):", reply_markup=cancel_kb)


@router.message(CleaningCashAddFSM.amount, F.text)
async def cash_add_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    await state.update_data(amount=str(amount))
    await state.set_state(CleaningCashAddFSM.cash_holder)
    await _ask_cash_holder(msg, income=True)


@router.message(CleaningCashAddFSM.cash_holder, F.text)
async def cash_add_cash_holder(msg: Message, state: FSMContext) -> None:
    cash_holder = _parse_cash_holder(msg.text)
    if cash_holder is None:
        await _reask_cash_holder(msg)
        return
    await state.update_data(cash_holder=cash_holder)
    await state.set_state(CleaningCashAddFSM.comment)
    await msg.answer("Комментарий (или «-»):", reply_markup=cancel_kb)


@router.message(CleaningCashAddFSM.comment, F.text)
async def cash_add_comment(msg: Message, state: FSMContext) -> None:
    comment = msg.text.strip()
    if comment == "-":
        comment = ""
    await state.update_data(comment=comment)
    data = await state.get_data()
    await state.set_state(CleaningCashAddFSM.confirm)
    await msg.answer(
        f"Подтвердите приход: {data['method']} {_money_str(Decimal(data['amount']))}₽"
        f"\n{_cash_holder_line(data['cash_holder'], income=True)}"
        + (f"\nКомментарий: {comment}" if comment else ""),
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningCashAddFSM.confirm, F.text == "Провести")
async def cash_add_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    amount = Decimal(data["amount"])
    method = data["method"]
    comment = data.get("comment") or None
    cash_holder = data["cash_holder"]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await add_cash_income(
                conn, method=method, amount=amount, comment=comment,
                cash_holder=cash_holder,
            )
            balance_after = await get_cleaning_balance(conn)
            olya_balance = (
                await get_olya_balance(conn) if cash_holder == CASH_HOLDER_OLYA else None
            )
    await send_cleaning_money_flow(
        bot,
        format_cash_op_alert(
            op_label="Приход",
            bucket=method,
            amount=amount,
            comment=comment,
            balance_after=balance_after,
            olya_balance=olya_balance,
        ),
    )
    await state.clear()
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(
        f"Приход зачислен. Касса: {_money_str(balance_after)}₽",
        reply_markup=kb,
    )


# ---------- /cleaning_cash_withdrawal ----------


@router.message(Command("cleaning_cash_withdrawal"))
async def start_cash_withdrawal(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    await state.clear()
    await state.set_state(CleaningCashWithdrawalFSM.amount)
    await msg.answer(
        "Изъятие из кассы клининга (не считается расходом в P&L).\nСумма (руб):",
        reply_markup=cancel_kb,
    )


@router.message(CleaningCashWithdrawalFSM.amount, F.text)
async def cash_wd_amount(msg: Message, state: FSMContext) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    await state.update_data(amount=str(amount))
    await state.set_state(CleaningCashWithdrawalFSM.cash_holder)
    await _ask_cash_holder(msg)


@router.message(CleaningCashWithdrawalFSM.cash_holder, F.text)
async def cash_wd_cash_holder(msg: Message, state: FSMContext) -> None:
    cash_holder = _parse_cash_holder(msg.text)
    if cash_holder is None:
        await _reask_cash_holder(msg)
        return
    await state.update_data(cash_holder=cash_holder)
    await state.set_state(CleaningCashWithdrawalFSM.comment)
    await msg.answer("Комментарий (или «-»):", reply_markup=cancel_kb)


@router.message(CleaningCashWithdrawalFSM.comment, F.text)
async def cash_wd_comment(msg: Message, state: FSMContext) -> None:
    comment = msg.text.strip()
    if comment == "-":
        comment = ""
    await state.update_data(comment=comment)
    data = await state.get_data()
    await state.set_state(CleaningCashWithdrawalFSM.confirm)
    await msg.answer(
        f"Подтвердите изъятие: {_money_str(Decimal(data['amount']))}₽"
        f"\n{_cash_holder_line(data['cash_holder'])}"
        + (f"\nКомментарий: {comment}" if comment else ""),
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningCashWithdrawalFSM.confirm, F.text == "Провести")
async def cash_wd_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    amount = Decimal(data["amount"])
    comment = data.get("comment") or None
    cash_holder = data["cash_holder"]
    async with pool.acquire() as conn:
        async with conn.transaction():
            await add_cash_withdrawal(
                conn, amount=amount, comment=comment, cash_holder=cash_holder,
            )
            balance_after = await get_cleaning_balance(conn)
            olya_balance = (
                await get_olya_balance(conn) if cash_holder == CASH_HOLDER_OLYA else None
            )
    await send_cleaning_money_flow(
        bot,
        format_cash_op_alert(
            op_label="Изъятие",
            bucket="Касса клининга",
            amount=amount,
            comment=comment,
            balance_after=balance_after,
            olya_balance=olya_balance,
        ),
    )
    await state.clear()
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(
        f"Изъятие проведено. Касса: {_money_str(balance_after)}₽",
        reply_markup=kb,
    )


# ---------- /cleaning_move: перемещение между кучками ----------
# «Деньги Ольга» ↔ «Касса (Дима)»; вся касса клининга не меняется (ТЗ
# docs/plans/2026-10-05-olya-money-move.md, задача 3). Остаток источника
# проверяется на шаге суммы и ещё раз под замком при записи (record_cash_move).

_CASH_MOVE_SOURCES = {
    CASH_HOLDER_OLYA_LABEL: CASH_HOLDER_OLYA,
    CASH_HOLDER_DIMA_LABEL: CASH_HOLDER_DIMA,
}


def _cash_move_source_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=CASH_HOLDER_OLYA_LABEL),
                KeyboardButton(text=CASH_HOLDER_DIMA_LABEL),
            ],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
    )


def _cash_move_exceeds_text(label: str, balance: Decimal) -> str:
    return f"Нельзя больше остатка: в «{label}» {_money_str(balance)}₽."


@router.message(Command("cleaning_move"))
async def start_cash_move(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    await state.clear()
    await state.set_state(CleaningCashMoveFSM.source)
    await msg.answer("Откуда перемещаем?", reply_markup=_cash_move_source_kb())


@router.message(CleaningCashMoveFSM.source, F.text)
async def cash_move_source(msg: Message, state: FSMContext, **kw) -> None:
    source = _CASH_MOVE_SOURCES.get(msg.text.strip())
    if source is None:
        await msg.answer(
            f"Выберите «{CASH_HOLDER_OLYA_LABEL}» или «{CASH_HOLDER_DIMA_LABEL}» "
            "кнопками ниже.",
            reply_markup=_cash_move_source_kb(),
        )
        return
    pool: asyncpg.Pool = kw["pool"]
    async with pool.acquire() as conn:
        balance = await get_holder_balance(conn, source)
    label = cash_holder_label(source)
    if balance <= 0:
        await state.clear()
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(
            f"В «{label}» {_money_str(balance)}₽ — перемещать нечего.",
            reply_markup=kb,
        )
        return
    await state.update_data(source=source)
    await state.set_state(CleaningCashMoveFSM.amount)
    await msg.answer(
        f"{cash_move_route(source)}. Сейчас в «{label}»: {_money_str(balance)}₽. "
        "Сумма (руб):",
        reply_markup=cancel_kb,
    )


@router.message(CleaningCashMoveFSM.amount, F.text)
async def cash_move_amount(msg: Message, state: FSMContext, **kw) -> None:
    amount = parse_amount(msg.text)
    if amount is None or amount <= 0:
        await msg.answer("Нужно число > 0.", reply_markup=cancel_kb)
        return
    source = (await state.get_data())["source"]
    pool: asyncpg.Pool = kw["pool"]
    async with pool.acquire() as conn:
        balance = await get_holder_balance(conn, source)
    if amount > balance:
        await msg.answer(
            _cash_move_exceeds_text(cash_holder_label(source), balance),
            reply_markup=cancel_kb,
        )
        return
    await state.update_data(amount=str(amount))
    await state.set_state(CleaningCashMoveFSM.comment)
    await msg.answer("Комментарий (или «-»):", reply_markup=cancel_kb)


@router.message(CleaningCashMoveFSM.comment, F.text)
async def cash_move_comment(msg: Message, state: FSMContext) -> None:
    comment = msg.text.strip()
    if comment == "-":
        comment = ""
    await state.update_data(comment=comment)
    data = await state.get_data()
    await state.set_state(CleaningCashMoveFSM.confirm)
    await msg.answer(
        "Подтвердите перемещение"
        f"\n{cash_move_route(data['source'])}: {_money_str(Decimal(data['amount']))}₽"
        + (f"\nКомментарий: {comment}" if comment else ""),
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningCashMoveFSM.confirm, F.text == "Провести")
async def cash_move_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    source = data["source"]
    amount = Decimal(data["amount"])
    comment = data.get("comment") or None
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                move_id = await record_cash_move(
                    conn, source=source, amount=amount, comment=comment
                )
                # Замок перемещений держится до конца транзакции — остатки
                # для чата согласованы с записью.
                olya_balance = await get_olya_balance(conn)
                dima_balance = await get_dima_balance(conn)
    except CashMoveExceedsBalance as exc:
        await state.clear()
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(
            _cash_move_exceeds_text(exc.label, exc.balance),
            reply_markup=kb,
        )
        return
    await state.clear()
    await send_cleaning_money_flow(
        bot,
        format_cash_move_alert(
            route=cash_move_route(source),
            amount=amount,
            comment=comment,
            olya_balance=olya_balance,
            dima_balance=dima_balance,
        ),
    )
    # Запрос роли (П1, task-3-fixes.md) — после отправки в чат, чтобы её сбой
    # не помешал уведомлению о уже проведённом перемещении.
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(f"Перемещение #{move_id} проведено.", reply_markup=kb)


# ---------- /cleaning_move_delete [N]: удаление перемещения ----------
# По образцу /cleaning_dividend_cancel (ТЗ docs/plans/2026-10-05-olya-money-move.md,
# задача 4). Удаление проверяется на шаге подтверждения (check_cash_move_delete)
# и ещё раз под замком при «Провести» (delete_cash_move).

# id строк кассы — integer (serial): номер больше не может существовать, а в
# запрос не влезет — отвечаем как на «не найдено».
_PG_INT4_MAX = 2_147_483_647


def _cash_move_not_found_text(move_id: int) -> str:
    return f"Перемещение #{move_id} не найдено или уже удалено."


def _cash_move_goes_negative_text(label: str, balance: Decimal) -> str:
    return f"Нельзя: в «{label}» станет {_money_str(balance)}₽."


@router.message(Command("cleaning_move_delete"))
async def start_cash_move_delete(
    msg: Message, state: FSMContext, command: CommandObject = None, **kw
) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_manage_cash"):
        await msg.answer("Команда доступна только администраторам.")
        return
    arg = ((command.args if command else "") or "").strip()
    if not arg.isdecimal():
        async with pool.acquire() as conn:
            rows = await list_recent_cash_moves(conn)
        if not rows:
            await msg.answer("Перемещений пока не было.")
            return
        lines = ["Последние перемещения:"]
        lines += [
            f"#{r['id']} — {cash_move_route(r['cash_holder'])}: "
            f"{_money_str(Decimal(r['amount']))}₽, "
            f"{r['happened_at'].astimezone(MOSCOW_TZ):%d.%m %H:%M}"
            for r in rows
        ]
        lines.append("Удалить: /cleaning_move_delete N")
        await msg.answer("\n".join(lines))
        return

    move_id = int(arg)
    # Команда с номером начинает новый сценарий: прежнее подтверждение не висит.
    await state.clear()
    if move_id > _PG_INT4_MAX:
        kb = await _after_op_kb(msg, state, kw, None)
        await msg.answer(_cash_move_not_found_text(move_id), reply_markup=kb)
        return
    try:
        async with pool.acquire() as conn:
            move = await check_cash_move_delete(conn, move_id=move_id)
    except CashMoveDeleteGoesNegative as exc:
        kb = await _after_op_kb(msg, state, kw, None)
        await msg.answer(
            _cash_move_goes_negative_text(exc.label, exc.balance), reply_markup=kb
        )
        return
    if move is None:
        kb = await _after_op_kb(msg, state, kw, None)
        await msg.answer(_cash_move_not_found_text(move_id), reply_markup=kb)
        return
    await state.update_data(move_id=move_id)
    await state.set_state(CleaningCashMoveDeleteFSM.confirm)
    await msg.answer(
        f"Удалить перемещение #{move_id}?"
        f"\n{cash_move_route(move['cash_holder'])}: {_money_str(Decimal(move['amount']))}₽",
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningCashMoveDeleteFSM.confirm, F.text == "Провести")
async def cash_move_delete_provesti(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    move_id = int((await state.get_data())["move_id"])
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                deleted = await delete_cash_move(conn, move_id=move_id)
                if deleted is not None:
                    # Замок перемещений держится до конца транзакции — остатки
                    # для чата согласованы с удалением.
                    olya_balance = await get_olya_balance(conn)
                    dima_balance = await get_dima_balance(conn)
    except CashMoveDeleteGoesNegative as exc:
        await state.clear()
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(
            _cash_move_goes_negative_text(exc.label, exc.balance),
            reply_markup=kb,
        )
        return
    await state.clear()
    if deleted is None:
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(_cash_move_not_found_text(move_id), reply_markup=kb)
        return
    await send_cleaning_money_flow(
        bot,
        format_cash_move_delete_alert(
            move_id=move_id,
            route=cash_move_route(deleted["cash_holder"]),
            amount=Decimal(deleted["amount"]),
            olya_balance=olya_balance,
            dima_balance=dima_balance,
        ),
    )
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(f"Перемещение #{move_id} удалено.", reply_markup=kb)


# ---------- /cleaning_cancel_order N ----------


@router.message(Command("cleaning_cancel_order"))
async def start_cancel_order(
    msg: Message, state: FSMContext, command: CommandObject = None, **kw
) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_cancel_orders"):
        await msg.answer("Команда доступна только администраторам.")
        return
    arg = (command.args if command else "") or ""
    arg = arg.strip()
    if not arg.isdigit():
        await msg.answer("Использование: /cleaning_cancel_order N (N — id заказа уборки).")
        return
    order_id = int(arg)
    await state.clear()
    await state.update_data(cancel_order_id=order_id)
    await state.set_state(CleaningCancelOrderFSM.confirm)
    await msg.answer(
        f"Отменить заказ уборки #{order_id}?\n"
        "Будут soft-deleted все кассовые строки заказа, бонусы клиента откатятся.",
        reply_markup=_confirm_kb(),
    )


@router.message(CleaningCancelOrderFSM.confirm, F.text == "Провести")
async def cancel_order_confirmed(msg: Message, state: FSMContext, **kw) -> None:
    pool: asyncpg.Pool = kw["pool"]
    bot = kw["bot"]
    data = await state.get_data()
    order_id = int(data["cancel_order_id"])
    async with pool.acquire() as conn:
        async with conn.transaction():
            result = await cancel_order(conn, order_id=order_id)
            balance_after = await get_cleaning_balance(conn) if result else None
            # Решение 05.10, п.6: у уборки были строки денег Оли — её остаток после отмены.
            olya_balance = (
                await get_olya_balance(conn)
                if result and result["olya_rows_deleted"]
                else None
            )
    await state.clear()
    if result is None:
        kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
        await msg.answer(
            f"Заказ #{order_id} не найден или уже отменён.",
            reply_markup=kb,
        )
        return
    await send_cleaning_money_flow(
        bot,
        format_cancel_order_alert(
            order_id=result["order_id"],
            address=result["address"],
            total_amount=result["total_amount"],
            bonuses_used=result["bonuses_used"],
            bonuses_earned=result["bonuses_earned"],
            cashbook_rows_deleted=result["cashbook_rows_deleted"],
            balance_after=balance_after,
            olya_balance=olya_balance,
        ),
    )
    kb = await _after_op_kb(msg, state, kw, ReplyKeyboardRemove())
    await msg.answer(
        f"Заказ #{order_id} отменён. Касса: {_money_str(balance_after)}₽",
        reply_markup=kb,
    )


# ---------- /cleaning_cash day|month|year ----------


@router.message(Command("cleaning_cash"))
async def cleaning_cash_report(
    msg: Message, command: CommandObject = None, **kw
) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_view_reports"):
        await msg.answer("Команда доступна только администраторам.")
        return
    arg = ((command.args if command else "") or "").strip().lower() or "day"
    if arg not in {"day", "month", "year"}:
        await msg.answer("Использование: /cleaning_cash day|month|year")
        return
    start_utc, end_utc, label = _period_bounds(arg)
    async with pool.acquire() as conn:
        report = await get_cleaning_cash_report(conn, start_utc, end_utc)
        balance_after = await get_cleaning_balance(conn)
    await msg.answer(
        format_cash_report(label=label, report=report, balance_after=balance_after)
    )


# ---------- /cleaning_orders day|month ----------


@router.message(Command("cleaning_orders"))
async def cleaning_orders_list(
    msg: Message, command: CommandObject = None, **kw
) -> None:
    pool: asyncpg.Pool = kw["pool"]
    if not await _has_permission(pool, msg.from_user.id, "cleaning_view_reports"):
        await msg.answer("Команда доступна только администраторам.")
        return
    arg = ((command.args if command else "") or "").strip().lower() or "day"
    if arg not in {"day", "month"}:
        await msg.answer("Использование: /cleaning_orders day|month")
        return
    start_utc, end_utc, label = _period_bounds(arg)
    async with pool.acquire() as conn:
        orders = await get_cleaning_orders_list(conn, start_utc, end_utc)
    await msg.answer(format_orders_list(label=label, orders=orders))

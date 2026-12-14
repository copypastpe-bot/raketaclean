"""amoCRM автообзвона: сделки нажавшим «1» и метка бонусов (ТЗ 2026-12-12, задача 3).

Предложение — из кампании строки (ТЗ 2026-12-14 «таблица обзвона», задача 4):
название сделки — название кампании, в примечании — её бонусы, срок и название,
в метке — её число бонусов.

`LeadcallCrm.tick` — шаг того же 30-секундного цикла автообзвона
(`days.LeadcallLoop`), после шага звонков.

Сделка. Нажавшему «1» шаг звонков ставит `deal_status='queued'`. Сделки
выпускаются по одной: с 10:00 до 20:00 МСК, не чаще одной в 10 минут и только
когда автозвонок никому не звонит — дальше сделку по тегу «Отклик на промо»
ведёт он. Номер сделки пишется в базу сразу после создания, `deal_status` при
этом остаётся `queued`; `created` — после примечания. Строка `queued` с номером
сделки — «сделка есть, примечания нет»: повтор дописывает только примечание,
второй сделки не заводит, и 10-минутная пауза к нему не применяется.

Метка. Ответившим без «1» (`answered`, `pressed_2`) — бонусы кампании в поле
«Бонусные баллы» каждого контакта amoCRM, у которого среди телефонов есть этот номер;
таких контактов нет — `no_contact`. Окна у метки нет.

Сбой — повтор следующим проходом; три подряд — `failed`, по сделке ещё и
сообщение владельцу. Сделка при этом уже заведена (не вышло только примечание) —
`created` без сообщения: её ведёт автозвонок, иначе человеку позвонят двое.
Счётчик сбоев сбрасывается только после записи итога в базу: итог не записался —
следующий проход пишет только его, amoCRM не зовёт. Номер заведённой сделки
помнится по строке до записи в базу: повтор второй сделки не заводит.
Счётчики и номера живут в памяти процесса: перезапуск даёт строке ещё до трёх
попыток (решение координатора). Текст ошибки в журнал и в `last_error` — с
телефонами под маской.

Репетиция (`LEADCALL_DRY_RUN`) строк звонков не заводит, поэтому шаг в ней
ничего не делает — ни amoCRM, ни базы; клиент амо у неё всё равно
`rehearsal_amo`, который писать не может.
"""

from __future__ import annotations

import logging
import traceback
from datetime import datetime, time, timedelta, timezone
from typing import Any, Callable, Optional

from adminbot.amo import ids
from adminbot.amo.fields import MOSCOW_TZ, contact_phones, enum_field
from adminbot.autocall.leads import LEADCALL_TAG, PROMO_TAG
from adminbot.leadcall.store import LeadcallCrmCall
from adminbot.phone import for_owner, mask, mask_in_text
from adminbot.promo_callback.sync import FALLBACK_NAME

log = logging.getLogger("adminbot.leadcall")

DEAL_FROM = time(10, 0)               # МСК: сделки выпускаются с 10:00
DEAL_UNTIL = time(20, 0)              # МСК: до 20:00, дальше ждут утра
DEAL_GAP = timedelta(seconds=600)     # не чаще одной сделки в 10 минут
MAX_ATTEMPTS = 3                      # столько сбоев подряд — и строка `failed`

DEAL_CREATED = "created"
DEAL_FAILED = "failed"
METKA_DONE = "done"
METKA_NO_CONTACT = "no_contact"
METKA_FAILED = "failed"

# Вид сообщения владельцу (см. tg/outbox.py): сделку по нажавшему «1» завести не вышло.
MAIL_LEADCALL_DEAL_FAILED = "leadcall_deal_failed"


def note_text(pressed_at: datetime, *, bonus: int, bonus_expires_at: datetime,
              campaign: str) -> str:
    """Примечание в сделку: когда нажал «1» и что обещано кампанией (даты по Москве)."""
    when = pressed_at.astimezone(MOSCOW_TZ).strftime("%d.%m %H:%M")
    until = bonus_expires_at.astimezone(MOSCOW_TZ).strftime("%d.%m")
    return (f"🤖 Автообзвон {when}: нажал «1». Начислено {bonus} бонусов до {until}, "
            f"кампания «{campaign}».")


def deal_failed_text(phone10: str, error: str) -> str:
    """Сообщение владельцу: телефон целиком — ему звонить самому."""
    return (f"Автообзвон: не завёл сделку по {for_owner(phone10)} — позвоните сами. "
            f"Ошибка: {error}")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _error_text(exc: BaseException) -> str:
    return mask_in_text(str(exc) or type(exc).__name__)


def _trace(exc: BaseException) -> str:
    return mask_in_text("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))


class LeadcallCrm:
    """Шаг цикла автообзвона: сделки из очереди и метки в контактах amoCRM."""

    def __init__(self, store: Any, amo: Any, own_pool: Any, mail: Any, settings: Any, *,
                 now: Callable[[], datetime] = _utc_now) -> None:
        self.store = store
        self.amo = amo
        self.own_pool = own_pool
        self.mail = mail
        self.settings = settings
        self.now = now
        # Сбои подряд и текст последнего — по строке; живут, пока итог не записан.
        self._deal_failures: dict[int, int] = {}
        self._deal_errors: dict[int, str] = {}
        self._metka_failures: dict[int, int] = {}
        self._metka_errors: dict[int, str] = {}
        # Заведённая сделка по строке (номер, когда заведена): запись номера
        # в базу могла не пройти, а повтор не должен заводить вторую.
        self._made_deals: dict[int, tuple[int, datetime]] = {}
        # Контакт сделки по строке: заведённый контакт амо находит по телефону
        # не сразу, а повтор после сбоя не должен заводить второй.
        self._contacts: dict[int, int] = {}

    async def tick(self) -> None:
        if self.settings.leadcall_dry_run:
            return
        now = self.now()
        await self._deals(now)
        await self._metka()

    # --- сделки ---

    async def _deals(self, now: datetime) -> None:
        # Сделка уже есть — только примечание, без окна и пауз.
        for call in await self.store.deals_without_note():
            await self._deal(call, now)

        if not (DEAL_FROM <= now.astimezone(MOSCOW_TZ).time() < DEAL_UNTIL):
            return
        last = await self.store.last_deal_created_at()
        if last is not None and now - last < DEAL_GAP:
            return
        if await self.store.autocall_busy():
            return
        call = await self.store.next_queued_deal()
        if call is not None:
            await self._deal(call, now)

    async def _deal(self, call: LeadcallCrmCall, now: datetime) -> None:
        if self._deal_failures.get(call.id, 0) >= MAX_ATTEMPTS:
            await self._deal_give_up(call)             # итог не записан — только он
            return
        deal_id = call.deal_id
        try:
            if deal_id is None:
                made = self._made_deals.get(call.id)
                if made is None:
                    contact_id = await self._deal_contact(call)
                    intent = await self.amo.create_lead(
                        name=call.label, pipeline_id=ids.PIPELINE_PRIMARY,
                        status_id=ids.PRIM_STAGE_NEW_LEAD, contact_id=contact_id,
                        custom_fields=[enum_field(ids.FIELD_SOURCE,
                                                  ids.SOURCE_ENUM_ACTIVE_SALE)],
                        tags=[PROMO_TAG, LEADCALL_TAG])
                    if intent.entity_id is None:
                        raise RuntimeError("amoCRM не вернула номер новой сделки")
                    made = self._made_deals[call.id] = (intent.entity_id, now)
                deal_id = made[0]
                # Номер сделки — в базу сразу: повтор заведёт только примечание.
                await self.store.save_deal(call.id, deal_id, made[1])
            pressed_at = call.finished_at or call.started_at or now
            await self.amo.add_note(deal_id, note_text(
                pressed_at, bonus=call.bonus, bonus_expires_at=call.bonus_expires_at,
                campaign=call.label))
            await self.store.set_crm_status(call.id, deal_status=DEAL_CREATED)
        except Exception as exc:                       # noqa: BLE001 — сбой CRM или базы
            await self._deal_failed(call, exc)
            return
        self._forget_deal(call.id)
        log.info("Автообзвон: звонок №%s на %s — сделка #%s заведена", call.id,
                 mask(call.phone10), deal_id)

    async def _deal_contact(self, call: LeadcallCrmCall) -> int:
        contact_id = self._contacts.get(call.id)
        if contact_id is None:
            found = await self._contacts_with_phone(call.phone10)
            contact_id = found[0] if found else None
        if contact_id is None:
            created = await self.amo.create_contact(name=FALLBACK_NAME,
                                                    phone="+7" + call.phone10)
            if created.entity_id is None:
                raise RuntimeError("amoCRM не вернула номер нового контакта")
            contact_id = created.entity_id
        self._contacts[call.id] = contact_id
        return contact_id

    async def _deal_failed(self, call: LeadcallCrmCall, exc: Exception) -> None:
        attempts = self._deal_failures.get(call.id, 0) + 1
        error = _error_text(exc)
        self._deal_failures[call.id] = attempts
        self._deal_errors[call.id] = error
        log.warning("Автообзвон: звонок №%s на %s — сделка, попытка %s/%s не удалась: %s",
                    call.id, mask(call.phone10), attempts, MAX_ATTEMPTS, error)
        if attempts < MAX_ATTEMPTS:
            await self._save_quietly(call, error=error)
            return
        await self._deal_give_up(call)

    async def _deal_give_up(self, call: LeadcallCrmCall) -> None:
        """Три сбоя подряд: итог в базу; не записался — счётчик остаётся до повтора.

        Сделки нет — `failed` и сообщение владельцу. Сделка есть (не вышло только
        примечание) — `created` без сообщения: её ведёт автозвонок, иначе позвонят двое.
        """
        error = self._deal_errors.get(call.id, "")
        made = self._made_deals.get(call.id)
        deal_id = call.deal_id if call.deal_id is not None else (made[0] if made else None)
        try:
            if deal_id is None:
                await self.store.set_crm_status(call.id, deal_status=DEAL_FAILED, error=error)
            else:
                if call.deal_id is None:
                    await self.store.save_deal(call.id, deal_id, made[1])
                await self.store.set_crm_status(call.id, deal_status=DEAL_CREATED, error=error)
        except Exception as exc:                       # noqa: BLE001 — повтор следующим проходом
            log.error("Автообзвон: звонок №%s — итог по сделке не записан\n%s",
                      call.id, _trace(exc))
            return
        self._forget_deal(call.id)
        if deal_id is None:
            await self._tell_owner(call, error)
        else:
            log.warning("Автообзвон: звонок №%s на %s — сделка #%s есть, примечание не "
                        "записано: %s", call.id, mask(call.phone10), deal_id, error)

    def _forget_deal(self, call_id: int) -> None:
        for memory in (self._deal_failures, self._deal_errors, self._contacts, self._made_deals):
            memory.pop(call_id, None)

    async def _tell_owner(self, call: LeadcallCrmCall, error: str) -> None:
        try:
            await self.mail.send(deal_failed_text(call.phone10, error),
                                 kind=MAIL_LEADCALL_DEAL_FAILED, ref=call.id)
        except Exception as exc:                       # noqa: BLE001 — строка уже `failed`
            log.error("Автообзвон: звонок №%s — сообщение о несозданной сделке не ушло\n%s",
                      call.id, _trace(exc))

    # --- метка: бонусы кампании ---

    async def _metka(self) -> None:
        for call in await self.store.pending_metka():
            if self._metka_failures.get(call.id, 0) >= MAX_ATTEMPTS:
                await self._metka_give_up(call)        # итог не записан — только он
                continue
            try:
                contact_ids = await self._contacts_with_phone(call.phone10)
                for contact_id in contact_ids:
                    await self.amo.set_contact_number_field(
                        contact_id, field_id=ids.FIELD_CONTACT_BONUS, value=call.bonus)
                status = METKA_DONE if contact_ids else METKA_NO_CONTACT
                await self.store.set_crm_status(call.id, metka_status=status)
            except Exception as exc:                   # noqa: BLE001 — сбой CRM или базы
                await self._metka_failed(call, exc)
                continue
            self._forget_metka(call.id)
            log.info("Автообзвон: звонок №%s на %s — метка %s, контактов %s", call.id,
                     mask(call.phone10), status, len(contact_ids))

    async def _metka_failed(self, call: LeadcallCrmCall, exc: Exception) -> None:
        attempts = self._metka_failures.get(call.id, 0) + 1
        error = _error_text(exc)
        self._metka_failures[call.id] = attempts
        self._metka_errors[call.id] = error
        log.warning("Автообзвон: звонок №%s на %s — метка, попытка %s/%s не удалась: %s",
                    call.id, mask(call.phone10), attempts, MAX_ATTEMPTS, error)
        if attempts < MAX_ATTEMPTS:
            await self._save_quietly(call, error=error)
            return
        await self._metka_give_up(call)

    async def _metka_give_up(self, call: LeadcallCrmCall) -> None:
        """Три сбоя подряд: `failed` в базу; не записался — счётчик остаётся до повтора."""
        if await self._save_quietly(call, metka_status=METKA_FAILED,
                                    error=self._metka_errors.get(call.id)):
            self._forget_metka(call.id)

    def _forget_metka(self, call_id: int) -> None:
        self._metka_failures.pop(call_id, None)
        self._metka_errors.pop(call_id, None)

    # --- общее ---

    async def _contacts_with_phone(self, phone10: str) -> list[int]:
        """Все контакты, у которых среди телефонов есть этот номер (10 цифр).

        Амо ищет подстрокой, поэтому найденных проверяем сами, как
        `PromoCallbackSync._find_contact`.
        """
        found: list[int] = []
        for contact in await self.amo.find_contacts_by_phone(phone10):
            contact_id = contact.get("id")
            if contact_id is None or phone10 not in contact_phones(contact):
                continue
            if int(contact_id) not in found:
                found.append(int(contact_id))
        return found

    async def _save_quietly(self, call: LeadcallCrmCall, **fields: Any) -> bool:
        """Отметка сбоя сама не роняет проход: база бывает недоступна."""
        try:
            await self.store.set_crm_status(call.id, **fields)
        except Exception as exc:                       # noqa: BLE001
            log.error("Автообзвон: звонок №%s — отметка о сбое не записана\n%s",
                      call.id, _trace(exc))
            return False
        return True

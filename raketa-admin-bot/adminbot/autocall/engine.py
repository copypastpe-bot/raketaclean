"""Движок автозвонка: связывает машину попыток (chain.py) с АТС и амо.

Устройство то же, что у движков заказов и календаря: движок не знает ни про
Postgres, ни про сеть напрямую — у него есть хранилище (store), телефония
(pbx) и клиент amoCRM (amo). Собственно решения «что делать дальше» уже
приняты в chain.py; здесь их только исполняют.

Три вещи, которые определяют устройство `process_due`:

1. **Намерение фиксируется до звонка.** Прежде чем попросить АТС набрать
   номер, движок сначала переводит цепочку в статус "calling" и уже
   увеличивает счётчик попыток. Если процесс упадёт между этой записью и
   ответом АТС (обрыв сети, рестарт сервиса, что угодно), к попытке никогда
   не вернутся дважды: при следующем проходе цепочка обнаружится в
   "calling" без call_id, исход взять неоткуда, и через
   CALL_OUTCOME_TIMEOUT_SEC она сама уйдёт в Outcome.UNKNOWN — как и
   положено пропавшей попытке, а не тихо забудется и не позвонит второй раз
   за ту же попытку.
2. **Репетиция не звонит и не оставляет следов в амо.** Она проговаривает
   «позвонил бы» владельцу один раз и закрывает цепочку — иначе тот же тик
   повторял бы «позвонил бы» бесконечно.
3. **Неизвестный исход = неудача менеджера.** Робот никогда не звонит
   бесконтрольно: если история АТС не отвечает дольше CALL_OUTCOME_TIMEOUT_SEC,
   движок считает попытку неудачной для менеджера и отдаёт её машине
   переходов как Outcome.UNKNOWN — chain.py дальше обращается с ней так же,
   как с любой другой неудачей менеджера.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional, Protocol, Sequence

import aiohttp

from adminbot.amo import ids
from adminbot.amo.client import AmoError
from adminbot.autocall.chain import (
    CANCEL_CLIENT_CALLED,
    CANCEL_MANAGER_CALLED,
    CARD_RETRY_CLIENT,
    CARD_RETRY_MANAGER,
    FINAL_STATUSES,
    STATUS_CALLING,
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_ERROR,
    STATUS_GAVE_UP,
    STATUS_QUEUED,
    Chain,
    Done,
    GaveUp,
    MoveLeadNoContact,
    NotifyManager,
    Outcome,
    Retry,
    advance,
)
from adminbot.autocall.notes import deal_note_text
from adminbot.autocall.pbx import Pbx
from adminbot.autocall.store import AutocallStore, ManagerCallbacks
from adminbot.autocall.window import next_call_moment
from adminbot.models import AutocallLead

log = logging.getLogger(__name__)

#: Сколько ждём исход попытки из истории АТС, прежде чем считать её
#: пропавшей (Outcome.UNKNOWN). Решение плана: молчание АТС — тоже
#: неудача менеджера, а не повод звонить клиенту ещё раз наугад.
#: 30 минут, а не 5 (решение Р-10, 2026-12-02): АТС пишет звонок в историю
#: только после его конца, поэтому разговор дольше срока выглядел как
#: «менеджер не взял» (4 из 44 разговоров с 02.09, 5–6,5 минуты).
CALL_OUTCOME_TIMEOUT_SEC = 1800

#: Сетевые сбои внутри process_due не роняют движок: цепочка уходит в
#: STATUS_ERROR и вернётся к работе через минуту (наблюдатель её найдёт
#: снова через store.due). Список — конкретные типы, а не голый Exception:
#: программный баг должен падать и быть заметным, а не тихо превращаться
#: в "error" со следующей попыткой через 60 секунд.
_TRANSIENT_ERRORS = (AmoError, aiohttp.ClientError, asyncio.TimeoutError, OSError)

#: Пауза перед повторной попыткой после сетевого сбоя.
_ERROR_RETRY = timedelta(seconds=60)


def _message_not_modified(exc: Exception) -> bool:
    """Telegram отказал в правке, потому что править нечего: текст и кнопка те же.

    Бывает при повторе шага после сбоя записи в базу. Сообщение уже такое, как
    нужно, — это удачная правка, а не повод слать новое. Узнаём по тексту
    ответа: движок не знает про aiogram и его классы ошибок.
    """
    return "message is not modified" in str(exc).lower()

NotifyManagerFn = Callable[[int, str], Awaitable[None]]
NotifyOwnerRehearsalFn = Callable[[int, Optional[str]], Awaitable[None]]
NotifyOwnerConnectedFn = Callable[[int], Awaitable[None]]


@dataclass(frozen=True)
class ManagerCard:
    """Сообщение менеджеру с кнопкой «Я уже перезвонил» — или его итог (ТЗ 2026-10-23).

    Движок решает, ЧТО сказать; текст строит `tg/autocall_cards.manager_card_text`
    там, где известны ссылка на амо и телефон клиента (main.py).

    kind     — вид из chain.CARD_KINDS;
    button   — показывать ли кнопку (пока впереди повтор — да, итог — нет);
    retry_at — когда повтор (уже после окна звонков), для retry_*;
    at       — момент события итога: соединил (done), звонок через АТС (client_called);
    now      — момент решения: повтор не сегодня — в тексте появится дата.
    """

    kind: str
    button: bool
    retry_at: Optional[datetime] = None
    at: Optional[datetime] = None
    now: Optional[datetime] = None


class ManagerChat(Protocol):
    """Личка менеджера в рабочем боте: отправить сообщение и поправить его."""

    async def send(self, lead_id: int, card: ManagerCard) -> int:
        """Отправить и вернуть номер сообщения."""

    async def edit(self, message_id: int, lead_id: int, card: ManagerCard) -> None:
        """Поправить отправленное; не вышло (сообщение удалено и т. п.) — исключение."""


class AutocallEngine:
    """Продвигает одну цепочку автозвонка на один шаг за вызов `process_due`."""

    def __init__(
        self,
        *,
        pbx: Pbx,
        amo: Any,
        store: AutocallStore,
        manager_dials: Sequence[str],
        window_from_hour: int = 10,
        window_to_hour: int = 20,
        notify_manager: Optional[NotifyManagerFn] = None,
        notify_owner_rehearsal: Optional[NotifyOwnerRehearsalFn] = None,
        notify_owner_connected: Optional[NotifyOwnerConnectedFn] = None,
        manager_button: bool = False,
        manager_chat: Optional[ManagerChat] = None,
        manager_callbacks: Optional[ManagerCallbacks] = None,
        pbx_recheck: bool = False,
        dry_run: bool = True,
    ) -> None:
        self.pbx = pbx
        self.amo = amo
        self.store = store
        # Телефоны менеджера по порядку: первый — рабочий, следующий — личный.
        # Решение владельца 2026-09-02: не взял рабочий — повтор идёт на личный.
        self.manager_dials = tuple(manager_dials)
        self.window_from_hour = window_from_hour
        self.window_to_hour = window_to_hour
        self.notify_manager = notify_manager
        self.notify_owner_rehearsal = notify_owner_rehearsal
        # Отчёт владельцу о состоявшемся соединении — неделя наблюдения
        # (дизайн §6.5): по каждой доведённой до конца цепочке он видит одно
        # сообщение со ссылкой на сделку, как и в уборке/календаре.
        self.notify_owner_connected = notify_owner_connected
        # Кнопка «Я уже перезвонил» (ТЗ 2026-10-23, выключатель
        # AUTOCALL_MANAGER_BUTTON). Выключатель выключен — поведение ровно
        # прежнее: личку и нажатия движок не трогает, даже если их передали.
        self.manager_button = manager_button
        self.manager_chat = manager_chat
        self.manager_callbacks = manager_callbacks
        # Проверка истории АТС перед повтором (ТЗ 2026-10-23, выключатель
        # AUTOCALL_PBX_RECHECK). Выключена — АТС перед повтором не спрашиваем.
        self.pbx_recheck = pbx_recheck
        self.dry_run = dry_run

    @property
    def _cards_on(self) -> bool:
        """Сообщение менеджеру с кнопкой вместо прежних отдельных сообщений."""
        return self.manager_button and self.manager_chat is not None

    async def process_due(self, link: AutocallLead, now: datetime) -> None:
        """Продвинуть одну цепочку (см. модульную докстрину — три инварианта выше).

        `link` — запись из `store.due(now)`: наблюдатель находит её сам, движок
        только исполняет один шаг. Финальные статусы (done|no_contact|gave_up|
        cancelled) сюда попадать не должны — `due` их не отдаёт; если всё же пришли (баг
        вызывающего), выходим тихо с предупреждением в лог, а не падаем.
        """
        if link.status in FINAL_STATUSES:
            log.warning(
                "Автозвонок, сделка %s: process_due вызван по закрытой цепочке "
                "(статус %s) — выхожу без изменений", link.lead_id, link.status,
            )
            return

        try:
            if link.status == STATUS_ERROR:
                await self._recover_error(link, now)
            elif link.status == STATUS_QUEUED:
                await self._process_queued(link, now)
            elif link.status == STATUS_CALLING:
                await self._process_calling(link, now)
            else:
                log.warning(
                    "Автозвонок, сделка %s: незнакомый статус %s — выхожу без изменений",
                    link.lead_id, link.status,
                )
        except _TRANSIENT_ERRORS as exc:
            await self.store.update(
                link.lead_id, status=STATUS_ERROR, last_error=str(exc),
                next_action_at=now + _ERROR_RETRY,
            )
            await self.store.log_action(
                link.lead_id, "error", dry_run=self.dry_run, payload={"error": str(exc)},
            )

    # --- восстановление после сбоя ---

    async def _recover_error(self, link: AutocallLead, now: datetime) -> None:
        """Статус "error" не знает сам, на каком шаге упал — судим по фактам.

        called_at заполнен → команда АТС уже отдавалась (или отдача сорвалась
        прямо на ней) — довести как "calling". Иначе сбой был раньше самого
        звонка — довести как "queued". last_error чистим сразу: если
        восстановление снова упадёт, ошибку запишет заново тот же обработчик.
        """
        cleared = await self.store.update(link.lead_id, last_error=None)
        if cleared is None:
            # Симметрично с другими аномалиями (финальный/незнакомый статус):
            # запись пропала из хранилища — не падаем, но не молчим об этом.
            log.warning(
                "Автозвонок, сделка %s: не удалось снять last_error — "
                "записи нет в хранилище", link.lead_id,
            )
        recovered = cleared if cleared is not None else link
        if recovered.called_at is not None:
            await self._process_calling(recovered, now)
        else:
            await self._process_queued(recovered, now)

    # --- статус "queued" ---

    async def _process_queued(self, link: AutocallLead, now: datetime) -> None:
        moment = next_call_moment(
            now, now=now, from_hour=self.window_from_hour, to_hour=self.window_to_hour,
        )
        if moment > now:
            # Ночь или вечер — звонить нельзя, заявка ждёт открытия окна.
            await self.store.update(link.lead_id, next_action_at=moment)
            return

        if self.dry_run:
            # Репетиция не звонит и не пишет в амо (см. модульную докстрину,
            # пункт 2): один раз «позвонил бы» — и цепочка закрыта, иначе
            # каждый следующий тик повторял бы то же самое владельцу.
            await self.store.log_action(
                link.lead_id, "would_call", dry_run=True, payload={"phone10": link.phone10},
            )
            if self.notify_owner_rehearsal is not None:
                await self.notify_owner_rehearsal(link.lead_id, link.phone10)
            await self.store.update(link.lead_id, status=STATUS_DONE)
            return

        # Бой. Последний рубеж перед командой АТС: что бы ни лежало в
        # хранилище (ручная правка записи, сбой ровно между шагами создания
        # цепочки без телефона), звонить нечем — движок не должен передавать
        # АТС пустой client_phone. Наблюдатель уже не заводит такую цепочку
        # живой ("queued"), но полагаться только на источник неправильно:
        # опечатка в другом месте не должна приводить к звонку в никуда.
        if not link.phone10:
            await self.store.update(
                link.lead_id, status=STATUS_GAVE_UP,
                last_error="звонок без телефона невозможен",
            )
            await self.store.log_action(
                link.lead_id, "no_phone", dry_run=self.dry_run, payload=None,
            )
            return

        # Повтор, а менеджер уже нажал «Я уже перезвонил» (ТЗ 2026-10-23) —
        # робот останавливается, звонка нет. Первую попытку ничто не держит.
        if link.attempts_total >= 1 and await self._manager_pressed(link):
            await self._cancel(link, CANCEL_MANAGER_CALLED)
            return

        # Повтор, а с клиентом после прошлой попытки уже был звонок через АТС —
        # клиент перезвонил сам (даже если не дозвонился) или звонили из офиса
        # (ТЗ 2026-10-23, решение владельца 5). Робот останавливается.
        if link.attempts_total >= 1:
            contact_at = await self._pbx_contact(link, now)
            if contact_at is not None:
                await self._cancel(link, CANCEL_CLIENT_CALLED, contact_at)
                return

        # Намерение — ДО команды АТС (инвариант №1 из модульной докстрины):
        # упади мы между этой записью и звонком, второй звонок по той же
        # попытке не уйдёт — цепочка обнаружится в "calling" без call_id и
        # уйдёт в Outcome.UNKNOWN по таймауту, а не позвонит ещё раз.
        # last_called_at, в отличие от called_at, возврат в очередь переживает:
        # перед повтором по нему видно, когда робот звонил в прошлый раз.
        await self.store.update(
            link.lead_id, status=STATUS_CALLING, called_at=now, last_called_at=now,
            attempts_total=link.attempts_total + 1, next_action_at=None, call_id=None,
        )
        call_id = await self.pbx.call_now(
            to_dial=self._dial_for(link), client_phone=link.phone10,
        )
        await self.store.update(link.lead_id, call_id=call_id)
        await self.store.log_action(
            link.lead_id, "call_started", dry_run=self.dry_run, payload={"call_id": call_id},
        )

    def _dial_for(self, link: AutocallLead) -> str:
        """На какой телефон менеджера звонить в этой попытке.

        Счёт идёт по НЕУДАЧАМ менеджера, а не по попыткам вообще: если
        трубку не взял клиент, менеджер ни при чём — повтор снова идёт на
        его рабочий номер. Список короче числа неудач (например, телефон
        задан один) — остаёмся на последнем.

        Пустой список проверяется здесь, а не в конструкторе: репетиция
        никому не звонит и обязана подниматься даже с незаполненными
        настройками АТС — иначе правка уронила бы работающую службу.
        """
        if not self.manager_dials:
            raise ValueError(
                "звонок невозможен: не задан ни один телефон менеджера "
                "(PBX_MANAGER_DIAL)"
            )
        index = min(link.manager_failures, len(self.manager_dials) - 1)
        return self.manager_dials[index]

    # --- статус "calling" ---

    async def _process_calling(self, link: AutocallLead, now: datetime) -> None:
        outcome: Optional[Outcome] = None
        if link.call_id is not None:
            outcome = await self.pbx.call_outcome(link.call_id, called_at=link.called_at)

        if outcome is None:
            elapsed = (now - link.called_at).total_seconds() if link.called_at else None
            if elapsed is not None and elapsed < CALL_OUTCOME_TIMEOUT_SEC:
                return  # исхода ещё нет — спросим на следующем тике
            outcome = Outcome.UNKNOWN  # история АТС молчит: неудача менеджера

        await self.store.log_action(
            link.lead_id, "outcome", dry_run=self.dry_run, payload={"outcome": outcome.value},
        )

        gave_up_reason: Optional[str] = None
        chain = Chain(
            lead_id=link.lead_id, status=STATUS_CALLING,
            attempts_total=link.attempts_total, manager_failures=link.manager_failures,
            client_failures=link.client_failures, next_action_at=link.next_action_at,
        )
        new_chain, effects = advance(chain, outcome, now)

        # Исход ведёт к повтору, а менеджер нажал «Я уже перезвонил», пока шёл
        # этот звонок: рабочий бот уже написал «Принято». Повтора всё равно не
        # будет — закрываем сразу, как проверка перед повтором, иначе сообщение
        # «Повтор в …» до самого повтора (вечером — на всю ночь) обещало бы
        # звонок. Эффекты повтора — только он сам и client_retry_10, оба не нужны.
        if any(isinstance(effect, Retry) for effect in effects) \
                and await self._manager_pressed(link):
            await self._cancel(link, CANCEL_MANAGER_CALLED, fields={
                "attempts_total": new_chain.attempts_total,
                "manager_failures": new_chain.manager_failures,
                "client_failures": new_chain.client_failures,
                # Как при возврате в очередь: строка закрытой цепочки та же,
                # что после остановки перед повтором, и примечание то же.
                "called_at": None,
                "call_id": None,
            })
            return

        # Один store.update на весь исход — не по одному на эффект. next_action_at
        # берём из new_chain (для Done/GaveUp/переноса он уже None); Retry —
        # единственный эффект, который его переопределяет через окно звонков.
        update_fields: dict[str, Any] = {
            "status": new_chain.status,
            "attempts_total": new_chain.attempts_total,
            "manager_failures": new_chain.manager_failures,
            "client_failures": new_chain.client_failures,
            "next_action_at": new_chain.next_action_at,
        }

        # Сообщение с кнопкой (ТЗ 2026-10-23): впереди повтор — оно вместо
        # прежнего client_retry_10; итог — правка того же сообщения вместо
        # нового. Сообщения по цепочке нет — итог прежним путём.
        use_card = self._cards_on and (
            new_chain.status == STATUS_QUEUED or link.tg_message_id is not None)
        final_kind: Optional[str] = None

        for effect in effects:
            if isinstance(effect, Retry):
                # Повтор уважает окно звонков: желаемый момент из chain.py —
                # ещё не то, что можно записать в next_action_at напрямую.
                update_fields["next_action_at"] = next_call_moment(
                    effect.at, now=now,
                    from_hour=self.window_from_hour, to_hour=self.window_to_hour,
                )
                # called_at/call_id от только что разобранной попытки не должны
                # пережить возврат в очередь (по образцу боевой ветки
                # _process_queued, которая всегда сбрасывает их перед новым
                # звонком). Иначе сбой ровно на записи намерения следующей
                # попытки оставит в строке status=error со СТАРЫМ call_id —
                # и _recover_error примет его за «попытка ещё идёт», переспросит
                # АТС по этому call_id и засчитает один и тот же исход дважды,
                # не сделав ни одного нового звонка.
                update_fields["called_at"] = None
                update_fields["call_id"] = None
            elif isinstance(effect, NotifyManager):
                if use_card:
                    final_kind = effect.kind
                else:
                    await self._notify_manager(link.lead_id, effect.kind)
            elif isinstance(effect, MoveLeadNoContact):
                await self.amo.move_lead(
                    link.lead_id, ids.PIPELINE_PRIMARY, ids.PRIM_STAGE_NO_CONTACT,
                )
                await self.store.log_action(
                    link.lead_id, "move_no_contact", dry_run=self.dry_run, payload=None,
                )
            elif isinstance(effect, GaveUp):
                gave_up_reason = effect.reason
                await self.store.log_action(
                    link.lead_id, "gave_up", dry_run=self.dry_run,
                    payload={"reason": effect.reason},
                )
            elif isinstance(effect, Done):
                await self._notify_connected(link.lead_id)

        if use_card:
            card = self._outcome_card(link, new_chain.status, outcome, final_kind,
                                      update_fields["next_action_at"], now)
            if card is not None:
                message_id = await self._show_card(link, card)
                if message_id is not None:
                    update_fields["tg_message_id"] = message_id

        await self.store.update(link.lead_id, **update_fields)

        if new_chain.status in FINAL_STATUSES:
            await self._leave_deal_note(link, new_chain.status, gave_up_reason)

    # --- кнопка «Я уже перезвонил» (ТЗ 2026-10-23) ---

    async def _manager_pressed(self, link: AutocallLead) -> bool:
        """Нажимал ли менеджер кнопку по сделке. Выключатель выключен — не спрашиваем.

        Таблица нажатий не ответила (нет миграции рабочего бота, сеть) —
        считаем «не нажимал» и звоним, как раньше, с отметкой в журнале: сбой
        проверки не должен держать звонок клиенту (то же правило, что в ТЗ для
        проверки истории АТС).
        """
        if not (self.manager_button and self.manager_callbacks is not None):
            return False
        try:
            return await self.manager_callbacks.pressed(link.lead_id)
        except Exception as exc:  # noqa: BLE001 — сбой проверки не держит звонок
            log.exception(
                "Автозвонок, сделка %s: не удалось проверить кнопку «Я уже "
                "перезвонил» — звоню, как раньше", link.lead_id,
            )
            await self.store.log_action(
                link.lead_id, "button_check_failed", dry_run=self.dry_run,
                payload={"error": str(exc)},
            )
            return False

    async def _pbx_contact(self, link: AutocallLead, now: datetime) -> Optional[datetime]:
        """Когда после прошлой попытки был звонок с клиентом через АТС; None — не было.

        Выключатель выключен — АТС не спрашиваем. Нет времени прошлой попытки
        (цепочка заведена до миграции 022) — окна нет, тоже не спрашиваем.
        История не ответила (сеть, ошибка АТС) — считаем «не было» и звоним, как
        раньше, с отметкой `recheck_failed` в журнале: сбой проверки не должен
        задерживать звонок клиенту (решение ТЗ, по образцу `_manager_pressed`).
        """
        if not self.pbx_recheck or link.last_called_at is None:
            return None
        try:
            return await self.pbx.contact_since(
                link.phone10, since=link.last_called_at, until=now,
                manager_phones=self.manager_dials,
            )
        except Exception as exc:  # noqa: BLE001 — сбой проверки не держит звонок
            log.exception(
                "Автозвонок, сделка %s: не удалось проверить историю АТС перед "
                "повтором — звоню, как раньше", link.lead_id,
            )
            await self.store.log_action(
                link.lead_id, "recheck_failed", dry_run=self.dry_run,
                payload={"error": str(exc)},
            )
            return None

    async def _cancel(self, link: AutocallLead, reason: str,
                      contact_at: Optional[datetime] = None, *,
                      fields: Optional[dict[str, Any]] = None) -> None:
        """Робот остановился до повтора: статус cancelled, итог сообщения, примечание.

        `reason` — chain.CANCEL_*; `contact_at` — когда в истории АТС был звонок
        с клиентом (только для client_called). Итог правит сообщение с кнопкой;
        его нет — менеджеру ничего нового не уходит (отдельного прежнего
        сообщения для такого итога нет). `fields` — что ещё записать в строку
        той же записью (исход только что разобранной попытки).
        """
        if fields:
            link = dc_replace(link, **fields)
        update_fields: dict[str, Any] = {
            **(fields or {}), "status": STATUS_CANCELLED, "next_action_at": None,
        }
        payload: dict[str, Any] = {"reason": reason}
        if contact_at is not None:
            payload["contact_at"] = contact_at.isoformat()
        await self.store.log_action(
            link.lead_id, "cancelled", dry_run=self.dry_run, payload=payload,
        )
        if self._cards_on and link.tg_message_id is not None:
            message_id = await self._show_card(
                link, ManagerCard(kind=reason, button=False, at=contact_at))
            if message_id is not None:
                update_fields["tg_message_id"] = message_id
        await self.store.update(link.lead_id, **update_fields)
        await self._leave_deal_note(link, STATUS_CANCELLED, reason, contact_at=contact_at)

    @staticmethod
    def _outcome_card(link: AutocallLead, status: str, outcome: Outcome,
                      final_kind: Optional[str], retry_at: Optional[datetime],
                      now: datetime) -> Optional[ManagerCard]:
        """Что показать менеджеру после исхода попытки: повтор с кнопкой или итог."""
        if status == STATUS_QUEUED:
            kind = (CARD_RETRY_CLIENT if outcome is Outcome.CLIENT_NO_ANSWER
                    else CARD_RETRY_MANAGER)
            return ManagerCard(kind=kind, button=True, retry_at=retry_at, now=now)
        if status == STATUS_DONE:
            return ManagerCard(kind=STATUS_DONE, button=False, at=link.called_at or now)
        if final_kind is not None:
            return ManagerCard(kind=final_kind, button=False)
        return None

    async def _show_card(self, link: AutocallLead, card: ManagerCard) -> Optional[int]:
        """Показать менеджеру сообщение с кнопкой: поправить то же или отправить новое.

        Возвращает номер сообщения, которое цепочка теперь помнит, или None —
        отправить не вышло. Правка не удалась (сообщение удалено и т. п.) —
        отправляется новое; «message is not modified» — правка удалась.
        Сбой отправки цепочку не роняет — как у `_notify_manager`.
        """
        if link.tg_message_id is not None:
            try:
                await self.manager_chat.edit(link.tg_message_id, link.lead_id, card)
            except Exception as exc:  # noqa: BLE001 — не вышло править — отправим новое
                edited = _message_not_modified(exc)
                if not edited:
                    log.warning(
                        "Автозвонок, сделка %s: сообщение менеджеру %s не поправилось "
                        "(%s) — отправляю новое", link.lead_id, link.tg_message_id, exc,
                    )
                    await self.store.log_action(
                        link.lead_id, "card_edit_failed", dry_run=self.dry_run,
                        payload={"kind": card.kind, "message_id": link.tg_message_id,
                                 "error": str(exc)},
                    )
            else:
                edited = True
            if edited:
                await self.store.log_action(
                    link.lead_id, "notify", dry_run=self.dry_run,
                    payload={"kind": card.kind, "message_id": link.tg_message_id,
                             "edited": True},
                )
                return link.tg_message_id
        try:
            message_id = await self.manager_chat.send(link.lead_id, card)
        except Exception as exc:  # noqa: BLE001 — недоставленное сообщение не роняет цепочку
            log.exception(
                "Автозвонок, сделка %s: сообщение менеджеру (%s) не ушло",
                link.lead_id, card.kind,
            )
            await self.store.log_action(
                link.lead_id, "notify_failed", dry_run=self.dry_run,
                payload={"kind": card.kind, "error": str(exc)},
            )
            return None
        await self.store.log_action(
            link.lead_id, "notify", dry_run=self.dry_run,
            payload={"kind": card.kind, "message_id": message_id, "edited": False},
        )
        return message_id

    # --- вспомогательное ---

    async def _leave_deal_note(
        self, link: AutocallLead, status: str, reason: Optional[str],
        contact_at: Optional[datetime] = None,
    ) -> None:
        """Написать в сделку, чем кончилась цепочка: один раз, при финале.

        Зачем: звонок робота не попадает в карточку сделки — связка АТС с амо
        раскладывает звонки по внутренним номерам и знает только 100 «Амо», а
        робот звонит менеджеру на мобильный. На живой заявке 2026-09-02 вызов
        в АТС записан, а в амо его нет. Пока это не решено на стороне
        onlinePBX, след в сделке оставляет сам робот (решение владельца).

        Упавшее примечание не роняет цепочку — по образцу `_notify_manager`:
        след для человека не должен отменять уже принятое решение робота.
        """
        try:
            text = deal_note_text(status, called_at=link.called_at, reason=reason,
                                  contact_at=contact_at)
            await self.amo.add_note(link.lead_id, text)
        except Exception:  # noqa: BLE001 — примечание не важнее самой цепочки
            log.exception(
                "Автозвонок, сделка %s: примечание об итоге (%s) не записано",
                link.lead_id, status,
            )
            return
        await self.store.log_action(
            link.lead_id, "deal_note", dry_run=self.dry_run, payload={"status": status},
        )

    async def _notify_manager(self, lead_id: int, kind: str) -> None:
        """Сообщение менеджеру не должно ронять цепочку: транспорт бывает недоступен.

        Недоставленное сообщение — не повод останавливать автозвонок или
        уводить сделку в "error": владелец узнает о сбое из журнала, а
        цепочка продолжит жить по своим правилам как ни в чём не бывало.
        """
        if self.notify_manager is None:
            return
        try:
            await self.notify_manager(lead_id, kind)
        except Exception as exc:  # noqa: BLE001 — недоставленное сообщение не роняет цепочку
            log.exception(
                "Автозвонок, сделка %s: сообщение менеджеру (%s) не ушло", lead_id, kind,
            )
            await self.store.log_action(
                lead_id, "notify_failed", dry_run=self.dry_run,
                payload={"kind": kind, "error": str(exc)},
            )
            return
        await self.store.log_action(
            lead_id, "notify", dry_run=self.dry_run, payload={"kind": kind},
        )

    async def _notify_connected(self, lead_id: int) -> None:
        """Отчёт владельцу о соединении — неделя наблюдения (дизайн §6.5).

        Тот же принцип, что и у сообщения менеджеру: недоставленный отчёт не
        должен ронять цепочку. Цепочка к этому моменту уже закрыта (done),
        поэтому сбой отчёта не мешает самой работе — только журналу.
        """
        if self.notify_owner_connected is None:
            return
        try:
            await self.notify_owner_connected(lead_id)
        except Exception as exc:  # noqa: BLE001 — недоставленный отчёт не роняет цепочку
            log.exception(
                "Автозвонок, сделка %s: отчёт владельцу о соединении не ушёл", lead_id,
            )
            await self.store.log_action(
                lead_id, "notify_failed", dry_run=self.dry_run,
                payload={"kind": "connected", "error": str(exc)},
            )
            return
        await self.store.log_action(
            lead_id, "notify", dry_run=self.dry_run, payload={"kind": "connected"},
        )

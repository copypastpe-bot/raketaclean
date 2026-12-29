"""Автоинформатор АТС onlinePBX для автообзвона лидов (ТЗ 2026-12-12, задача 2).

Один звонок — один автоинформатор на один номер: запись владельца, «1» → 5010
(«спасибо»), «2» → 5011 («не побеспокоим»). Ответила ли линия — из итогов
автоинформатора (`success`); какую цифру нажали — из истории звонков АТС
(событие `dtmf`). Факты API — проба на АТС 12.12 (раздел «Факты АТС» ТЗ).

`InformerApi` — тонкая обёртка над `OnlinePbx.call_api`; `digit_from_history`
и `outcome_for` — чистые функции без сети.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import aiohttp

from adminbot.autocall.pbx import PbxError, _as_stamp, _is_true, _last10_digits
from adminbot.config import DEFAULT_LEADCALL_TRUNK_NUMBER

# Итоги звонка (`leadcall_calls.outcome`).
OUTCOME_PRESSED_1 = "pressed_1"
OUTCOME_PRESSED_2 = "pressed_2"
OUTCOME_ANSWERED = "answered"
OUTCOME_NO_ANSWER = "no_answer"
OUTCOME_UNKNOWN = "unknown"

STATUS_FINISH = "FINISH"

# Кнопки автоинформатора: внутренние номера АТС, созданы 12.12.
DIAL_PRESSED_1 = "5010"
DIAL_PRESSED_2 = "5011"

DIAL_TIME_SEC = 30          # сколько ждать ответа линии
MAX_WAIT_DTMF_SEC = 10      # сколько ждать нажатия после записи
MAX_CALL_ATTEMPTS = 1
TIMEZONE = "UTC+0300"
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# Своя запись робота в истории — не раньше старта звонка минус это.
OWN_RECORD_SLACK_SEC = 60
# Признаки записи робота в истории (проба 12.12).
ROBOT_ACCOUNTCODE = "outbound"
# caller звонка с нажатием: 0000 — «спасибо» дослушали; номер кнопки — положили
# трубку раньше, перевода на 0000 не было (история АТС 15–29.12).
ROBOT_CALLERS_PRESSED = ("0000", DIAL_PRESSED_1, DIAL_PRESSED_2)

_NOT_FOUND = "AUTO_INFORMERS_NOT_FOUND"


@dataclass(frozen=True)
class ContactResult:
    phone: str
    success: bool
    reason: Optional[str]


@dataclass(frozen=True)
class InformerState:
    status: str
    finished: list[ContactResult]
    awaiting: int = 0           # сколько номеров ещё ждут набора


class InformerApi:
    """Автоинформаторы и история звонков АТС через `OnlinePbx.call_api`."""

    def __init__(self, pbx: Any) -> None:
        self.pbx = pbx

    async def gateway_for(self, number: str) -> str:
        """Хэш шлюза транка с этим номером — его просит автоинформатор."""
        payload = await self.pbx.call_api("POST", "trunks/get.json", form={"_": "1"})
        wanted = _last10_digits(number)
        for trunk in _as_list(payload.get("data")):
            if _last10_digits(str(trunk.get("number") or "")) == wanted and trunk.get("gateway"):
                return str(trunk["gateway"])
        raise PbxError(f"trunks/get.json: транк {number} не найден")

    async def create(self, *, name: str, phone11: str, audio_path: str, gateway: str,
                     hours: str = "(10:00-18:00)") -> str:
        """Создать автоинформатор на один номер; АТС набирает его в течение минуты."""
        form = aiohttp.FormData()
        fields = [
            ("name", name),
            ("timezone", TIMEZONE),
            ("status", "PLAY"),
            ("gateway", gateway),
            ("audio_type", "AUDIO_FILE"),
            ("dial_time", str(DIAL_TIME_SEC)),
            ("max_wait_dtmf", str(MAX_WAIT_DTMF_SEC)),
            ("max_call_attempts", str(MAX_CALL_ATTEMPTS)),
            ("contacts_list[title]", name),
            ("contacts_list[contacts][0][phone_number]", phone11),
            ("dialpad_menu[d1]", DIAL_PRESSED_1),
            ("dialpad_menu[d2]", DIAL_PRESSED_2),
        ]
        for day in WEEK:
            fields.append((f"working_days_enabled[{day}]", "true"))
            fields.append((f"working_hours[{day}]", hours))
        for key, value in fields:
            form.add_field(key, value)
        audio = Path(audio_path)
        # Байты, а не открытый файл: форму можно отправить повторно (протухший ключ).
        form.add_field("audio", audio.read_bytes(), filename=audio.name,
                       content_type="audio/wav")

        payload = await self.pbx.call_api("POST", "auto-informers", form=form)
        data = payload.get("data")
        informer_id = data.get("id") if isinstance(data, Mapping) else None
        if not informer_id:
            raise PbxError("auto-informers: в ответе нет id автоинформатора")
        return str(informer_id)

    async def get(self, informer_id: str) -> InformerState:
        payload = await self.pbx.call_api("GET", f"auto-informers/{informer_id}")
        data = payload.get("data")
        data = data if isinstance(data, Mapping) else {}
        contacts = data.get("contacts_list")
        contacts = contacts if isinstance(contacts, Mapping) else {}
        finished = [ContactResult(phone=str(item.get("phone_number") or ""),
                                  success=_is_true(item.get("success")),
                                  reason=(None if item.get("reason") is None
                                          else str(item.get("reason"))))
                    for item in _as_list(contacts.get("finished_contacts"))]
        return InformerState(status=str(data.get("status") or ""), finished=finished,
                             awaiting=len(_as_list(contacts.get("awaiting_contacts"))))

    async def delete(self, informer_id: str) -> None:
        await self.pbx.call_api("DELETE", f"auto-informers/{informer_id}")

    async def find_by_name(self, name: str) -> Optional[str]:
        """id автоинформатора с этим именем; нет ни одного или нет такого — None."""
        try:
            payload = await self.pbx.call_api("GET", "auto-informers")
        except PbxError as exc:
            if exc.error_code == _NOT_FOUND:
                return None
            raise
        for informer in _as_list(payload.get("data")):
            if informer.get("name") == name and informer.get("id"):
                return str(informer["id"])
        return None

    async def history(self, *, since: datetime, until: datetime) -> list[dict]:
        """История звонков за окно по времени начала — как `OnlinePbx.call_outcome`."""
        payload = await self.pbx.call_api(
            "POST", "mongo_history/search.json",
            form={"start_stamp_from": str(int(since.timestamp())),
                  "start_stamp_to": str(int(until.timestamp())),
                  "per_page": "200"})
        return _as_list(payload.get("data"))


def digit_from_history(records: Iterable[Mapping[str, Any]], *, phone10: str,
                       since: datetime,
                       trunk: str = DEFAULT_LEADCALL_TRUNK_NUMBER) -> tuple[bool, Optional[str]]:
    """(нашлась ли запись звонка робота, первая нажатая цифра или None).

    Запись робота — только две формы, обе с `accountcode=outbound` и `gateway`,
    оканчивающимся на номер обзвона: с нажатием — `caller_id_number` равен `0000`
    («спасибо» дослушали) или номеру кнопки 5010/5011 (положили трубку раньше),
    телефон лида в `destination_number`; без нажатия — телефон лида
    в `caller_id_number`, `destination_number` пуст. Телефон — по последним 10
    цифрам, `start_stamp` не раньше `since` минус минута. Тем же шлюзом идут
    звонки автозвонка (`caller_id_number=100`) и входящие от лида — они не наши.
    Цифра — первое событие `dtmf` по `timestamp`.
    """
    trunk10 = _last10_digits(trunk)
    since_ts = since.timestamp() - OWN_RECORD_SLACK_SEC
    found = False
    first: Optional[tuple[float, str]] = None
    for record in records:
        if not isinstance(record, Mapping):
            continue
        if str(record.get("accountcode") or "").strip() != ROBOT_ACCOUNTCODE:
            continue
        gateway = "".join(ch for ch in str(record.get("gateway") or "") if ch.isdigit())
        if not trunk10 or not gateway.endswith(trunk10):
            continue
        caller = str(record.get("caller_id_number") or "").strip()
        destination = str(record.get("destination_number") or "").strip()
        pressed_form = (caller in ROBOT_CALLERS_PRESSED
                        and _last10_digits(destination) == phone10)
        silent_form = not destination and _last10_digits(caller) == phone10
        if not (pressed_form or silent_form):
            continue
        stamp = _as_stamp(record.get("start_stamp"))
        if stamp is None or stamp < since_ts:
            continue
        found = True
        for event in _as_list(record.get("events")):
            if event.get("type") != "dtmf" or not event.get("digit"):
                continue
            key = (_event_time(event.get("timestamp")), str(event["digit"]))
            if first is None or key[0] < first[0]:
                first = key
    return found, (first[1] if first is not None else None)


def outcome_for(answered: bool, found: bool, digit: Optional[str]) -> Optional[str]:
    """Итог звонка; None — линия ответила, а записи в истории ещё нет (ждём)."""
    if not answered:
        return OUTCOME_NO_ANSWER
    if not found:
        return None
    if digit == "1":
        return OUTCOME_PRESSED_1
    if digit == "2":
        return OUTCOME_PRESSED_2
    return OUTCOME_ANSWERED


def _event_time(value: Any) -> float:
    """Время события; не разобрать — в самый конец."""
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return float("inf")


def _as_list(value: Any) -> list:
    """Список словарей из ответа АТС; всё остальное — пусто."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]

"""Автоинформатор АТС для автообзвона: разбор истории, итог звонка, форма создания.

ТЗ 2026-12-12, задача 2. Разбор (`digit_from_history`, `outcome_for`) — чистые
функции, проверяются на записях истории по образцу пробы на АТС 12.12. Обёртка
`InformerApi` проверяется против подделки `call_api`, транспорт `call_api` —
против поддельного сервера (тот же приём, что в test_autocall_pbx.py).
Телефоны выдуманные (`7999000000N`).
"""

from datetime import datetime, timedelta, timezone

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from adminbot.autocall.pbx import OnlinePbx, PbxError
from adminbot.leadcall.informer import (
    ContactResult, InformerApi, InformerState, digit_from_history, outcome_for)

PHONE10 = "9990000001"
OTHER10 = "9990000002"
TRUNK = "79040437523"
STARTED = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)     # 11:00 МСК
T0 = int(STARTED.timestamp())


def _pressed(digits_at, *, phone10=PHONE10, start=T0 + 40):
    """Звонок робота с нажатием: цифры и их время (как в пробе 12.12)."""
    events = [{"type": "dtmf", "digit": digit, "timestamp": str(ts)} for digit, ts in digits_at]
    events += [{"type": "transfer", "number": "5010"}, {"type": "transfer", "number": "0000"}]
    return {"accountcode": "outbound", "caller_id_number": "0000",
            "destination_number": "+7" + phone10, "gateway": TRUNK,
            "start_stamp": str(start), "events": events,
            "hangup_cause": "UNALLOCATED_NUMBER"}


def _no_press(*, phone10=PHONE10, start=T0 + 40):
    """Звонок робота без нажатия: телефон лида в caller_id_number, событий нет."""
    return {"accountcode": "outbound", "caller_id_number": "+7" + phone10,
            "destination_number": "", "gateway": TRUNK, "start_stamp": str(start),
            "events": []}


# --- разбор истории ---

def test_digit_1_from_dtmf():
    records = [_pressed([("1", T0 + 55)])]

    assert digit_from_history(records, phone10=PHONE10, since=STARTED) == (True, "1")


def test_first_digit_wins():
    """Нажал 1, потом 2 — считается 1, даже если события пришли не по порядку."""
    records = [_pressed([("2", T0 + 60), ("1", T0 + 55)])]

    assert digit_from_history(records, phone10=PHONE10, since=STARTED) == (True, "1")


def test_no_press_record_found_without_digit():
    assert digit_from_history([_no_press()], phone10=PHONE10, since=STARTED) == (True, None)


@pytest.mark.parametrize("button, digit", [("5010", "1"), ("5011", "2")])
def test_hangup_before_thanks_ends_is_a_press(button, digit):
    """Нажал и положил трубку, не дослушав «спасибо»: caller — номер кнопки, а не 0000.

    Записи АТС 15–29.12: перевода на 0000 нет, остался только перевод на кнопку.
    """
    record = _pressed([(digit, T0 + 55)])
    record["caller_id_number"] = button
    record["events"] = [event for event in record["events"] if event["type"] == "dtmf"]
    record["events"].append({"type": "transfer", "number": button})
    record["hangup_cause"] = "NORMAL_CLEARING"

    assert digit_from_history([record], phone10=PHONE10, since=STARTED) == (True, digit)


def test_other_phone_ignored():
    """Чужой номер, звонок автозвонка и запись раньше старта минус минута — не наши."""
    autocall = {"accountcode": "inbound", "caller_id_number": "100",
                "destination_number": "+7" + PHONE10, "gateway": "79990000009",
                "start_stamp": str(T0 + 40),
                "events": [{"type": "dtmf", "digit": "1", "timestamp": str(T0 + 50)}]}
    records = [
        _pressed([("1", T0 + 55)], phone10=OTHER10),
        _no_press(phone10=OTHER10),
        autocall,
        _pressed([("1", T0 - 70)], start=T0 - 61),
    ]

    assert digit_from_history(records, phone10=PHONE10, since=STARTED) == (False, None)


def test_autocall_and_incoming_on_trunk_ignored():
    """Тот же шлюз …7523: звонок автозвонка и входящий от лида — не запись обзвона."""
    autocall = {"accountcode": "outbound", "caller_id_number": "100",
                "destination_number": "+7" + PHONE10, "gateway": TRUNK,
                "start_stamp": str(T0 + 40),
                "events": [{"type": "dtmf", "digit": "1", "timestamp": str(T0 + 50)}]}
    incoming = {"accountcode": "inbound", "caller_id_number": "+7" + PHONE10,
                "destination_number": "", "gateway": TRUNK, "start_stamp": str(T0 + 45),
                "events": [{"type": "dtmf", "digit": "2", "timestamp": str(T0 + 52)}]}

    assert digit_from_history([autocall], phone10=PHONE10, since=STARTED) == (False, None)
    assert digit_from_history([incoming], phone10=PHONE10, since=STARTED) == (False, None)


def test_outcome_for_table():
    assert outcome_for(False, False, None) == "no_answer"
    assert outcome_for(False, True, "1") == "no_answer"
    assert outcome_for(True, False, None) is None
    assert outcome_for(True, True, "1") == "pressed_1"
    assert outcome_for(True, True, "2") == "pressed_2"
    assert outcome_for(True, True, None) == "answered"
    assert outcome_for(True, True, "5") == "answered"


# --- InformerApi против подделки call_api ---

class FakeCallApi:
    """Подделка OnlinePbx: помнит вызовы call_api и отдаёт заготовленный ответ."""

    def __init__(self, response=None, error=None):
        self.calls = []
        self.response = response if response is not None else {"status": "1", "data": {}}
        self.error = error

    async def call_api(self, method, path, *, form=None, params=None):
        self.calls.append((method, path, _form_fields(form), params))
        if self.error is not None:
            raise self.error
        return self.response


def _form_fields(form):
    """Поля формы списком (имя, значение, имя файла) — FormData разбираем изнутри."""
    if form is None:
        return None
    if isinstance(form, aiohttp.FormData):
        return [(opts["name"], value, opts.get("filename")) for opts, _h, value in form._fields]
    return [(name, value, None) for name, value in form.items()]


_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def test_create_form_fields(tmp_path):
    audio = tmp_path / "raketa-1000.wav"
    audio.write_bytes(b"RIFF0000WAVEfmt ")
    pbx = FakeCallApi({"status": "1", "data": {"id": "a" * 32}})

    informer_id = await InformerApi(pbx).create(
        name="Автообзвон 7", phone11="7" + PHONE10, audio_path=str(audio), gateway="gw-hash")

    assert informer_id == "a" * 32
    method, path, fields, params = pbx.calls[0]
    assert (method, path, params) == ("POST", "auto-informers", None)
    values = {name: value for name, value, _file in fields}
    expected = {
        "name": "Автообзвон 7",
        "timezone": "UTC+0300",
        "status": "PLAY",
        "gateway": "gw-hash",
        "audio_type": "AUDIO_FILE",
        "dial_time": "30",
        "max_wait_dtmf": "10",
        "max_call_attempts": "1",
        "contacts_list[title]": "Автообзвон 7",
        "contacts_list[contacts][0][phone_number]": "79990000001",
        "dialpad_menu[d1]": "5010",
        "dialpad_menu[d2]": "5011",
    }
    for day in _WEEK:
        expected[f"working_days_enabled[{day}]"] = "true"
        expected[f"working_hours[{day}]"] = "(10:00-18:00)"
    for name, value in expected.items():
        assert values.get(name) == value, name
    audio_fields = [(value, file) for name, value, file in fields if name == "audio"]
    assert audio_fields == [(b"RIFF0000WAVEfmt ", "raketa-1000.wav")]


async def test_get_reads_finished_and_awaiting():
    pbx = FakeCallApi({"status": "1", "data": {
        "status": "FINISH",
        "contacts_list": {
            "finished_contacts": [{"phone_number": "79990000001", "success": True,
                                   "reason": None}],
            "awaiting_contacts": [],
        }}})

    state = await InformerApi(pbx).get("a" * 32)

    assert pbx.calls[0][:2] == ("GET", "auto-informers/" + "a" * 32)
    assert state == InformerState(status="FINISH",
                                  finished=[ContactResult("79990000001", True, None)],
                                  awaiting=0)


async def test_gateway_and_find_by_name():
    trunks = FakeCallApi({"status": "1", "data": [
        {"number": "79990000009", "gateway": "other"},
        {"number": TRUNK, "gateway": "gw-hash"}]})
    assert await InformerApi(trunks).gateway_for(TRUNK) == "gw-hash"
    assert trunks.calls[0][:2] == ("POST", "trunks/get.json")

    listed = FakeCallApi({"status": "1", "data": [
        {"id": "b" * 32, "name": "Автообзвон 6"}, {"id": "c" * 32, "name": "Автообзвон 7"}]})
    assert await InformerApi(listed).find_by_name("Автообзвон 7") == "c" * 32
    assert await InformerApi(listed).find_by_name("Автообзвон 8") is None

    empty = FakeCallApi(error=PbxError("auto-informers: нет",
                                       error_code="AUTO_INFORMERS_NOT_FOUND"))
    assert await InformerApi(empty).find_by_name("Автообзвон 7") is None


# --- транспорт call_api против поддельного сервера ---

class FakeServer:
    def __init__(self):
        self.requests = []
        self.responses = {}
        self.auth_calls = 0

    def stub(self, key, *responses):
        self.responses[key] = list(responses)

    async def handle(self, request: web.Request):
        if request.path == "/auth.json":
            self.auth_calls += 1
            return web.json_response({"status": "1",
                                      "data": {"key_id": f"k{self.auth_calls}", "key": "s"}})
        body = {}
        if request.method == "POST":
            for name, value in (await request.post()).items():
                body[name] = value.file.read() if hasattr(value, "file") else value
        self.requests.append((request.method, request.path, dict(request.query), body,
                              request.headers.get("x-pbx-authentication")))
        queue = self.responses.get((request.method, request.path)) or [{"status": "1"}]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, int):                 # код HTTP без тела АТС — сбой шлюза
            return web.Response(status=answer, text="<html>Bad Gateway</html>")
        return web.json_response(answer)


@pytest.fixture
async def server():
    fake = FakeServer()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    test_server = TestServer(app)
    await test_server.start_server()
    client = OnlinePbx(base_url=str(test_server.make_url("")).rstrip("/"), api_key="test-key")
    try:
        yield client, fake
    finally:
        await client.close()
        await test_server.close()


async def test_call_api_multipart_retried_after_expired_key(server):
    """Протухший ключ — новый ключ и повтор той же формы целиком, с файлом."""
    client, fake = server
    fake.stub(("POST", "/auto-informers"),
              {"status": "0", "comment": "not authorized", "isNotAuth": True},
              {"status": "1", "data": {"id": "d" * 32}})
    form = aiohttp.FormData()
    form.add_field("name", "Автообзвон 7")
    form.add_field("audio", b"RIFF0000WAVE", filename="a.wav", content_type="audio/wav")

    payload = await client.call_api("POST", "auto-informers", form=form)

    assert payload["data"]["id"] == "d" * 32
    assert fake.auth_calls == 2
    assert [(m, p, body, auth) for m, p, _q, body, auth in fake.requests] == [
        ("POST", "/auto-informers", {"name": "Автообзвон 7", "audio": b"RIFF0000WAVE"}, "k1:s"),
        ("POST", "/auto-informers", {"name": "Автообзвон 7", "audio": b"RIFF0000WAVE"}, "k2:s"),
    ]


async def test_call_api_get_params_and_error_code(server):
    client, fake = server
    fake.stub(("GET", "/auto-informers"),
              {"status": "0", "comment": "not found", "errorCode": "AUTO_INFORMERS_NOT_FOUND"})

    with pytest.raises(PbxError) as caught:
        await client.call_api("GET", "auto-informers", params={"page": "1"})

    assert caught.value.error_code == "AUTO_INFORMERS_NOT_FOUND"
    assert fake.requests[0][:3] == ("GET", "/auto-informers", {"page": "1"})
    await client.call_api("DELETE", "auto-informers/" + "e" * 32)
    assert fake.requests[-1][:2] == ("DELETE", "/auto-informers/" + "e" * 32)


async def test_call_api_5xx_is_network_failure_not_pbx_error(server):
    """5xx — АТС не ответила по существу: ошибка сети aiohttp, а не PbxError."""
    client, fake = server
    fake.stub(("POST", "/auto-informers"), 502)

    with pytest.raises(aiohttp.ClientResponseError) as caught:
        await client.call_api("POST", "auto-informers", form={"name": "Автообзвон 7"})

    assert caught.value.status == 502
    assert not isinstance(caught.value, PbxError)


async def test_history_window_like_call_outcome():
    pbx = FakeCallApi({"status": "1", "data": [_no_press()]})

    records = await InformerApi(pbx).history(since=STARTED - timedelta(seconds=60),
                                             until=STARTED + timedelta(minutes=5))

    assert records == [_no_press()]
    method, path, fields, _params = pbx.calls[0]
    assert (method, path) == ("POST", "mongo_history/search.json")
    assert {name: value for name, value, _f in fields} == {
        "start_stamp_from": str(T0 - 60), "start_stamp_to": str(T0 + 300), "per_page": "200"}

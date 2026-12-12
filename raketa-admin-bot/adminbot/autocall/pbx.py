"""Протокол АТС для автозвонка: боевой клиент OnlinePbx и фейк для тестов.

Движок (Задача 8) знает лишь два метода протокола `Pbx`: запустить звонок
«менеджер → клиент» и спросить, чем он закончился; с ТЗ 2026-10-23 — третий:
был ли звонок с клиентом после попытки робота (`contact_since`). Как АТС это делает
внутри — не касается ни машины переходов (chain.py), ни хранилища
(store.py). `MemoryPbx` — фейк для тестов и репетиции («репетиция не
оставляет следов»); `OnlinePbx` — боевой клиент api2.onlinepbx.ru, факты о
её API разведаны вживую на боевой АТС (Задача 7, 2026-08-31) и уточнены на
стенде с владельцем 2026-09-02.

Голосовой отбивки в звонке НЕТ, хотя дизайн её предполагал: `call/now.json`
аудио не проигрывает, а модуль «Приветствие» ломает переадресацию —
официальный ответ поддержки onlinePBX. Менеджер понимает, что звонит робот,
по другому признаку: телефон зазвонил, а приложение АТС молчало (решение
владельца 2026-09-02). У настоящего входящего сначала звонит приложение и
только через 10 секунд включается переадресация на мобильный.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import (
    Any, Awaitable, Callable, Iterable, Mapping, Optional, Protocol, Sequence,
)

import aiohttp

from adminbot.autocall.chain import Outcome
from adminbot.phone import mask

log = logging.getLogger(__name__)


class Pbx(Protocol):
    """Минимум, который движку нужен от телефонии."""

    async def call_now(self, *, to_dial: str, client_phone: str) -> str:
        """Запустить звонок «менеджеру, затем клиенту», вернуть id в АТС."""
        ...

    async def call_outcome(self, call_id: str, *, called_at: datetime) -> Optional[Outcome]:
        """Чем закончился звонок.

        None — звонок ещё идёт либо истории в АТС пока нет (движок спросит
        ещё раз позже); иначе — исход из adminbot.autocall.chain.Outcome.
        """
        ...

    async def contact_since(
        self, client_phone: str, *, since: datetime, until: datetime,
        manager_phones: Sequence[str],
    ) -> Optional[datetime]:
        """Самый ранний звонок с номером клиента в окне [since; until] (ТЗ 2026-10-23).

        Свои попытки робота не считаются: `since` — время прошлой попытки,
        `manager_phones` — телефоны менеджера, которые набирает робот (правило —
        в `contact_from_history`). None — звонков с клиентом не было.
        """
        ...


class MemoryPbx:
    """Фейковая АТС в памяти: для тестов и репетиции. В сеть не ходит никогда.

    Тот же принцип, что у MemoryAutocallStore: «репетиция не оставляет
    следов» — реальный звонок живому человеку украл бы у неё право быть
    репетицией. Поэтому call_now ничего не набирает, а просто запоминает
    вызов в self.calls и выдаёт предсказуемый id ("fake-1", "fake-2", …);
    исход звонка не выдумывается автоматически, а программируется заранее
    тестом — через конструктор (`outcomes`) или `set_outcome`.
    """

    def __init__(self, outcomes: Optional[dict[str, Outcome]] = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self._outcomes: dict[str, Outcome] = dict(outcomes or {})
        self._next_id = 1
        # Проверка истории перед повтором: ответ задаёт тест, запросы — для проверки.
        self._contact: Optional[datetime] = None
        self.contact_queries: list[tuple[str, datetime, datetime, tuple[str, ...]]] = []

    async def call_now(self, *, to_dial: str, client_phone: str) -> str:
        call_id = f"fake-{self._next_id}"
        self._next_id += 1
        self.calls.append((to_dial, client_phone))
        return call_id

    async def call_outcome(self, call_id: str, *, called_at: datetime) -> Optional[Outcome]:
        # called_at не используется: фейку не нужно время, чтобы отдать
        # запрограммированный исход — оно нужно только боевому клиенту,
        # который ходит в реальную историю звонков АТС.
        return self._outcomes.get(call_id)

    def set_outcome(self, call_id: str, outcome: Outcome) -> None:
        """Запрограммировать исход звонка — можно и после call_now."""
        self._outcomes[call_id] = outcome

    async def contact_since(
        self, client_phone: str, *, since: datetime, until: datetime,
        manager_phones: Sequence[str],
    ) -> Optional[datetime]:
        self.contact_queries.append((client_phone, since, until, tuple(manager_phones)))
        return self._contact

    def set_contact(self, moment: Optional[datetime]) -> None:
        """Запрограммировать ответ проверки истории: когда был звонок с клиентом."""
        self._contact = moment


class PbxError(RuntimeError, OSError):
    """АТС ответила протокольной ошибкой (`status: "0"` в теле запроса).

    Наследник ОДНОВРЕМЕННО RuntimeError и OSError — не случайно. Движок
    (engine.py, `_TRANSIENT_ERRORS`) ловит `(AmoError, aiohttp.ClientError,
    asyncio.TimeoutError, OSError)` как сбои, после которых цепочку можно
    смело повторить следующим тиком, а не ронять процесс. Сделав PbxError
    подклассом OSError, ошибку АТС движок обрабатывает так же — без
    отдельной правки списка транзиентных ошибок в engine.py.
    """

    def __init__(self, comment: str, *, error_code: Optional[str] = None) -> None:
        super().__init__(comment)
        self.comment = comment
        # `errorCode` из ответа АТС, если был (`call_api`): по нему отличают
        # «нет ни одного автоинформатора» от настоящей ошибки.
        self.error_code = error_code


#: Префикс синтетического id звонка, когда call/now.json не вернул свой.
_SEARCH_PREFIX = "search:"


class OnlinePbx:
    """Боевой клиент онлайн-АТС raketaclean (api2.onlinepbx.ru).

    Разведанные факты API (проверено вживую на боевой АТС 2026-08-31,
    см. docs/plans/2026-08-31-autocall-implementation.md, Задача 7):

    - Аутентификация — обмен ключа: `POST {base}/auth.json` form-data
      `auth_key=<ключ>&new=true` → `{"status":"1","data":{"key_id":…,"key":…}}`.
      Дальше каждый запрос несёт заголовок `x-pbx-authentication: key_id:key`
      (Bearer НЕ работает). Пара кэшируется в `_key_id`/`_key` и переживает
      много запросов; протухнув, даёт `status: "0"` с `isNotAuth` или
      `errorCode: "WRONG_AUTH_DATA"` — тогда `_request` обменивает ключ ещё
      раз и повторяет исходный запрос РОВНО один раз.
    - Ответы АТС ВСЕГДА приходят с HTTP 200: ошибка всегда в теле
      (`status: "0"` + `comment`), а не в коде ответа.
    - Автозвонок использует только три пути: `auth.json`, `call/now.json`,
      `mongo_history/search.json`. Автообзвон лидов (ТЗ 2026-12-12) ходит
      в автоинформаторы и транки через общий `call_api`.

    Стиль жизненного цикла (`_ensure_session`/`close`/`__aenter__`) — как у
    AmoClient (adminbot/amo/client.py): один aiohttp.ClientSession на
    экземпляр, закрывается, только если этот клиент сам его создал.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        session: Optional[aiohttp.ClientSession] = None,
        timeout_sec: float = 15.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.timeout_sec = timeout_sec
        # Профиль конструктора — как у AmoClient (тесты подменяют паузу без
        # реального ожидания). Сегодняшняя логика ретраит только протухший
        # ключ и без паузы; поле держим ради той же формы вызова и на случай
        # будущих ретраев по перегрузке АТС.
        self._sleep = sleep
        self._session = session
        self._owns_session = session is None
        self._key_id: Optional[str] = None
        self._key: Optional[str] = None

    # --- жизненный цикл (см. AmoClient._ensure_session/close/__aenter__) ---

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> "OnlinePbx":
        await self._ensure_session()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    # --- транспорт ---

    async def _auth(self) -> None:
        """Обменять ключ API на пару key_id:key, которой подписан каждый запрос.

        `POST {base}/auth.json` form-data `auth_key=<ключ>&new=true`. Пара
        кэшируется в self._key_id/self._key до следующего протухания.
        """
        session = await self._ensure_session()
        async with session.post(
            f"{self.base_url}/auth.json",
            data={"auth_key": self.api_key, "new": "true"},
            timeout=aiohttp.ClientTimeout(total=self.timeout_sec),
        ) as resp:
            payload = await resp.json(content_type=None)

        if not isinstance(payload, dict) or str(payload.get("status")) != "1":
            comment = payload.get("comment") if isinstance(payload, dict) else None
            raise PbxError(f"auth.json: {comment or 'не удалось получить ключ доступа'}")

        data = payload.get("data") or {}
        key_id, key = data.get("key_id"), data.get("key")
        if not key_id or not key:
            raise PbxError("auth.json: в ответе нет key_id/key")
        self._key_id, self._key = str(key_id), str(key)

    async def _request(
        self, path: str, *, json_body: Any = None, form: Optional[Mapping[str, Any]] = None,
    ) -> dict:
        """POST в АТС с заголовком аутентификации; при протухшем ключе — один повтор.

        Ответ АТС ВСЕГДА HTTP 200 — ошибка сидит в теле (`status: "0"` +
        `comment`), поэтому только протокольная ошибка АТС оборачивается в
        PbxError. Обрывы сети и таймауты (aiohttp.ClientError,
        asyncio.TimeoutError) наружу не заворачиваются: они и так входят в
        список транзиентных ошибок движка (engine.py, `_TRANSIENT_ERRORS`).
        """
        session = await self._ensure_session()
        if self._key_id is None or self._key is None:
            await self._auth()

        url = f"{self.base_url}{path}"
        for attempt in (1, 2):
            headers = {"x-pbx-authentication": f"{self._key_id}:{self._key}"}
            async with session.post(
                url, json=json_body, data=form, headers=headers,
                timeout=aiohttp.ClientTimeout(total=self.timeout_sec),
            ) as resp:
                payload = await resp.json(content_type=None)

            if not isinstance(payload, dict):
                raise PbxError(f"{path}: неожиданный ответ АТС (не объект)")
            if str(payload.get("status")) == "1":
                return payload

            comment = str(payload.get("comment") or "АТС ответила ошибкой без пояснения")
            if attempt == 1 and _is_auth_expired(payload):
                log.warning("АТС: ключ доступа протух (%s) — переаутентификация", comment)
                await self._auth()
                continue
            raise PbxError(f"{path}: {comment}")

        raise PbxError(f"{path}: АТС снова отказала после переаутентификации")

    async def call_api(
        self, method: str, path: str, *,
        form: aiohttp.FormData | Mapping[str, str] | None = None,
        params: Optional[Mapping[str, str]] = None,
    ) -> dict:
        """Любой метод API АТС (автообзвон лидов, ТЗ 2026-12-12): GET, POST, DELETE.

        Ключ, один повтор при протухшем ключе и разбор ошибки — как в `_request`;
        вдобавок в PbxError кладётся `errorCode` ответа, а ответ 5xx — это
        `aiohttp.ClientResponseError` (АТС не ответила, как обрыв). Форма уходит как есть:
        FormData с файлом — multipart, словарь — обычная форма. FormData aiohttp
        3.12 с файлом-байтами отправляется повторно целиком — на этом держится
        повтор после протухшего ключа (`tests/test_leadcall_informer.py`).
        """
        session = await self._ensure_session()
        if self._key_id is None or self._key is None:
            await self._auth()

        url = f"{self.base_url}/{path.lstrip('/')}"
        for attempt in (1, 2):
            headers = {"x-pbx-authentication": f"{self._key_id}:{self._key}"}
            data = dict(form) if isinstance(form, Mapping) else form
            async with session.request(
                method, url, data=data, params=params, headers=headers,
                timeout=aiohttp.ClientTimeout(total=self.timeout_sec),
            ) as resp:
                if resp.status >= 500:
                    # АТС ответа не дала (сбой шлюза): ошибка сети, а не PbxError —
                    # запрос мог дойти, решает вызывающий.
                    resp.raise_for_status()
                payload = await resp.json(content_type=None)

            if not isinstance(payload, dict):
                raise PbxError(f"{path}: неожиданный ответ АТС (не объект)")
            if str(payload.get("status")) == "1":
                return payload

            comment = str(payload.get("comment") or "АТС ответила ошибкой без пояснения")
            if attempt == 1 and _is_auth_expired(payload):
                log.warning("АТС: ключ доступа протух (%s) — переаутентификация", comment)
                await self._auth()
                continue
            raise PbxError(f"{path}: {comment}",
                           error_code=str(payload.get("errorCode") or "") or None)

        raise PbxError(f"{path}: АТС снова отказала после переаутентификации")

    # --- протокол Pbx ---

    async def call_now(self, *, to_dial: str, client_phone: str) -> str:
        """Запустить звонок «менеджер(to_dial), затем клиент», вернуть id попытки.

        `POST call/now.json` JSON `{"from": to_dial, "to": "7"+client_phone}`
        (формат тела разведан на стенде: пустое тело даёт «body must be
        object»). В ответе приходит `{"status":"1","data":{"uuid": …}}` —
        так описано в спецификации АТС (HTTP API 2.10.1) и так было на
        стенде 2026-09-02.

        Но ответа может не быть вовсе: АТС держит его, пока менеджер не
        снимет трубку. Взял через 7 секунд — ответ пришёл; не взял — наш
        таймаут оборвал ожидание, а телефон звонил всю минуту (оба случая
        сняты на стенде). Поэтому таймаут здесь НЕ ошибка: звонок идёт,
        и попытке нужен id. В этом случае — как и когда uuid не пришёл —
        строим синтетический `search:{телефон}:{unix-время старта}`: по нему
        `call_outcome` найдёт попытку в истории через телефон и время.

        Обмен ключа делаем ДО команды звонка: если оборвётся он, значит
        звонок не ушёл, и такую ошибку глотать нельзя — движок повторит
        попытку следующим тиком.

        Синтетический id хранит телефон ЦЕЛИКОМ (без маски) — это не лог, а
        рабочие данные для последующего поиска; в логи телефон уходит только
        замаскированным (`adminbot.phone.mask`).
        """
        started_at = datetime.now(timezone.utc)
        if self._key_id is None or self._key is None:
            await self._auth()

        synthetic_id = f"{_SEARCH_PREFIX}{client_phone}:{int(started_at.timestamp())}"
        try:
            payload = await self._request(
                "/call/now.json", json_body={"from": to_dial, "to": "7" + client_phone},
            )
        except asyncio.TimeoutError:
            log.info(
                "АТС: звонок менеджер(%s)→клиент %s запущен, ответа нет — "
                "менеджер пока не снял трубку; исход ищем в истории",
                to_dial, mask(client_phone),
            )
            return synthetic_id

        call_id = _extract_call_id(payload.get("data"))
        if call_id is None:
            call_id = synthetic_id
            log.info(
                "АТС: звонок менеджер(%s)→клиент %s запущен, id не пришёл — "
                "использую синтетический (поиск по телефону/времени)",
                to_dial, mask(client_phone),
            )
        else:
            log.info(
                "АТС: звонок менеджер(%s)→клиент %s запущен, id=%s",
                to_dial, mask(client_phone), call_id,
            )
        return call_id

    async def call_outcome(self, call_id: str, *, called_at: datetime) -> Optional[Outcome]:
        """Чем закончился звонок — разбор истории АТС (`mongo_history/search.json`).

        Окно поиска — [called_at−60с; called_at+900с] по времени НАЧАЛА звонка
        (`start_stamp`): запас на задержку старта. Длина разговора на окно не
        влияет — запись появляется после конца звонка, а начало у неё прежнее;
        ждёт её движок до engine.CALL_OUTCOME_TIMEOUT_SEC. call_id вида "search:…"
        (см. call_now) — ищем по телефону, разобранному из id; иначе — по
        боевому uuid, который вернула АТС. Сам разбор списка записей — в
        чистой `outcome_from_history` (тестируется без сети, см.
        tests/test_autocall_pbx.py); `called_at` уходит туда же — из нескольких
        записей берётся ближайшая к попытке (задача 5 ТЗ 2026-12-12).
        """
        parsed = parse_search_id(call_id)
        client_phone = parsed[0] if parsed is not None else None
        uuid = call_id if parsed is None else None

        start_from = int(called_at.timestamp()) - 60
        start_to = int(called_at.timestamp()) + 900
        payload = await self._request(
            "/mongo_history/search.json",
            form={
                "start_stamp_from": str(start_from),
                "start_stamp_to": str(start_to),
                "per_page": "200",
            },
        )
        records = payload.get("data")
        if not isinstance(records, list):
            records = []
        return outcome_from_history(records, client_phone=client_phone, uuid=uuid,
                                    called_at=called_at)

    async def contact_since(
        self, client_phone: str, *, since: datetime, until: datetime,
        manager_phones: Sequence[str],
    ) -> Optional[datetime]:
        """Был ли звонок с клиентом после попытки робота — история АТС (ТЗ 2026-10-23).

        Окно запроса — [since; until]: от прошлой попытки робота до «сейчас».
        Разбор — в чистой `contact_from_history`. Ошибку АТС и обрыв сети не
        глотаем: что делать при сбое проверки, решает движок (звонит, как
        раньше, с отметкой `recheck_failed`).
        """
        payload = await self._request(
            "/mongo_history/search.json",
            form={
                "start_stamp_from": str(int(since.timestamp())),
                "start_stamp_to": str(int(until.timestamp())),
                "per_page": "200",
            },
        )
        records = payload.get("data")
        if not isinstance(records, list):
            records = []
        return contact_from_history(records, client_phone=client_phone, since=since,
                                    manager_phones=manager_phones)


# --- разборная часть: чистые функции, без сети (тестируются напрямую) ---

def parse_search_id(call_id: str) -> Optional[tuple[str, datetime]]:
    """Разобрать синтетический id `search:{телефон}:{unix-время}` → (телефон, время).

    None — id не синтетический (боевой uuid из call/now.json) или повреждён;
    тогда вызывающий код ищет по call_id как по uuid и ожидаемо ничего не
    находит (история никогда не хранит наш собственный синтетический id).
    """
    if not call_id.startswith(_SEARCH_PREFIX):
        return None
    rest = call_id[len(_SEARCH_PREFIX):]
    phone, sep, ts_raw = rest.rpartition(":")
    if not sep or not phone or not ts_raw.isdigit():
        return None
    return phone, datetime.fromtimestamp(int(ts_raw), tz=timezone.utc)


#: Признаки записи робота автообзвона лидов (проба на АТС 12.12, ТЗ 2026-12-12):
#: номер звонящего у звонка с нажатием и внутренние номера кнопок «1» и «2».
#: Свои копии, а не импорт из `adminbot.leadcall.informer`: тот импортирует отсюда.
LEADCALL_CALLER_ID = "0000"
LEADCALL_TRANSFER_NUMBERS = ("5010", "5011")


def is_leadcall_record(record: Mapping[str, Any]) -> bool:
    """Запись истории — звонок робота автообзвона лидов (задача 5 ТЗ 2026-12-12).

    Автообзвон звонит лидам с той же АТС, и его запись по телефону лида может
    попасть в окно, где автозвонок ищет свою попытку или «клиент перезвонил».
    Только при `accountcode` == "outbound" (у всех записей робота на пробе 12.12;
    у своих записей автозвонка — "inbound"), и тогда любой из трёх признаков:

    - `caller_id_number` == "0000" (звонок с нажатием);
    - событие `transfer` на 5010 или 5011 (кнопки «1» и «2»);
    - последние 10 цифр `caller_id_number` не пусты и `destination_number` пуст
      (линия ответила без нажатия).
    """
    if str(record.get("accountcode") or "") != "outbound":
        return False
    caller = str(record.get("caller_id_number") or "")
    if caller == LEADCALL_CALLER_ID:
        return True
    events = record.get("events")
    if isinstance(events, list):
        for event in events:
            if (isinstance(event, Mapping) and event.get("type") == "transfer"
                    and str(event.get("number") or "") in LEADCALL_TRANSFER_NUMBERS):
                return True
    return (bool(_last10_digits(caller))
            and not str(record.get("destination_number") or "").strip())


def outcome_from_history(
    records: Iterable[Mapping[str, Any]],
    *, client_phone: Optional[str] = None, uuid: Optional[str] = None,
    called_at: Optional[datetime] = None,
) -> Optional[Outcome]:
    """Разобрать исход попытки по записям истории АТС (чистая функция, без сети).

    Выбор записи попытки: по `uuid` (боевой call_id) ЛИБО по совпадению
    последних 10 цифр `destination_number` с `client_phone` — номер в истории
    встречается в разных форматах (79…/89…/+79…), поэтому сравниваем только
    по хвосту. Запись по `uuid` берётся без фильтра (uuid — точный признак своего
    звонка); при поиске по телефону записи робота автообзвона лидов
    (`is_leadcall_record`) не берутся. Подошло несколько записей и `called_at` дан — берётся
    ближайшая к нему по `start_stamp` (запись без разбираемого `start_stamp` —
    последней, при равенстве — первая по списку); без `called_at` — первая,
    как раньше (задача 5 ТЗ 2026-12-12).

    Правила откалиброваны на живых записях боевой АТС (стенд с владельцем
    2026-09-02, по одному прогону на исход):

    - Совпадений нет → None: истории по попытке пока нет, движок спросит
      позже. Если она не появится вовсе, движок сам досчитает секунды до
      CALL_OUTCOME_TIMEOUT_SEC и отдаст машине переходов Outcome.UNKNOWN.
    - `contacted: true` (или `user_talk_time > 0`) → CONNECTED. Главный
      признак — именно `contacted`: время разговора равно нулю в ДВУХ
      исходах из трёх, потому что АТС считает разговор только после того,
      как соединились обе стороны.
    - Звонок ещё не завершён (нет ни `end_stamp`, ни `hangup_cause`) → None.
    - Завершён без соединения, но событие «перевод» на телефон клиента есть
      → CLIENT_NO_ANSWER: менеджер трубку взял, до клиента дозванивались, он
      не подошёл (образец стенда: `NO_USER_RESPONSE`, 73 секунды).
    - Завершён без соединения и без события перевода → MANAGER_NO_ANSWER:
      менеджер не взял, АТС клиента даже не набирала (образец стенда:
      `NO_ANSWER`, 60 секунд, события пустые).

    Последняя ветка — смена поведения: раньше функция такого исхода не
    возвращала вовсе, и «менеджер не взял» приходил к машине переходов как
    CLIENT_NO_ANSWER — то есть виноватым оказывался клиент, а сделка после
    второго раза уезжала на этап «Не было первого контакта».
    """
    matched: list[Mapping[str, Any]] = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        if uuid is not None:
            if str(record.get("uuid") or "") == uuid:
                matched.append(record)
        elif (client_phone is not None and _matches_phone(record, client_phone)
              and not is_leadcall_record(record)):
            matched.append(record)

    if not matched:
        return None

    record = matched[0]
    if called_at is not None and len(matched) > 1:
        called_ts = called_at.timestamp()

        def distance(candidate: Mapping[str, Any]) -> float:
            stamp = _as_stamp(candidate.get("start_stamp"))
            return float("inf") if stamp is None else abs(stamp - called_ts)

        record = min(matched, key=distance)
    if _is_true(record.get("contacted")) or _as_int(record.get("user_talk_time")) > 0:
        return Outcome.CONNECTED
    if not (record.get("end_stamp") or record.get("hangup_cause")):
        return None
    if _client_was_dialled(record):
        return Outcome.CLIENT_NO_ANSWER
    return Outcome.MANAGER_NO_ANSWER


#: Своя запись робота — не дальше этого от времени попытки (разведка 23.10:
#: `start_stamp` записи совпадает с временем попытки с точностью до секунд).
OWN_ATTEMPT_WINDOW_SEC = 60


def contact_from_history(
    records: Iterable[Mapping[str, Any]],
    *, client_phone: str, since: datetime, manager_phones: Sequence[str],
) -> Optional[datetime]:
    """Самый ранний звонок с клиентом после попытки робота (чистая функция, без сети).

    Правило — по итогам разведки истории АТС 23.10 (ТЗ 2026-10-23, Задача 0):

    - запись «с клиентом» — последние 10 цифр `caller_id_number` ИЛИ
      `destination_number` равны телефону клиента: входящий от клиента несёт
      его номер в `caller_id_number`, звонок клиенту — в `destination_number`;
    - своя запись робота — `destination_number` = клиент, `caller_id_number` —
      один из телефонов менеджера (`manager_phones`, по 10 цифрам) и
      `start_stamp` не дальше OWN_ATTEMPT_WINDOW_SEC от `since` (время прошлой
      попытки). Такая запись не считается. Звонок с номера менеджера через АТС
      позже этих 60 с считается — это уже не попытка робота;
    - запись робота автообзвона лидов (`is_leadcall_record`) не считается
      (задача 5 ТЗ 2026-12-12);
    - любой другой звонок с клиентом считается, даже пропущенный (решение
      владельца 5): исход звонка не смотрим.

    Направление по `accountcode` не определить — там `inbound` у всех записей,
    и у звонков робота тоже. Записи раньше `since` и без разбираемого
    `start_stamp` пропускаются: без времени звонок нельзя ни сравнить с
    попыткой, ни назвать менеджеру. Ответ — UTC-момент самого раннего
    подходящего звонка; нет таких — None.
    """
    wanted = _last10_digits(client_phone)
    if len(wanted) != 10:
        return None
    dials = {tail for tail in (_last10_digits(phone) for phone in manager_phones) if tail}
    since_ts = since.timestamp()

    earliest: Optional[int] = None
    for record in records:
        if not isinstance(record, Mapping) or is_leadcall_record(record):
            continue
        caller = _last10_digits(str(record.get("caller_id_number") or ""))
        destination = _last10_digits(str(record.get("destination_number") or ""))
        if wanted not in (caller, destination):
            continue
        stamp = _as_stamp(record.get("start_stamp"))
        if stamp is None or stamp < int(since_ts):
            continue
        own_attempt = (destination == wanted and caller in dials
                       and abs(stamp - since_ts) <= OWN_ATTEMPT_WINDOW_SEC)
        if own_attempt:
            continue
        if earliest is None or stamp < earliest:
            earliest = stamp

    if earliest is None:
        return None
    return datetime.fromtimestamp(earliest, tz=timezone.utc)


def _as_stamp(value: Any) -> Optional[int]:
    """`start_stamp` — unix-время строкой (разведка 23.10); число тоже понимаем."""
    if value is None or isinstance(value, bool):
        return None
    try:
        stamp = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return stamp if stamp > 0 else None


def _client_was_dialled(record: Mapping[str, Any]) -> bool:
    """Есть ли в событиях записи перевод на телефон клиента.

    Телефон клиента берём из самой записи (`destination_number`), а не из
    аргументов: так признак работает одинаково и когда попытку нашли по
    телефону, и когда по боевому uuid.
    """
    wanted = _last10_digits(str(record.get("destination_number") or ""))
    if len(wanted) != 10:
        return False
    events = record.get("events")
    if not isinstance(events, list):
        return False
    for event in events:
        if not isinstance(event, Mapping) or event.get("type") != "transfer":
            continue
        if _last10_digits(str(event.get("number") or "")) == wanted:
            return True
    return False


def _is_true(value: Any) -> bool:
    """`contacted` приходит булевым, но строку "true"/"1" тоже понимаем."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1")


def _matches_phone(record: Mapping[str, Any], client_phone: str) -> bool:
    """Хвост destination_number совпадает с телефоном клиента (10 цифр)."""
    wanted = _last10_digits(client_phone)
    got = _last10_digits(str(record.get("destination_number") or ""))
    return len(wanted) == 10 and got == wanted


def _last10_digits(value: str) -> str:
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[-10:]


def _extract_call_id(data: Any) -> Optional[str]:
    """id попытки из ответа call/now.json — формат ответа не разведан (см. call_now)."""
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, Mapping):
        return None
    for key in ("uuid", "id", "call_id"):
        value = data.get(key)
        if value:
            return str(value)
    return None


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _is_auth_expired(payload: Mapping[str, Any]) -> bool:
    """Протухший ключ: `isNotAuth` либо errorCode "WRONG_AUTH_DATA" (факты разведки)."""
    if payload.get("isNotAuth"):
        return True
    return str(payload.get("errorCode") or "") == "WRONG_AUTH_DATA"

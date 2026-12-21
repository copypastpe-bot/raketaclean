# -*- coding: utf-8 -*-
"""Отбор для автообзвона: клиенты amoCRM с выполненной сделкой за год (Р-28, Р-30, Р-37, Р-38).

«Воронка для реализации», этап 142, сделка закрыта в указанном году; убраны заказывавшие в 2026
(сделка той же воронки с 01.01.2026, не 143). Галочка «заказ ведёт владелец» не отсеивает (Р-38). Один клиент — одна строка с самым
крупным чеком года. Только чтение amoCRM ключом рабочего бота (токен — /opt/telegram-bot/.env,
адрес — switches.env; перенаправление на другой адрес — остановка, Р-38). Пишет /home/admin/leadcall-clients/candidates-<год>.tsv
(phone10, contact_id, closed, price). Печатает только числа: телефоны и ключ наружу не идут.

Запуск с машины владельца (скрипт идёт на сервер через stdin, под admin):
    ssh timeweb 'timeout 600 python3 - 2023' < raketa-admin-bot/ops/leadcall/amo_base.py
Дальше — base_preview.sql (подсчёт), затем campaign_insert.sql (вставка, по слову владельца).
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone, timedelta

PIPELINE = 4482787          # «Воронка для реализации»
WON, LOST = 142, 143
MSK = timezone(timedelta(hours=3))
YEAR = int(sys.argv[1])
FROM = int(datetime(YEAR, 1, 1, tzinfo=MSK).timestamp())
TO = int(datetime(YEAR + 1, 1, 1, tzinfo=MSK).timestamp()) - 1
Y2026 = int(datetime(2026, 1, 1, tzinfo=MSK).timestamp())
OUT = f"/home/admin/leadcall-clients/candidates-{YEAR}.tsv"


def load_env(path):
    env = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


env = load_env("/opt/telegram-bot/.env")
env.update({k: v for k, v in load_env("/opt/telegram-bot/switches.env").items() if k == "AMOCRM_API_BASE"})
BASE = env.get("AMOCRM_API_BASE", "").rstrip("/")
TOKEN = env.get("AMOCRM_API_TOKEN", "")
if not BASE or not TOKEN:
    sys.exit("нет AMOCRM_API_BASE или AMOCRM_API_TOKEN")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # urllib несёт заголовок с ключом и на чужой адрес — по перенаправлению не идём (Р-38).
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SystemExit(f"amoCRM перенаправила запрос на другой адрес ({code}) — остановлено, ключ туда не ушёл")


OPENER = urllib.request.build_opener(_NoRedirect)


def get(path, params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"})
    for attempt in range(5):
        try:
            with OPENER.open(req, timeout=30) as r:
                time.sleep(0.2)
                if r.status == 204:
                    return {}
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(2 + attempt * 2)
                continue
            raise SystemExit(f"amoCRM {e.code} на {path}")
    raise SystemExit(f"amoCRM 429 подряд на {path}")


def leads_pages(params):
    page = 1
    while True:
        p = list(params) + [("limit", 250), ("page", page)]
        data = get("/api/v4/leads", p)
        items = (data.get("_embedded") or {}).get("leads") or []
        yield from items
        if len(items) < 250:
            return
        page += 1


def main_contact(lead):
    cs = (lead.get("_embedded") or {}).get("contacts") or []
    for c in cs:
        if c.get("is_main"):
            return c["id"]
    return cs[0]["id"] if cs else None


def p10(raw):
    d = re.sub(r"\D", "", raw or "")
    if re.fullmatch(r"[78]\d{10}", d):
        return d[-10:]
    return d


def contacts_phones(ids):
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 200):
        p = [("filter[id][]", x) for x in ids[i:i + 200]] + [("limit", 250)]
        data = get("/api/v4/contacts", p)
        for c in (data.get("_embedded") or {}).get("contacts") or []:
            phones = []
            for f in c.get("custom_fields_values") or []:
                if f.get("field_code") == "PHONE":
                    phones += [v.get("value") for v in f.get("values") or []]
            out[c["id"]] = [p10(x) for x in phones if x]
    return out


# 1. Выполненные сделки года.
won = list(leads_pages([
    ("filter[pipeline_id]", PIPELINE),
    ("filter[statuses][0][pipeline_id]", PIPELINE), ("filter[statuses][0][status_id]", WON),
    ("filter[closed_at][from]", FROM), ("filter[closed_at][to]", TO), ("with", "contacts"),
]))
won = [l for l in won if l.get("status_id") == WON and FROM <= (l.get("closed_at") or 0) <= TO]
print(f"сделок {YEAR} на этапе 142:", len(won))
months = Counter(datetime.fromtimestamp(l["closed_at"], MSK).strftime("%m") for l in won)
print("по месяцам закрытия:", " ".join(f"{m}:{n}" for m, n in sorted(months.items())))
print("сумма заполнена:", sum(1 for l in won if (l.get("price") or 0) > 0),
      "| от 5000:", sum(1 for l in won if (l.get("price") or 0) >= 5000))
no_contact = sum(1 for l in won if main_contact(l) is None)
print("без контакта:", no_contact)

# лучшая сделка на контакт: самый крупный чек, при равенстве — свежее
best = {}
for l in won:
    cid = main_contact(l)
    if cid is None:
        continue
    key = ((l.get("price") or 0), l["closed_at"])
    if cid not in best or key > ((best[cid].get("price") or 0), best[cid]["closed_at"]):
        best[cid] = l
print("контактов:", len(best))

# 2. Заказывавшие в 2026: сделки той же воронки, созданные с 01.01.2026, не «не реализовано».
recent = [l for l in leads_pages([("filter[pipeline_id]", PIPELINE), ("filter[created_at][from]", Y2026),
                                   ("with", "contacts")])
          if l.get("pipeline_id") == PIPELINE and l.get("status_id") != LOST]
recent_contacts = {main_contact(l) for l in recent} - {None}
print("сделок воронки с 2026 (не 143):", len(recent), "| их контактов:", len(recent_contacts))

phones = contacts_phones(set(best) | recent_contacts)
recent_phones = {p for cid in recent_contacts for p in phones.get(cid, [])}

rows, no_phone, again = [], 0, 0
for cid, l in best.items():
    ph = phones.get(cid) or []
    if not ph:
        no_phone += 1
        continue
    if cid in recent_contacts or ph[0] in recent_phones:
        again += 1
        continue
    closed = datetime.fromtimestamp(l["closed_at"], MSK).strftime("%Y-%m-%d")
    rows.append((ph[0], cid, closed, l.get("price") or 0))
print("без телефона:", no_phone, "| заказывали в 2026 (amoCRM):", again, "| в файл:", len(rows),
      "| из них от 5000:", sum(1 for r in rows if r[3] >= 5000))

old = os.umask(0o077)
with open(OUT, "w", encoding="utf-8") as f:
    for r in rows:
        f.write("\t".join(str(x) for x in r) + "\n")
os.umask(old)
print("файл:", OUT)

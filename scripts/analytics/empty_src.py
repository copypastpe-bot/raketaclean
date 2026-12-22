# -*- coding: utf-8 -*-
# Разбор отказов без источника против отказов с источником (первичная воронка, без ковров).
# Аналитика 2026-12-22, только чтение amoCRM ключом рабочего бота, печатает только числа.
# Запуск: ssh timeweb 'timeout 600 python3 -' < scripts/analytics/empty_src.py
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


from datetime import datetime, timezone, timedelta
from statistics import median
MSK = timezone(timedelta(hours=3))
PIPE, F_SRC, F_SVC = 4482751, 18781, 271915
CARPET = {"Ковер вывоз", "Ковры КРИСТАЛ"}
fields, page = [], 1
while True:
    data = get("/api/v4/leads/custom_fields", [("limit", 250), ("page", page)])
    items = (data.get("_embedded") or {}).get("custom_fields") or []
    fields += items
    if len(items) < 250:
        break
    page += 1
F_WHY = [f["id"] for f in fields if re.search(r"причин", f["name"], re.I)]
print("поля причин:", [(f["id"], f["name"]) for f in fields if f["id"] in F_WHY])
deals, page = [], 1
while True:
    data = get("/api/v4/leads", [("filter[pipeline_id]", PIPE), ("with", "contacts,loss_reason"), ("limit", 250), ("page", page)])
    items = (data.get("_embedded") or {}).get("leads") or []
    deals += [l for l in items if l.get("pipeline_id") == PIPE]
    if len(items) < 250:
        break
    page += 1

def vals(l, fid):
    for f in l.get("custom_fields_values") or []:
        if f.get("field_id") == fid:
            return [str(v.get("value")) for v in f.get("values") or [] if v.get("value") not in (None, "")]
    return []
def contact(l):
    cs = (l.get("_embedded") or {}).get("contacts") or []
    return cs[0]["id"] if cs else None

deals = [l for l in deals if not (set(vals(l, F_SVC)) & CARPET)]
won_by_contact = {}
for l in deals:
    if l.get("status_id") == 142 and contact(l):
        won_by_contact.setdefault(contact(l), []).append(l["created_at"])

def stats(group, label):
    print(f"\n== {label}: {len(group)}")
    by_y = Counter(datetime.fromtimestamp(l["created_at"], MSK).year for l in group)
    print("по годам:", " ".join(f"{y}:{n}" for y, n in sorted(by_y.items())))
    noc = sum(1 for l in group if not contact(l))
    robot = sum(1 for l in group if not l.get("created_by"))
    dup = sum(1 for l in group if contact(l) and any(abs(t - l["created_at"]) <= 30 * 86400 for t in won_by_contact.get(contact(l), [])))
    hrs = [((l.get("closed_at") or l["created_at"]) - l["created_at"]) / 3600 for l in group]
    print(f"без контакта: {noc} ({noc*100//max(len(group),1)}%) | созданы автоматически: {robot} ({robot*100//max(len(group),1)}%)"
          f" | у клиента заказ ±30 дней в другой заявке: {dup} ({dup*100//max(len(group),1)}%)"
          f" | закрыты через (медиана): {median(hrs):.1f} ч | закрыты в первый час: {sum(1 for h in hrs if h <= 1)*100//max(len(group),1)}%")
    lr = Counter(((l.get("_embedded") or {}).get("loss_reason") or [{}])[0].get("name") or "—нет—" for l in group)
    print("причина отказа (amo):", "; ".join(f"{k} {v}" for k, v in lr.most_common(10)))
    for fid in F_WHY:
        cf = Counter((vals(l, fid) or ["—пусто—"])[0][:30] for l in group)
        print(f"поле {fid}:", "; ".join(f"{k} {v}" for k, v in cf.most_common(10)))

lost = [l for l in deals if l.get("status_id") == 143]
empty = [l for l in lost if not vals(l, F_SRC)]
stats(empty, "ОТКАЗЫ БЕЗ ИСТОЧНИКА")
stats([l for l in empty if datetime.fromtimestamp(l["created_at"], MSK).year in (2023, 2024)], "из них 2023–2024")
stats([l for l in lost if vals(l, F_SRC)], "ОТКАЗЫ С ИСТОЧНИКОМ")

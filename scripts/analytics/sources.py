# -*- coding: utf-8 -*-
# Заявки и заказы по источнику и году (первичная воронка, без ковров «Ковер вывоз»/«Ковры КРИСТАЛ»).
# Аналитика 2026-12-22, только чтение amoCRM ключом рабочего бота, печатает только числа.
# Запуск: ssh timeweb 'timeout 600 python3 -' < scripts/analytics/sources.py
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
MSK = timezone(timedelta(hours=3))
PIPE, F_SRC, F_SVC = 4482751, 18781, 271915
CARPET = {"Ковер вывоз", "Ковры КРИСТАЛ"}
deals, page = [], 1
while True:
    data = get("/api/v4/leads", [("filter[pipeline_id]", PIPE), ("limit", 250), ("page", page)])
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

req, won, status = Counter(), Counter(), Counter()
carpet = mixed = 0
for l in deals:
    svc = set(vals(l, F_SVC))
    if svc & CARPET:
        carpet += 1
        mixed += bool(svc - CARPET)
        continue
    y = datetime.fromtimestamp(l["created_at"], MSK).year
    src = (vals(l, F_SRC) or ["без источника"])[0]
    req[(src, y)] += 1
    st = l.get("status_id")
    status[(y, "заказ" if st == 142 else "отказ" if st == 143 else "в работе")] += 1
    if st == 142:
        won[(src, y)] += 1
years = sorted({y for _, y in req})
print(f"заявок всего: {len(deals)} | ковровых убрано: {carpet} (из них с другой услугой тоже: {mixed}) | осталось: {sum(req.values())}")
print("по годам (заказ/отказ/в работе):", " ".join(f"{y}:{status[(y,'заказ')]}/{status[(y,'отказ')]}/{status[(y,'в работе')]}" for y in years))
tot = Counter()
for (s, y), n in req.items():
    tot[s] += n
small = sorted(s for s, n in tot.items() if n < 30 and s != "без источника")
def grp(s): return "прочие" if s in small else s
R, W = Counter(), Counter()
for (s, y), n in req.items(): R[(grp(s), y)] += n
for (s, y), n in won.items(): W[(grp(s), y)] += n
order = sorted({grp(s) for s in tot}, key=lambda s: (s in ("прочие", "без источника"), -sum(R[(s, y)] for y in years)))
print("в «прочие»:", ", ".join(f"{s} {tot[s]}" for s in small))
print("\nЗАЯВКИ | источник | " + " | ".join(map(str, years)) + " | всего")
for s in order:
    print(f"{s} | " + " | ".join(str(R[(s, y)]) for y in years) + f" | {sum(R[(s, y)] for y in years)}")
print("ИТОГО | " + " | ".join(str(sum(R[(s, y)] for s in order)) for y in years) + f" | {sum(R.values())}")
print("\nЗАКАЗЫ | источник | " + " | ".join(map(str, years)) + " | всего")
def cell(w, r): return f"{w} ({w * 100 / r:.0f}%)" if r else "—"
for s in order:
    print(f"{s} | " + " | ".join(cell(W[(s, y)], R[(s, y)]) for y in years) + f" | {cell(sum(W[(s, y)] for y in years), sum(R[(s, y)] for y in years))}")
print("ИТОГО | " + " | ".join(cell(sum(W[(s, y)] for s in order), sum(R[(s, y)] for s in order)) for y in years) + f" | {cell(sum(W.values()), sum(R.values()))}")

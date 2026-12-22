# -*- coding: utf-8 -*-
# Средний и медианный чек по году и источнику, ценность нового клиента (выполненные «Воронки для реализации»).
# Аналитика 2026-12-22, только чтение amoCRM ключом рабочего бота, печатает только числа.
# Запуск: ssh timeweb 'timeout 600 python3 -' < scripts/analytics/checks.py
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
from statistics import median, mean
MSK = timezone(timedelta(hours=3))
PIPE, F_SRC = 4482787, 18781

def p10(raw):
    d = re.sub(r"\D", "", raw or "")
    return d[-10:] if re.fullmatch(r"[78]\d{10}", d) else d
def main_contact(l):
    cs = (l.get("_embedded") or {}).get("contacts") or []
    for c in cs:
        if c.get("is_main"):
            return c["id"]
    return cs[0]["id"] if cs else None
def src(l):
    for f in l.get("custom_fields_values") or []:
        if f.get("field_id") == F_SRC:
            v = [x.get("value") for x in f.get("values") or [] if x.get("value")]
            if v:
                return str(v[0])
    return "без источника"

deals, page = [], 1
while True:
    data = get("/api/v4/leads", [("filter[statuses][0][pipeline_id]", PIPE), ("filter[statuses][0][status_id]", 142),
                                  ("with", "contacts"), ("limit", 250), ("page", page)])
    items = (data.get("_embedded") or {}).get("leads") or []
    deals += [l for l in items if l.get("pipeline_id") == PIPE and l.get("status_id") == 142]
    if len(items) < 250:
        break
    page += 1
year = lambda l: datetime.fromtimestamp(l.get("closed_at") or l["created_at"], MSK).year
priced = [l for l in deals if (l.get("price") or 0) > 0]
years = sorted({year(l) for l in deals})
print(f"сделок: {len(deals)} | с суммой: {len(priced)} | пустая или 0: {len(deals) - len(priced)} ("
      + " ".join(f"{y}:{sum(1 for l in deals if year(l) == y and not (l.get('price') or 0) > 0)}" for y in years) + ")")

def cell(xs):
    return f"{mean(xs):,.0f} / {median(xs):,.0f} ({len(xs)})".replace(",", " ") if xs else "—"
print("\nЧЕК ПО ГОДАМ | год | средний / медиана (заказов) | выручка")
for y in years:
    xs = [l["price"] for l in priced if year(l) == y]
    print(f"{y} | {cell(xs)} | {sum(xs):,.0f}".replace(",", " "))
xs = [l["price"] for l in priced]
print(f"все | {cell(xs)} | {sum(xs):,.0f}".replace(",", " "))

tot = Counter(src(l) for l in priced)
small = {s for s, n in tot.items() if n < 30 and s != "без источника"}
g = lambda l: "прочие" if src(l) in small else src(l)
order = sorted({g(l) for l in priced}, key=lambda s: (s in ("прочие", "без источника"), -sum(1 for l in priced if g(l) == s)))
print("в «прочие»:", ", ".join(f"{s} {tot[s]}" for s in sorted(small)))
print("\nЧЕК ПО ИСТОЧНИКАМ | источник | " + " | ".join(map(str, years)) + " | все годы")
for s in order:
    print(f"{s} | " + " | ".join(cell([l["price"] for l in priced if g(l) == s and year(l) == y]) for y in years)
          + f" | {cell([l['price'] for l in priced if g(l) == s])}")

cids = {main_contact(l) for l in deals} - {None}
phone, ids = {}, list(cids)
for i in range(0, len(ids), 200):
    data = get("/api/v4/contacts", [("filter[id][]", x) for x in ids[i:i + 200]] + [("limit", 250)])
    for c in (data.get("_embedded") or {}).get("contacts") or []:
        ph = [p10(v.get("value")) for f in c.get("custom_fields_values") or [] if f.get("field_code") == "PHONE"
              for v in f.get("values") or [] if v.get("value")]
        ph = [p for p in ph if p]
        if ph:
            phone[c["id"]] = ph[0]
cl = {}
for l in deals:
    cid = main_contact(l)
    if cid is None:
        continue
    cl.setdefault(phone.get(cid) or f"c{cid}", []).append((l.get("closed_at") or l["created_at"], l.get("price") or 0))
print("\nКЛИЕНТ ЗА ВСЁ ВРЕМЯ | год прихода | новых | заказов на клиента | выручки на клиента | медиана выручки")
for y in years:
    coh = [sorted(v) for v in cl.values() if datetime.fromtimestamp(min(v)[0], MSK).year == y]
    money = [sum(p for _, p in v) for v in coh]
    print(f"{y} | {len(coh)} | {sum(len(v) for v in coh) / len(coh):.2f} | {mean(money):,.0f} | {median(money):,.0f}".replace(",", " "))

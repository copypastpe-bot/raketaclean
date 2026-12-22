# -*- coding: utf-8 -*-
# Возвращаемость клиентов по году первого заказа (выполненные «Воронки для реализации», без ковров, клиент = телефон).
# Аналитика 2026-12-22, только чтение amoCRM ключом рабочего бота, печатает только числа.
# Запуск: ssh timeweb 'timeout 600 python3 -' < scripts/analytics/retention.py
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
PIPE, LAST = 4482787, 2026

def p10(raw):
    d = re.sub(r"\D", "", raw or "")
    return d[-10:] if re.fullmatch(r"[78]\d{10}", d) else d

deals, page = [], 1
while True:
    data = get("/api/v4/leads", [("filter[statuses][0][pipeline_id]", PIPE), ("filter[statuses][0][status_id]", 142),
                                  ("with", "contacts"), ("limit", 250), ("page", page)])
    items = (data.get("_embedded") or {}).get("leads") or []
    deals += [l for l in items if l.get("pipeline_id") == PIPE and l.get("status_id") == 142]
    if len(items) < 250:
        break
    page += 1

def main_contact(l):
    cs = (l.get("_embedded") or {}).get("contacts") or []
    for c in cs:
        if c.get("is_main"):
            return c["id"]
    return cs[0]["id"] if cs else None

cids = {main_contact(l) for l in deals} - {None}
phone = {}
ids = list(cids)
for i in range(0, len(ids), 200):
    data = get("/api/v4/contacts", [("filter[id][]", x) for x in ids[i:i + 200]] + [("limit", 250)])
    for c in (data.get("_embedded") or {}).get("contacts") or []:
        ph = [p10(v.get("value")) for f in c.get("custom_fields_values") or [] if f.get("field_code") == "PHONE"
              for v in f.get("values") or [] if v.get("value")]
        ph = [p for p in ph if p]
        if ph:
            phone[c["id"]] = ph[0]

orders, no_contact = {}, 0
for l in deals:
    cid = main_contact(l)
    if cid is None:
        no_contact += 1
        continue
    key = phone.get(cid) or f"c{cid}"
    orders.setdefault(key, []).append(datetime.fromtimestamp(l.get("closed_at") or l["created_at"], MSK))
cards_per_phone = Counter(phone[c] for c in cids if c in phone)
print(f"сделок: {len(deals)} | без карточки: {no_contact} | карточек: {len(cids)} | без телефона: {len(cids) - len(phone)}"
      f" | клиентов после склейки по телефону: {len(orders)} | телефонов на 2+ карточках: {sum(1 for n in cards_per_phone.values() if n > 1)}")

gaps = Counter()
for ds in orders.values():
    ds.sort()
    for a, b in zip(ds, ds[1:]):
        g = (b.date() - a.date()).days
        gaps["0 дн" if g == 0 else "1-3 дн" if g <= 3 else "4-14 дн" if g <= 14 else "15+ дн"] += 1
print("промежутки между заказами одного клиента:", " | ".join(f"{k}: {gaps[k]}" for k in ("0 дн", "1-3 дн", "4-14 дн", "15+ дн")))

years = range(min(ds[0].year for ds in orders.values()), LAST + 1)
print("\nВИД 1 | год | новых | вернулись хоть раз | 1 раз | 2 раза | 3 раза | 4+ раз")
for y in years:
    coh = [ds for ds in orders.values() if ds[0].year == y]
    r = Counter(min(len(ds) - 1, 4) for ds in coh)
    back = len(coh) - r[0]
    print(f"{y} | {len(coh)} | {back} ({back * 100 / max(len(coh), 1):.0f}%) | {r[1]} | {r[2]} | {r[3]} | {r[4]}")

print("\nВИД 2 | год прихода | новых | " + " | ".join(f"заказали в {y}" for y in years))
for y in years:
    coh = [ds for ds in orders.values() if ds[0].year == y]
    cells = []
    for z in years:
        if z < y:
            cells.append("—")
            continue
        n = sum(1 for ds in coh if any(d.year == z for d in ds[1:]))
        cells.append(f"{n} ({n * 100 / max(len(coh), 1):.0f}%)")
    print(f"{y} | {len(coh)} | " + " | ".join(cells))

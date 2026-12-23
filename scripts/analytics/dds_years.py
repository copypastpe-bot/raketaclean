# -*- coding: utf-8 -*-
# ДДС мебели и ковров (Excel владельца «Ракета <год>.xlsx») -> суммы по статьям за год.
# 2021 — лист «Год», 2022+ — месячные листы (строка «Итог:», суммы на две строки выше, перенос остатка в «Мебель»).
# Аналитика 2026-12-23. Файлы ДДС в git не класть. Запуск: python3 -I dds_years.py "Ракета 2021.xlsx" ... (нужен openpyxl)
import sys, re, json, openpyxl
from collections import defaultdict
MONTHS = ["Январь","Февраль","Март","Апрель","Май","Июнь","Июль","Август","Сентябрь","Октябрь","Ноябрь","Декабрь"]
INCOME = {"мебель": "заказы", "партнеры": "партнёры", "ковры": "ковры", "кредит/прочее": "прочий приход"}
EXP = {"химия": "химия", "оборудование/расходка": "оборудование", "гсм": "бензин/парковки", "гсм/парковки": "бензин/парковки",
 "парковка": "бензин/парковки", "связь": "связь, CRM, банк", "crm": "связь, CRM, банк", "банк": "связь, CRM, банк",
 "комиссии": "связь, CRM, банк", "бухгалтер": "бухгалтер", "налоги": "налоги", "офис": "офис", "кредиты": "кредиты (возврат)",
 "кредит/прочее": "кредиты (возврат)", "подбор персонала": "найм", "разное": "разное", "обеды": "разное", "корпоратив": "разное",
 "ковры": "ковры (оплата партнёру)", "дима": "зп Дима", "женя": "зп Женя", "дв дима": "дивиденды Дима", "дв женя": "дивиденды Женя"}
n = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
norm = lambda h: re.sub(r"\s+", " ", str(h or "")).strip().lower()

def collect(H, sums, ad_start, ad_end, out):
    first_exp = H.index("химия")
    for c, h in enumerate(H):
        if not h or c == 0 or c >= ad_end:
            continue
        v = n(sums[c])
        if c < first_exp:
            out["приход: " + INCOME.get(h, "прочий приход")] += v
        elif c >= ad_start:
            out["реклама: " + h] += v
        elif h in EXP:
            out[EXP[h]] += v
        else:
            out["зп сотрудников"] += v

Y = defaultdict(lambda: defaultdict(float))
for path in sys.argv[1:]:
    year = re.search(r"20\d\d", path).group()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if year == "2021":
        rows = [list(r) for r in wb["Год"].iter_rows(max_row=20, max_col=45, values_only=True)]
        H = [norm(c) for c in rows[1]]
        ad_start = next(i for i, c in enumerate(rows[0]) if norm(c) == "реклама")
        ad_end = next(i for i in range(ad_start, len(H)) if not H[i])
        tot = next(r for r in rows if norm(r[0]).startswith("итог"))
        collect(H, tot, ad_start, ad_end, Y[year])
        Y[year]["_месяцев"] = 12
        continue
    for m in MONTHS:
        if m not in wb.sheetnames:
            continue
        rows = [list(r) for r in wb[m].iter_rows(max_row=70, max_col=60, values_only=True)]
        hdr = next(i for i, r in enumerate(rows) if any(norm(c) == "химия" for c in r))
        itog = next(i for i, r in enumerate(rows) if norm(r[0]).startswith("итог"))
        H = [norm(c) for c in rows[hdr]]
        ad_start = max(i for i, h in enumerate(H) if h == "дв женя") + 1
        out = defaultdict(float)
        collect(H, rows[itog - 2], ad_start, len(H), out)
        out["приход: заказы"] -= n(rows[hdr + 1][1])
        for k, v in out.items():
            Y[year][k] += v
        Y[year]["_месяцев"] += 1
json.dump(Y, open("dds_years.json", "w"), ensure_ascii=False)
years = sorted(Y)
keys = sorted({k for y in years for k in Y[y]}, key=lambda k: (not k.startswith("приход"), k.startswith("реклама"), k))
print("статья | " + " | ".join(years))
for k in keys:
    print(f"{k} | " + " | ".join(f"{Y[y].get(k, 0):,.0f}".replace(",", " ") for y in years))

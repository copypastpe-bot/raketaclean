"""Пересчёт бонусов «как должно быть» против журнала робота.

Правильный мир: начисление — «пачка» со сроком; трата съедает пачки, начиная
с той, что сгорает раньше; сгорает только несъеденный остаток пачки в момент
её срока. Строки робота reason='expire' в правильном мире не учитываются.
"""
import csv
import sys
from collections import defaultdict
from datetime import datetime, timezone

D = sys.argv[1]
NOW = datetime.now(timezone.utc).timestamp()
LAST_RUN = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc).timestamp()   # 09.12 12:00 МСК
TODAY_RUN = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc).timestamp()  # 10.12 12:00 МСК
GARBAGE = {776}  # начисление 2147483647 при загрузке базы

f = lambda s: float(s) if s else None
tx = defaultdict(list)
for r in csv.reader(open(f"{D}/tx.csv")):
    tid, cid, delta, reason, hap, exp, src, mreason, cre = r
    if not cid or int(tid) in GARBAGE:
        continue
    tx[int(cid)].append(dict(id=int(tid), delta=int(delta), reason=reason,
                             t=f(hap), exp=f(exp), src=src, mreason=mreason))
balance = {int(a): int(float(b)) for a, b in csv.reader(open(f"{D}/clients.csv"))}

rows = []
for cid, items in tx.items():
    items.sort(key=lambda x: (x["t"], x["id"]))
    lots = []  # [exp, id, remaining]
    uncovered = 0
    natural_burn = 0

    def expire_until(t):
        global natural_burn
        nonlocal_burn = 0
        for lot in lots:
            if lot[0] is not None and lot[0] <= t and lot[2] > 0:
                nonlocal_burn += lot[2]
                lot[2] = 0
        return nonlocal_burn

    for it in items:
        natural_burn += expire_until(it["t"])
        if it["reason"] == "expire":
            continue
        if it["delta"] > 0:
            if it["reason"] == "birthday":  # подарок не копится: остаток прошлого сгорает
                for lot in lots:
                    if lot[3] == "birthday" and lot[2] > 0:
                        natural_burn += lot[2]
                        lot[2] = 0
            lots.append([it["exp"], it["id"], it["delta"], it["reason"]])
        elif it["delta"] < 0:
            need = -it["delta"]
            for lot in sorted(lots, key=lambda l: (l[0] is None, l[0] or 0, l[1])):
                if need == 0:
                    break
                take = min(need, lot[2])
                lot[2] -= take
                need -= take
            uncovered += need
    natural_burn += expire_until(LAST_RUN)
    correct = sum(l[2] for l in lots)
    journal = sum(i["delta"] for i in items)  # после 09.12 12:00 робот ещё не жёг
    robot_burn = -sum(i["delta"] for i in items if i["reason"] == "expire")
    # висящие сгорания робота: срок вышел до прошлого запуска, отметки нет
    closed = {i["src"] for i in items if i["reason"] == "expire"}
    stuck = [i for i in items if i["delta"] > 0 and i["exp"] and i["exp"] <= LAST_RUN
             and str(i["id"]) not in closed]
    rows.append(dict(cid=cid, correct=correct, journal=journal, card=balance.get(cid, 0),
                     lost=correct - journal, robot_burn=robot_burn, natural_burn=natural_burn,
                     uncovered=uncovered, stuck=len(stuck), stuck_sum=sum(i["delta"] for i in stuck)))

lost = [r for r in rows if r["lost"] > 0]
over = [r for r in rows if r["lost"] < 0]
print("клиентов с журналом:", len(rows))
print("потеряли из-за робота (должно > журнала):", len(lost), "на сумму", sum(r["lost"] for r in lost))
print("  из них у кого сейчас в карточке 0:", sum(1 for r in lost if r["card"] == 0))
print("получили лишнее (должно < журнала):", len(over), "на сумму", -sum(r["lost"] for r in over))
print("робот сжёг всего:", sum(r["robot_burn"] for r in rows), "| по-честному сгорело бы к сегодня:", sum(r["natural_burn"] for r in rows))
print("траты без покрытия начислениями:", sum(1 for r in rows if r["uncovered"]), "клиентов,", sum(r["uncovered"] for r in rows))
print("карточка != журнал:", sum(1 for r in rows if r["card"] != r["journal"]), "клиентов")
print("висящие сгорания:", sum(1 for r in rows if r["stuck"]), "клиентов,", sum(r["stuck"] for r in rows), "начислений,", sum(r["stuck_sum"] for r in rows))
print()
print("размер потерь:")
for lo, hi in [(1, 100), (100, 300), (300, 500), (500, 1000), (1000, 10**9)]:
    sel = [r for r in lost if lo <= r["lost"] < hi]
    print(f"  {lo}–{hi}: {len(sel)} клиентов, {sum(r['lost'] for r in sel)}")
print()
print("топ-15 потерь: клиент | должно | журнал | карточка | потеря")
for r in sorted(lost, key=lambda r: -r["lost"])[:15]:
    print(f"  {r['cid']} | {r['correct']} | {r['journal']} | {r['card']} | {r['lost']}")
print()
print("лишнее: клиент | должно | журнал | карточка | разница")
for r in sorted(over, key=lambda r: r["lost"])[:10]:
    print(f"  {r['cid']} | {r['correct']} | {r['journal']} | {r['card']} | {r['lost']}")
with open(f"{D}/result.csv", "w") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(sorted(rows, key=lambda r: -r["lost"]))

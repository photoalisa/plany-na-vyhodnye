import csv, statistics, collections, datetime, json, sys

PATH = r"C:\Users\alisa\OneDrive\Документы\MultiTool\HomeChats\Chat-8\out\backup-events-20261128.csv"

rows = []
with open(PATH, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        rows.append(r)

print("всего строк:", len(rows))
print("статусы:", collections.Counter(r["status"] for r in rows).most_common())
active = [r for r in rows if r["status"] == "active"]
print("активных:", len(active))

by_src = collections.Counter(r["source"] for r in active)
total = sum(by_src.values())
items = by_src.most_common()

print("\n--- ABC по активным карточкам ---")
cum = 0
abc = {}
for name, n in items:
    share = n / total * 100
    cum += share
    cls = "A" if cum <= 80 else ("B" if cum <= 95 else "C")
    abc.setdefault(cls, []).append(name)
    print(f"{name}\t{n}\t{share:.1f}%\t{cum:.1f}%\t{cls}")
print("\nA:", abc.get("A", []))
print("B:", abc.get("B", []))
print("C:", abc.get("C", []))
print("группы:", {k: len(v) for k, v in abc.items()})

print("\n--- даты parsed_at ---")
dates = collections.Counter(r["parsed_at"][:10] for r in active if r["parsed_at"])
for d, n in sorted(dates.items()):
    print(d, n)

print("\n--- XYZ: разброс по датам прогонов ---")
per = collections.defaultdict(collections.Counter)
for r in active:
    d = r["parsed_at"][:10]
    if d:
        per[r["source"]][d] += 1
all_dates = sorted({r["parsed_at"][:10] for r in active if r["parsed_at"]})
res = []
for src, cnt in by_src.items():
    cnt_d = per.get(src, {})
    series = [cnt_d.get(d, 0) for d in all_dates]
    mean = statistics.mean(series)
    sd = statistics.pstdev(series) if len(series) > 1 else 0.0
    cv = sd / mean if mean else 0.0
    cls = "X" if cv < 0.34 else ("Y" if cv <= 0.67 else "Z")
    res.append((src, cnt, mean, cv, cls, series))
res.sort(key=lambda x: (-x[1]))
for src, cnt, mean, cv, cls, series in res:
    print(f"{src}\tкарточек {cnt}\tсреднее {mean:.1f}\tCV {cv:.2f}\t{cls}\t{series}")

print("\nXYZ по группам:", collections.Counter(r[4] for r in res))

print("\n--- покрытие выходных активными событиями ---")
today = datetime.date(2026, 11, 28)
weekends = []
d = today
while len(weekends) < 8:
    if d.weekday() == 5:
        weekends.append(d)
    d += datetime.timedelta(days=1)
print("окна:", [str(x) for x in weekends])
cov = collections.defaultdict(set)
for r in active:
    try:
        s = datetime.date.fromisoformat(r["date_start"]) if r["date_start"] else None
        e = datetime.date.fromisoformat(r["date_end"]) if r["date_end"] else s
    except ValueError:
        continue
    if s is None:
        continue
    for w in weekends:
        we = w + datetime.timedelta(days=1)
        if s <= we and e >= w:
            cov[r["source"]].add(w)
perm = collections.Counter(r["source"] for r in active if not r["date_start"])
out = []
for src, n in by_src.items():
    c = len(cov.get(src, set()))
    out.append((src, n, c, c / len(weekends) * 100, perm.get(src, 0)))
out.sort(key=lambda x: (-x[2], -x[1]))
for src, n, c, p, pm in out:
    print(f"{src}\tкарточек {n}\tвыходных {c}/8 ({p:.0f}%)\tбез дат {pm}")

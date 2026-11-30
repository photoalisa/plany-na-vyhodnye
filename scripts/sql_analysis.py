import argparse
import csv
import datetime
import json
import os
import sqlite3

QUERIES = [
    (
        "01-overview.sql",
        "Сколько в выпуске",
        """
SELECT
  COUNT(*)                                   AS карточек,
  COUNT(DISTINCT source)                     AS источников,
  COUNT(DISTINCT venue)                      AS площадок,
  SUM(CASE WHEN is_free = 'TRUE' THEN 1 ELSE 0 END) AS бесплатных
FROM events
WHERE status = 'active';
""",
    ),
    (
        "02-abc.sql",
        "ABC: вклад источников",
        """
WITH per_source AS (
  SELECT source, COUNT(*) AS cards
  FROM events
  WHERE status = 'active'
  GROUP BY source
),
ranked AS (
  SELECT
    source,
    cards,
    ROUND(100.0 * cards / (SELECT COUNT(*) FROM events WHERE status = 'active'), 1) AS share,
    ROUND(100.0 * SUM(cards) OVER (ORDER BY cards DESC
         ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
         / (SELECT COUNT(*) FROM events WHERE status = 'active'), 1) AS cumulative
  FROM per_source
)
SELECT
  source,
  cards,
  share,
  cumulative,
  CASE WHEN cumulative <= 80 THEN 'A'
       WHEN cumulative <= 95 THEN 'B'
       ELSE 'C' END AS grp
FROM ranked
ORDER BY cards DESC, source;
""",
    ),
    (
        "03-no-price.sql",
        "Карточки без цены",
        """
SELECT COUNT(*) AS всего,
       SUM(CASE WHEN TRIM(COALESCE(price_text, '')) = ''
                  OR LOWER(price_text) LIKE '%уточня%'
                THEN 1 ELSE 0 END) AS без_цены
FROM events
WHERE status = 'active';
""",
    ),
    (
        "04-no-age.sql",
        "Карточки без возраста",
        """
SELECT COUNT(*) AS всего,
       SUM(CASE WHEN TRIM(COALESCE(age, '')) = '' THEN 1 ELSE 0 END) AS без_возраста
FROM events
WHERE status = 'active';
""",
    ),
    (
        "05-weekend-coverage.sql",
        "Покрытие выходных по источникам",
        """
SELECT
  e.source,
  COUNT(DISTINCT w.day) AS выходных_из_8,
  COUNT(DISTINCT e.id)  AS карточек
FROM events e
JOIN weekends w
  ON e.date_start <= w.w_end
 AND COALESCE(NULLIF(e.date_end, ''), e.date_start) >= w.day
WHERE e.status = 'active'
  AND COALESCE(e.date_start, '') <> ''
GROUP BY e.source
ORDER BY выходных_из_8 DESC, карточек DESC;
""",
    ),
    (
        "06-no-dates.sql",
        "Постоянные экспозиции без дат",
        """
SELECT source, COUNT(*) AS без_дат
FROM events
WHERE status = 'active' AND COALESCE(date_start, '') = ''
GROUP BY source
ORDER BY без_дат DESC;
""",
    ),
    (
        "07-duplicates.sql",
        "Одна ссылка на несколько карточек",
        """
SELECT source_url, COUNT(*) AS карточек, GROUP_CONCAT(title, ' | ') AS названия
FROM events
WHERE status = 'active' AND COALESCE(source_url, '') <> ''
GROUP BY source_url
HAVING COUNT(*) > 1
ORDER BY карточек DESC;
""",
    ),
    (
        "08-districts.sql",
        "Распределение по районам и области",
        """
SELECT
  CASE WHEN COALESCE(district, '') = '' THEN 'не определён' ELSE district END AS район,
  COUNT(*) AS карточек
FROM events
WHERE status = 'active'
GROUP BY район
ORDER BY карточек DESC;
""",
    ),
    (
        "09-free-share.sql",
        "Бесплатное и платное",
        """
SELECT
  CASE WHEN is_free = 'TRUE' THEN 'бесплатно' ELSE 'платно' END AS тип,
  COUNT(*) AS карточек,
  ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM events WHERE status = 'active'), 1) AS доля
FROM events
WHERE status = 'active'
GROUP BY тип;
""",
    ),
    (
        "10-anomaly-free.sql",
        "«Бесплатно» при цене в тексте",
        """
SELECT id, source, title, price_text
FROM events
WHERE status = 'active'
  AND is_free = 'TRUE'
  AND (price_text LIKE '%₽%' OR price_text LIKE '%руб%')
ORDER BY source;
""",
    ),
]


def build_db(csv_path, db_path, weekends_count=8, start=datetime.date(2026, 11, 28)):
    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    cur = con.cursor()

    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        cur.execute(
            "CREATE TABLE events (%s)" % ", ".join('"%s" TEXT' % c for c in cols)
        )
        placeholders = ", ".join("?" for _ in cols)
        rows = [[r.get(c, "") or "" for c in cols] for r in reader]
        cur.executemany("INSERT INTO events VALUES (%s)" % placeholders, rows)

    weekends = []
    d = start
    while len(weekends) < weekends_count:
        if d.weekday() == 5:
            weekends.append((d.isoformat(), (d + datetime.timedelta(days=1)).isoformat()))
        d += datetime.timedelta(days=1)
    cur.execute("CREATE TABLE weekends (day TEXT, w_end TEXT)")
    cur.executemany("INSERT INTO weekends VALUES (?, ?)", weekends)

    con.commit()
    return con, len(rows), weekends


def main():
    ap = argparse.ArgumentParser()
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--csv", default=os.path.join(base, "out", "backup-events-20261128.csv"))
    ap.add_argument("--db", default=os.path.join(base, "out", "nsk_weekend.sqlite"))
    ap.add_argument("--sql-dir", default=os.path.join(base, "sql"))
    ap.add_argument("--out", default=os.path.join(base, "out", "sql-results.json"))
    args = ap.parse_args()

    os.makedirs(args.sql_dir, exist_ok=True)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    con, loaded, weekends = build_db(args.csv, args.db)
    cur = con.cursor()

    results = []
    for name, title, sql in QUERIES:
        with open(os.path.join(args.sql_dir, name), "w", encoding="utf-8") as f:
            f.write(sql.strip() + "\n")
        cur.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        results.append(
            {
                "file": name,
                "title": title,
                "sql": sql.strip(),
                "columns": cols,
                "rows": [[("" if v is None else str(v)) for v in r] for r in rows],
            }
        )
        print("%-26s %-38s строк: %d" % (name, title, len(rows)))

    payload = {
        "csv": os.path.relpath(args.csv, base),
        "loaded_rows": loaded,
        "weekends": [w[0] for w in weekends],
        "queries": results,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    con.close()
    print("выгрузка:", os.path.relpath(args.out, base))
    print("строк в таблице events:", loaded, "| выходных:", len(weekends))


if __name__ == "__main__":
    main()

import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "out", "sql-results.json")
DST = os.path.join(BASE, "Кейс", "dashboard.html")

with open(SRC, encoding="utf-8") as f:
    data = json.load(f)

q = {x["file"]: x for x in data["queries"]}

overview = q["01-overview.sql"]["rows"][0]
cards, sources, venues, free = int(overview[0]), int(overview[1]), int(overview[2]), int(overview[3])

no_price = q["03-no-price.sql"]["rows"][0]
no_age = q["04-no-age.sql"]["rows"][0]
price_share = round(100.0 * int(no_price[1]) / int(no_price[0]), 1)
age_share = round(100.0 * int(no_age[1]) / int(no_age[0]), 1)
free_share = round(100.0 * free / cards, 1)

abc = [(r[0], int(r[1]), float(r[2]), r[4]) for r in q["02-abc.sql"]["rows"]]
coverage = [(r[0], int(r[1]), int(r[2])) for r in q["05-weekend-coverage.sql"]["rows"]]
districts = [(r[0], int(r[1])) for r in q["08-districts.sql"]["rows"]]
nodates = [(r[0], int(r[1])) for r in q["06-no-dates.sql"]["rows"]]
weekends = data["weekends"]

max_abc = max(x[1] for x in abc)
max_dist = max(x[1] for x in districts)


def ru(iso):
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


def esc(s):
    return (
        str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


abc_rows = "\n".join(
    f"""      <div class="row">
        <div class="row__name">{esc(name)}</div>
        <div class="row__bar"><span class="bar bar--{grp.lower()}" style="width:{cards_ / max_abc * 100:.1f}%"></span></div>
        <div class="row__val">{cards_} <span class="muted">· {share:.0f} %</span></div>
      </div>"""
    for name, cards_, share, grp in abc[:12]
)

dist_rows = "\n".join(
    f"""      <div class="row">
        <div class="row__name">{esc(name)}</div>
        <div class="row__bar"><span class="bar bar--neutral" style="width:{n / max_dist * 100:.1f}%"></span></div>
        <div class="row__val">{n}</div>
      </div>"""
    for name, n in districts
)

cov_rows = "\n".join(
    f"""      <div class="row">
        <div class="row__name">{esc(name)}</div>
        <div class="row__bar"><span class="bar bar--{'x' if cov == 8 else ('y' if cov >= 4 else 'z')}" style="width:{cov / 8 * 100:.1f}%"></span></div>
        <div class="row__val">{cov} / 8 <span class="muted">· {cards_} карт.</span></div>
      </div>"""
    for name, cov, cards_ in coverage[:12]
)

nodates_txt = ", ".join(f"{esc(n)} {c}" for n, c in nodates)

html = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Качество выпуска · Планы на выходные</title>
<style>
  :root {{
    --bg:#FBFAF7; --surface:#F1EEE7; --text:#14110F; --muted:#6B625A;
    --line:#E3DDD1; --accent:#1F5E4B; --red:#A8452F; --yellow:#B0801F; --green:#2E7D5B;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text);
    font:16px/1.5 "Golos Text","Inter",-apple-system,system-ui,sans-serif; }}
  .wrap {{ max-width:1180px; margin:0 auto; padding:56px 32px 80px; }}
  header {{ display:flex; flex-wrap:wrap; gap:16px; align-items:baseline; justify-content:space-between; }}
  h1 {{ font-size:40px; line-height:1.1; margin:0 0 8px; letter-spacing:-0.02em; }}
  .sub {{ color:var(--muted); max-width:720px; margin:0; }}
  .tag {{ display:inline-block; padding:6px 14px; border-radius:999px; background:var(--accent);
    color:#fff; font-size:12px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; }}
  section {{ margin-top:40px; }}
  h2 {{ font-size:22px; margin:0 0 6px; }}
  .hint {{ color:var(--muted); font-size:14px; margin:0 0 16px; }}
  .kpi {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:14px; }}
  .card {{ background:var(--surface); border-radius:14px; padding:18px 20px; }}
  .card__v {{ font-size:34px; font-weight:800; letter-spacing:-0.02em; }}
  .card__l {{ color:var(--muted); font-size:13px; margin-top:2px; }}
  .card--warn .card__v {{ color:var(--red); }}
  .card--ok .card__v {{ color:var(--green); }}
  .row {{ display:grid; grid-template-columns:220px 1fr 110px; gap:12px; align-items:center;
    padding:6px 0; border-bottom:1px solid var(--line); }}
  .row__name {{ font-size:14px; }}
  .row__bar {{ background:#fff; border-radius:6px; height:14px; overflow:hidden; box-shadow:inset 0 0 0 1px var(--line); }}
  .bar {{ display:block; height:100%; }}
  .bar--a {{ background:var(--accent); }}
  .bar--b {{ background:#6E9A88; }}
  .bar--c {{ background:#C9C0B0; }}
  .bar--neutral {{ background:#A9A094; }}
  .bar--x {{ background:var(--green); }}
  .bar--y {{ background:var(--yellow); }}
  .bar--z {{ background:var(--red); }}
  .row__val {{ font-size:14px; text-align:right; font-variant-numeric:tabular-nums; }}
  .muted {{ color:var(--muted); }}
  .gauges {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:18px; }}
  .gauge {{ background:var(--surface); border-radius:14px; padding:18px 20px; }}
  .gauge__head {{ display:flex; justify-content:space-between; font-size:14px; margin-bottom:10px; }}
  .gauge__track {{ position:relative; height:16px; background:#fff; border-radius:8px;
    box-shadow:inset 0 0 0 1px var(--line); overflow:hidden; }}
  .gauge__fill {{ display:block; height:100%; }}
  .gauge__mark {{ position:absolute; top:-4px; width:2px; height:24px; background:var(--text); }}
  .gauge__foot {{ font-size:13px; color:var(--muted); margin-top:8px; }}
  .notes {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:18px; }}
  .note {{ border-left:4px solid var(--line); padding-left:14px; }}
  .note h3 {{ font-size:15px; margin:0 0 4px; }}
  .note p {{ margin:0; color:var(--muted); font-size:14px; }}
  footer {{ margin-top:48px; padding-top:18px; border-top:1px solid var(--line);
    color:var(--muted); font-size:13px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <span class="tag">BI · выпуск</span>
      <h1>Качество выпуска</h1>
      <p class="sub">Срез на 28.11.2026. Числа считаются запросами из <code>sql/</code> по выгрузке
      таблицы: <code>python scripts/sql_analysis.py</code>, затем <code>python scripts/build_dashboard.py</code>.</p>
    </div>
    <div class="muted" style="font-size:14px">{cards} карточек · {sources} источников · {venues} площадок</div>
  </header>

  <section>
    <div class="kpi">
      <div class="card"><div class="card__v">{cards}</div><div class="card__l">карточек в выпуске</div></div>
      <div class="card card--ok"><div class="card__v">{free}</div><div class="card__l">бесплатных, {free_share:.0f} %</div></div>
      <div class="card card--warn"><div class="card__v">{price_share:.0f} %</div><div class="card__l">без цены, порог 15 %</div></div>
      <div class="card card--warn"><div class="card__v">{age_share:.0f} %</div><div class="card__l">без возраста, порог 40 %</div></div>
      <div class="card"><div class="card__v">{sources}</div><div class="card__l">источников</div></div>
    </div>
  </section>

  <section>
    <h2>Ограничители качества</h2>
    <p class="hint">Чёрная черта — порог из kpi.docx. Пока полоса правее порога, цель по трафику не засчитывается.</p>
    <div class="gauges">
      <div class="gauge">
        <div class="gauge__head"><span>Карточки без цены</span><span><b>{price_share:.0f} %</b> из {cards}</span></div>
        <div class="gauge__track">
          <span class="gauge__fill" style="width:{price_share}%;background:var(--red)"></span>
          <span class="gauge__mark" style="left:15%"></span>
        </div>
        <div class="gauge__foot">Порог 15 %. Без цены {no_price[1]} карточек, «уточняйте» считается отсутствием.</div>
      </div>
      <div class="gauge">
        <div class="gauge__head"><span>Карточки без возраста</span><span><b>{age_share:.0f} %</b> из {cards}</span></div>
        <div class="gauge__track">
          <span class="gauge__fill" style="width:{age_share}%;background:var(--yellow)"></span>
          <span class="gauge__mark" style="left:40%"></span>
        </div>
        <div class="gauge__foot">Порог 40 %. Метка берётся только из анонса площадки, поэтому часть карточек её не имеет.</div>
      </div>
    </div>
  </section>

  <section>
    <h2>ABC: откуда берутся карточки</h2>
    <p class="hint">Тёмный цвет — группа A, средний — B, светлый — C. Доля от {cards} карточек.</p>
{abc_rows}
  </section>

  <section>
    <h2>Покрытие выходных</h2>
    <p class="hint">На сколько из восьми выходных с {ru(weekends[0])} по {ru(weekends[-1])} у источника есть событие.
      Зелёный — X, жёлтый — Y, красный — Z.</p>
{cov_rows}
  </section>

  <section>
    <h2>Районы</h2>
    <p class="hint">Четверть карточек без района: у части источников он не публикуется.</p>
{dist_rows}
  </section>

  <section>
    <h2>Что важно знать при чтении</h2>
    <div class="notes">
      <div class="note">
        <h3>Считаем карточки, не людей</h3>
        <p>Счётчик работает без cookie: удержание и уникальные посетители не измеряются. Панель показывает
          качество данных, а не поведение аудитории.</p>
      </div>
      <div class="note">
        <h3>Постоянные экспозиции вне календаря</h3>
        <p>Без дат: {nodates_txt}. В покрытие выходных они не попадают, хотя в выпуске есть.</p>
      </div>
      <div class="note">
        <h3>Один срез, не динамика</h3>
        <p>Данные за 28.11.2026. Чтобы видеть тренд, нужны сохранённые срезы по выпускам: сейчас их нет.</p>
      </div>
    </div>
  </section>

  <footer>
    Источник: {esc(data['csv'])} · {data['loaded_rows']} строк в таблице events ·
    панель собирается скриптом, руками не правится.
  </footer>
</div>
</body>
</html>
"""

with open(DST, "w", encoding="utf-8") as f:
    f.write(html)

print("dashboard:", os.path.relpath(DST, BASE), len(html), "символов")

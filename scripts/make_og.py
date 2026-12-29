"""Превью ссылки (og:image) под текущее окно выпуска.

    python scripts/make_og.py
    python scripts/make_og.py --date 2027-01-11 --out out/og-regular.png

Рисует 1200×630 в стиле сайта: знак-пилон, Golos Text, тёплый фон #FBFAF7.
Для обычных выходных справа «сб–вс» и «афиша на два дня». В новогоднее окно
(31 декабря — 10 января) — даты каникул и подпись «11 дней праздников»; даты
и слово «каникулы» не повторяются в других блоках.
Файл кладётся в static/og.png, откуда сборка копирует его в корень сайта.

Нужен Playwright (`pip install playwright`, `playwright install chromium`).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.dates import issue_window

FONTS = (ROOT / "static" / "assets" / "fonts").resolve()
MARK = (ROOT / "static" / "mark.svg").resolve()
DEFAULT_OUT = ROOT / "static" / "og.png"

MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def weekend_of(today: date) -> tuple[date, date]:
    sat = today + timedelta(days=(5 - today.weekday()) % 7)
    return sat, sat + timedelta(days=1)


def label(sat: date, sun: date) -> tuple[str, str]:
    """«14—15» и «ноября» (или два месяца, если выходные переходят)."""
    if sat.month == sun.month:
        return f"{sat.day}–{sun.day}", MONTHS[sun.month - 1]
    return (f"{sat.day} {MONTHS[sat.month - 1]} – {sun.day}",
            MONTHS[sun.month - 1])


def html(today: date | None = None) -> str:
    window = issue_window(today or date.today())
    holiday = window.is_holidays
    mark_svg = MARK.read_text(encoding="utf-8")

    heading = ("Куда пойти<br>на новогодних<br>каникулах" if holiday
               else "Куда пойти<br>на выходных")
    days = (f"{window.start.day:02d}.{window.start.month:02d}<br>— "
            f"{window.end.day:02d}.{window.end.month:02d}"
            if holiday else "сб–вс")
    subtitle = "11 дней праздников" if holiday else "афиша на два дня"
    note = "Бесплатные и платные,<br>для детей и взрослых"
    footer = "photoalisa.github.io/plany-na-vyhodnye"
    head_class = "head head--holiday" if holiday else "head"
    days_class = "days days--holiday" if holiday else "days"
    month_class = "month month--holiday" if holiday else "month"

    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<style>
@font-face{{font-family:"Golos Text";font-style:normal;font-weight:400 900;font-display:block;
  src:url("file:///{FONTS.as_posix()}/golos-text-cyrillic.woff2") format("woff2")}}
@font-face{{font-family:"Golos Text";font-style:normal;font-weight:400 900;font-display:block;
  src:url("file:///{FONTS.as_posix()}/golos-text-latin.woff2") format("woff2")}}
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0;width:1200px;height:630px;background:#FBFAF7;
  font-family:"Golos Text",sans-serif;color:#14110F}}
.canvas{{position:relative;width:1200px;height:630px;padding:64px 72px;
  display:grid;grid-template-columns:1fr 392px;column-gap:56px;background:#FBFAF7}}
.left{{display:flex;flex-direction:column;justify-content:space-between;min-width:0}}
.brand{{display:flex;align-items:center;gap:19px}}
.brand svg{{width:52px;height:52px;border-radius:12px;display:block}}
.brand__name{{font-size:28px;font-weight:600;line-height:1;letter-spacing:-.005em}}
.brand__city{{font-size:19px;font-weight:600;letter-spacing:.16em;text-transform:uppercase;
  color:#6B625A;line-height:1;margin-top:5px}}
.head h1{{margin:0;font-size:76px;line-height:1.04;letter-spacing:-.02em;font-weight:700}}
.head--holiday h1{{font-size:68px;line-height:1.03}}
.head p{{margin:22px 0 0;font-size:25px;line-height:1.35;color:#6B625A}}
.foot{{display:flex;align-items:center;gap:14px;font-size:19px;color:#6B625A}}
.foot b{{color:#14110F;font-weight:600}}
.right{{border-left:1px solid #E3DDD1;padding-left:44px;display:flex;
  flex-direction:column;justify-content:center;gap:6px}}
.days{{font-size:92px;line-height:1;font-weight:700;letter-spacing:-.03em;color:#1F5E4B;
  font-variant-numeric:tabular-nums;white-space:nowrap}}
.days--holiday{{font-size:76px;line-height:1.04;letter-spacing:-.025em}}
.month{{font-size:32px;line-height:1.1;color:#1F5E4B;font-weight:600;margin-top:4px}}
.month--holiday{{font-size:28px;line-height:1.16;max-width:340px}}
.note{{margin-top:18px;font-size:17px;color:#6B625A;line-height:1.4;max-width:22ch}}
</style></head>
<body><div class="canvas">
  <div class="left">
    <div class="brand">{mark_svg}
      <div>
        <div class="brand__name">Планы на выходные</div>
        <div class="brand__city">Новосибирск и область</div>
      </div>
    </div>
    <div class="{head_class}">
      <h1>{heading}</h1>
      <p>Выставки, лекции, концерты и прогулки.<br>Каталог событий с источниками.</p>
    </div>
    <div class="foot">{footer}</div>
  </div>
  <div class="right">
    <div class="{days_class}">{days}</div>
    <div class="{month_class}">{subtitle}</div>
    <div class="note">{note}</div>
  </div>
</div></body></html>
"""


async def render(markup: str, out: Path) -> None:
    from playwright.async_api import async_playwright

    page_path = ROOT / ".cache" / "og-preview.html"
    page_path.parent.mkdir(exist_ok=True)
    page_path.write_text(markup, encoding="utf-8")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(viewport={"width": 1200, "height": 630},
                                      device_scale_factor=1)
        await page.goto(page_path.as_uri())
        await page.evaluate("document.fonts.ready")
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(out))
        await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Превью ссылки под окно выпуска")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="куда сохранить PNG")
    parser.add_argument("--date", help="дата выпуска YYYY-MM-DD (по умолчанию сегодня)")
    args = parser.parse_args()

    day = date.fromisoformat(args.date) if args.date else None
    out = Path(args.out)
    asyncio.run(render(html(day), out))
    print(f"[+] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

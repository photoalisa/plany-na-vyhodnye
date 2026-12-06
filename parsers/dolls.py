"""Музей «Кукольная коллекция» (ул. Дуси Ковальчук, 250).

Страница /vystavka — единственная, где стоят даты: сезонная пара экспозиций
(«В городе N зима» и «Новогодние миниатюры»). Даты в тексте: «с 10.11.26 по
28.02.27», поэтому разбираем их регуляркой и переводим в ISO.
"""

from __future__ import annotations

import re

import bs4

from common import http, quality, text

BASE = "https://xn----itbfjgahby7bf.xn--p1ai"
PAGE = f"{BASE}/vystavka"

_RE_RANGE = re.compile(
    r"с\s*(\d{2})\.(\d{2})\.(\d{2})\s*по\s*(\d{2})\.(\d{2})\.(\d{2})", re.IGNORECASE
)


def _iso(day: str, month: str, year: str) -> str:
    year = year if len(year) == 4 else "20" + year
    return f"{year}-{month}-{day}"


def fetch() -> list[dict]:
    html = http.get_text(PAGE, ttl=3600)
    if not html:
        print("  [!] страница выставки недоступна")
        return []

    soup = bs4.BeautifulSoup(html, "html.parser")
    plain = text.clean(soup.get_text(" ", strip=True))

    m = _RE_RANGE.search(plain)
    if not m:
        print("  [!] даты выставки не найдены")
        return []
    date_raw = f"{_iso(*m.group(1, 2, 3))} – {_iso(*m.group(4, 5, 6))}"

    winter = re.search(r"«В городе N[^»]*»", plain)
    mini = re.search(r"«Новогодние миниатюры»", plain)
    titles = [
        winter.group(0).strip() if winter else "«В городе N Зима»",
        mini.group(0).strip() if mini else "«Новогодние миниатюры»",
    ]

    details = (
        "Режим работы: вт–пт с 11:00 до 17:00, сб–вс с 11:00 до 18:00, "
        "понедельник — выходной. Билет 350 ₽, группа от 10 человек — 300 ₽ "
        "с человека. С 29 декабря по 3 января музей отдыхает, с 4 по 11 января "
        "работает без выходных."
    )

    events: list[dict] = []
    for i, title in enumerate(titles):
        extra = (
            "Ежегодная экспозиция: новогодние истории из детства, ватные игрушки, "
            "теддики, будуарные куклы, ёлочные украшения и праздничный декор."
            if i == 0
            else "Коллекция «Новогодние миниатюры»: архитектурные домики ручной работы, "
                 "заснеженный город и зимний каток в витрине."
        )
        events.append({
            "source": "Кукольная коллекция",
            "title": title,
            "date_raw": date_raw,
            "time_text": "11:00–18:00",
            "source_url": PAGE,
            "text_raw": f"{extra} {details}",
            "venue": "Музей «Кукольная коллекция»",
            "address": "ул. Дуси Ковальчук, 250",
            "district": "Заельцовский",
            "kind_hint": "long_term",
            "tags": "выставки, куклы, новый год, дети",
            "price_source": "350 ₽",
            "is_free": False,
        })
    return quality.check("Кукольная коллекция", events)

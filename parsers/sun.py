"""Музей Солнца (museumofsun.ru) — афиша одной страницей.

Карточка = div.block_afisha: дата и рубрика в span.block_afisha-text, заголовок
в h4, описание и цена в p.paragraph-text. Часть карточек без даты (квесты,
экскурсии) — это постоянные предложения, они идут как permanent.
"""

from __future__ import annotations

import re
from datetime import date

import bs4

from common import http, quality, text

BASE = "https://museumofsun.ru"
AFISHA = f"{BASE}/afisha/"

_RE_DMY = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
_RE_FROM = re.compile(r"^с\s+(\d{1,2})\s+([а-я]+)\s+(\d{4})", re.IGNORECASE)
_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_RE_RANGE = re.compile(r"от\s+(\d+)\s+до\s+(\d+)", re.IGNORECASE)
_RE_ONE = re.compile(r"(\d+)\s*(?:руб|₽)", re.IGNORECASE)
_RE_MONTH = re.compile(
    r"январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр",
    re.IGNORECASE,
)


def _price(value: str) -> tuple[str, bool]:
    """Строка «Стоимость: …» -> (цена для таблицы, бесплатно ли)."""
    low = value.lower()
    if "бесплат" in low:
        return "Бесплатно", True
    m = _RE_RANGE.search(value)
    if m:
        return f"{m.group(1)}–{m.group(2)} ₽", False
    m = _RE_ONE.search(value)
    if m:
        return f"{m.group(1)} ₽", False
    return "", False


def _date(value: str) -> tuple[str, str]:
    """Дата из карточки -> (date_raw, kind_hint)."""
    value = value.strip()
    m = _RE_DMY.match(value)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}", "one_time"
    m = _RE_FROM.match(value)
    if m and m.group(2).lower() in _MONTHS:
        d, mo, y = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}", "long_term"
    return "постоянно", "permanent"


_LABEL_MONTHS = (
    ("январ", 1), ("феврал", 2), ("март", 3), ("апрел", 4), ("май", 5), ("мая", 5),
    ("июн", 6), ("июл", 7), ("август", 8), ("сентябр", 9), ("октябр", 10),
    ("ноябр", 11), ("декабр", 12),
)


def _label_month(value: str) -> int | None:
    low = value.lower()
    for key, num in _LABEL_MONTHS:
        if key in low:
            return num
    return None


def fetch() -> list[dict]:
    html = http.get_text(AFISHA, ttl=3600)
    if not html:
        print("  [!] афиша музея Солнца недоступна")
        return []

    soup = bs4.BeautifulSoup(html, "html.parser")
    cards = soup.select("div.block_afisha")
    print(f"  карточек: {len(cards)}")

    events: list[dict] = []
    seen: set[str] = set()
    for card in cards:
        link = card.select_one("h4.block_afisha-title")
        if not link:
            continue
        title = text.clean(link.get_text(" ", strip=True))
        if not title or title in seen:
            continue

        href = ""
        parent = link.find_parent("a")
        if parent:
            href = (parent.get("href") or "").strip()
        source_url = href if href.startswith("http") else (BASE + href if href else AFISHA)

        marks = [text.clean(s.get_text(" ", strip=True)) for s in card.select("span.block_afisha-text")]
        date_raw, kind = _date(marks[0]) if marks else ("постоянно", "permanent")
        category = marks[1] if len(marks) > 1 else ""

        # Метка вида «МАРТ КВЕСТ» — прошлый сезон: даты нет, а месяц в подписи
        # не текущий. Такую карточку в выпуск не берём; если месяц совпадает
        # с текущим, оставляем как постоянное предложение.
        labels = [n for n in (_label_month(m) for m in marks) if n]
        if kind == "permanent" and labels and all(n != date.today().month for n in labels):
            continue

        paragraphs = [text.clean(p.get_text(" ", strip=True)) for p in card.select("p.paragraph-text")]
        price_line = next((p for p in paragraphs if p.lower().startswith("стоимость")), "")
        desc = next((p for p in paragraphs if not p.lower().startswith("стоимость")), "")
        price_text, is_free = _price(price_line)

        image_url = ""
        img = card.select_one("div.card_too_img")
        if img:
            m = re.search(r"url\(([^)]+)\)", img.get("style") or "")
            if m:
                src = m.group(1).strip("'\"")
                image_url = src if src.startswith("http") else BASE + src

        seen.add(title)
        events.append({
            "source": "Музей Солнца",
            "title": title,
            "date_raw": date_raw,
            "time_text": "",
            "source_url": source_url,
            "image_url": image_url,
            "text_raw": desc or f"{title} — Музей Солнца в Новосибирске.",
            "venue": "Музей Солнца",
            "address": "ул. Дуси Ковальчук, 179/3",
            "district": "Заельцовский",
            "kind_hint": kind,
            "tags": "музей, экскурсии, " + (category.lower() if category else "события"),
            "price_source": price_text,
            "is_free": is_free,
        })
    return quality.check("Музей Солнца", events)

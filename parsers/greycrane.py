"""Дом Серого Журавля (greycranehouse.ru) — показы механического спектакля.

Сайт на Tilda отдаёт расписание таблицей `.vb-ufelh-offer__schedule`: в каждой
строке дата, время и ссылка на билетную страницу Qtickets. На главной лежат
цена, возраст и описание программы, на странице показа — og:image и описание.
Берём только даты ближайших выходных; время показов перечисляем через запятую
(«11:00, 15:00, 18:00»), чтобы не плодить по три карточки на один день.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

import bs4

from common import dates, http, quality, selectors, text

BASE = "https://greycranehouse.ru/"
VENUE = "Дом Серого Журавля"
ADDRESS = "ул. Иркутская, 32"
DISTRICT = "Железнодорожный"

_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11,
    "декабря": 12,
}
_RE_DATE = re.compile(r"^\s*(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?", re.IGNORECASE)
_RE_TIME = re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b")
_RE_AGE = re.compile(r"(?<!\d)(\d{1,2})\s*\+")
_SHOW_SELECTORS = [
    "a.vb-ufelh-offer__schedule-link",
    ".vb-ufelh-offer__schedule a[href]",
]


def _clean(value: str) -> str:
    return text.clean(re.sub(r"\s+", " ", value or ""))


def _parse_date(value: str, today: date) -> date | None:
    """Дата из строки расписания; год берём из строки или из ближайшего будущего."""
    match = _RE_DATE.match(_clean(value))
    if not match:
        return None
    day = int(match.group(1))
    month_key = match.group(2).lower().replace("ё", "е")
    month = _MONTHS.get(month_key)
    if not month:
        return None
    if match.group(3):
        year = int(match.group(3))
    else:
        # «12 января» в декабрьском расписании — это уже следующий год.
        year = today.year + (1 if month < today.month else 0)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _times(value: str) -> str:
    found = []
    for match in _RE_TIME.finditer(value or ""):
        hour, minute = match.group(0).split(":", 1)
        found.append(f"{int(hour):02d}:{minute}")
    return ", ".join(found)


def _title(date_text: str, link_text: str) -> str:
    low = f"{date_text} {link_text}".lower()
    if "старый новый год" in low:
        return "Старый Новый год в Доме Серого Журавля"
    if "новогодняя мистерия" in low:
        return "Новогодняя мистерия «Легенда о Каменном острове»"
    return "Механический спектакль «Легенда о Каменном острове»"


def _parse_schedule(html_doc: str, today: date) -> tuple[list[dict], bs4.BeautifulSoup]:
    soup = bs4.BeautifulSoup(html_doc, "html.parser")
    links, _ = selectors.pick_all(soup, _SHOW_SELECTORS, label="расписание показов")
    window = dates.issue_window(today)
    target = set(window.days)
    events: list[dict] = []
    seen: set[str] = set()

    for link in links:
        href = (link.get("href") or "").strip()
        if not href:
            continue
        source_url = urljoin(BASE, href)
        date_el = link.select_one(".vb-ufelh-offer__schedule-date")
        time_el = link.select_one(".vb-ufelh-offer__schedule-time")
        date_text = _clean(date_el.get_text(" ", strip=True) if date_el else "")
        show_date = _parse_date(date_text, today)
        if show_date is None or show_date not in target:
            continue
        if source_url in seen:
            continue
        seen.add(source_url)

        time_text = _times(time_el.get_text(" ", strip=True) if time_el else link.get_text(" ", strip=True))
        title = _title(date_text, link.get_text(" ", strip=True))
        new_year = "новогодняя мистерия" in f"{date_text} {link.get_text(' ', strip=True)}".lower()
        events.append({
            "source": "Дом Серого Журавля",
            "title": title,
            "date_raw": show_date.strftime("%d.%m.%Y"),
            "time_text": time_text,
            "kind_hint": "one_time",
            "source_url": source_url,
            "venue": VENUE,
            "address": ADDRESS,
            "district": DISTRICT,
            "category": "спектакль",
            "tags": "спектакли, театр, новый год" if new_year else "спектакли, театр",
        })
    return events, soup


def _main_meta(soup: bs4.BeautifulSoup) -> tuple[str, str, str]:
    """Цена, возраст и описание программы с главной страницы."""
    price_node = soup.select_one(".vb-ufelh-offer__price")
    price_source = _clean(price_node.get_text(" ", strip=True)) if price_node else ""
    if not price_source:
        for node in soup.find_all(string=lambda s: s and "Цена билета" in s):
            parent = node.parent
            if parent is not None:
                price_source = _clean(parent.get_text(" ", strip=True))
                break

    age_text = ""
    for selector in (".vb-ufelh-offer__eyebrow", ".vb-off-offer__eyebrow"):
        node = soup.select_one(selector)
        if node:
            match = _RE_AGE.search(node.get_text(" ", strip=True))
            if match:
                age_text = re.sub(r"\s+", "", match.group(0))
                break
    if not age_text:
        match = _RE_AGE.search(soup.get_text(" ", strip=True))
        if match:
            age_text = re.sub(r"\s+", "", match.group(0))

    newyear = soup.select_one(".vb-ufelh-offer__newyear")
    main_desc = _clean(newyear.get_text(" ", strip=True)) if newyear else ""
    return price_source, age_text, main_desc


def _show_meta(html_doc: str) -> tuple[str, str]:
    """Описание и афиша со страницы показа Qtickets."""
    soup = bs4.BeautifulSoup(html_doc or "", "html.parser")
    desc_node = soup.select_one("meta[name='description']") or soup.select_one("meta[property='og:description']")
    image_node = soup.select_one("meta[property='og:image']")
    desc = _clean(desc_node.get("content") or "") if desc_node else ""
    image = (image_node.get("content") or "").strip() if image_node else ""
    return desc, image


def _collect(today: date) -> list[dict]:
    html = http.get_text(BASE, ttl=1800)
    if not html:
        print("  [!] сайт Дома Серого Журавля недоступен")
        return []

    events, soup = _parse_schedule(html, today)
    print(f"  показов на выходные: {len(events)}")
    if not events:
        return quality.check("Дом Серого Журавля", [])

    price_source, age_text, main_desc = _main_meta(soup)
    for event in events:
        show_html = http.get_text(event["source_url"], ttl=6 * 3600)
        desc, image = _show_meta(show_html) if show_html else ("", "")
        event["text_raw"] = desc or main_desc or f"{event['title']} — {VENUE}."
        event["image_url"] = image if image.startswith("http") else ""
        event["price_source"] = price_source
        if age_text:
            event["age_text"] = age_text

    return quality.check("Дом Серого Журавля", events)


def fetch() -> list[dict]:
    return _collect(date.today())

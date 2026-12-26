"""МФК «Сан Сити» — события из ленты /events/.

Лента Битрикса показывает дату публикации, а не дату события: у карточки
«Тыквенный спас» стоит 21.10.2025, а сам праздник — 1 ноября. Поэтому
открываем только свежие карточки, а дату, время и описание берём со
страницы события. Карточки-афиши без текста («Афиша интересных событий» —
картинка месяца) пропускаем: расписание в картинке машинно не читается,
такие события заводятся вручную.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from urllib.parse import urljoin

import bs4

from common import dates, http, quality, text

BASE = "https://mfk-suncity.ru"
INDEX_URL = f"{BASE}/events/"
MAX_PAGES = 12
# Событие публикуют заранее, но старые карточки ленты открывать незачем:
# в архиве сайта лежат сотни новостей начиная с 2012 года.
PUBLICATION_WINDOW_DAYS = 120

VENUE = "МФК «Сан Сити»"
ADDRESS = "пл. Карла Маркса, 7"
DISTRICT = "Ленинский"

_RANGE_RE = re.compile(
    rf"(?<!\d)(?:с\s+)?(\d{{1,2}})\s*(?:[-–—]|до|по|и)\s*(\d{{1,2}})\s+"
    rf"({dates.MONTH_PATTERN})(?:\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_TIME_RANGE_RE = re.compile(
    r"(?<!\d)(?:с\s+)?(\d{1,2})[:.](\d{2})\s*(?:до|[-–—])\s*(\d{1,2})[:.](\d{2})(?!\d)",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"(?<!\d)(\d{1,2})[:.](\d{2})(?!\d)")


def _published(raw: str) -> date | None:
    """Дата публикации карточки в формате дд.мм.гггг."""
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*", raw or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _cards_from_html(html: str, page_url: str) -> list[dict]:
    soup = bs4.BeautifulSoup(html, "html.parser")
    cards: list[dict] = []
    seen: set[str] = set()
    for el in soup.select(".elist .event, .evlist .event"):
        a = el.select_one("h2 a")
        if not a or not (a.get("href") or "").strip():
            continue
        href = (a.get("href") or "").strip()
        url = urljoin(page_url, href)
        if url in seen:
            continue
        seen.add(url)
        date_el = el.select_one(".date")
        img = el.select_one("img")
        img_src = (img.get("src") or "").strip() if img else ""
        cards.append({
            "url": url,
            "title": text.clean(a.get_text(" ", strip=True)),
            "published": _published(date_el.get_text(" ", strip=True) if date_el else ""),
            "image": urljoin(page_url, img_src) if img_src else "",
        })
    return cards


def _cards(today: date) -> list[dict]:
    """Свежие карточки ленты; на первой же старой странице останавливаемся."""
    cutoff = today - timedelta(days=PUBLICATION_WINDOW_DAYS)
    fresh: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        page_url = INDEX_URL if page == 1 else f"{INDEX_URL}?PAGEN_2={page}"
        html = http.get_text(page_url, ttl=1800)
        if not html:
            break
        cards = _cards_from_html(html, page_url)
        if not cards:
            break
        stop = False
        for card in cards:
            if card["published"] and card["published"] < cutoff:
                stop = True
                break
            if card["published"]:
                fresh.append(card)
        if stop or len(cards) < 20:
            break
    return fresh


def _detail_fields(html: str) -> dict | None:
    soup = bs4.BeautifulSoup(html, "html.parser")
    article = soup.select_one(".article")
    if not article:
        return None
    title_el = article.select_one(".text h2") or article.select_one("h2")
    title = text.clean(title_el.get_text(" ", strip=True)) if title_el else ""
    preview = article.select_one(".preview img")
    img_src = (preview.get("src") or "").strip() if preview else ""
    text_el = article.select_one(".text")
    body = ""
    if text_el:
        for tag in text_el.select("h2, a.back, script, style"):
            tag.decompose()
        body = text.clean(text_el.get_text(" ", strip=True))
    return {
        "title": title,
        "image": urljoin(BASE + "/", img_src) if img_src else "",
        "body": body,
    }


def _date_raw(body: str, title: str = "") -> str:
    """Период события из текста страницы, а не дата публикации карточки."""
    blob = f"{title} {body}".strip()
    for m in _RANGE_RE.finditer(blob):
        day_from, day_to, month, year = m.groups()
        raw = f"{int(day_from)}–{int(day_to)} {month}"
        if year:
            raw += f" {year}"
        if dates.parse_period(raw).start:
            return raw
    raw = dates.find_period_text(blob)
    if raw and dates.parse_period(raw).start:
        return raw
    return ""


def _time_from_text(body: str) -> str:
    m = _TIME_RANGE_RE.search(body)
    if m:
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if 0 <= h1 <= 23 and 0 <= h2 <= 23 and h2 * 60 + m2 > h1 * 60 + m1:
            return f"{h1:02d}:{m1:02d}–{h2:02d}:{m2:02d}"
    for m in _TIME_RE.finditer(body):
        h, mi = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h:02d}:{mi:02d}"
    return ""


def _event(card: dict, today: date) -> dict | None:
    html = http.get_text(card["url"], ttl=24 * 3600)
    if not html:
        return None
    detail = _detail_fields(html)
    if not detail:
        return None
    title = detail["title"] or card["title"]
    if not title or text.is_digest(title):
        return None
    body = detail["body"]
    if not body:
        return None

    date_raw = _date_raw(body, title)
    if not date_raw:
        return None
    period = dates.parse_period(date_raw, today=today)
    if not period.start or not period.is_relevant(today):
        return None

    time_text = _time_from_text(body) or period.time_text
    return {
        "source": "Сан Сити",
        "title": title,
        "date_raw": date_raw,
        "time_text": time_text,
        "source_url": card["url"],
        "image_url": detail["image"] or card["image"],
        "text_raw": body,
        "venue": VENUE,
        "address": ADDRESS,
        "district": DISTRICT,
        "category": "событие",
        "tags": "торговый центр",
        "price_source": body[:600],
    }


def fetch(today: date | None = None) -> list[dict]:
    today = today or date.today()
    cards = _cards(today)
    print(f"  свежих карточек в ленте событий: {len(cards)}")
    if not cards:
        return []
    events = []
    for card in cards:
        item = _event(card, today)
        if item:
            events.append(item)
    if not events:
        print("  событий на ближайшие выходные нет (текущая афиша может быть картинкой)")
        return []
    return quality.check("Сан Сити", events)

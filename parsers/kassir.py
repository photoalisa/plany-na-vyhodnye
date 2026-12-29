"""KASSIR.RU — билетная афиша: стендап-клубы, бары, кабаре-кафе.

Взяты площадки, которых нет у нас: стендап и вечерние бары. Страница зала
отдаёт карточки без JavaScript: ссылка на событие, название, `time[datetime]`
с точной датой и временем и цена строкой «от 990 ₽». Ссылка ведёт на страницу
события, откуда берём описание и афишу.

Особенность листинга: первая карточка — «Афиша <название зала>», это не событие,
её пропускаем. Часть карточек идёт без времени (событие на весь день) — тогда
время берём из `datetime`, если оно есть, иначе оставляем пустым.
"""

from __future__ import annotations

import json
import re

import bs4

from common import http, text

BASE = "https://nsk.kassir.ru"

# Зал: адрес листинга, название для карточки, категория по умолчанию.
VENUES: list[tuple[str, str, str]] = [
    ("/kluby/bar-standup-room", "Бар Standup Room", "событие"),
    ("/koncertnye-zaly/kabare-kafe-brodyachaya-sobaka", "Кабаре-кафе «Бродячая собака»", "концерт"),
    ("/drugoe/bar-nyura", "Бар «Нюра»", "событие"),
    ("/kluby/bar-isterika", "Бар «Истерика»", "событие"),
]

# Категория по разделу адреса события.
_BY_PATH = (
    ("/koncert/", "концерт"),
    ("/shou/", "концерт"),
    ("/standup/", "концерт"),
    ("/teatr/", "спектакль"),
    ("/detyam/", "событие"),
    ("/prazdniki/", "событие"),
)

_RE_PRICE = re.compile(r"(\d[\d\s]{2,6})\s*₽")

# Адреса на Kassir.ru встречаются в двух порядках (ул. Ленина, 10а и
# Красный проспект, 167) и часто с запятой перед номером дома. Прежний
# шаблон требовал номер в той же части строки без запятой, поэтому адреса
# баров не разбирались.
_ADDRESS_RE = re.compile(
    r"(?:(?:ул\.?|улица|пр-кт|пр-т|проспект|площадь|пл\.|наб\.|переулок|пер\.)"
    r"\s*[^,;]{2,40}"
    r"|[А-ЯЁA-Z][^,;\d]{2,40}\s+(?:ул\.?|улица|пр-кт|пр-т|проспект|площадь|пл\.|наб\.|переулок|пер\.))"
    r",?\s*(?:д\.\s*)?\d+[а-яA-Za-z]?(?:/\d+)?",
    re.I,
)


def _find_address(value: str) -> str:
    """Находит улицу с номером дома в строке или адресном JSON."""
    match = _ADDRESS_RE.search(value or "")
    if not match:
        return ""
    address = text.clean(match.group(0))
    return re.sub(r"^ул\s+", "ул. ", address, flags=re.I)


def _iter_addresses(node):
    """Достаёт значения address из JSON-LD вложенной структуры."""
    if isinstance(node, dict):
        address = node.get("address")
        if isinstance(address, str):
            yield address
        elif isinstance(address, dict):
            street = address.get("streetAddress") or ""
            locality = address.get("addressLocality") or ""
            yield f"{locality}, {street}".strip(", ")
        for child in node.values():
            yield from _iter_addresses(child)
    elif isinstance(node, list):
        for child in node:
            yield from _iter_addresses(child)


def _page_address(soup: bs4.BeautifulSoup) -> str:
    """Адрес площадки из JSON-LD, иначе из видимого текста страницы."""
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        for candidate in _iter_addresses(data):
            address = _find_address(candidate)
            if address:
                return address

    for raw in soup.find_all(string=True):
        candidate = text.clean(str(raw))
        if not candidate or len(candidate) > 120:
            continue
        address = _find_address(candidate)
        if address:
            return address
    return ""


def _category(href: str, fallback: str) -> str:
    for marker, value in _BY_PATH:
        if marker in href:
            return value
    return fallback


def _detail(url: str) -> tuple[str, str, str]:
    """Описание, афиша и адрес со страницы события."""
    html = http.get_text(url, ttl=24 * 3600)
    if not html:
        return "", "", ""
    soup = bs4.BeautifulSoup(html, "html.parser")

    image = ""
    og = soup.select_one("meta[property='og:image']")
    if og and og.get("content"):
        image = og["content"]

    address = _page_address(soup)

    # Описание события: первый содержательный абзац. Метатег не годится,
    # там шаблон билетного оператора с датой и названием.
    desc = ""
    for p in soup.find_all("p"):
        candidate = text.clean(p.get_text(" ", strip=True))
        if len(candidate) >= 60:
            desc = candidate
            break
    if not desc:
        meta = soup.select_one("meta[name='description']")
        if meta and meta.get("content"):
            desc = text.clean(meta["content"])
    return desc, image, address


def _cards(soup: bs4.BeautifulSoup) -> list[bs4.element.Tag]:
    return soup.select("article.recommendation-item")


def fetch() -> list[dict]:
    events: list[dict] = []
    seen: set[str] = set()

    for path, venue, fallback_category in VENUES:
        html = http.get_text(BASE + path, ttl=6 * 3600)
        if not html:
            continue
        soup = bs4.BeautifulSoup(html, "html.parser")
        venue_address = _page_address(soup)

        for card in _cards(soup):
            link = card.select_one("a[href]")
            title_tag = card.select_one("h2")
            time_tag = card.select_one("time[datetime]")
            if not (link and title_tag and time_tag):
                continue

            title = text.clean(title_tag.get_text(" ", strip=True))
            if not title or title.lower().startswith("афиша"):
                continue

            href = link["href"]
            url = href if href.startswith("http") else BASE + href
            if url in seen:
                continue
            seen.add(url)

            # Время в атрибуте — местное, но с меткой +00:00: «18:00» на странице
            # и «18:00» в datetime. Приводим к формату, который понимает
            # common.dates: «12.12.2026 18:00», без пересчёта часового пояса.
            stamp = time_tag["datetime"][:16]  # 2026-12-12T18:00
            date_raw = f"{stamp[8:10]}.{stamp[5:7]}.{stamp[0:4]} {stamp[11:16]}"

            price_tag = card.select_one(".recommendation-item_text-block")
            price = ""
            if price_tag:
                match = _RE_PRICE.search(price_tag.get_text(" ", strip=True))
                if match:
                    price = f"от {match.group(1).strip()} ₽"

            desc, image, address = _detail(url)
            events.append({
                "title": title,
                "date_raw": date_raw,
                "source_url": url,
                "text_raw": desc or f"{title} — {venue}. Билеты на KASSIR.RU.",
                "venue": venue,
                "address": address or venue_address,
                "category": _category(href, fallback_category),
                "price_text": price,
                "image_url": image,
            })

    return events

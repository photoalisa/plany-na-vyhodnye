"""Цена со страницы события.

Афиши музеев и библиотек цену в разметке не отдают: сумма лежит в тексте
страницы события. Здесь читаем страницу и берём её оттуда, но строго — только
рядом с валютой или словом «билет», «вход», «стоимость», «цена». Без этого
ценой становится «Билеты 6 декабря», «300 мест» или номер телефона.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import bs4

from . import http, text as txt
from config import PRICE_PAGES_SKIP

MAX_CHARS = 40000
TTL = 24 * 3600

AMOUNT = (
    r"\d{1,5}(?:[\s\u00a0]\d{3})?"
    r"(?:\s*[/–—-]\s*\d{1,5}(?:[\s\u00a0]\d{3})?)?"
)
CURRENCY = r"(?:₽|руб(?:\.|лей|ля|ль)?|р\.)"
RE_CURRENCY = re.compile(
    rf"(?P<prefix>от\s+)?(?P<amount>{AMOUNT})\s*(?P<cur>{CURRENCY})",
    re.IGNORECASE,
)
RE_MARKER = re.compile(
    rf"(?P<marker>вход|билет\w*|стоимост\w*|цена|цен[ыа])\s*[:\-–—]?\s*"
    rf"(?P<prefix>от\s+)?(?P<amount>{AMOUNT})(?P<cur>\s*{CURRENCY})?",
    re.IGNORECASE,
)
# «Билеты 6 декабря», «300 мест», «250 мест в зале»: число есть, цены нет.
RE_BAD_TAIL = re.compile(
    r"^\s*(?:мест|чел|человек|минут|мин|час|часа|часов|год|года|лет|%|процент|"
    r"январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр|"
    r"этаж|зал|км|метр)",
    re.IGNORECASE,
)
# Заглушка из common/model.py: пустую цену в выпуск не ставят, но для дотяга
# это ровно тот случай, где цены ещё нет.
PLACEHOLDERS = {"", "уточняйте", "уточняйте на сайте", "цена не указана"}

SINGLE = r"\d{1,5}(?:[\s\u00a0]\d{3})?"
RE_RANGE = re.compile(
    rf"от\s+(?P<low>{SINGLE})\s+до\s+(?P<high>{SINGLE})\s*(?P<cur>{CURRENCY})",
    re.IGNORECASE,
)
# Строки про мастер-классы, экскурсии, сувениры и формы заявок: сумма там есть,
# но это не вход на событие. Без этого «Участие в мастерской — 1000 рублей»
# становилось ценой спектакля, а «Кол-во человек Стоимость 1 000» — ценой
# выставки.
RE_NOISE = re.compile(
    r"кол-?во|количество|человек|групп|заявк|персональн|конфиденц|мастер-класс|"
    r"мастерск|экскурс|сувенир|прокат|фотосесс|аренд|каталог|абонемент",
    re.IGNORECASE,
)

# «с 15.11.2026 по 30.11.2026 — 2 800 руб»: дата и цена слипались в
# «2026–2 800». Даты в тексте ценой не бывают, убираем их до разбора.
RE_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b")
# Если рядом с названием больше пяти сумм, это афиша, а не страница события.
MAX_PRICES = 5

RE_FREE = re.compile(
    r"(?:вход|посещени\w*|участие)\s+(?:свободн|бесплатн)\w*|"
    r"бесплатн\w*\s+(?:вход|посещени\w*|участие)",
    re.IGNORECASE,
)


def page_text(url: str, ttl: int = TTL) -> str:
    """Видимый текст страницы события без скриптов и стилей."""
    if not url or not url.startswith("http"):
        return ""
    html = http.get_text(url, ttl=ttl)
    if not html:
        return ""
    soup = bs4.BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    raw = txt.clean(soup.get_text(" ", strip=True))[:MAX_CHARS]
    return RE_DATE.sub(" ", raw)


def _values(amount: str) -> list[int]:
    found = []
    for chunk in re.findall(r"\d[\d\s\u00a0]*", amount or ""):
        try:
            found.append(int(chunk.replace("\u00a0", "").replace(" ", "")))
        except ValueError:
            continue
    return found


def _plausible(amount: str, cur: str, tail: str) -> bool:
    """Похоже ли число на цену билета, а не на дату, места или телефон."""
    if RE_BAD_TAIL.match(tail or ""):
        return False
    values = _values(amount)
    if not values:
        return False
    low, high = min(values), max(values)
    if cur:
        return 10 <= low <= 50000 and high <= 100000
    # Без валюты сумма должна быть правдоподобной ценой: «вход 300» да, «вход 6» нет.
    return 50 <= low <= 20000 and high <= 50000


def _label(phrase: str, cur: str) -> str:
    label = txt.price_label(phrase)
    if label:
        return label
    # «вход 300» без валюты: price_label без ₽ возвращает пусто, а сумма есть.
    return txt.price_label(f"{phrase} ₽")


def _phrase(match: re.Match) -> str:
    """Сумма с «от» и валютой: «от 250 ₽», «300 / 400 ₽»."""
    prefix = match.group("prefix") or ""
    cur = (match.group("cur") or "").strip()
    return f"{prefix}{match.group('amount').strip()} {cur}".strip()


def _span(text: str, title: str) -> tuple[int, int] | None:
    """Где в тексте стоит название события.

    На страницах-афишах (ТИЦ, НаДвиж) рядом лежат чужие карточки, и цена
    соседа оказывается ближе, чем своя. Поэтому ищем цену только вокруг
    названия, а не по всей странице.
    """
    words = re.findall(r"[А-Яа-яЁёA-Za-z0-9]{4,}", title or "")[:4]
    if not words:
        return None
    pattern = re.compile(r"\W{0,60}".join(re.escape(w) for w in words), re.IGNORECASE)
    found = pattern.search(text)
    return (found.start(), found.end()) if found else None


def _sentences(text: str, title: str = "") -> list[str]:
    """Предложения страницы: без мусорных, в окне вокруг названия события."""
    span = _span(text, title) if title else None
    low, high = (span[0] - 400, span[1] + 3500) if span else (0, len(text))
    result, pos = [], 0
    for sentence in txt.split_sentences(text):
        index = text.find(sentence, pos)
        if index < 0:
            continue
        pos = index + len(sentence)
        if len(sentence) > 400 or RE_NOISE.search(sentence):
            continue
        if not (low <= index <= high):
            continue
        result.append(sentence)
    return result


def from_text(text: str, title: str = "") -> tuple[str, bool, str]:
    """Возвращает (цена, «бесплатно», фрагмент-основание)."""
    if not text:
        return "", False, ""
    sentences = _sentences(text, title)
    if sum(len(RE_CURRENCY.findall(s)) for s in sentences) > MAX_PRICES:
        return "", False, ""

    for sentence in sentences:
        match = RE_RANGE.search(sentence)
        if match and _plausible(match.group("low"), match.group("cur"), ""):
            low = _values(match.group("low"))[0]
            high = _values(match.group("high"))[0]
            if low < high:
                return f"{low}–{high} ₽", False, sentence[:160]

    # Слово-маркер важнее валюты: «билет от 250» надёжнее, чем «300 ₽» в
    # строке про скидку на кофе из подвала сайта.
    for sentence in sentences:
        for match in RE_MARKER.finditer(sentence):
            cur = (match.group("cur") or "").strip()
            tail = sentence[match.end():match.end() + 20]
            if _plausible(match.group("amount"), cur, tail):
                label = _label(_phrase(match), cur)
                if label:
                    return label, False, sentence[:160]

    for sentence in sentences:
        for match in RE_CURRENCY.finditer(sentence):
            cur = match.group("cur")
            tail = sentence[match.end():match.end() + 20]
            if _plausible(match.group("amount"), cur, tail):
                label = _label(_phrase(match), cur)
                if label:
                    return label, False, sentence[:160]

    for sentence in sentences:
        if not RE_FREE.search(sentence):
            continue
        # «Бесплатно для школьников» — не бесплатный вход для остальных.
        if txt.has_free_condition(sentence):
            continue
        return "Бесплатно", True, sentence[:160]

    return "", False, ""


def missing(value: str) -> bool:
    return (value or "").strip().lower() in PLACEHOLDERS


def targets(events: list[dict]) -> list[dict]:
    """События, у которых цены нет (в том числе заглушка) и есть страница."""
    return [
        event for event in events
        if missing(event.get("price_text"))
        and event.get("source") not in PRICE_PAGES_SKIP
        and not event.get("is_free")
        and (event.get("source_url") or "").startswith("http")
    ]


def fill(events: list[dict], workers: int = 6, limit: int = 0,
         ttl: int = TTL) -> dict:
    """Добирает цену со страниц событий. Возвращает счётчики."""
    todo = targets(events)
    if limit:
        todo = todo[:limit]
    stats = {"candidates": len(todo), "pages": 0, "price": 0, "free": 0,
             "samples": []}
    if not todo:
        return stats

    urls = sorted({event["source_url"] for event in todo})
    texts: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        jobs = {pool.submit(page_text, url, ttl): url for url in urls}
        for job in as_completed(jobs):
            url = jobs[job]
            try:
                texts[url] = job.result() or ""
            except Exception:  # noqa: BLE001 — одна битая страница не рушит шаг
                texts[url] = ""
    stats["pages"] = sum(1 for value in texts.values() if value)

    for event in todo:
        label, free, evidence = from_text(
            texts.get(event["source_url"], ""), event.get("title", "")
        )
        if not label:
            continue
        event["price_text"] = label
        event["is_free"] = bool(free)
        stats["free" if free else "price"] += 1
        if len(stats["samples"]) < 10:
            stats["samples"].append((event.get("title", "")[:60], label, evidence))

    return stats


def summary(stats: dict) -> str:
    if not stats or not stats.get("candidates"):
        return ""
    return (
        f"[i] Цена со страниц: проверено {stats['candidates']}, "
        f"страниц прочитано {stats['pages']}, "
        f"цен +{stats['price']}, бесплатных +{stats['free']}"
    )

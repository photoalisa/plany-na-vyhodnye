"""Музей Н.К. Рериха в Новосибирске (nsk.sibro.ru) — мероприятия из афиши.

Сайт отдаёт афишу одной длинной страницей: блок «МЕРОПРИЯТИЯ» — это текст,
где даты и время стоят в разметке, а не в карточках. Поэтому разбираем блок
по датам, а внутри даты — по времени начала.

Выставки берём отдельной страницей: у них нет даты конца, поэтому они идут
как постоянные экспозиции (kind=permanent), а не как события на выходные.
"""

from __future__ import annotations

import re

import bs4

from common import dates, http, quality, selectors, text

AFISHA = "https://nsk.sibro.ru/afisha/"
EXHIBITIONS = "https://nsk.sibro.ru/exhibition/list.php"
BASE = "https://nsk.sibro.ru"

MONTHS = (
    "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
)
_RE_DATE = re.compile(rf"^(?P<day>\d{{1,2}})\s+(?P<month>{MONTHS})\b", re.IGNORECASE)
_RE_TIME = re.compile(r"(?<!\d)(?P<h>[01]?\d|2[0-3])[:.](?P<m>[0-5]\d)(?!\d)")
_RE_FREE = re.compile(r"вход\s+(свободный|бесплатный)|бесплатн", re.IGNORECASE)
_RE_CLOSED = re.compile(r"музей\s+закрыт|залы\s+для\s+посещения\s+закрыты", re.IGNORECASE)


def _find(lines: list[str], markers: tuple[str, ...], start_at: int = 0) -> tuple[int, str] | tuple[None, str]:
    """Первая строка, где встретился один из маркеров, и сам маркер."""
    for i in range(start_at, len(lines)):
        low = lines[i].lower()
        for marker in markers:
            if marker in low:
                return i, marker
    return None, ""


def _block(lines: list[str]) -> list[str]:
    """Кусок страницы между «БЛИЖАЙШИЕ МЕРОПРИЯТИЯ И ДАТЫ» и «ТРАНСЛЯЦИИ».

    Маркеры идут от точного к общему: если площадка перепишет заголовок, блок
    всё равно найдётся, а отчёт качества покажет, что сработал запасной.
    """
    start, marker = _find(lines, ("ближайшие мероприятия",))
    if start is None:
        start, marker = _find(lines, ("мероприятия и даты", "афиша", "мероприятия"))
        if start is not None:
            selectors.FALLBACKS["начало афиши"] = f"ближайшие мероприятия -> {marker}"
    if start is None:
        return []

    end, _ = _find(lines, ("трансляции",), start_at=start + 1)
    if end is None:
        end, marker = _find(lines, ("контакты", "как добраться", "билеты"), start_at=start + 1)
        if end is not None:
            selectors.FALLBACKS["конец афиши"] = f"трансляции -> {marker}"
    return lines[start + 1:end]


def _title(body: str) -> str:
    body = re.sub(r"^[\s\-—–•·]+", "", body)
    part = body.split(";", 1)[0]
    if len(part) < 15:
        part = re.split(r"(?<=[.!?])\s+", body, maxsplit=1)[0]
    part = text.clean(part).strip(" .;,—-")
    part = re.sub(r"\s+\*?Вход\b.*$", "", part, flags=re.IGNORECASE).strip(" .;,—-")
    if len(part) > 120:
        sentences = re.split(r"(?<=[.!?])\s+", part)
        acc = sentences[0]
        for s in sentences[1:]:
            if len(acc) + 1 + len(s) <= 120:
                acc = f"{acc} {s}"
            else:
                break
        part = acc
    if len(part) > 120:
        part = part[:120].rsplit(" ", 1)[0] + "…"
    return part


def _exhibitions() -> list[dict]:
    """Выставки музея: даты конца на сайте нет, поэтому kind=permanent."""
    html = http.get_text(EXHIBITIONS, ttl=3600)
    if not html:
        print("  [!] список выставок музея недоступен")
        return []

    soup = bs4.BeautifulSoup(html, "html.parser")
    cards, card_sel = selectors.pick_all(
        soup,
        [
            "div.col-sm-6.border.p-3",
            "div.col-sm-6.border",
            "div[class*=col-sm-6][class*=border]",
            "div.card",
        ],
        label="карточки выставок",
    )
    print(f"  карточек выставок: {len(cards)} ({card_sel or 'селектор не сработал'})")

    out: list[dict] = []
    seen: set[str] = set()
    for card in cards:
        link, _ = selectors.pick(
            card,
            ["table.polosa a.noline", "a.noline", "a[href*='exhibition']", "a[href]"],
            label="ссылка выставки",
        )
        if not link:
            continue
        title = text.clean(link.get_text(" ", strip=True))
        if not title or title in seen:
            continue

        body = text.clean(card.get_text(" ", strip=True))
        if "Работает в Новосибирске" not in body:
            continue

        href = (link.get("href") or "").strip()
        source_url = href if href.startswith("http") else BASE + href

        desc = body.split(title, 1)[-1]
        desc = desc.split("подробнее")[0]
        desc = text.clean(desc).strip(" »")
        if len(desc) < 20:
            desc = f"{title} — выставка Музея Н.К. Рериха в Новосибирске."

        image_url = ""
        img, _ = selectors.pick(
            card,
            ["img.preview_picture_shadow", "img[src*='upload']", "img[src]"],
            label="афиша выставки",
        )
        if img:
            src = (img.get("src") or "").strip()
            if src:
                image_url = src if src.startswith("http") else BASE + src

        seen.add(title)
        details = (
            "Вторник — выходной. Часы работы: 11:00–18:00 с сентября по апрель, "
            "11:00–19:00 с мая по август. В последнее воскресенье месяца выставочные "
            "залы закрыты. Билет: 400 ₽, студенты и пенсионеры 200 ₽, школьники 100 ₽, "
            "дошкольники бесплатно."
        )
        out.append({
            "source": "Музей Рериха",
            "title": title,
            "date_raw": "постоянно",
            "time_text": "11:00–18:00",
            "source_url": source_url,
            "image_url": image_url,
            "text_raw": f"{desc} {details}",
            "venue": "Музей Н.К. Рериха",
            "address": "ул. Коммунистическая, 38",
            "district": "Центральный",
            "kind_hint": "permanent",
            "tags": "выставки, живопись, музей",
            "price_source": "400 / 200 / 100 ₽",
            "is_free": False,
        })
    return out


def fetch() -> list[dict]:
    html = http.get_text(AFISHA, ttl=1800)
    if not html:
        print("  [!] афиша музея недоступна")
        return []

    soup = bs4.BeautifulSoup(html, "html.parser")
    lines = [text.clean(x) for x in soup.get_text("\n", strip=True).split("\n")]
    lines = [x for x in lines if x]

    block = _block(lines)
    print(f"  строк блока: {len(block)}")
    if not block:
        return []

    chunks: list[tuple[str, list[str]]] = []
    for line in block:
        m = _RE_DATE.match(line)
        if m:
            chunks.append((f"{m.group('day')} {m.group('month').lower()}", []))
        elif chunks:
            chunks[-1][1].append(line)

    events: list[dict] = []
    seen: set[str] = set()
    for date_raw, body_lines in chunks:
        body = " ".join(body_lines)
        if not body or _RE_CLOSED.search(body) and not _RE_TIME.search(body):
            continue

        free = bool(_RE_FREE.search(body))
        times = list(_RE_TIME.finditer(body))

        items: list[tuple[str, str]] = []
        if times:
            for i, m in enumerate(times):
                stop = times[i + 1].start() if i + 1 < len(times) else len(body)
                frag = body[m.end():stop]
                items.append((f"{int(m.group('h')):02d}:{m.group('m')}", frag))
        else:
            items.append(("", body))

        for time_text, frag in items:
            title = _title(frag) or _title(body)
            if not title or len(title) < 4:
                continue
            key = (title + date_raw).lower()
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "source": "Музей Рериха",
                "title": title,
                "date_raw": date_raw,
                "time_text": time_text,
                "source_url": AFISHA,
                "text_raw": text.clean(frag or body),
                "venue": "Музей Н.К. Рериха",
                "address": "ул. Коммунистическая, 38",
                "district": "Центральный",
                "kind_hint": "one_time" if time_text else "long_term",
                "tags": "лекции, концерты, встречи",
                "price_source": "Бесплатно" if free else (
                    "400 / 200 / 100 ₽"
                    if re.search(r"музейным\s*бил", body.lower())
                    else ""
                ),
                "is_free": free,
            })
    return quality.check("Музей Рериха", events + _exhibitions(), expect_min=8)

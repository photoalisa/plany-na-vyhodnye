"""Музей Н.К. Рериха в Новосибирске (nsk.sibro.ru) — мероприятия из афиши.

Сайт отдаёт афишу одной длинной страницей: блок «МЕРОПРИЯТИЯ» — это текст,
где даты и время стоят в разметке, а не в карточках. Поэтому разбираем блок
по датам, а внутри даты — по времени начала.

Выставки музея не берём: у них указана только дата открытия (иногда 2022 год),
конца экспозиции нет, и на «эти выходные» они не отвечают.
"""

from __future__ import annotations

import re

import bs4

from common import dates, http, text

AFISHA = "https://nsk.sibro.ru/afisha/"

MONTHS = (
    "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
)
_RE_DATE = re.compile(rf"^(?P<day>\d{{1,2}})\s+(?P<month>{MONTHS})\b", re.IGNORECASE)
_RE_TIME = re.compile(r"(?<!\d)(?P<h>[01]?\d|2[0-3])[:.](?P<m>[0-5]\d)(?!\d)")
_RE_FREE = re.compile(r"вход\s+(свободный|бесплатный)|бесплатн", re.IGNORECASE)
_RE_CLOSED = re.compile(r"музей\s+закрыт|залы\s+для\s+посещения\s+закрыты", re.IGNORECASE)


def _block(lines: list[str]) -> list[str]:
    """Кусок страницы между «БЛИЖАЙШИЕ МЕРОПРИЯТИЯ И ДАТЫ» и «ТРАНСЛЯЦИИ»."""
    start = end = None
    for i, line in enumerate(lines):
        low = line.lower()
        if start is None and "ближайшие мероприятия" in low:
            start = i
        elif start is not None and low.startswith("трансляции"):
            end = i
            break
    if start is None:
        return []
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
                "price_source": "Бесплатно" if free else "",
                "is_free": free,
            })
    return events

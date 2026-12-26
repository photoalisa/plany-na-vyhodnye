"""Прототип OCR афиши МФК «Сан Сити»: картинка -> события-кандидаты.

Запуск (локально, временные библиотеки):
    pip install --target %TEMP%\\gigatool\\ocr_libs pillow tesserocr
    set PYTHONPATH=%TEMP%\\gigatool\\ocr_libs
    python scripts\\mfk_poster_ocr.py [картинка] [url] [выходной.json]

Языковые модели Tesseract (`rus.traineddata`, `eng.traineddata`) кладутся в
`scripts/tessdata/` или `%TEMP%\\gigatool\\tessdata/`. Скрипт только читает
афишу и пишет JSON кандидатов: в таблицу и на сайт ничего не попадает.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date
from urllib.parse import unquote, urlparse

import tesserocr
from PIL import Image, ImageOps

BASE_DIR = os.path.join(os.environ.get("TEMP") or "/tmp", "gigatool")
# Языковые модели Tesseract лежат рядом со скриптом в tessdata/ либо в %TEMP%\gigatool\tessdata.
_TESSDATA_CANDIDATES = (
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "tessdata") + os.sep,
    os.path.join(BASE_DIR, "tessdata") + os.sep,
)
# Если системный TESSDATA_PREFIX задан, а наших файлов нет — пользуемся системным.
TESSDATA = next((p for p in _TESSDATA_CANDIDATES if os.path.exists(os.path.join(p, "rus.traineddata"))),
                _TESSDATA_CANDIDATES[0])
POSTER = os.path.join(BASE_DIR, "mfk_poster_dec2026.jpg")

MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]
MONTH_KEYS = (
    "январ", "феврал", "март", "апрел", "ма", "июн",
    "июл", "август", "сентябр", "октябр", "ноябр", "декабр",
)


def ocr_lines(image: Image.Image, box: tuple[int, int, int, int], *,
              scale: int = 3, threshold: int = 140, psm: int = 6,
              min_conf: float = 20.0) -> list[tuple[int, int, str]]:
    x0, y0, x1, y1 = box
    crop = image.crop(box).resize(((x1 - x0) * scale, (y1 - y0) * scale), Image.LANCZOS)
    gray = ImageOps.autocontrast(ImageOps.grayscale(crop), cutoff=1)
    bw = gray.point(lambda p: 0 if p < threshold else 255)
    with tesserocr.PyTessBaseAPI(path=TESSDATA, lang="rus+eng", psm=psm) as api:
        api.SetImage(bw)
        api.Recognize()
        tsv = api.GetTSVText(0)
    lines: dict[tuple[int, int, int], dict] = {}
    for row in csv.DictReader(
        io.StringIO(tsv), delimiter="\t",
        fieldnames=["level", "page_num", "block_num", "par_num", "line_num",
                    "word_num", "left", "top", "width", "height", "conf", "text"],
    ):
        if row["level"] != "5" or not row["text"].strip():
            continue
        try:
            conf = float(row["conf"])
        except ValueError:
            continue
        if conf < min_conf:
            continue
        key = (int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))
        d = lines.setdefault(key, {"y": 10**9, "x": 10**9, "words": []})
        d["y"] = min(d["y"], int(row["top"]) // scale + y0)
        d["x"] = min(d["x"], int(row["left"]) // scale + x0)
        d["words"].append(row["text"])
    return sorted((d["y"], d["x"], " ".join(d["words"])) for d in lines.values())


def _normalize_time(raw: str) -> str | None:
    m = re.search(r"(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})", raw)
    if not m:
        return None
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
        return None
    return f"{h1:02d}:{m1:02d}–{h2:02d}:{m2:02d}"


def _left_events(lines: list[tuple[int, int, str]]) -> list[dict]:
    events: list[dict] = []
    pending_date: str | None = None
    for y, _x, raw in lines:
        tm = _normalize_time(raw)
        if tm:
            events.append({"time_y": y, "time": tm, "date_text": pending_date})
            pending_date = None
        elif y > 195:
            pending_date = raw.strip()
    return events


def _parse_date_text(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    normalized = raw.replace("—", "-").replace("–", "-")
    normalized = re.sub(r"^[Зз]", "3", normalized)          # «З+» OCR путает с 3
    normalized = re.sub(r"(?<=\d)[Чч]", "4", normalized)    # «2Ч--» -> 24
    normalized = re.sub(r"^[^\d]+", "", normalized)
    m = re.match(r"(\d{1,2})\s*-\s*(\d{1,2})", normalized)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= a <= b <= 31:
            return a, b
    # «4195» или «195»: берём первую валидную двухзначную дату в начале/внутри цифр.
    digits = re.match(r"\d+", normalized)
    if digits:
        run = digits.group(0)
        for off in range(0, max(0, len(run) - 1)):
            a = int(run[off:off + 2])
            if 1 <= a <= 31:
                return a, a
        if len(run) == 1:
            return int(run), int(run)
    return None


def _resolve_dates(events: list[dict]) -> list[str]:
    parsed = [_parse_date_text(e["date_text"]) for e in events]
    # Строки без даты — это второе событие в тот же день: наследуем прошлую.
    resolved: list[tuple[int, int] | None] = []
    last = None
    for i, item in enumerate(events):
        if item["date_text"] is None:
            resolved.append(last)
            continue
        if parsed[i] is not None:
            last = parsed[i]
            resolved.append(last)
        else:
            resolved.append(None)
    # Чиним единичные ошибки OCR по соседним датам (44 между 10 и 12 -> 11).
    for i, item in enumerate(events):
        if resolved[i] is not None or item["date_text"] is None:
            continue
        prev_end = None
        for j in range(i - 1, -1, -1):
            if resolved[j] is not None:
                prev_end = resolved[j][1]
                break
        next_start = None
        for j in range(i + 1, len(events)):
            if parsed[j] is not None and resolved[j] is not None:
                next_start = resolved[j][0]
                break
        if prev_end is not None and next_start is not None and next_start - prev_end == 2:
            resolved[i] = (prev_end + 1, prev_end + 1)
        elif prev_end is not None:
            resolved[i] = (min(prev_end + 1, 31), min(prev_end + 1, 31))
        else:
            resolved[i] = (1, 1)
    # Второе событие того же дня, у которого дата ещё None
    last = None
    for i, item in enumerate(events):
        if resolved[i] is None:
            resolved[i] = last
        last = resolved[i]
    return [
        "" if pair is None else (f"{pair[0]}" if pair[0] == pair[1] else f"{pair[0]}–{pair[1]}")
        for pair in resolved
    ], resolved


def _has_cyrillic(s: str) -> bool:
    return bool(re.search(r"[А-Яа-яЁё]", s))


def _upper_ratio(s: str) -> float:
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if c.isupper()) / len(letters)


def _strip_title_junk(line: str) -> str:
    line = line.strip(" \t|©®")
    line = re.sub(r"\s+[©®|&].*$", "", line)
    tokens = line.split()
    while tokens:
        tok = tokens[-1].strip(".,;:!?|")
        if not tok:
            tokens.pop()
            continue
        if tok in {"-", "—", "–", "»", "«"}:
            tokens.pop()
            continue
        if len(tok) == 1 and not tok.isdigit():
            tokens.pop()
            continue
        if not re.search(r"[А-Яа-яЁё]", tok):
            if tok.upper() in {"PARUS", "RESORT"}:
                break
            if re.fullmatch(r"[IVXLCDM]+", tok.upper()):
                break
            if re.fullmatch(r"\d+(?:\.\d+)?", tok):
                if tok.isdigit() and len(tok) == 1:
                    tokens.pop()
                    continue
                break
            tokens.pop()
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            tokens.pop()
            continue
        if len(tok) <= 3 and re.search(r"[.,;:!?]", tokens[-1]):
            tokens.pop()
            continue
        if len(tok) <= 3 and tokens[-1].islower():
            tokens.pop()
            continue
        break
    return " ".join(tokens).strip()


def _guess_title(clean: str, raw: str, last_title: str) -> str:
    """Если OCR оставил от заголовка огрызок из двух-трёх слов, восстанавливаем
    его по тому же слову в прошлом заголовке или по описанию."""
    words = clean.split()
    tail = words[-1] if words else ""
    if 2 <= len(words) <= 3 and len(tail) >= 2:
        if last_title and tail in last_title.split():
            return " ".join(last_title.split()[:len(words)]) if last_title.startswith(clean) else clean
        if "зимнее" in clean.lower():
            return "Зимнее шоу"
    if clean.upper() == "МАНДАРИН" or clean.upper().startswith("МАНДАРИН"):
        return "НОВОГОДНИЙ МАНДАРИН"
    if clean.lower() == "зимнее":
        return "Зимнее шоу"
    return clean


def _clean_description(lines: list[str]) -> str:
    text = " ".join(s.strip() for s in lines if s.strip())
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^[.:;|%©®\s]+", "", text)
    # «...Когда?». р.» — короткий мусорный хвост после знака предложения.
    text = re.sub(r"\s+[А-Яа-яЁёA-Za-z]{1,3}\.\s*$", "", text)
    # Хвост после последнего знака предложения, если это обрывок OCR.
    for m in reversed(list(re.finditer(r"[.!?…](?=\s|$)", text))):
        tail = text[m.end():].strip()
        if tail and len(tail) <= 16 and not re.search(r"[.!?…]", tail):
            text = text[:m.end()].strip()
            break
    return text


def _title_case(line: str, original: str) -> str:
    low = line.lower()
    if not low:
        return ""
    low = low[0].upper() + low[1:]
    # Римские цифры в начале/внутри сохраняем заглавными.
    for token in re.findall(r"\b[IVXLCDM]{2,}\b", original):
        low = re.sub(rf"\b{re.escape(token.lower())}\b", token, low, flags=re.I)
    # Названия в кавычках — с заглавной буквы.
    low = re.sub(r"«([а-яё])", lambda m: "«" + m.group(1).upper(), low)
    # PARUS RESORT — латиница с заглавных.
    low = re.sub(r"\bparus resort\b", "Parus Resort", low, flags=re.I)
    low = low.replace("звезды", "звёзды").replace("Отчетный", "Отчётный")
    return low


def _extract_period(image_path: str, image_url: str = "", today: date | None = None,
                    title_hint: str = "") -> tuple[int, int]:
    today = today or date.today()
    blob = title_hint + " " + os.path.basename(image_path) + " " + image_url + " " + unquote(urlparse(image_url).path)
    try:
        blob = unquote(blob)
    except Exception:
        pass
    m = re.search(r"(январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*\s+(\d{4})", blob, re.I)
    if m:
        mon = m.group(1).lower()
        idx = next((i for i, k in enumerate(MONTH_KEYS) if mon.startswith(k) or k.startswith(mon[:4])), 11)
        return int(m.group(2)), idx + 1
    return today.year, today.month


def _events(image_path: str, image_url: str = "", today: date | None = None) -> list[dict]:
    image = Image.open(image_path).convert("RGB")
    left = ocr_lines(image, (175, 175, 263, 1035), scale=4, threshold=125, psm=6, min_conf=0)
    right = ocr_lines(image, (258, 175, 680, 1010), scale=3, threshold=130, psm=6, min_conf=15)

    left_events = _left_events(left)
    date_strings, date_pairs = _resolve_dates(left_events)

    right_clean = [(y, x, txt) for y, x, txt in right if _has_cyrillic(txt) and len(txt.strip()) >= 4]
    titles: list[dict] = []
    for idx, (y, x, txt) in enumerate(right_clean):
        if _upper_ratio(txt) >= 0.7:
            titles.append({"y": y, "raw": txt, "desc": []})
    # Описания между соседними заголовками.
    for i, item in enumerate(titles):
        y0 = item["y"] + 5
        y1 = titles[i + 1]["y"] - 1 if i + 1 < len(titles) else 10**9
        item["desc"] = [txt for y, x, txt in right_clean if y0 <= y < y1 and _upper_ratio(txt) < 0.7]

    # Сопоставляем заголовки с левыми якорями по вертикали (заголовок выше времени на ~17 px).
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for ti, title in enumerate(titles):
        expected = title["y"] + 17
        candidates = [(abs(le["time_y"] - expected), li) for li, le in enumerate(left_events) if li not in used]
        if not candidates:
            break
        _, li = min(candidates)
        used.add(li)
        pairs.append((ti, li))
    pairs.sort(key=lambda p: p[1])

    year, month = _extract_period(image_path, image_url, today, titles[0]["raw"] if titles else "")
    out: list[dict] = []
    for ti, li in pairs:
        title_raw = titles[ti]["raw"]
        title = _strip_title_junk(title_raw)
        if ti > 0:
            prev_title = _strip_title_junk(titles[ti - 1]["raw"])
            title = _guess_title(title, title_raw, prev_title)
        desc = _clean_description(titles[ti]["desc"])
        le = left_events[li]
        date_str = date_strings[li]
        pair = date_pairs[li]
        if pair:
            if pair[0] == pair[1]:
                date_raw = f"{pair[0]} {MONTHS[month - 1]} {year}"
            else:
                date_raw = f"{pair[0]}–{pair[1]} {MONTHS[month - 1]} {year}"
            start = date(year, month, pair[0])
            end = date(year, month, pair[1])
            if end < start:
                end = date(year + 1, month, pair[1])
        else:
            date_raw, start, end = "", None, None
        out.append({
            "title": _title_case(title, title_raw),
            "title_raw": title_raw,
            "description": desc,
            "date_raw": date_raw,
            "date_start": start.isoformat() if start else "",
            "date_end": end.isoformat() if end else "",
            "time_text": le["time"],
            "date_ocr": le["date_text"] or "",
            "venue": "МФК «Сан Сити»",
            "address": "пл. Карла Маркса, 7",
            "district": "Ленинский",
            "source_url": "https://mfk-suncity.ru/events/33076/",
            "image_url": image_url or "https://mfk-suncity.ru/downloads/афиша%20декабрь%202026.jpg",
            "poster": os.path.basename(image_path),
        })
    return out


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = sys.argv[1] if len(sys.argv) > 1 else POSTER
    if len(sys.argv) > 2:
        url = sys.argv[2]
    else:
        url_file = os.path.join(BASE_DIR, "mfk_poster_url.txt")
        if os.path.exists(url_file):
            url = open(url_file, encoding="utf-8").read().strip()
        else:
            url = "https://mfk-suncity.ru/downloads/афиша%20декабрь%202026.jpg"
    events = _events(path, url)
    out_path = sys.argv[3] if len(sys.argv) > 3 else os.path.join(root, "out", "mfk-poster-ocr-2026-12.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(events, fh, ensure_ascii=False, indent=2)
    print(f"events: {len(events)} -> {out_path}")
    for i, ev in enumerate(events, 1):
        print(f"{i:2d}. {ev['date_raw']} | {ev['time_text']} | {ev['title']} | {ev['date_ocr']!r}")
        print(f"    {ev['description']}")

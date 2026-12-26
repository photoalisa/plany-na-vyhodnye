"""OCR табличных афиш парков: строки таблицы -> события."""
from __future__ import annotations

import io
import csv
import os
import re
import sys
from collections import defaultdict
from datetime import date

import tesserocr
from PIL import Image, ImageOps

BASE_DIR = os.path.join(os.environ.get("TEMP") or "/tmp", "gigatool")
_TESSDATA_CANDIDATES = (
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "tessdata") + os.sep,
    os.path.join(BASE_DIR, "tessdata") + os.sep,
)
td = next((p for p in _TESSDATA_CANDIDATES if os.path.exists(os.path.join(p, "rus.traineddata"))),
          _TESSDATA_CANDIDATES[0])
POST_DIR = os.path.join(BASE_DIR, "park_posters")


def ocr_text(img: Image.Image, psm: int = 6, lang: str = "rus+eng") -> str:
    with tesserocr.PyTessBaseAPI(path=td, lang=lang, psm=psm) as api:
        api.SetImage(img)
        return api.GetUTF8Text()


def gray(img: Image.Image) -> Image.Image:
    return ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)


def dark_frac(g: Image.Image, y: int, x0: int, x1: int, step: int = 3) -> float:
    arr = g.load()
    hit = 0
    total = 0
    for x in range(x0, x1, step):
        total += 1
        if arr[x, y] < 130:
            hit += 1
    return hit / max(total, 1)


def groups_of(hits: list[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for y in hits:
        if out and y <= out[-1][1] + 1:
            out[-1][1] = y
        else:
            out.append([y, y])
    return [(a, b) for a, b in out]


def table_boundaries(g: Image.Image) -> tuple[int, int, list[int]]:
    w, h = g.size
    hits = [y for y in range(0, h) if dark_frac(g, y, 330, 1850) > 0.5]
    groups = groups_of(hits)
    if len(groups) < 3:
        raise RuntimeError(f"не найдена таблица: {groups[:5]}")
    # Первая тонкая горизонтальная полоса — первая граница строки.
    first_thin = next((i for i, (a, b) in enumerate(groups) if b - a <= 5 and a > 80), None)
    if first_thin is None or first_thin == 0:
        raise RuntimeError(f"не найдена верхняя граница таблицы: {groups[:6]}")
    top = groups[first_thin - 1][1]
    bottom = groups[-1][0]
    if bottom <= top:
        bottom = h - 1
    seps = [int((a + b) / 2) for a, b in groups[first_thin:] if b - a <= 12 and top < a < bottom]
    return top, bottom, seps


def line_in_date_col(g: Image.Image, y: int) -> bool:
    return dark_frac(g, y, 150, 330) > 0.5


def ocr_date_cell(img: Image.Image) -> int | None:
    cell = gray(img)
    for thr in (170, 185, 155, 200):
        bw = cell.point(lambda p, t=thr: 0 if p < t else 255)
        for psm in (6, 11, 7):
            txt = ocr_text(bw, psm=psm)
            m = re.search(r"(?<!\d)(\d{1,2})(?!\d)", txt)
            if m and 1 <= int(m.group(1)) <= 31:
                return int(m.group(1))
    return None


def ocr_time_cell(img: Image.Image) -> str | None:
    g = gray(img)
    for psm in (7, 6, 11):
        txt = ocr_text(g, psm=psm).replace("О", "0").replace("о", "0")
        m = re.search(r"(\d{1,2})[:.](\d{2})", txt)
        if m:
            h, mi = int(m.group(1)), int(m.group(2))
            if 0 <= h <= 23 and 0 <= mi <= 59:
                return f"{h:02d}:{mi:02d}"
    return None


PLACE_START = re.compile(
    r"(?:^|\s)(?:Сбор|В\s*здании|На\s+площадке|На\s+малой|У\s+|Главная\s+сцена|"
    r"Мастер-классная|Актовый\s+зал|У\s+новогодней|У\s+главного|У\s+сцены|"
    r"Верхн|Площадка|Территория|Фойе|Локация|Сцена|Малая\s+площадка)",
    re.I,
)


def clean_line(s: str) -> str:
    s = s.replace("Ha", "На").replace("Вздании", "В здании")
    s = re.sub(r"^[\s\\/|$°*.+]+", "", s)
    s = re.sub(r"^[NMМ](?=\s)", "", s)
    s = re.sub(r"\s*[+©@]+\s*$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" :.|\\")
    return s

def parse_text_block(img: Image.Image) -> tuple[str, str]:
    lines = [clean_line(x) for x in ocr_text(gray(img), psm=6).splitlines() if x.strip()]
    lines = [x for x in lines if x]
    if not lines:
        return "", ""
    for i, line in enumerate(lines):
        m = PLACE_START.search(line)
        if m and m.start() > 0:
            # Место прилипло к названию в одной строке.
            title = " ".join(lines[:i] + [line[:m.start()]]).strip()
            place = " ".join([line[m.start():]] + lines[i + 1:]).strip()
            return title, place
        if m and m.start() == 0:
            return " ".join(lines[:i]).strip(), " ".join(lines[i:]).strip()
    return " ".join(lines), ""


def parse_poster(path: str) -> dict:
    img = Image.open(path).convert("RGB")
    g = gray(img)
    top, bottom, seps = table_boundaries(g)
    bounds = [top] + seps + [bottom]
    # Ячейки дат: границы, которые пересекают левую колонку.
    date_bounds = [top]
    for y in bounds[1:-1]:
        if line_in_date_col(g, y):
            date_bounds.append(y)
    date_bounds.append(bottom)
    date_cells = []
    for a, b in zip(date_bounds, date_bounds[1:]):
        # дата может быть вверху/середине ячейки; OCR всей ячейки
        date_cells.append((a, b, ocr_date_cell(img.crop((150, a + 3, 330, b - 3)))))
    # Заголовок парка/адрес
    head = ocr_text(gray(img.crop((230, 270, 1200, 480))), psm=6)
    m = re.search(r"Парк\s*[«\"]([^»\"]+)[»\"]", head, re.I)
    park = m.group(1).strip() if m else ""
    if park:
        top = max(top, 480)
    ma = re.search(r"(?:ул\.|улица)\s*[^\n,]+,\s*\d+[а-я]?", head, re.I)
    address = clean_line(ma.group(0)) if ma else ""
    rows = []
    for a, b in zip(bounds, bounds[1:]):
        y0, y1 = a + 3, b - 3
        if y1 - y0 < 30:
            continue
        time_val = ocr_time_cell(img.crop((330, y0, 570, y1)))
        title, place = parse_text_block(img.crop((595, y0, 1900, y1)))
        if not title and not time_val:
            continue
        # Дата ячейки, в которую попадает середина строки
        mid = (y0 + y1) / 2
        dval = None
        for da, db, dv in date_cells:
            if da <= mid <= db:
                dval = dv
                break
        rows.append({
            "date_day": dval, "time_text": time_val or "",
            "title": title, "place": place,
        })
    return {"park": park, "address": address, "top": top, "bottom": bottom,
            "seps": seps, "date_cells": date_cells, "rows": rows,
            "header": " ".join(head.split())[:180]}


if __name__ == "__main__":
    import glob, json, datetime
    files = sorted(glob.glob(os.path.join(POST_DIR, "*.png")))
    files = [f for f in files if Image.open(f).width >= 1000]
    prev_park = prev_addr = ""
    all_events = []
    for f in files:
        r = parse_poster(f)
        park = r["park"] or prev_park
        addr = r["address"] or prev_addr
        if r["park"]:
            prev_park, prev_addr = r["park"], r["address"]
        print(f"{os.path.basename(f)}: {park or '?'} rows={len(r['rows'])} head={r['header'][:80]!r}")
        for i, row in enumerate(r["rows"], 1):
            ev = {
                "park": park, "address": addr,
                "date_day": row["date_day"], "time_text": row["time_text"],
                "title": row["title"], "place": row["place"],
                "poster": os.path.basename(f),
            }
            all_events.append(ev)
            print(f"  {row['date_day']} {row['time_text']} | {row['title'][:90]} | {row['place'][:60]}")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(root, "out", "park-poster-ocr-2026-12.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(all_events, fh, ensure_ascii=False, indent=2)
    print("TOTAL", len(all_events), "->", out_path)

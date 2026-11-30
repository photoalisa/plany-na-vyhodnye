"""Пересчёт флага «бесплатно» в листе событий.

    python scripts/recalc_price_flags.py            # только показать, что изменится
    python scripts/recalc_price_flags.py --apply    # записать в таблицу

Нужен после правки разбора цены: правило «вход платный сильнее слова
бесплатно» появилось 30.11, а флаг is_free в готовых строках остался старым.
Здесь правится только этот случай: строка, в тексте которой написано «вход
платный» или «по билетам», но флаг стоит «бесплатно». Цена «Бесплатно» в
такой строке снимается: она противоречит тексту анонса.

Остальные поля не трогаются: числа из описания (годы, «20 лет») ценой не
становятся, иначе в карточках появились бы «1947 ₽» и «2026 ₽».
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gspread  # noqa: E402

from common import sheets, text  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="записать изменения")
    ap.add_argument("--limit", type=int, default=40, help="сколько примеров печатать")
    args = ap.parse_args()

    client = gspread.service_account(filename=str(sheets.CREDENTIALS))
    client.set_timeout(sheets.SHEETS_TIMEOUT)
    book = client.open(sheets.SHEET_NAME)
    ws = book.worksheet(sheets.DATA_TAB)
    values = ws.get_all_values()
    header = [str(h).strip() for h in values[0]]

    i_status = header.index("status")
    i_price = header.index("price_text")
    i_free = header.index("is_free")
    i_raw = header.index("text_raw")
    i_title = header.index("title")

    changes: list[tuple[int, str, list[tuple[int, str, str]]]] = []
    checked = 0
    for n, row in enumerate(values[1:], start=2):
        if i_status >= len(row) or row[i_status].strip() != "active":
            continue
        checked += 1
        title = row[i_title] if i_title < len(row) else ""
        price = row[i_price] if i_price < len(row) else ""
        is_free = (row[i_free] if i_free < len(row) else "").strip().upper() == "TRUE"
        raw = row[i_raw] if i_raw < len(row) else ""

        paid = text.has_paid_entry(raw, price)
        if not paid or not is_free:
            continue

        cells: list[tuple[int, str, str]] = []
        low = price.strip().lower()
        if low.startswith("бесплат"):
            cells.append((i_price, price, ""))
        cells.append((i_free, "TRUE", "FALSE"))
        changes.append((n, title, cells))

    print(f"активных строк проверено: {checked}")
    print(f"строк с ложным «бесплатно»: {len(changes)}")
    for n, title, cells in changes[: args.limit]:
        diff = "; ".join(f"{header[i]}: {old!r} -> {new!r}" for i, old, new in cells)
        print(f"  строка {n}: {title[:58]} | {diff}")

    if not args.apply:
        print("режим просмотра: таблица не изменена")
        return 0

    for n, _title, cells in changes:
        for i, _old, new in cells:
            ws.update_cell(n, i + 1, new)
    print(f"записано строк: {len(changes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

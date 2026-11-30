"""Приведение написаний площадок в таблице к одному виду.

    python scripts/canonicalize_venues.py            # показать изменения
    python scripts/canonicalize_venues.py --apply    # записать

Правило одно: «Дворец культуры «X»» и «Дом культуры «X»» становятся «ДК «X»»,
«Центр культуры ЦК19» — «Центр культуры «ЦК19»». Меняется только поле venue.
"""

from __future__ import annotations

import argparse
from collections import Counter
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gspread  # noqa: E402

from common import sheets, text  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="записать изменения")
    args = ap.parse_args()

    client = gspread.service_account(filename=str(sheets.CREDENTIALS))
    client.set_timeout(sheets.SHEETS_TIMEOUT)
    book = client.open(sheets.SHEET_NAME)
    ws = book.worksheet(sheets.DATA_TAB)
    values = ws.get_all_values()
    header = [str(h).strip() for h in values[0]]
    i_venue = header.index("venue")
    i_title = header.index("title")

    changes: list[tuple[int, str, str, str]] = []
    for n, row in enumerate(values[1:], start=2):
        row = row + [""] * (len(header) - len(row))
        old = row[i_venue].strip()
        new = text.canonical_venue(old)
        if old != new:
            changes.append((n, row[i_title], old, new))

    print(f"строк с изменением написания: {len(changes)}")
    pairs = Counter((old, new) for _n, _t, old, new in changes)
    for (old, new), count in pairs.most_common():
        print(f"  {count:2}×  {old!r} -> {new!r}")
    for n, title, old, new in changes[:15]:
        print(f"  строка {n}: {title[:56]} | {old!r} -> {new!r}")

    if not args.apply:
        print("режим просмотра: таблица не изменена")
        return 0

    for n, _title, _old, new in changes:
        ws.update_cell(n, i_venue + 1, new)
    print(f"записано строк: {len(changes)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

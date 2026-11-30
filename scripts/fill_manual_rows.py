"""Заполняет пустые поля у строк, добавленных руками.

    python scripts/fill_manual_rows.py            # показать, что будет записано
    python scripts/fill_manual_rows.py --apply    # записать

Правило: заполняются только пустые ячейки, существующие значения не трогаются.
Считаются id, kind, category, district, age и tags. Возраст берётся только из
текста анонса: придумывать маркировку нельзя (436-ФЗ).
"""

from __future__ import annotations

import argparse
from collections import Counter
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gspread  # noqa: E402

from common import dates, model, sheets, text  # noqa: E402

FIELDS = ("id", "kind", "category", "district", "age", "tags")

# В таблице теги пишутся во множественном числе: «мастер-классы, бесплатно».
# Категория хранится в единственном, поэтому для тегов её нужно перевести.
_TAG_FORMS = {
    "мастер-класс": "мастер-классы",
    "лекция": "лекции",
    "концерт": "концерты",
    "квартирник": "квартирники",
    "спектакль": "спектакли",
    "выставка": "выставки",
    "экскурсия": "экскурсии",
    "событие": "события",
    "фестиваль": "фестивали",
    "ярмарка": "ярмарки",
    "игра": "игры",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="", help="только указанный источник")
    args = ap.parse_args()

    client = gspread.service_account(filename=str(sheets.CREDENTIALS))
    client.set_timeout(sheets.SHEETS_TIMEOUT)
    book = client.open(sheets.SHEET_NAME)
    ws = book.worksheet(sheets.DATA_TAB)
    values = ws.get_all_values()
    header = [str(h).strip() for h in values[0]]
    idx = {h: i for i, h in enumerate(header)}

    existing_ids = {
        r[idx["id"]].strip() for r in values[1:]
        if len(r) > idx["id"] and r[idx["id"]].strip()
    }

    plan: list[tuple[int, str, str, list[tuple[str, str]]]] = []
    for n, row in enumerate(values[1:], start=2):
        row = row + [""] * (len(header) - len(row))
        source = row[idx["source"]].strip()
        if args.only and source != args.only:
            continue
        if source != "Вручную":
            continue
        title = row[idx["title"]].strip()
        url = row[idx["source_url"]].strip()
        date_raw = row[idx["date_raw"]].strip()
        raw = row[idx["text_raw"]].strip()

        new_values = []
        if not row[idx["id"]].strip():
            new_id = model.make_id(source, url, title)
            if new_id not in existing_ids:
                existing_ids.add(new_id)
                new_values.append(("id", new_id))

        if not row[idx["kind"]].strip() and date_raw:
            kind = dates.parse_period(date_raw).kind
            if kind and kind != "unknown":
                new_values.append(("kind", kind))

        category = row[idx["category"]].strip()
        if not category:
            guess = model._category_from_tags(row[idx["tags"]].strip(), title) or "событие"
            new_values.append(("category", guess))
            category = guess

        if not row[idx["district"]].strip():
            district = (
                text.guess_district(row[idx["venue"]], row[idx["address"]])
                or text.guess_district(raw, strict=True)
            )
            if district:
                new_values.append(("district", district))


        if not row[idx["tags"]].strip() and category:
            form = _TAG_FORMS.get(category, category)
            free = row[idx["is_free"]].strip().upper() == "TRUE"
            tags = form + ", бесплатно" if free else form
            new_values.append(("tags", tags))

        if new_values:
            plan.append((n, title, source, new_values))

    counts = Counter(field for _n, _t, _s, items in plan for field, _v in items)
    print(f"строк к правке: {len(plan)}")
    print("по полям:", dict(counts))
    for n, title, _source, items in plan:
        changes = "; ".join(f"{k}={v!r}" for k, v in items)
        print(f"  строка {n}: {title[:48]:50} | {changes}")

    if not args.apply:
        print("режим просмотра: таблица не изменена")
        return 0

    for n, _title, _source, items in plan:
        for field, value in items:
            ws.update_cell(n, idx[field] + 1, value)
    print(f"записано строк: {len(plan)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

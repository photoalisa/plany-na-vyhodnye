"""Приводит гео, флаг «за городом» и район к одному правилу.

Правило: район — только у Новосибирска; если гео другой город области, флаг
«за городом» стоит, а район пустой. Скрипт смотрит на фактическую площадку и
адрес и показывает, где поля расходятся. Ничего не удаляет и не трогает
остальные колонки.

    python scripts/fix_geo.py            # только показать
    python scripts/fix_geo.py --apply    # записать
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import sheets, text  # noqa: E402


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    store = sheets.SheetStore(use_google=True)
    if store.sheet is None:
        print("[-] Нет доступа к таблице")
        return 2

    rows = store.rows
    idx = {c: i for i, c in enumerate(rows[0])}
    status_col = idx["status"]

    body: list[dict] = []
    for row_idx, row in enumerate(rows[1:], start=2):
        if not row or not row[0].strip():
            continue
        if (row[status_col] or "").strip() != "active":
            continue

        def cell(name: str) -> str:
            col = idx[name]
            return (row[col] if len(row) > col else "").strip()

        venue, address = cell("venue"), cell("address")
        geo = cell("geo_area")
        district = cell("district")
        outside = cell("is_outside_city").upper() == "TRUE"

        # Город берём из того, что видно: площадка и адрес. Пустое гео тоже
        # пересчитываем — иначе событие области снова станет Новосибирском.
        real = geo or text.guess_area(venue, address)
        if not real:
            continue
        want_outside = real != "Новосибирск"

        updates = {}
        if geo != real:
            updates["geo_area"] = real
        if outside != want_outside:
            updates["is_outside_city"] = "TRUE" if want_outside else "FALSE"
        # Район у области означал бы район Новосибирска — это та самая подмена.
        if want_outside and district:
            updates["district"] = ""

        if not updates:
            continue
        print(f"\n{row[0]} | {cell('source')} | {cell('title')[:52]}")
        print(f"   {venue[:58]} | {address[:40]}")
        for name, value in updates.items():
            print(f"   {name}: {cell(name)!r} -> {value!r}")
        for name, value in updates.items():
            body.append({
                "range": f"{sheets._col_letter(idx[name] + 1)}{row_idx}",
                "values": [[value]],
            })

    print(f"\nстрок к правке: {len({b['range'][1:] for b in body})}, ячеек: {len(body)}")
    if not apply:
        print("[i] Это предпросмотр. Повтори с --apply, чтобы записать.")
        return 0
    for start in range(0, len(body), 50):
        store.sheet.batch_update(body[start:start + 50], value_input_option="USER_ENTERED")
    print("[+] записано")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Отчёт качества источника: что парсер отдал за прогон и где просел.

Считает обязательные поля по контракту парсеров, короткие заголовки, повторы
внутри источника и срабатывания запасных селекторов. Печатает строку в лог и
складывает короткий JSON в out/runs/<дата>/, чтобы сломанный источник было
видно по файлу, а не по всему run.log.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from common import selectors

REQUIRED = ("title", "date_raw", "source_url")
SHORT_TITLE = 5
RUNS_DIR = Path("out/runs")

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "j", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "ju", "я": "ja",
}


def slug(name: str) -> str:
    out = "".join(_TRANSLIT.get(ch, ch) for ch in name.lower())
    out = re.sub(r"[^a-z0-9]+", "-", out).strip("-")
    return out or "source"


def _empty(value) -> bool:
    return not str(value or "").strip()


def check(
    source: str,
    rows: list[dict],
    *,
    expect_min: int = 0,
    write: bool = True,
) -> list[dict]:
    """Посчитать показатели, напечатать строку и сохранить артефакт.

    Возвращает те же строки, чтобы вызывать прямо из fetch().
    """
    fallbacks = selectors.take_fallbacks()

    by_field = {field: sum(1 for r in rows if _empty(r.get(field))) for field in REQUIRED}
    short = sum(
        1 for r in rows
        if len(str(r.get("title") or "").strip()) < SHORT_TITLE
    )
    keys: set[tuple[str, str]] = set()
    duplicates = 0
    for r in rows:
        key = (
            str(r.get("title") or "").strip().lower(),
            str(r.get("date_raw") or "").strip().lower(),
        )
        if key in keys:
            duplicates += 1
        keys.add(key)
    kinds: dict[str, int] = {}
    for r in rows:
        kind = str(r.get("kind_hint") or "?")
        kinds[kind] = kinds.get(kind, 0) + 1

    verdict = "ok"
    problems: list[str] = []
    missing = sum(by_field.values())
    if not rows:
        verdict = "fail"
        problems.append("ни одной строки")
    elif expect_min and len(rows) < expect_min:
        verdict = "warn"
        problems.append(f"строк {len(rows)} при обычных {expect_min}")
    if missing:
        verdict = "fail" if verdict == "fail" else "warn"
        fields = ", ".join(f"{k}: {v}" for k, v in by_field.items() if v)
        problems.append(f"пустые обязательные поля ({fields})")
    if short:
        verdict = "warn" if verdict == "ok" else verdict
        problems.append(f"коротких заголовков {short}")
    if duplicates:
        verdict = "warn" if verdict == "ok" else verdict
        problems.append(f"повторов {duplicates}")
    if fallbacks:
        verdict = "warn" if verdict == "ok" else verdict
        problems.append("запасные селекторы: " + "; ".join(
            f"{label} {pair}" for label, pair in fallbacks.items()
        ))

    tail = "" if verdict == "ok" else " | " + ", ".join(problems)
    print(f"  [q] {source}: строк {len(rows)}, пустых {missing}, "
          f"дублей {duplicates}, запасных {len(fallbacks)}{tail}")

    if write:
        payload = {
            "source": source,
            "date": date.today().isoformat(),
            "verdict": verdict,
            "rows": len(rows),
            "missing": by_field,
            "short_titles": short,
            "duplicates": duplicates,
            "kinds": kinds,
            "fallbacks": fallbacks,
            "titles": [str(r.get("title") or "")[:120] for r in rows[:10]],
        }
        path = RUNS_DIR / date.today().isoformat() / f"{slug(source)}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    return rows

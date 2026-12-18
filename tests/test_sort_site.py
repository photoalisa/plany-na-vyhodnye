"""Порядок карточек в каталоге: дни выходных, время, постоянные в конце.

    python tests/test_sort_site.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.build_site import sort_key  # noqa: E402


def ev(title: str, kind: str, days: list[str], time: str = "") -> dict:
    return {"title": title, "kind": kind, "days": days, "time": time}


ITEMS = [
    ev("Воскресенье разовое", "one_time", ["sun"], "12:00"),
    ev("Постоянная с временем", "permanent", ["sat", "sun"], "10:00"),
    ev("Суббота длительная", "long_term", ["sat"], "09:00"),
    ev("Оба дня выставка", "long_term", ["sat", "sun"], "11:00"),
    ev("Воскресенье каждое", "recurring", ["sun"], "11:00"),
    ev("Суббота без времени", "one_time", ["sat"], ""),
    ev("Суббота разовая", "one_time", ["sat"], "10:00"),
    ev("Суббота каждую", "recurring", ["sat"], "13:00"),
    ev("Постоянная без времени", "permanent", ["sat", "sun"], ""),
    ev("Оба дня без времени", "long_term", ["sat", "sun"], ""),
]

EXPECTED = [
    "Суббота длительная",
    "Суббота разовая",
    "Суббота каждую",
    "Суббота без времени",
    "Воскресенье каждое",
    "Воскресенье разовое",
    "Оба дня выставка",
    "Оба дня без времени",
    "Постоянная с временем",
    "Постоянная без времени",
]


def check() -> int:
    got = [item["title"] for item in sorted(ITEMS, key=sort_key)]
    errors = 0
    for pos, (want, actual) in enumerate(zip(EXPECTED, got), start=1):
        ok = want == actual
        if not ok:
            errors += 1
        print(f"{'ok  ' if ok else 'FAIL'} {pos:2}. {actual}")
    if len(got) != len(EXPECTED):
        errors += 1
        print(f"FAIL длина: получилось {len(got)}, ожидалось {len(EXPECTED)}")
    print(f"итого: событий {len(ITEMS)}, ошибок {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check())

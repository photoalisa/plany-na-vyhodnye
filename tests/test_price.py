"""Проверка разбора цены.

    python tests/test_price.py

Раньше шаблон не требовал валюту, поэтому в цену попадали годы, юбилеи,
сантиметры и телефоны: «1947», «80», «150-летие», «223–25–52». Эти случаи
зафиксированы, чтобы правило не откатилось.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.text import parse_price, price_label  # noqa: E402

# (текст, ожидаемая цена, ожидаемый флаг «бесплатно»)
CASES = [
    ("Выставка посвящена 95-летнему юбилею школы", "", False),
    ("Экспозиция рассказывает о 1947 годе", "", False),
    ("Здание построено в 2008 году", "", False),
    ("Почти 100 работ юных художников", "", False),
    ("Зимний дворик достигает 80 сантиметров в ширину", "", False),
    ("К 150-летию архитектора", "", False),
    ("Справки по тел. 223–25–52", "", False),
    ("6+", "", False),
    ("Вход 300 рублей", "300 руб", False),
    ("Стоимость: 350 рублей", "350 руб", False),
    ("Билет от 250", "250 ₽", False),
    ("300/400 руб.", "300/400 руб.", False),
    ("от 500 ₽", "от 500 ₽", False),
    ("Бесплатно", "Бесплатно", True),
    ("вход свободный", "Бесплатно", True),
    ("Вход свободный. Новогодние каникулы — время не только для отдыха", "Бесплатно", True),
    ("Бесплатно только для детей", "Бесплатно только для детей", False),
    ("Вход платный", "Вход платный", False),
]

# Что не должно попадать в карточку после нормализации.
LABELS = [
    ("1947", ""),
    ("350", ""),
    ("6", ""),
    ("300 рублей", "300 ₽"),
    ("500 / 400 ₽", "500 / 400 ₽"),
    ("Бесплатно", "Бесплатно"),
    ("", ""),
]


def check() -> int:
    errors = 0
    for blob, price, free in CASES:
        got_price, got_free = parse_price(blob)
        ok = "ok  " if (got_price == price and got_free == free) else "FAIL"
        if ok == "FAIL":
            errors += 1
        print(f"{ok} {blob[:44]:46} цена={got_price!r:20} бесплатно={got_free}")

    print()
    for raw, expected in LABELS:
        got = price_label(raw)
        ok = "ok  " if got == expected else "FAIL"
        if ok == "FAIL":
            errors += 1
        print(f"{ok} нормализация {raw!r:16} -> {got!r}")

    print(f"итого: случаев {len(CASES) + len(LABELS)}, ошибок {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check())

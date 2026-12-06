"""Проверка разбора цены со страницы события.

    python tests/test_price_page.py

Правило: ценой становится только сумма рядом с валютой или словом «билет»,
«вход», «стоимость», «цена». Даты, число мест и телефоны ценой не считаются.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.pricepage import from_text  # noqa: E402

# (текст страницы, ожидаемая цена, ожидаемый флаг «бесплатно»)
CASES = [
    ("Билеты 6 декабря в 19:00, приходите", "", False),
    ("В зале всего 300 мест", "", False),
    ("Справки по телефону 223 25 52", "", False),
    ("Вход 300 рублей", "300 ₽", False),
    ("Стоимость билета: 350 руб.", "350 ₽", False),
    ("Цена от 250 ₽, школьникам скидка", "от 250 ₽", False),
    ("Билеты 300/400 ₽", "300 / 400 ₽", False),
    ("Взрослый билет 600–1000 ₽", "600–1000 ₽", False),
    ("Вход свободный", "Бесплатно", True),
    ("Посещение бесплатное для всех", "Бесплатно", True),
    ("Бесплатно для школьников, взрослым 300 ₽", "300 ₽", False),
    ("Бесплатно по Пушкинской карте", "", False),
    ("Экспозиция открыта с 1947 года", "", False),
    ("Выставка к 150-летию архитектора", "", False),
    ("Вход 6+", "", False),
    # Сумма рядом, но это не вход на событие.
    ("Участие в этно-мастерской платное – 1000 рублей.", "", False),
    ("Кол-во человек Стоимость 1 000 Я согласен на обработку персональных данных", "", False),
    ("Купить билет на выставку. Стоимость билетов — 200 руб., для школьников 100 руб.", "200 ₽", False),
    ("Стоимость посещения Входной билет: от 70 до 120 рублей.", "70–120 ₽", False),
]

FAILED = []


def main() -> int:
    for text, price, free in CASES:
        got_price, got_free, _ = from_text(text)
        ok = got_price == price and got_free == free
        mark = "ok " if ok else "FAIL"
        print(f"{mark} {text[:60]!r} → {got_price!r} / {got_free}"
              + ("" if ok else f"  (ждали {price!r} / {free})"))
        if not ok:
            FAILED.append((text, price, free, got_price, got_free))

    print()
    if FAILED:
        print(f"Провалено: {len(FAILED)} из {len(CASES)}")
        return 1
    print(f"Все {len(CASES)} случаев прошли")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

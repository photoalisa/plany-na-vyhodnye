"""Оффлайн-проверка разбора адресов парсера Kassir.ru.

    python tests/test_kassir.py

Сеть не нужна: проверяются адреса с запятой перед номером дома, адрес в
обратном порядке и выдача адреса из JSON-LD страницы площадки.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bs4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from parsers import kassir  # noqa: E402


def check() -> int:
    errors = 0

    def ok(condition: bool, message: str) -> None:
        nonlocal errors
        print(("ок   " if condition else "FAIL ") + message)
        if not condition:
            errors += 1

    cases = [
        ("г. Новосибирск, ул. Ленина, 10а", "ул. Ленина, 10а"),
        ("Новосибирск, ул Ленина, 10а", "ул. Ленина, 10а"),
        ("Новосибирск, пр-кт Димитрова, 7", "пр-кт Димитрова, 7"),
        ("Новосибирск, ул Каменская, 32", "ул. Каменская, 32"),
        ("Новосибирск, Красный проспект, 167", "Красный проспект, 167"),
    ]
    for raw, expected in cases:
        actual = kassir._find_address(raw)
        ok(actual == expected, f"{raw!r} -> {actual!r}")

    ld_html = """
    <html><body>
      <script type="application/ld+json">
      {"@graph": [{"@type": "Event", "location": {"address": "Новосибирск, ул Каменская, 32"}}]}
      </script>
    </body></html>
    """
    soup = bs4.BeautifulSoup(ld_html, "html.parser")
    ok(kassir._page_address(soup) == "ул. Каменская, 32",
       "адрес площадки берётся из JSON-LD")

    visible_html = """
    <html><body>
      <p>Бар Standup Room</p>
      <p class="mt-1 text-pretty">г. Новосибирск, ул. Ленина, 10а</p>
    </body></html>
    """
    soup = bs4.BeautifulSoup(visible_html, "html.parser")
    ok(kassir._page_address(soup) == "ул. Ленина, 10а",
       "адрес площадки берётся из видимого текста")

    no_address = """
    <html><body>
      <script type="application/ld+json">
      {"@graph": [{"location": {"address": "Бар Нюра"}}]}
      </script>
      <span>Красный проспект</span>
    </body></html>
    """
    soup = bs4.BeautifulSoup(no_address, "html.parser")
    ok(kassir._page_address(soup) == "",
       "без номера дома адрес не подставляется")

    print(f"\nИтог: ошибок {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check())

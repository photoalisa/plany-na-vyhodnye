"""Оффлайн-проверка парсера Дома Серого Журавля.

    python tests/test_greycrane.py

Сеть не нужна: проверяются разбор расписания Tilda, выборка только ближайших
выходных, цены и возраста с главной, афиша и описание со страницы показа
Qtickets, а также итоговая нормализация через common.model.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import model, validate  # noqa: E402
from parsers import greycrane  # noqa: E402

MAIN_HTML = """
<html><body>
  <p class="vb-ufelh-offer__eyebrow">Механический спектакль по мифологии Алтая | 6+</p>
  <div class="vb-ufelh-offer__newyear">
    <p class="vb-ufelh-offer__newyear-eyebrow">Новогодняя мистерия • 16 декабря 2026 — 10 января 2027</p>
    <p>В Новый год — с новыми впечатлениями! На время праздников особняк 1912 года превратится в портал в мир древних сказаний.</p>
  </div>
  <div class="vb-ufelh-offer__price">
    <p class="vb-ufelh-offer__price-value">Цена билета 1500 ₽</p>
    <p class="vb-ufelh-offer__price-value">Семейный билет 2800 ₽</p>
  </div>
  <div class="vb-ufelh-offer__schedule-wrap">
    <a class="vb-ufelh-offer__schedule-link" href="https://qtickets.ru/show/1042798">
      <span class="vb-ufelh-offer__schedule-date">18 декабря, пятница, <strong>Новогодняя мистерия!</strong></span>
      <span class="vb-ufelh-offer__schedule-time">16:00, 19:00</span>
    </a>
    <a class="vb-ufelh-offer__schedule-link" href="https://qtickets.ru/show/1042800">
      <span class="vb-ufelh-offer__schedule-date">19 декабря, суббота, <strong>Новогодняя мистерия!</strong></span>
      <span class="vb-ufelh-offer__schedule-time">11:00, 15:00, 18:00</span>
    </a>
    <a class="vb-ufelh-offer__schedule-link" href="https://qtickets.ru/show/1042804">
      <span class="vb-ufelh-offer__schedule-date">20 декабря, воскресенье, <strong>Новогодняя мистерия!</strong></span>
      <span class="vb-ufelh-offer__schedule-time">11:00, 15:00, 18:00</span>
    </a>
    <a class="vb-ufelh-offer__schedule-link" href="https://qtickets.ru/show/1042934">
      <span class="vb-ufelh-offer__schedule-date">26 декабря, суббота, <strong>Новогодняя мистерия!</strong></span>
      <span class="vb-ufelh-offer__schedule-time">11:00, 15:00, 18:00</span>
    </a>
    <a class="vb-ufelh-offer__schedule-link" href="https://qtickets.ru/show/1034889">
      <span class="vb-ufelh-offer__schedule-date">12 января, вторник (есть льготные билеты)</span>
      <span class="vb-ufelh-offer__schedule-time">16:00, 18:00</span>
    </a>
  </div>
</body></html>
"""

SHOW_HTML = """
<html><head>
  <meta name="description" content="В Новый год с новыми впечатлениями! Приглашаем в самобытное театральное пространство Новосибирска.">
  <meta property="og:image" content="https://cdn.qtickets.tech/thumbs/647938_445_0_0_0_auto_90_3b5ac30a.jpg">
</head><body></body></html>
"""


def check() -> int:
    errors = 0

    def ok(condition: bool, message: str) -> None:
        nonlocal errors
        print(("ок   " if condition else "FAIL ") + message)
        if not condition:
            errors += 1

    today = date(2026, 12, 18)
    ok(greycrane._parse_date("19 декабря, суббота", today) == date(2026, 12, 19),
       "19 декабря без года разбирается в 2026 год")
    ok(greycrane._parse_date("12 января, вторник", today) == date(2027, 1, 12),
       "12 января в декабрьском расписании переносится на 2027 год")
    ok(greycrane._parse_date("2 января 2027, суббота", today) == date(2027, 1, 2),
       "явный 2027 год не перезаписывается")

    events, soup = greycrane._parse_schedule(MAIN_HTML, today)
    ok(len(events) == 2, f"на 19–20 декабря берутся 2 показа (получено {len(events)})")
    ok([e["date_raw"] for e in events] == ["19.12.2026", "20.12.2026"],
       "даты показов 19 и 20 декабря")
    ok(events[0]["time_text"] == "11:00, 15:00, 18:00",
       "время показов перечислено через запятую")
    ok(events[0]["source_url"] == "https://qtickets.ru/show/1042800",
       "ссылка ведёт на билетную страницу показа")
    ok(events[0]["title"] == "Новогодняя мистерия «Легенда о Каменном острове»",
       "заголовок новогодней программы")
    ok(events[0]["venue"] == "Дом Серого Журавля"
       and events[0]["address"] == "ул. Иркутская, 32"
       and events[0]["district"] == "Железнодорожный",
       "площадка, адрес и район")

    price, age, desc = greycrane._main_meta(soup)
    ok("1500" in price and "2800" in price, "цена и семейный билет взяты с главной")
    ok(age == "6+", f"возраст 6+ ({age!r})")
    ok("Новый год" in desc, "описание новогодней программы с главной")

    show_desc, show_image = greycrane._show_meta(SHOW_HTML)
    ok("В Новый год" in show_desc, "описание со страницы показа")
    ok(show_image.startswith("https://cdn.qtickets.tech/"), "афиша со страницы показа")

    def fake_get(url: str, **kwargs) -> str:
        if url == greycrane.BASE:
            return MAIN_HTML
        if "qtickets.ru/show/" in url:
            return SHOW_HTML
        return ""

    with patch.object(greycrane.http, "get_text", side_effect=fake_get), \
            patch.object(greycrane.quality, "check", side_effect=lambda name, rows, **kw: rows):
        fetched = greycrane._collect(today)

    ok(len(fetched) == 2, "fetch/_collect возвращает два события выходных")
    first = model.make_event(**fetched[0])
    ok(first["date_start"] == "2026-12-19" and first["date_end"] == "2026-12-19",
       "дата события нормализуется в ISO")
    ok(first["time_text"] == "11:00, 15:00, 18:00", "время сохраняется в карточке")
    ok(first["price_text"] == "1500 ₽" and not first["is_free"],
       "цена 1500 ₽, не бесплатно")
    ok(first["age"] == "6+", "возраст 6+ в карточке")
    ok(first["district"] == "Железнодорожный" and first["geo_area"] == "Новосибирск",
       "география: Новосибирск, Железнодорожный район")
    ok(first["category"] == "спектакль" and first["kind"] == "one_time",
       "категория и вид события")
    ok(not validate.validate(first, check_image=False),
       "событие проходит валидацию без ошибок")
    ok(validate.classify(first["source_url"])[0] == "allowed",
       "ссылка на qtickets.ru в белом списке")
    ok(validate.classify(first["image_url"])[0] == "allowed",
       "афиша cdn.qtickets.tech в белом списке")

    with patch.object(greycrane.http, "get_text", return_value=""):
        ok(greycrane._collect(today) == [], "недоступный сайт даёт пустой список")

    print(f"итого: случаев 20, ошибок {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check())

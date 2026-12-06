import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "scripts"))
import build_site as b

rows = [
    {
        "source": "ЦК19", "title": "Выставка «Свет»", "text_short": "Выставка современной живописи.",
        "date_start": "2026-11-07", "date_end": "2026-11-08", "kind": "выставка", "time_text": "12:00",
        "venue": "ЦК19", "address": "ул. Свердлова, 13", "district": "Центр", "category": "выставка",
        "price_text": "от 300 ₽", "is_free": "нет", "source_url": "https://example.org/e1",
        "image_url": "https://example.org/i1.jpg", "status": "active", "is_child_friendly": "да",
        "age": "6+", "geo_area": "Центр", "open_days": "",
    },
    {
        "source": "Парки", "title": "Прогулка в парке", "text_short": "",
        "date_start": "2026-11-07", "date_end": "", "time_text": "", "venue": "", "address": "",
        "district": "", "category": "прогулка", "price_text": "", "is_free": "да",
        "source_url": "https://example.org/e2", "image_url": "", "status": "active",
        "is_child_friendly": "", "age": "", "geo_area": "", "open_days": "",
    },
    {
        "source": "Музей", "title": "Концерт «Осень»", "text_short": "Камерный концерт.",
        "date_start": "2026-11-08", "date_end": "", "time_text": "19:00", "venue": "Музей",
        "address": "", "district": "", "category": "концерт", "price_text": "300–500 ₽",
        "is_free": "", "source_url": "https://example.org/e3", "image_url": "", "status": "active",
        "is_child_friendly": "", "age": "12+", "geo_area": "", "open_days": "",
    },
]

evs = b.events_from_rows(rows)
data = json.loads(b.json_ld(evs, "Тестовая страница"))
items = data["itemListElement"]

print("событий:", len(items))
for it in items:
    print(it["name"], "|", ", ".join(sorted(k for k in it if k not in ("@type", "name"))))

checks = []


def check(condition, message):
    checks.append((bool(condition), message))


check(items[0]["eventStatus"] == "https://schema.org/EventScheduled", "eventStatus есть у всех")
check(items[0].get("description"), "description заполняется")
check(items[0]["organizer"]["name"] == "ЦК19", "organizer = площадка")
check(items[0]["offers"] == {
    "@type": "Offer", "price": 300, "priceCurrency": "RUB",
    "availability": "https://schema.org/InStock", "url": "https://example.org/e1",
}, "цена одной цифрой — Offer")
check(items[1]["offers"]["price"] == 0, "бесплатное событие — price 0")
check(items[1]["location"]["name"] == "Новосибирск", "без площадки подставляется город")
check(items[1]["organizer"]["name"] == "Парки", "организатор — источник, если нет площадки")
check(items[2]["offers"]["@type"] == "AggregateOffer", "диапазон — AggregateOffer")
check(items[2]["offers"]["lowPrice"] == 300 and items[2]["offers"]["highPrice"] == 500, "границы диапазона")
check(items[2]["location"]["name"] == "Музей", "location из площадки")

failed = [m for ok, m in checks if not ok]
print()
for ok, m in checks:
    print(("OK   " if ok else "FAIL ") + m)
print()
print("итог: " + ("все проверки пройдены" if not failed else f"провалено {len(failed)}"))
sys.exit(1 if failed else 0)

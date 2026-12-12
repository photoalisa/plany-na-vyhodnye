"""Две организации на Timepad: Музей этнографии детства и мастерская «Поток».

Ленты устроены одинаково, разбор общий (`common.timepad.fetch_org`), поэтому
это один источник на две организации: различаются адрес ленты и площадка.
Так же сделано у «Карты мира» и ГПНТБ, только там по одной организации на файл.

Адреса в ленте не отдаются: район выводится из описания карточки, адрес
подставляется со страницы события при обогащении.
"""

from __future__ import annotations

from common import quality, timepad

ORGS: list[tuple[str, str]] = [
    ("https://child-museum.timepad.ru", "Музей этнографии детства"),
    ("https://potok-tvorchestva.timepad.ru", "Комьюнити-мастерская «Поток»"),
]


def fetch() -> list[dict]:
    events: list[dict] = []
    for base, venue in ORGS:
        events += timepad.fetch_org(base, source="Таймпад", venue=venue, address="")
    return quality.check("Таймпад", events)

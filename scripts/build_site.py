"""Сборка сайта «Планы на выходные | Новосибирск» без Node.js.

Читает таблицу событий (data/events.csv или out/nsk_weekend.csv) и собирает
готовый статический сайт в dist/:

    index.html              каталог на ближайшие выходные
    besplatno/              бесплатно
    s-detmi/                с детьми
    s-zhivotnymi/           с животными (s-sobakoy/ — редирект)
    progulki-i-priroda/     прогулки и природа
    za-gorodom/             за городом
    404.html                страница «не найдено»
    sitemap.xml, robots.txt
    assets/style.css, assets/app.js, placeholder.svg

Запуск:
    python scripts/build_site.py
    python scripts/build_site.py --date 2026-11-07   # собрать под другую неделю
    python scripts/build_site.py --csv out/nsk_weekend.csv --out dist
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common import articles as articles_store  # noqa: E402
from common import dates as date_rules  # noqa: E402
from common import sheets as sheets_store  # noqa: E402
from common.address import postal_address  # noqa: E402
from common.closures import ClosureStore  # noqa: E402

# Публичный адрес сайта: он попадает в canonical, sitemap.xml и robots.txt.
# Пока домен не подключён, сайт живёт на GitHub Pages по этому адресу; при
# переезде на свой домен адрес меняется одной строкой (или флагом --site-url).
SITE_URL = "https://photoalisa.github.io/plany-na-vyhodnye"

# Версия статики для обхода кэша браузера: GitHub Pages отдаёт style.css/app.js
# с долгим кэшем без версии в URL, поэтому после правки CSS/JS посетители
# неделями видели старую версию. Число меняется при каждой сборке.
BUILD_VERSION = datetime.now().strftime("%Y%m%d%H%M")
SITE_NAME = "Планы на выходные · Новосибирск"

# Что писать вместо цены, когда источник её не отдаёт. Одна формулировка на
# весь сайт: раньше в карточках встречались «Цена на сайте», пустая строка и
# «Уточняйте», и понять, платное событие или нет, было нельзя.
PRICE_UNKNOWN = "Цена на сайте"

# Ссылка на Яндекс-Форму для «Сообщить об ошибке» и «Предложить событие».
# Пока пусто — кнопки на сайте не выводятся.
FORM_URL = "https://forms.yandex.ru/u/6ae5f9844a052dc8658c5088"

# Счётчик посещений GoatCounter: без cookie и без персональных данных, поэтому
# согласие посетителя не требуется. Код сайта — поддомен, который выдаётся при
# регистрации на goatcounter.com (например «plany-nsk»). Пока пусто — скрипт
# на сайт не попадает.
GOATCOUNTER_SITE = "plany-nsk"
DEFAULT_CSV = Path("data/events.csv")
FALLBACK_CSV = Path("out/nsk_weekend.csv")

# Готовые файлы, которые просто копируются в сборку: картинка превью для
# соцсетей и всё, что положат сюда вручную.
STATIC_DIR = ROOT / "static"


def og_image_name() -> str:
    """Имя файла превью для текущего выпуска.

    Адрес картинки меняется вместе с выпуском, чтобы Telegram и другие
    соцсети не брали старую картинку из кэша по постоянному /og.png.
    """
    window = CURRENT_WINDOW
    if window.slug:
        return f"og-{window.slug}.png"
    return f"og-{window.start.isoformat()}.png"


def og_image_url() -> str:
    return f"{SITE_URL}/{og_image_name()}"


MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]
MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

FILTERS = [
    ("free", "Бесплатно", "besplatno",
     "Бесплатные мероприятия в Новосибирске на выходные",
     "Куда сходить в Новосибирске бесплатно в субботу и воскресенье: выставки, "
     "лекции, концерты и прогулки без билета. Список обновляется каждую неделю."),
    ("child", "С детьми", "s-detmi",
     "Куда пойти с детьми в Новосибирске на выходные",
     "События Новосибирска, куда можно прийти с ребёнком: выставки, мастер-классы, "
     "спектакли и прогулки. Возраст и цена указаны в карточке."),
    ("dog", "С животными", "s-zhivotnymi",
     "Куда пойти с животными в Новосибирске",
     "События и места, куда можно прийти с питомцем: прогулки, парки, городские "
     "площадки и встречи. Проверяем, что животное действительно пустят."),
    ("nature", "Прогулки и природа", "progulki-i-priroda",
     "Прогулки и природа в Новосибирске на выходные",
     "Парки, набережные, Берёзовая роща, музеи природы и выставки о природе: "
     "куда пойти гулять в субботу и воскресенье."),
    ("outside", "За городом", "za-gorodom",
     "Куда съездить за город из Новосибирска на один день",
     "Пригород и область на выходные: Бердск, Кольцово, Академгородок, Сузун. "
     "Всё, что можно посетить за один день и вернуться вечером."),
]


# --------------------------------------------------------------------- данные
def events_from_rows(rows: list[dict]) -> list[dict]:
    """Сырые строки таблицы → события, готовые к выводу.

    Публикуем только активные строки с разрешённой ссылкой: если домен попал
    в запрещённые или ждёт проверки, карточка на сайт не идёт, даже когда
    статус в таблице остался `active`.
    """
    from common import validate

    ready, blocked = [], []
    for row in rows:
        if (row.get("status") or "active") != "active":
            continue
        status, _reason, host = validate.classify((row.get("source_url") or "").strip())
        if status != "allowed":
            blocked.append(f"{host or '—'} ({status})")
            continue
        ready.append(norm_event(row))
    if blocked:
        unique = sorted(set(blocked))
        print(f"[i] Не публикую строк с непроверенной ссылкой: {len(blocked)} "
              f"({', '.join(unique[:4])}{'…' if len(unique) > 4 else ''})")
    return ready


def load_events(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"Нет файла {path}. Сначала запустите парсер или check.py")
    with path.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return events_from_rows(rows)


def load_from_sheet(name: str, creds: str, tab: str | None = None) -> list[dict]:
    """Читает события прямо из Google-таблицы."""
    rows = sheets_store.read_table(name=name, creds=creds, tab=tab)
    return events_from_rows(rows)


def save_rows_cache(rows: list[dict], path: Path) -> None:
    """Кладём прочитанное из таблицы в CSV — пригодится офлайн и для истории."""
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    header = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"[+] Снимок таблицы сохранён: {path} ({len(rows)} строк)")


def truthy(value: str) -> bool:
    return str(value or "").strip().upper() in {"TRUE", "1", "YES", "ДА"}


def parse_date(value: str) -> date | None:
    try:
        return datetime.strptime((value or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def norm_event(row: dict) -> dict:
    start = parse_date(row.get("date_start", ""))
    end = parse_date(row.get("date_end", "")) or start
    return {
        "title": (row.get("title") or "").strip(),
        "text": (row.get("text_short") or row.get("text_raw") or "").strip(),
        "url": (row.get("source_url") or "").strip(),
        "image": (row.get("image_url") or "").strip() if truthy(row.get("image_ok", "")) else "",
        "start": start,
        "end": end,
        "kind": row.get("kind") or "one_time",
        "time": (row.get("time_text") or "").strip(),
        "venue": (row.get("venue") or "").strip(),
        "address": (row.get("address") or "").strip(),
        "district": (row.get("district") or "").strip(),
        "area": (row.get("geo_area") or "Новосибирск").strip(),
        "price": (row.get("price_text") or "").strip(),
        "age": (row.get("age") or "").strip(),
        "open_days": (row.get("open_days") or "").strip(),
        "category": (row.get("category") or "").strip(),
        "source": (row.get("source") or "").strip(),
        "flags": {
            "free": truthy(row.get("is_free", "")),
            "child": truthy(row.get("is_child_ok", "")),
            "dog": truthy(row.get("is_dog_ok", "")),
            "nature": truthy(row.get("is_nature", "")),
            "outside": truthy(row.get("is_outside_city", "")),
        },
    }


def weekend_of(today: date) -> tuple[date, date]:
    wd = today.weekday()
    if wd == 5:
        sat = today
    elif wd == 6:
        sat = today - timedelta(days=1)
    else:
        sat = today + timedelta(days=5 - wd)
    return sat, sat + timedelta(days=1)


def on_issue(ev: dict, window=None, today: date | None = None) -> bool:
    """Пересекается ли событие с окном выпуска и ещё не закончилось."""
    window = window or CURRENT_WINDOW
    today = today or CURRENT_TODAY
    if ev["kind"] == "permanent" and not ev["start"]:
        return True
    if not ev["start"]:
        return False
    end = ev["end"] or ev["start"]
    return ev["start"] <= window.end and end >= max(window.start, today)


def open_weekdays(ev: dict) -> set[int] | None:
    """Дни недели, когда событие доступно, из поля open_days.

    None означает «ограничений нет»: большинство площадок работает все дни,
    а вот музей с выходным в воскресенье должен попасть только на субботу.
    """
    raw = (ev.get("open_days") or "").strip()
    if not raw:
        return None
    return {int(ch) for ch in re.findall(r"\d", raw)}


def days_of(ev: dict, window=None) -> list[date]:
    """Даты окна, когда событие реально доступно."""
    window = window or CURRENT_WINDOW
    start = ev["start"]
    if ev["kind"] == "permanent" or not start:
        return list(window.days)
    end = ev["end"] or start
    return [d for d in window.days if start <= d <= end]


def event_bounds(ev: dict, window=None) -> tuple[str, str]:
    """Когда событие начинается и заканчивается — в формате для браузера."""
    window = window or CURRENT_WINDOW
    raw_days = ev.get("days") or [d.isoformat() for d in window.days]
    dates = sorted(date.fromisoformat(d) for d in raw_days)
    first, last = dates[0], dates[-1]

    times = re.findall(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", ev.get("time") or "")
    if not times:
        return (f"{first.isoformat()}T00:00:00+07:00",
                f"{last.isoformat()}T23:59:00+07:00")

    sh, sm = int(times[0][0]), int(times[0][1])
    eh, em = int(times[-1][0]), int(times[-1][1])
    minutes = eh * 60 + em + (60 if len(times) == 1 else 0)
    end_day = last
    if minutes >= 24 * 60:
        end_day, minutes = last + timedelta(days=1), minutes % (24 * 60)
    return (f"{first.isoformat()}T{sh:02d}:{sm:02d}:00+07:00",
            f"{end_day.isoformat()}T{minutes // 60:02d}:{minutes % 60:02d}:00+07:00")


# --------------------------------------------------------------------- разметка
def esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение после числа: 1 событие, 2 события, 5 событий."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


_SENTENCE_STOP = re.compile(r"[.!?…](?=\s)")
_ABBREV_TAIL = re.compile(r"(?:\b[а-яёa-z]{1,2}|\bсм|\bдр|\bруб|\bтыс)\.$", re.IGNORECASE)


def cut_text(value: str, limit: int = 240) -> str:
    """Обрезка карточки по границе предложения, а не по середине слова.

    Раньше текст резался ровно на 240-м знаке, и карточка музея
    заканчивалась обрывком вроде «…ксерокопии его пи».

    Точку внутри сокращения («к. 19 в.», «г. Искитима») и точку внутри
    кавычек («Искитим. Вехи истории») за конец предложения не считаем.
    """
    value = (value or "").strip()
    if len(value) <= limit:
        return value

    window = value[: limit + 60]
    cut = -1
    for match in _SENTENCE_STOP.finditer(window):
        before = window[: match.start() + 1]
        if before.count("«") != before.count("»"):
            continue
        if _ABBREV_TAIL.search(before):
            continue
        if match.end() >= 80:
            cut = match.end()
    if cut > 0:
        return window[:cut].strip()

    space = value.rfind(" ", 0, limit)
    return value[: space if space > 0 else limit].rstrip(" ,;:—-") + "…"


def date_label(ev: dict, weekend: bool = True) -> str:
    """Дата в карточке по реальным дням окна."""
    time_part = f", {ev['time']}" if ev["time"] else ""
    days = (ev.get("days") or []) if weekend else []
    if ev["kind"] == "permanent":
        if ev.get("category") == "экскурсия":
            return "постоянно" + (f", {ev['time']}" if ev["time"] else "")
        return "постоянная экспозиция"
    if not ev["start"]:
        return "дата уточняется"
    if ev["kind"] == "recurring":
        if days:
            ds = [date.fromisoformat(d) for d in days]
            wd = {d.weekday() for d in ds}
            if wd == {5}:
                return "каждую субботу" + time_part
            if wd == {6}:
                return "каждое воскресенье" + time_part
            if wd and wd <= {5, 6}:
                return "каждые выходные" + time_part
            if len(ds) >= 5:
                return "ежедневно" + time_part
            return "по расписанию" + time_part
        return ("по выходным" if getattr(CURRENT_WINDOW, "kind", "weekend") == "weekend" else "по расписанию") + time_part

    if days:
        ds = sorted(date.fromisoformat(d) for d in days)
        if len(ds) == 1:
            d = ds[0]
            return f"{d.day} {MONTHS[d.month - 1]}, {WEEKDAYS[d.weekday()]}{time_part}"
        if ds[0].month == ds[-1].month:
            return f"{ds[0].day}–{ds[-1].day} {MONTHS[ds[-1].month - 1]}{time_part}"
        return f"{ds[0].day} {MONTHS[ds[0].month - 1]} – {ds[-1].day} {MONTHS[ds[-1].month - 1]}{time_part}"

    if not ev["end"] or ev["end"] == ev["start"]:
        return f"{ev['start'].day} {MONTHS_SHORT[ev['start'].month - 1]}, {WEEKDAYS[ev['start'].weekday()]}"
    return f"{ev['start'].day} {MONTHS_SHORT[ev['start'].month - 1]} – {ev['end'].day} {MONTHS_SHORT[ev['end'].month - 1]}"


def sort_key(ev: dict):
    """Дата первого доступного дня → время → название; постоянные в конце."""
    days = ev.get("days") or []
    title = ev.get("title") or ""
    time_text = ev.get("time") or "99:99"
    if ev.get("kind") == "permanent":
        return ("9999", 0, time_text, title)
    # Совместимость со старыми тестами/данными, где дни записаны как sat/sun.
    if any(d in ("sat", "sun") for d in days):
        if "sat" in days and "sun" not in days:
            return ("0000", 0, time_text, title)
        if "sun" in days and "sat" not in days:
            return ("0001", 0, time_text, title)
        return ("0002", 0, time_text, title)
    if days:
        ds = sorted(days)
        return (ds[0], 1 if len(ds) > 1 else 0, time_text, title)
    return ("9998", 0, time_text, title)


def _poster_html(ev: dict) -> str:
    """Подложка карточки, пока нет афиши: число и месяц или «постоянно»."""
    start = ev.get("start")
    if start:
        return (
            '<span class="card__poster" aria-hidden="true">'
            f'<span class="card__poster-day">{start.day}</span>'
            f'<span class="card__poster-mon">{MONTHS_SHORT[start.month - 1]}</span>'
            '</span>'
        )
    note = "постоянно" if ev.get("kind") == "permanent" else "событие"
    return ('<span class="card__poster" aria-hidden="true">'
            f'<span class="card__poster-note">{note}</span></span>')


def card_html(ev: dict, weekend: bool = True) -> str:
    img = ev["image"]
    # Афиши с чужих CDN грузятся медленно и иногда не приходят вовсе. Пока
    # картинки нет, в кадре стоит типографская подложка с числом и месяцем —
    # она читается как намеренная, а не как пустое место. Загрузившаяся
    # картинка закрывает её классом has-photo.
    poster = _poster_html(ev)
    image_html = (
        f'<img src="{esc(img)}" alt="{esc(ev["title"])}" loading="lazy" width="640" height="480" '
        f'onload="this.parentElement.classList.add(\'has-photo\')" '
        f'onerror="this.remove()">'
        if img else ""
    )
    meta = [date_label(ev, weekend)]
    # За городом района города нет — вместо него показываем населённый пункт,
    # иначе по карточке не понять, что событие в Сузуне, а не в Новосибирске.
    place = ev["district"]
    if ev["flags"]["outside"] and ev["area"] not in ("", "Новосибирск"):
        place = ev["area"]
        # «Сузун · МТК «Сузун-завод»» — масло масляное: населённый пункт уже
        # есть в названии площадки.
        if place.lower() in ev["venue"].lower():
            place = ""
    if place:
        meta.append(place)
    # Название площадки показываем целиком: обрезка по длине прятала
    # «Искитимский городской историко-художественный музей» и читатель не
    # понимал, куда ехать. Многоточие — только для совсем длинных названий.
    venue = ev["venue"]
    if len(venue) > 70:
        venue = venue[:67].rstrip(" ,.-–—") + "…"
    if venue:
        meta.append(venue)
    # Дата и место идут двумя строками со значками: в одну строку они
    # срастались в «21 ноября · Октябрьский · ГПНТБ СО РАН» и читались как
    # одно длинное предложение.
    place_line = " · ".join(meta[1:])
    meta_html = (f'<span class="card__meta-row">{ICON_CALENDAR}'
                 f'<span>{esc(meta[0])}</span></span>')
    if place_line:
        meta_html += (f'<span class="card__meta-row card__meta-row--muted">{ICON_PIN}'
                      f'<span>{esc(place_line)}</span></span>')
    attrs = " ".join(f'data-{k}="{str(v).lower()}"' for k, v in ev["flags"].items())
    day_attr = f' data-days="{" ".join(ev.get("days") or [])}"' if ev.get("days") else ""
    # data-end — конец события по часам посетителя: по нему браузер скрывает
    # прошедшее, чтобы в воскресенье вечером не висели субботние концерты.
    end_attr = f' data-end="{ev["ends_at"]}"' if ev.get("ends_at") else ""
    start_attr = f' data-start="{ev["starts_at"]}"' if ev.get("starts_at") else ""
    price = ev["price"] or ("Бесплатно" if ev["flags"]["free"] else PRICE_UNKNOWN)
    # Возрастная маркировка (436-ФЗ) — рядом с ценой, чтобы была видна сразу.
    if ev.get("age"):
        price = f"{price} · {ev['age']}"
    # Участники теста не понимали, что ссылка уводит на чужой сайт: подписываем
    # переход словами и значком внешней ссылки.
    # Ссылка ведёт не всегда на сайт организатора: это может быть группа во
    # «ВКонтакте», билетный сервис или другой агрегатор. Поэтому говорим
    # «страница источника», не обещая, кто именно её ведёт.
    link_label = ("Подробнее на странице источника "
                  "<span aria-hidden=\"true\">↗</span>")
    open_hint = f"Открыть страницу источника: {ev['title']}"
    return f"""
<article class="card" {attrs}{day_attr}{end_attr}{start_attr} data-district="{esc(ev['district'])}" data-geo="{esc(ev['area'])}">
  <a class="card__media" href="{esc(ev['url'])}" target="_blank" rel="noopener nofollow" title="{esc(open_hint)}" tabindex="-1" aria-hidden="true">
    {poster}
    {image_html}
  </a>
  <div class="card__body">
    <p class="card__meta">{meta_html}</p>
    <h3 class="card__title">{esc(ev['title'])}</h3>
    <p class="card__text">{esc(cut_text(ev['text']))}</p>
    <button class="card__more" type="button" hidden>Показать полностью</button>
    <p class="card__price">{esc(price)}</p>
    <a class="card__link" href="{esc(ev['url'])}" target="_blank" rel="noopener nofollow">{link_label}</a>
    {report_link()}
  </div>
</article>"""


def chips_html(active: str = "", events: list[dict] | None = None,
               skip: frozenset = frozenset()) -> str:
    """Фильтры — настоящие ссылки: по ним ходят поисковики, а JS гасит переход.

    Кнопкой их делать нельзя: страницы подборок (/besplatno/ и остальные)
    тогда ниоткуда не linked, и в индексе их не будет.

    Пустые подборки на главной не показываем: в ноябре «С животными» — это
    гарантированно пустая страница, и кликать по ней незачем. Сама страница
    остаётся (ссылки не ломаются) и закрыта от индексации.
    """
    buttons = []
    for key, label, slug, *_ in FILTERS:
        if key in skip:
            continue
        if events is not None and key != active:
            if not any(ev["flags"].get(key) for ev in events):
                continue
        # Чип — переключатель, а не ссылка на текущую страницу.
        current = ' aria-current="true"' if key == active else ""
        buttons.append(
            f'<a class="chip" href="/{slug}/" data-filter="{key}"{current}>{label}</a>'
        )
    return "".join(buttons)


def day_chips_html() -> str:
    window = CURRENT_WINDOW
    all_label = "Оба дня" if window.kind == "weekend" else "Все дни"
    parts = [f'<button class="chip" data-day="all" aria-pressed="true">{all_label}</button>']
    if window.is_holidays:
        parts.append('<button class="chip" data-day="near" aria-pressed="false" hidden>Сегодня и завтра</button>')
    for d in window.days:
        if window.kind == "weekend" and len(window.days) == 2:
            label = "Суббота" if d.weekday() == 5 else "Воскресенье"
        else:
            label = f"{d.day} {MONTHS_SHORT[d.month - 1]}"
        parts.append(f'<button class="chip" data-day="{d.isoformat()}" data-date="{d.isoformat()}" aria-pressed="false">{label}</button>')
    return "".join(parts)


def area_names(events: list[dict]) -> list[str]:
    """Населённые пункты области: сам Новосибирск сюда не входит."""
    return sorted({e["area"] for e in events
                   if e["area"] and e["area"] != "Новосибирск"})


def _picker_html(name: str, label: str, options: list[tuple[str, str]], aria: str) -> str:
    """Раскрывающийся список с чекбоксами: мест может быть несколько."""
    items = "".join(
        f'<label class="picker__item"><input type="checkbox" value="{esc(v)}">'
        f"<span>{esc(t)}</span></label>"
        for v, t in options
    )
    return (
        f'<details class="picker" data-picker="{name}">'
        f'<summary class="chip picker__btn" aria-label="{esc(aria)}">'
        f'<span data-picker-label>{esc(label)}</span></summary>'
        f'<div class="picker__menu">{items}'
        '<button type="button" class="chip picker__reset" data-picker-reset>Сбросить</button>'
        "</div></details>"
    )


def district_select_html(events: list[dict]) -> str:
    """Районы города. «Весь Новосибирск» отсекает область, не сужая до района."""
    districts = sorted({e["district"] for e in events if e["district"]})
    if not districts:
        return ""
    options = [("city", "Весь Новосибирск")] + [(d, d) for d in districts]
    return _picker_html("district", "Все районы", options, "Районы Новосибирска")


def area_select_html(events: list[dict], default_label: str = "Область") -> str:
    """Населённые пункты области — то, что человек ищет в фильтре «За городом».

    Подпись «Область», а не «За городом»: рядом стоит чип с таким же названием,
    и две одинаковые подписи с разным поведением путают.
    """
    areas = area_names(events)
    if len(areas) < 2:
        return ""
    return _picker_html("area", default_label, [(n, n) for n in areas],
                        "Населённые пункты области")


def json_ld(events: list[dict], page_name: str) -> str:
    def _offers(ev: dict):
        import re as _re

        common = {
            "priceCurrency": "RUB",
            "availability": "https://schema.org/InStock",
            "url": ev["url"],
        }
        if ev["flags"]["free"]:
            return {"@type": "Offer", "price": 0, **common}
        raw = ev["price"]
        if not raw:
            return None
        nums = []
        for chunk in _re.findall(r"\d[\d\s]{0,6}", raw):
            digits = _re.sub(r"\D", "", chunk)
            if not digits:
                continue
            value = int(digits)
            if 0 < value < 100000:
                nums.append(value)
        if not nums:
            return None
        is_range = len(nums) >= 2 and (_re.search(r"[–—]", raw) or " до " in raw.lower())
        if is_range:
            return {"@type": "AggregateOffer", "lowPrice": min(nums), "highPrice": max(nums), **common}
        return {"@type": "Offer", "price": nums[0], **common}

    items = []
    for ev in events[:20]:
        item = {
            "@type": "Event",
            "name": ev["title"],
            "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
            "eventStatus": "https://schema.org/EventScheduled",
        }
        # Даты для схемы — те же, что видит браузер: со смещением +07:00.
        # Иначе Rich Results получает то дату без времени, то обрезанный период.
        if ev.get("starts_at"):
            item["startDate"] = ev["starts_at"]
        elif ev["start"]:
            item["startDate"] = ev["start"].isoformat()
        if ev.get("ends_at"):
            item["endDate"] = ev["ends_at"]
        elif ev["end"]:
            item["endDate"] = ev["end"].isoformat()
        if ev["text"]:
            item["description"] = cut_text(ev["text"], 240)
        if ev["venue"] or ev["address"]:
            item["location"] = {
                "@type": "Place",
                "name": ev["venue"] or ev["address"],
                "address": postal_address(ev["address"], ev["area"]),
            }
        else:
            item["location"] = {
                "@type": "Place",
                "name": ev["area"] or "Новосибирск",
                "address": postal_address("", ev["area"]),
            }
        org_name = ev["venue"] or ev["source"]
        if org_name:
            item["organizer"] = {"@type": "Organization", "name": org_name}
        offer = _offers(ev)
        if offer:
            item["offers"] = offer
        if ev["image"]:
            item["image"] = ev["image"]
        items.append(item)
    return json.dumps(
        {"@context": "https://schema.org", "@type": "ItemList", "name": page_name, "itemListElement": items},
        ensure_ascii=False,
    )


def report_link() -> str:
    """Кнопка «Сообщить об ошибке» на карточке (однополевая Яндекс Форма)."""
    if not FORM_URL:
        return ""
    return (f'<a class="card__report" href="{esc(FORM_URL)}" '
            f'target="_blank" rel="noopener nofollow">Сообщить об ошибке</a>')


def offer_link() -> str:
    if not FORM_URL:
        return ""
    return f'<a href="{esc(FORM_URL)}" target="_blank" rel="noopener nofollow">Предложить событие</a>'


# Значки в мета-строке карточки: календарь для даты, метка для места.
# Контурные, 16 px, цвет наследуют от строки, поэтому работают и в тёмной теме.
ICON_CALENDAR = (
    '<svg class="card__icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" '
    'focusable="false"><rect x="2.2" y="3.4" width="11.6" height="10.2" rx="2" fill="none" '
    'stroke="currentColor" stroke-width="1.3"/><path d="M2.2 6.6h11.6M5.4 2.1v2.4M10.6 2.1v2.4" '
    'fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>'
)
ICON_PIN = (
    '<svg class="card__icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" '
    'focusable="false"><path d="M8 14.3s4.6-4.2 4.6-7.5A4.6 4.6 0 0 0 3.4 6.8c0 3.3 4.6 7.5 4.6 7.5z" '
    'fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>'
    '<circle cx="8" cy="6.7" r="1.65" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>'
)


def offer_block(placement: str = "intro") -> str:
    """Строка-приглашение прислать событие.

    На компьютере блок стоит рядом с описанием выпуска: там он не мешает
    и виден сразу. На телефоне то же место занимает первый экран, поэтому
    блок уезжает под список, к тем, кто уже посмотрел афишу. Разметка
    выводится дважды с разными идентификаторами: переставлять один блок
    средствами CSS нельзя, а скрывать его в разметке нельзя тем более.
    """
    if not FORM_URL:
        return ""
    after = placement == "after"
    section_class = "offer offer--after" if after else "offer offer--intro"
    title_id = "offer-title-after" if after else "offer-title"
    return f"""
  <section class="{section_class}" aria-labelledby="{title_id}">
    <div class="offer__text">
      <h2 id="{title_id}">Знаете хорошее место?</h2>
      <p>Расскажите о событии, которого нет в каталоге: проверим и поставим.</p>
    </div>
    <a href="{esc(FORM_URL)}" target="_blank" rel="noopener nofollow">Предложить событие</a>
  </section>"""


def counter_html() -> str:
    """Счётчик GoatCounter: ставим только когда заполнен код сайта."""
    code = GOATCOUNTER_SITE.strip()
    if not code:
        return ""
    return (f'<script data-goatcounter="https://{code}.goatcounter.com/count" '
            'async src="https://gc.zgo.at/count.js"></script>')


def stats_note() -> str:
    """Строка про статистику: выводим только когда счётчик действительно стоит."""
    if not GOATCOUNTER_SITE.strip():
        return ""
    return ("<br>Статистика посещений — GoatCounter: без cookie, без идентификаторов "
            "посетителя и без хранения IP, только обезличенные счётчики.")


# Роботы, которым сайт открыт намеренно: поисковики и ИИ-сервисы, которые
# приводят людей из ответов на вопросы «куда сходить в Новосибирске».
SEARCH_BOTS = ("YandexBot", "YandexAdditional", "Googlebot", "Bingbot", "Mail.RU_Bot",
               "Applebot")
# Claude-SearchBot добавлен отдельно: у Anthropic поиск и обучение разведены,
# и в ответах Claude участвует именно он.
AI_BOTS = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot",
           "Claude-User", "PerplexityBot", "Perplexity-User", "Google-Extended", "CCBot",
           "meta-externalagent", "Amazonbot", "Applebot-Extended")


def robots_txt() -> str:
    lines = ["# Открыто всем: сайт некоммерческий, скрывать нечего.", "",
             "User-agent: *", "Allow: /", ""]
    lines.append("# Поисковые роботы")
    for bot in SEARCH_BOTS:
        lines += [f"User-agent: {bot}", "Allow: /", ""]
    lines.append("# Роботы ИИ-сервисов: читать и цитировать можно")
    for bot in AI_BOTS:
        lines += [f"User-agent: {bot}", "Allow: /", ""]
    lines.append(f"Sitemap: {SITE_URL}/sitemap.xml")
    return "\n".join(lines) + "\n"


def llms_txt(events: list[dict], articles: list | None = None) -> str:
    """Короткое описание проекта для ИИ-краулеров и людей."""
    pages = [
        ("", ("Каталог на новогодние каникулы — события с 31 декабря по 10 января"
              if CURRENT_WINDOW.is_holidays else
              "Каталог на ближайшие выходные — все события субботы и воскресенья")),
        ("besplatno/", "Бесплатно — без билета"),
        ("s-detmi/", "С детьми — можно прийти с ребёнком"),
        ("s-zhivotnymi/", "С животными — куда пускают с питомцем"),
        ("progulki-i-priroda/", "Прогулки и природа"),
        ("za-gorodom/", "За городом"),
    ]
    lines = [
        f"# {SITE_NAME}",
        "",
        f"> Афиша Новосибирска на {'новогодние каникулы' if CURRENT_WINDOW.is_holidays else 'ближайшие выходные'}: выставки, лекции, концерты, "
        "прогулки. События собраны из открытых афиш музеев, библиотек и культурных "
        "центров, каталог пересобирается каждую неделю.",
        "",
        f"- Город: Новосибирск, Россия",
        f"- Период: {weekend_label(False)}",
        f"- Событий в каталоге сейчас: {len(events)}",
        "- Язык: русский",
        "- Обновление: раз в неделю",
        "",
        "## Страницы",
    ]
    for path, text in pages:
        lines.append(f"- [{text}]({SITE_URL}/{path})")
    if articles:
        lines += ["", "## Статьи"]
        for article in articles:
            lines.append(f"- [{article.h1}]({SITE_URL}/statyi/{article.slug}/): "
                         f"{article.description}")
    lines += [
        "",
        "## Что в карточке",
        "Дата и время, площадка и район, цена (минимальная, со словом «от»), "
        "возрастная маркировка по данным организатора, описание события и ссылка "
        "на страницу источника — сайт организатора, билетный сервис или сообщество, "
        "где указаны подробности.",
        "",
        "## Чего на сайте нет",
        "Сайт не продаёт билеты и не собирает персональные данные. Афиши не хранятся "
        "на сайте: изображения загружаются по ссылке источника. За достоверность "
        "события отвечает организатор.",
    ]
    return "\n".join(lines) + "\n"


def footer_html(articles_link: bool = False) -> str:
    """Общий подвал: одинаковый на каталоге, подборках и статьях."""
    link = '<a href="/statyi/">Статьи</a> · ' if articles_link else ""
    # Ссылка на корень: там рассказ о проекте, авторе и правилах. Без неё
    # каталог и описание проекта живут как два несвязанных адреса.
    about = '<a href="https://photoalisa.github.io/">О проекте</a> · '
    return f"""<footer>
    {about}{link}Сайт не просит персональные данные и не хранит афиши: изображения
    загружаются по ссылке источника. Карточка ведёт на страницу источника,
    где можно узнать подробности и купить билет. Ответственность за
    актуальность события несёт организатор. Возрастные ограничения — по
    данным организаторов, у остальных событий метки нет.
    <br>Афиши принадлежат организаторам и их правообладателям: по запросу
    удаляем. {offer_link()}{stats_note()}
  </footer>"""


def page_html(*, title: str, description: str, lead: str, events: list[dict],
              all_events: list[dict], path: str, active_filter: str = "",
              h1: str = "", show_filters: bool = True, canonical: str = "",
              noindex: bool = False, geo_select: bool = False,
              release: datetime | None = None) -> str:
    card_list = [card_html(ev) for ev in events]
    # Приглашение прислать событие стоит после первой карточки: человек уже
    # увидел, как выглядит афиша, но ещё не начал листать двести пятьдесят.
    offer_after = offer_block("after")
    if card_list and offer_after:
        cards = "\n".join(card_list[:1]) + "\n" + offer_after + "\n" + "\n".join(card_list[1:])
    else:
        cards = "\n".join(card_list)
    canonical_url = f"{SITE_URL}/{path}".rstrip("/") + ("/" if path else "/")
    canonical_url = canonical or canonical_url

    sr_heading = '  <h2 class="sr-only">События</h2>\n' if events else ""
    release_html = ""
    if release is not None:
        release_html = (
            f'  <p class="release"><time datetime="{release.date().isoformat()}">'
            f"{esc(release_label(release))}</time></p>\n"
        )

    # Сводка отвечает на вопрос «что тут есть» до первого экрана: человек видит
    # объём каталога и бесплатное, а не только заголовок. Считается из данных,
    # поэтому не расходится с карточками.
    summary_html = ""
    if path == "" and events:
        free = sum(1 for ev in events if ev["flags"].get("free"))
        shows = sum(1 for ev in events if ev.get("category") == "выставка")
        in_region = sum(1 for ev in events if ev["flags"].get("outside"))
        sep = "\u00a0· "
        summary_html = (
            f'  <p class="summary"><b>{len(events)}</b> '
            f"{plural(len(events), 'событие', 'события', 'событий')}{sep}из них "
            f'<b>{free}</b> бесплатных{sep}<b>{shows}</b> '
            f"{plural(shows, 'выставка', 'выставки', 'выставок')}{sep}"
            f'<b>{in_region}</b> в области</p>\n'
        )

    controls = ""
    if show_filters:
        # Дни и счётчик — первая строка, остальные фильтры — вторая: так на
        # телефоне сразу видно, что показано, и не приходится листать чипы.
        # «За городом» на главной — не чип, а список населённых пунктов
        # области: на главной это способ отобрать места, а не перейти на
        # подборку. На самой подборке /za-gorodom/ чип остаётся и подсвечен,
        # иначе страница выглядит обычным каталогом без включённого фильтра.
        skip = frozenset({"outside"}) if active_filter == "" else frozenset()
        if geo_select:
            places = area_select_html(all_events, default_label="Вся область")
        else:
            places = district_select_html(all_events) + area_select_html(all_events)
        controls = (
            '<div class="controls" data-open="false" data-active="false">'
            '<div class="controls__row controls__row--top">'
            + day_chips_html()
            # «Бесплатно» в верхней строке: на телефоне это самый частый фильтр,
            # держим его на виду. Такой же чип в шторке на телефоне скрыт,
            # иначе фильтр показывается дважды.
            + ('<a class="chip chip--top" href="/besplatno/" data-filter="free"'
               + (' aria-current="true"' if active_filter == "free" else '')
               + '>Бесплатно</a>')
            + f'<span class="count" role="status" aria-live="polite" aria-atomic="true">'
              f'<span data-count>{len(events)}</span></span>'
            + '<button class="filters-toggle" type="button" aria-expanded="false" '
              'aria-controls="filters-more" aria-label="Показать фильтры">'
              '<svg class="filters-toggle__icon" viewBox="0 0 24 24" width="20" height="20" fill="none" '
              'stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
              '<path d="M4 7h16M7 12h10M10 17h4"/></svg>'
              '<span class="filters-toggle__label">Фильтры</span>'
              '<svg class="filters-toggle__chevron" viewBox="0 0 24 24" width="14" height="14" fill="none" '
              'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" '
              'aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>'
              "</button>"
            + "</div>"
            '<div class="controls__row controls__row--more" id="filters-more">'
            + chips_html(active_filter, all_events, skip=skip)
            + places
            + '<button class="chip" data-reset>Сбросить</button>'
            + "</div>"
            "</div>"
        )

    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
{('<meta name="robots" content="noindex,follow">' if noindex else '')}
<link rel="canonical" href="{esc(canonical_url)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical_url)}">
<meta property="og:image" content="{esc(og_image_url())}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:locale" content="ru_RU">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#FBFAF7">
<link rel="stylesheet" href="/assets/style.css?v={BUILD_VERSION}">
<link rel="icon" href="/mark.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<script type="application/ld+json">{json_ld(events, title)}</script>
</head>
<body>
<a class="skip-link" href="#events">Перейти к содержимому</a>
<div class="wrap">
  <header class="top">
    {header_html()}
  </header>

  <main id="events">
  <div class="intro">
    <div class="intro__text">
  <h1>{esc(h1 or title)}</h1>
  <p class="lead">{esc(lead)}</p>
{summary_html}{release_html}
    </div>
  {offer_block()}
  </div>
  {controls}
  <p class="weekend-over" data-weekend-over hidden>
    <strong>{'Каникулы закончились.' if CURRENT_WINDOW.is_holidays else 'Эти выходные закончились.'}</strong> Пока показываем прошедшее.
  </p>

{sr_heading}  <div class="grid">{cards}</div>

  <p class="past" data-past hidden>
    <span data-past-label>Прошедшие события скрыты.</span>
    <button class="chip" data-past-toggle aria-pressed="false"></button>
  </p>

  <p class="empty">По этим фильтрам на выбранные дни ничего нет.
    <button class="chip" data-reset>Сбросить фильтры</button>
  </p>
  </main>

  <button class="to-top" type="button" data-to-top aria-label="Наверх" hidden>
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
  </button>
  {footer_html(articles_link=bool(ARTICLES))}
</div>
<script src="/assets/app.js?v={BUILD_VERSION}"></script>
{counter_html()}
</body>
</html>"""


def header_html() -> str:
    """Шапка: знак, название, город и дата выходных.

    Знак — пилон четвёртого моста, он же буква «Н»: узнаётся в 16 px и
    повторяется в иконке сайта, превью ссылок и карточках на главной.
    """
    return (
        '<a class="brand" href="/">'
        '<img class="brand__mark" src="/mark.svg" alt="" width="30" height="30">'
        '<span class="brand__text">'
        '<span class="brand__name">Планы на выходные</span>'
        '<span class="brand__city">Новосибирск и область</span>'
        "</span></a>"
        f'<span class="weekend">{esc(weekend_label(with_year=True))}</span>'
    )


def weekend_label(with_year: bool = False) -> str:
    window = CURRENT_WINDOW
    if window.kind == "holidays":
        return f"{window.label} {window.end.year}" if with_year else window.label
    sat, sun = window.start, window.end
    if sat.month == sun.month:
        label = f"{sat.day}–{sun.day} {MONTHS[sun.month - 1]}"
    else:
        label = f"{sat.day} {MONTHS[sat.month - 1]} – {sun.day} {MONTHS[sun.month - 1]}"
    # Год нужен в заголовке страницы: без него в выдаче не видно, свежий это
    # выпуск или карточка месячной давности.
    return f"{label} {sun.year}" if with_year else label


def fill_weekend(text: str) -> str:
    """Подставляет дату текущих выходных в текст статьи."""
    if not text:
        return text
    return (text.replace("{weekend_year}", weekend_label(with_year=True))
                .replace("{weekend}", weekend_label()))


def now_nsk() -> datetime:
    """Текущее время в Новосибирске.

    В Windows нет системной базы часовых поясов, поэтому zoneinfo может
    упасть; тогда берём фиксированный сдвиг UTC+7 — летнего времени в
    Новосибирске нет с 2014 года, разница круглый год одна.
    """
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Asia/Novosibirsk")).replace(tzinfo=None)
    except Exception:
        return datetime.now(timezone(timedelta(hours=7))).replace(tzinfo=None)


def release_label(moment: datetime) -> str:
    """«Выпуск от 9 ноября» — дата, на которую собран каталог."""
    return f"Выпуск от {moment.day} {MONTHS[moment.month - 1]}"


def human_date(iso: str) -> str:
    """«2026-11-06» → «6 ноября 2026»."""
    try:
        value = datetime.strptime((iso or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return ""
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def filter_slug(key: str) -> str:
    for item in FILTERS:
        if item[0] == key:
            return item[2]
    return ""


def article_live_block(article, events: list[dict]) -> str:
    """Живой блок: четыре актуальных события под тему статьи.

    Он и делает статью «свежей» в глазах поисковика: текст не меняется, а
    содержимое блока — каждую неделю.
    """
    key = article.filter
    matched = [ev for ev in events if not key or ev["flags"].get(key)]
    # Один источник часто отдаёт десяток событий со ссылкой на общую страницу.
    # В блоке такие строки выглядят как четыре ссылки в одно место, поэтому
    # сначала берём по одному событию на ссылку.
    subset: list[dict] = []
    seen_urls: set[str] = set()
    for ev in matched:
        url = ev.get("url") or ""
        if url and url in seen_urls:
            continue
        subset.append(ev)
        if url:
            seen_urls.add(url)
        if len(subset) == 4:
            break
    if not subset:
        return ""

    items = "".join(
        f'<li><a href="{esc(ev["url"])}" target="_blank" rel="noopener nofollow">'
        f'{esc(ev["title"])}</a> — {esc(date_label(ev))}</li>'
        for ev in subset
    )
    slug = filter_slug(key)
    more = (f'<a href="/{slug}/">Все события подборки</a>' if slug
            else '<a href="/">Все события</a>')
    return (
        '<section class="article__live">'
        f"<h2>{'Что идёт на новогодних каникулах' if CURRENT_WINDOW.is_holidays else 'Что идёт на этих выходных'}</h2>"
        f"<ul>{items}</ul>"
        f"<p>{more}</p>"
        "</section>"
    )


def article_json_ld(article) -> str:
    url = f"{SITE_URL}/statyi/{article.slug}/"
    article_data = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": article.h1,
        "description": article.description,
        "datePublished": article.date,
        "dateModified": article.updated or article.date,
        "inLanguage": "ru-RU",
        "author": {"@type": "Person", "name": "Алиса Спиридонова"},
        "publisher": {"@type": "Organization", "name": SITE_NAME, "url": f"{SITE_URL}/"},
        "image": og_image_url(),
        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
    }
    crumbs = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Главная", "item": f"{SITE_URL}/"},
            {"@type": "ListItem", "position": 2, "name": "Статьи", "item": f"{SITE_URL}/statyi/"},
            {"@type": "ListItem", "position": 3, "name": article.h1, "item": url},
        ],
    }
    return json.dumps([article_data, crumbs], ensure_ascii=False)


def article_page_html(article, events: list[dict], others: list) -> str:
    url = f"{SITE_URL}/statyi/{article.slug}/"
    body = articles_store.render_markdown(article.body)
    live = article_live_block(article, events)

    related = [a for a in others if a.slug != article.slug][:3]
    related_html = ""
    if related:
        links = "".join(
            f'<li><a href="/statyi/{esc(a.slug)}/">{esc(a.h1)}</a></li>' for a in related
        )
        related_html = (f'<section class="article__related"><h2>Читайте также</h2>'
                        f"<ul>{links}</ul></section>")

    updated = human_date(article.updated or article.date)
    meta = f'<p class="article__meta">Обновлено {esc(updated)}</p>' if updated else ""

    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(article.title)}</title>
<meta name="description" content="{esc(article.description)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="{esc(article.title)}">
<meta property="og:description" content="{esc(article.description)}">
<meta property="og:url" content="{esc(url)}">
<meta property="og:image" content="{esc(og_image_url())}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:locale" content="ru_RU">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#FBFAF7">
<link rel="stylesheet" href="/assets/style.css?v={BUILD_VERSION}">
<link rel="icon" href="/mark.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<script type="application/ld+json">{article_json_ld(article)}</script>
</head>
<body>
<a class="skip-link" href="#content">Перейти к тексту</a>
<div class="wrap">
  <header class="top">
    {header_html()}
  </header>

  <nav class="crumbs"><a href="/">Главная</a> · <a href="/statyi/">Статьи</a></nav>

  <main id="content">
  <article class="article">
    <h1>{esc(article.h1)}</h1>
    {meta}
    {body}
    {live}
    {related_html}
  </article>
  </main>

  {footer_html(articles_link=True)}
</div>
<script src="/assets/app.js?v={BUILD_VERSION}"></script>
{counter_html()}
</body>
</html>"""


def statyi_index_html(articles: list) -> str:
    """Список статей: точка входа для поисковика и для читателя."""
    items = "".join(
        f'<li><a href="/statyi/{esc(a.slug)}/">{esc(a.h1)}</a>'
        f"<p>{esc(a.description)}</p></li>"
        for a in articles
    )
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Статьи о том, как выбрать событие на выходные — Новосибирск</title>
<meta name="description" content="Как выбрать событие на выходные в Новосибирске: разборы форматов, советы по возрасту, цене и дороге.">
<link rel="canonical" href="{SITE_URL}/statyi/">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="Статьи — {esc(SITE_NAME)}">
<meta property="og:url" content="{SITE_URL}/statyi/">
<meta property="og:image" content="{esc(og_image_url())}">
<meta name="theme-color" content="#FBFAF7">
<link rel="stylesheet" href="/assets/style.css?v={BUILD_VERSION}">
<link rel="icon" href="/mark.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
</head>
<body>
<a class="skip-link" href="#content">Перейти к статьям</a>
<div class="wrap">
  <header class="top">
    {header_html()}
  </header>

  <nav class="crumbs"><a href="/">Главная</a> · Статьи</nav>

  <main id="content">
  <h1>Статьи</h1>
  <p class="lead">Как выбрать событие, а не листать двадцать вкладок.</p>
  <ul class="statyi">{items}</ul>
  </main>

  {footer_html(articles_link=False)}
</div>
<script src="/assets/app.js?v={BUILD_VERSION}"></script>
{counter_html()}
</body>
</html>"""


def build(rows: list[dict], out: Path, today: date, base: str = "",
          closures: ClosureStore | None = None) -> None:
    global CURRENT_WINDOW, CURRENT_TODAY, ARTICLES
    CURRENT_WINDOW = date_rules.issue_window(today)
    CURRENT_TODAY = today
    ARTICLES = articles_store.load_articles(ROOT / "content" / "articles")
    # Даты выходных в статьях не пишем руками: в тексте стоят {weekend} и
    # {weekend_year}, подставляются при сборке. Иначе статья про «эти выходные»
    # стареет через два дня, а из индекса не уходит.
    for article in ARTICLES:
        article.title = fill_weekend(article.title)
        article.h1 = fill_weekend(article.h1)
        article.description = fill_weekend(article.description)
        article.body = fill_weekend(article.body)
    release = now_nsk()
    base = base.rstrip("/")

    events = [e for e in events_from_rows(rows) if on_issue(e, CURRENT_WINDOW, today)]

    # Расписание площадки знает не каждый источник: у музея строка-первоисточник
    # приходит с open_days, а карточка агрегатора — без них. Иначе событие
    # висело бы в воскресенье у музея, закрытого по воскресеньям.
    venue_days: dict[str, str] = {}
    for ev in events:
        key = (ev.get("venue") or "").strip().lower()
        if key and ev.get("open_days"):
            venue_days.setdefault(key, ev["open_days"])
    for ev in events:
        if not ev.get("open_days"):
            ev["open_days"] = venue_days.get((ev.get("venue") or "").strip().lower(), "")

    # Площадка может не работать в один из выходных дней (санитарный день,
    # ремонт): такой день вычитаем, а если закрыты оба — событие не показываем.
    kept: list[dict] = []
    dropped = 0
    for ev in events:
        days = days_of(ev, CURRENT_WINDOW)

        # Площадка может работать не каждый день недели: музей с выходным в
        # воскресенье остаётся только в субботу, а закрытый в оба выходных
        # дня в каталог не попадает вовсе.
        allowed = open_weekdays(ev)
        if allowed is not None:
            days = [d for d in days if d.weekday() in allowed]

        if closures is not None:
            days = [d for d in days
                    if not closures.is_closed(ev.get("venue", ""), d)]
        ev["days"] = [d.isoformat() for d in days]
        if days:
            ev["starts_at"], ev["ends_at"] = event_bounds(ev, CURRENT_WINDOW)
            kept.append(ev)
        else:
            dropped += 1
    if dropped:
        print(f"[i] Скрыто по закрытию площадок: {dropped}")
    events = kept
    events.sort(key=sort_key)
    if not events:
        print("[!] На выбранный период нет событий — проверьте даты в таблице")

    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True)

    def local(content: str) -> str:
        """Пути вида /assets/… → с учётом подпапки на GitHub Pages.

        Сначала подставляем подпапку, затем заглушку: иначе «src="PLACEHOLDER"»
        превращается в двойной префикс /plany-na-vyhodnye/plany-na-vyhodnye/…
        и картинки-заглушки ломаются.
        """
        if base:
            content = content.replace('href="/', f'href="{base}/').replace('src="/', f'src="{base}/')
        content = content.replace("PLACEHOLDER",
                                  f"{base}/placeholder.svg" if base else "/placeholder.svg")
        return content

    (out / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (out / "assets" / "app.js").write_text(
        JS.replace("PLACEHOLDER", f"{base}/placeholder.svg" if base else "/placeholder.svg"),
        encoding="utf-8",
    )
    (out / "placeholder.svg").write_text(PLACEHOLDER_SVG, encoding="utf-8")

    if STATIC_DIR.exists():
        # Обходим вложенные папки: так в сборку попадают шрифты
        # (static/assets/fonts/…) и иконки, а не только файлы из корня.
        for extra in sorted(STATIC_DIR.rglob("*")):
            if extra.is_file():
                target = out / extra.relative_to(STATIC_DIR)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(extra.read_bytes())

    og_src = out / "og.png"
    if og_src.exists():
        shutil.copyfile(og_src, out / og_image_name())

    def write(rel: str, content: str) -> None:
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(local(content), encoding="utf-8")

    holiday = CURRENT_WINDOW.is_holidays
    write("index.html", page_html(
        title=(f"Куда пойти на новогодних каникулах в Новосибирске — {weekend_label(with_year=True)}"
               if holiday else
               f"Куда пойти на выходных в Новосибирске — {weekend_label(with_year=True)}"),
        description=("Афиша Новосибирска на новогодних каникулах с 31 декабря по 10 января: выставки, лекции, концерты "
                     "и прогулки. Адреса, ссылки на организаторов, есть бесплатные и для детей."
                     if holiday else
                     "Афиша Новосибирска на субботу и воскресенье: выставки, лекции, концерты "
                     "и прогулки. Адреса, ссылки на организаторов, есть бесплатные и для детей."),
        lead="Анонсы выставок, лекций, концертов и прогулок. Каждое событие ведёт на источник — там актуальная информация о мероприятии.",
        events=events, all_events=events, path="",
        # Дату выпуска показывает шапка: в заголовке она стояла второй раз
        # и на телефоне занимала строку, которую заголовок не возвращает.
        h1="Куда пойти на новогодних каникулах" if holiday else "Куда пойти на выходных",
        release=release,
    ))

    indexable: list[str] = []
    for key, label, slug, title, lead in FILTERS:
        subset = [e for e in events if e["flags"][key]]
        if subset:
            indexable.append(slug)
        write(f"{slug}/index.html", page_html(
            title=f"{title} — {weekend_label(with_year=True)}", description=lead, lead=lead,
            events=subset, all_events=events, path=f"{slug}/",
            active_filter=key, h1=title,
            geo_select=key == "outside",
            release=release,
            # пустую страницу не отдаём поисковикам: она ничего не даёт пользователю
            noindex=not subset,
        ))
        print(f"  /{slug}/ — {len(subset)} событий"
              + ("" if subset else " (пусто, закрыта от индексации)"))

    # Статьи: отдельные страницы /statyi/<slug>/ и оглавление /statyi/.
    if ARTICLES:
        for article in ARTICLES:
            write(f"statyi/{article.slug}/index.html",
                  article_page_html(article, events, ARTICLES))
            print(f"  /statyi/{article.slug}/ — статья")
        write("statyi/index.html", statyi_index_html(ARTICLES))
        print(f"  /statyi/ — статей: {len(ARTICLES)}")

    # Датированная статья про конкретные выходные переехала в постоянную рубрику:
    # старая страница стареет через два дня, а ссылки на неё уже разошлись.
    article_redirect = f"{base}/statyi/besplatno/" if base else "/statyi/besplatno/"
    write("statyi/besplatno-12-13-dekabrya/index.html", f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="robots" content="noindex,follow">
<meta http-equiv="refresh" content="0; url={article_redirect}">
<link rel="canonical" href="{SITE_URL}/statyi/besplatno/">
<title>Статья переехала</title></head>
<body><p>Статья переехала: <a href="/statyi/besplatno/">Бесплатно на выходных</a></p>
{counter_html()}</body></html>""")

    # Старый адрес «с собакой» — мягкий редирект на новую страницу,
    # чтобы не ломались уже сохранённые и проиндексированные ссылки.
    redirect_url = f"{base}/s-zhivotnymi/" if base else "/s-zhivotnymi/"
    write("s-sobakoy/index.html", f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0; url={redirect_url}">
<link rel="canonical" href="{SITE_URL}/s-zhivotnymi/">
<title>Страница переехала</title></head>
<body><p>Страница переехала: <a href="/s-zhivotnymi/">С животными</a></p>
{counter_html()}</body></html>""")
    write("404.html", page_html(
        title="Страница не найдена", description="Такой страницы нет.",
        lead="Кажется, этой страницы нет. Вернитесь в каталог событий на выходные.",
        events=[], all_events=events, path="404.html", show_filters=False,
        canonical=f"{SITE_URL}/404.html",
    ))

    urls = [""] + [f"{slug}/" for slug in indexable]
    today_iso = today.isoformat()
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemap.org/schemas/sitemap/0.9">'.replace(
                   "www.sitemap.org", "www.sitemaps.org")]
    for rel in urls:
        sitemap.append(f"  <url><loc>{SITE_URL}/{rel}</loc><lastmod>{today_iso}</lastmod>"
                       f"<changefreq>weekly</changefreq><priority>{'1.0' if not rel else '0.8'}</priority></url>")
    if ARTICLES:
        sitemap.append(f"  <url><loc>{SITE_URL}/statyi/</loc><lastmod>{today_iso}</lastmod>"
                       f"<changefreq>weekly</changefreq><priority>0.7</priority></url>")
        for article in ARTICLES:
            # lastmod статьи — дата её обновления, а не дата сборки: поисковик
            # должен видеть, что менялся именно текст.
            stamp = article.updated or article.date or today_iso
            sitemap.append(f"  <url><loc>{SITE_URL}/statyi/{article.slug}/</loc>"
                           f"<lastmod>{stamp}</lastmod>"
                           f"<changefreq>monthly</changefreq><priority>0.6</priority></url>")
    sitemap.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(sitemap), encoding="utf-8")
    (out / "robots.txt").write_text(robots_txt(), encoding="utf-8")
    (out / "llms.txt").write_text(llms_txt(events, ARTICLES), encoding="utf-8")

    pages_count = 7 + (len(ARTICLES) + 1 if ARTICLES else 0)
    print(f"[+] Готово: {out} — страниц {pages_count}, событий {len(events)}")
    if base:
        print(f"[+] Это версия для публикации: заливать содержимое {out} "
              f"в репозиторий (адрес {SITE_URL}/)")
    else:
        print(f"[!] Сборка без --base: только для локального просмотра "
              f"(python -m http.server --directory {out}). На GitHub её заливать нельзя — "
              f"стили и ссылки будут битыми.")


CSS = """
/* Шрифт лежит рядом с сайтом: без внешних запросов страница одинаково
   выглядит и открывается быстрее — важно для мобильных на слабом сигнале. */
@font-face{font-family:"Golos Text";font-style:normal;font-weight:400 900;font-display:swap;
  src:url("fonts/golos-text-cyrillic.woff2") format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:400 900;font-display:swap;
  src:url("fonts/golos-text-latin.woff2") format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,
  U+2074,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
:root{--bg:#FBFAF7;--ink:#14110F;--muted:#6B625A;--accent:#1F5E4B;--chip:#E8E2D6;--line:#E3DDD1;
  --media-bg:#F1EEE7;
  --font-display:"Golos Text",-apple-system,"Segoe UI",Roboto,sans-serif}
@media (prefers-color-scheme:dark){:root{--bg:#14110F;--ink:#F3EFE7;--muted:#A79E93;--accent:#7FC7A8;
  --chip:#242019;--line:#2E2822;--media-bg:#1F1B15}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 -apple-system,"Segoe UI",Roboto,sans-serif}
h1,h2,h3,.brand__name,.card__title{font-family:var(--font-display)}
.skip-link{position:absolute;left:-9999px;top:0;z-index:100;background:var(--accent);color:#fff;
  padding:10px 18px;border-radius:0 0 10px 0;font-size:14px;font-weight:600;text-decoration:none}
.skip-link:focus{left:0}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;
  clip:rect(0 0 0 0);white-space:nowrap;border:0}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.chip:focus-visible,a.chip:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.wrap{max-width:1120px;margin:0 auto;padding:24px 20px 64px}
header.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;
  border-bottom:1px solid var(--line);padding-bottom:16px}
.brand{display:inline-flex;align-items:center;gap:11px;text-decoration:none;color:var(--ink)}
.brand__mark{display:block;width:30px;height:30px;border-radius:7px}
.brand__text{display:flex;flex-direction:column;gap:3px}
.brand__name{font-size:16px;font-weight:600;letter-spacing:-.005em;line-height:1}
.brand__city{font-size:11px;font-weight:600;letter-spacing:.16em;text-transform:uppercase;
  color:var(--muted);line-height:1}
.weekend{color:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
h1{font-size:28px;line-height:1.2;margin:28px 0 6px}
h2{font-size:20px;margin:32px 0 12px}
.lead{color:var(--muted);margin:0 0 22px;max-width:62ch}
.release{color:var(--muted);font-size:13px;margin:-14px 0 18px}
.release time{font-variant-numeric:tabular-nums}
.summary{color:var(--muted);font-size:15px;margin:0 0 18px;font-variant-numeric:tabular-nums}
.summary b{color:var(--ink);font-weight:600}
.controls{position:sticky;top:0;background:var(--bg);padding:12px 0;z-index:5;
  display:flex;flex-direction:column;gap:8px;border-bottom:1px solid var(--line)}
.controls__row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.chip{border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:999px;
  padding:7px 14px;font-size:14px;cursor:pointer;font-family:inherit}
a.chip{display:inline-flex;align-items:center;text-decoration:none}
.chip[aria-pressed="true"],.chip[aria-current]{background:var(--accent);border-color:var(--accent);color:#fff}
/* Дубль «Бесплатно» в верхней строке: до воскресенья он не нужен и скрыт. */
.chip.chip--top{display:none}
select{border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:999px;
  padding:7px 12px;font-size:14px;font-family:inherit}
/* Место может быть не одно: районы и населённые пункты выбираются чекбоксами. */
.picker{position:relative}
.picker__btn{display:inline-flex;align-items:center;gap:6px}
.picker__btn::-webkit-details-marker{display:none}
.picker__btn::after{content:"";width:6px;height:6px;margin-left:2px;
  border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;
  transform:rotate(45deg) translateY(-1px);opacity:.6}
.picker[open] .picker__btn::after{transform:rotate(-135deg) translateY(-1px)}
.picker.is-set .picker__btn{border-color:var(--accent);color:var(--accent)}
.picker__menu{position:absolute;top:calc(100% + 6px);left:0;z-index:20;min-width:240px;
  max-width:min(320px,calc(100vw - 32px));max-height:min(60vh,360px);overflow:auto;
  background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:6px;
  box-shadow:0 12px 28px rgba(23,23,21,.14)}
.picker__item{display:flex;align-items:center;gap:8px;padding:9px 10px;border-radius:8px;
  font-size:14px;cursor:pointer}
.picker__item:hover{background:rgba(23,23,21,.05)}
.picker__item input{width:16px;height:16px;accent-color:var(--accent);flex:0 0 auto}
.picker__reset{margin:4px;font-size:13px}
/* На телефоне список раскрывается внутри шторки: абсолютное меню вылезало за экран. */
@media (max-width:640px){
  .picker[open]{flex:1 0 100%}
  .picker__menu{position:static;margin-top:8px;width:100%;max-width:none;
    box-shadow:none;max-height:50vh}
}
.count{margin-left:auto;color:var(--muted);font-size:14px}
/* Шторка фильтров. На широком экране все фильтры видны, поэтому кнопки нет;
   на телефоне она прячет лишние строки и оставляет дни, счётчик и себя. */
.filters-toggle{display:none;align-items:center;justify-content:center;gap:6px;
  border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:999px;
  padding:0 14px 0 12px;width:auto;min-width:44px;height:44px;font-family:inherit;cursor:pointer}
.filters-toggle__label{font-size:14px;font-weight:600;line-height:1}
/* Стрелка вниз подсказывает, что кнопка раскрывает строку фильтров.
   В открытом состоянии поворачивается вверх. */
.filters-toggle__chevron{flex:0 0 auto;transition:transform .18s ease}
.filters-toggle[aria-expanded="true"]{border-color:var(--accent);color:var(--accent)}
.filters-toggle[aria-expanded="true"] .filters-toggle__chevron{transform:rotate(180deg)}
@media (prefers-reduced-motion: reduce){
  .filters-toggle__chevron{transition:none}
}
/* На самых узких экранах подпись отдаём: с ней кнопка уезжает на отдельную
   строку, а иконка со стрелкой всё равно читается как «раскрыть». */
@media (max-width:345px){
  .filters-toggle{padding:0 9px;gap:1px}
  .filters-toggle__label{display:none}
}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:22px;margin-top:26px}
@keyframes gridFlash{from{opacity:.3}to{opacity:1}}
.grid--flash{animation:gridFlash .3s ease-out}
@media (prefers-reduced-motion: reduce){.grid--flash{animation:none}}
/* атрибут hidden должен побеждать display:flex у .card, иначе фильтры не скрывают карточки */
[hidden]{display:none !important}
.card{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--bg)}
/* Единый кадр 4:3: афиши приходят от организаторов разного размера, и без
   общей рамки сетка выглядит рваной. Картинка не обрезается (contain):
   на постерах бывает текст, который нельзя отрезать. */
.card__media{position:relative;display:block;background:var(--media-bg);aspect-ratio:4/3}
/* Картинка вынута из потока: иначе её собственная высота растягивала кадр
   и соотношение 4:3 не соблюдалось. */
.card__media img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;object-position:center}
/* Подложка кадра: пока афиша не пришла (чужой CDN медленный или отдал
   ошибку), в кадре стоит дата крупным числом. Загрузившаяся картинка
   закрывает подложку классом has-photo — иначе на постерах с полями
   просвечивали бы месяц и число. */
.card__poster{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
  justify-content:center;gap:2px;padding:8px;text-align:center;color:var(--accent);
  background:linear-gradient(155deg,#F8F4EB 0%,#EDE7DA 100%)}
.card__poster-day{font-size:clamp(34px,8vw,58px);line-height:.92;font-weight:650;letter-spacing:-.03em}
.card__poster-mon{font-size:12px;font-weight:600;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
.card__poster-note{font-size:12px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}
.card__media.has-photo .card__poster{display:none}
.card__body{padding:14px 16px 18px;display:flex;flex-direction:column;gap:8px;flex:1}
.card__meta{display:flex;flex-direction:column;gap:5px;margin:0}
.card__meta-row{display:flex;align-items:flex-start;gap:6px;font-size:13px;font-weight:600;
  color:var(--accent);line-height:1.35}
.card__meta-row--muted{color:var(--muted);font-weight:500}
.card__icon{flex:0 0 auto;margin-top:1px}
.card__title{margin:0;font-size:18px;line-height:1.28;letter-spacing:-.005em}
/* Описание события свёрнуто до трёх строк на любом экране: карточки в ряду
   одной высоты, а полный текст открывается кнопкой под ним. Высоту не
   растягиваем: пустая полоса под обрезанным текстом выглядела как дыра,
   поэтому цену и ссылку к низу прижимает margin-top:auto. */
.card__text{margin:0;font-size:15px;color:var(--muted);
  display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.card__text.is-open{display:block;overflow:visible;-webkit-line-clamp:unset}
/* Кнопка нужна только там, где текст не влезает: показывает её скрипт
   по замеру высоты. */
.card__more{display:inline-flex;align-items:center;align-self:flex-start;
  margin-top:2px;padding:4px 0;min-height:32px;
  border:0;background:none;color:var(--accent);font:inherit;font-size:14px;
  font-weight:600;text-decoration:underline;text-underline-offset:3px;cursor:pointer}
.card__more[hidden]{display:none}
.card__price{margin:auto 0 0;font-size:14px;font-weight:600}
/* Ссылка — цель для пальца: не меньше 44 px по высоте, иначе на телефоне
   в неё сложно попасть. */
.card__link{display:inline-flex;align-items:center;gap:6px;min-height:44px;
  font-size:14px;color:var(--accent);text-decoration:none}
.card__link:hover{text-decoration:underline}
.card__report{display:inline-block;font-size:13px;color:var(--muted);text-decoration:none;margin-top:2px}
.card__report:hover{text-decoration:underline}
/* прошедшее событие: видно, что оно было, но не путается с актуальным */
.card--past{opacity:.55}
.card--past .card__meta::after{content:" · уже прошло";color:var(--muted)}
.past{margin:20px 0 0;font-size:14px;color:var(--muted)}
.past .chip{margin-left:8px;font-size:13px;padding:5px 12px}
/* выходные кончились: пустая сетка без объяснения читается как поломка */
.weekend-over{margin:18px 0 0;padding:12px 16px;border:1px solid #E2DCCF;
  background:#F6F2E8;color:#3A3A34;font-size:14px;line-height:1.5}
.weekend-over strong{font-weight:600}
.empty{display:none;padding:40px 0;color:var(--muted)}
footer{margin-top:32px;color:var(--muted);font-size:13px}
/* Стрелка наверх: в каталоге больше двухсот карточек, и с середины списка
   до шапки приходится листать долго. Появляется после второго экрана. */
.to-top{position:fixed;right:14px;bottom:14px;z-index:40;display:inline-flex;
  align-items:center;justify-content:center;width:48px;height:48px;padding:0;
  border:1px solid var(--line);border-radius:50%;background:var(--bg);
  color:var(--accent);box-shadow:0 4px 16px rgba(20,17,15,.16);cursor:pointer}
.to-top[hidden]{display:none}
.to-top:hover{border-color:var(--accent)}
@media (min-width:1000px){.to-top{right:28px;bottom:28px}}
@media (max-width:640px){.grid{grid-template-columns:1fr}h1{font-size:24px}
  /* Шапка уже показывает бренд и дату, поэтому заголовок на телефоне
     не дублируем. Прячем визуально, но оставляем в разметке: без h1
     страница теряет структуру для поиска и скринридера. */
  .intro h1{position:absolute;width:1px;height:1px;margin:-1px;padding:0;
    overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
  /* На телефоне описание свёрнуто до двух строк: карточка занимает полтора
     экрана телефона. Кнопка «Показать полностью» уже включена базовыми
     стилями, здесь только уменьшаем высоту. */
  .card__text{-webkit-line-clamp:2}
  /* На телефоне ссылка выглядит кнопкой во всю ширину: видно, что она
     нажимается, и промахнуться сложнее. */
  .card__link{justify-content:center;width:100%;min-height:48px;margin-top:2px;
    border:1px solid var(--accent);border-radius:999px;font-size:15px;font-weight:600}
  /* Два списка мест на телефоне делят одну строку: по отдельности они
     растягивали фильтры на лишнюю сотню пикселей. */
  .controls__row select{flex:1 1 auto;min-width:0;min-height:44px}
  /* Шторка: в свёрнутом виде одна строка — дни, счётчик, кнопка. Если фильтры
     включены, под ней остаются только они и «Сбросить», чтобы было видно,
     почему выдача короткая. */
  .filters-toggle{display:inline-flex}
  /* В воскресенье «Субботы» в строке нет, и сразу за «Воскресеньем» встаёт
     «Бесплатно»: до шторки не надо раскрывать, чтобы отобрать бесплатное. */
  .controls[data-sunday="true"] .chip.chip--top{display:inline-flex}
  /* «Бесплатно» стоит в верхней строке, в шторке он не нужен: иначе на
     телефоне фильтр показывается дважды. */
  .controls__row--more .chip[data-filter="free"]{display:none}
  /* В воскресенье в строке на одну метку больше: ужимаем её и счётчик,
     иначе счётчик уезжает за правый край на 360–390 px. */
  .controls[data-sunday="true"] .controls__row--top{gap:4px}
  .controls[data-sunday="true"] .controls__row--top .chip{padding:0 10px;font-size:12px}
  .controls[data-sunday="true"] .count{font-size:12px;min-width:0;white-space:nowrap;
    overflow:hidden;text-overflow:ellipsis}
  .controls__row--top{gap:5px}
  /* Цель для пальца не меньше 44 px — как у остальных чипов и кнопки шторки. */
  .controls__row--top .chip{display:inline-flex;align-items:center;min-height:44px;
    padding:0 13px;font-size:13px}
  .count{font-size:13px}
  .controls[data-open="false"] .controls__row--more{display:none}
  .controls[data-open="false"][data-active="true"] .controls__row--more{display:flex}
  .controls[data-open="false"] .controls__row--more > *{display:none}
  .controls[data-open="false"] .controls__row--more > .chip[aria-current],
  .controls[data-open="false"] .controls__row--more > [data-reset]{display:inline-flex}
  .controls[data-open="false"] .controls__row--more > select.is-set{display:inline-block}}
/* Статьи: узкая колонка для чтения, живой блок событий и перелинковка */
.crumbs{margin:18px 0 0;font-size:14px;color:var(--muted)}
.crumbs a{color:var(--muted)}
.article{max-width:70ch;margin-top:8px}
.article h1{font-size:30px;line-height:1.2;margin:18px 0 8px}
.article__meta{margin:0 0 18px;font-size:14px;color:var(--muted)}
.article h2{font-size:22px;margin:30px 0 10px}
.article h3{font-size:18px;margin:24px 0 8px}
.article p{font-size:17px;line-height:1.6;margin:0 0 14px}
.article ul,.article ol{margin:0 0 16px;padding-left:22px;font-size:17px;line-height:1.6}
.article li{margin:0 0 8px}
.article a{color:var(--accent)}
.article__live{margin:32px 0 8px;padding:18px 20px;border:1px solid var(--line);border-radius:14px;background:var(--chip)}
.article__live h2{font-size:18px;margin:0 0 10px}
.article__live ul{margin:0 0 10px;font-size:15px;line-height:1.45}
.article__live a{font-weight:600}
.article__related{margin:32px 0 0;padding-top:18px;border-top:1px solid var(--line)}
.article__related h2{font-size:18px;margin:0 0 10px}
.article__related ul{list-style:none;padding:0;font-size:16px}
.statyi{list-style:none;padding:0;margin:26px 0 0;max-width:70ch}
.statyi li{padding:16px 0;border-bottom:1px solid var(--line)}
.statyi a{font-size:19px;font-weight:600;color:var(--ink);text-decoration:none}.statyi a:hover{color:var(--accent)}
.statyi p{margin:6px 0 0;font-size:15px;color:var(--muted)}
/* Приглашение прислать событие: компактная строка под описанием выпуска.
   В каталоге больше двухсот карточек, и блок в самом низу никто не увидит. */
/* На широком экране приглашение стоит справа от заголовка: полоса под описанием
   съедала высоту первого экрана, а каталог и без неё длинный. */
.intro{display:grid;gap:18px}
@media (min-width:1000px){
  /* Первый вариант: текст слева как есть, карточка справа своей высоты,
     низ выровнен по нижнему краю описания. */
  .intro{grid-template-columns:minmax(0,1fr) 380px;align-items:end;gap:32px}
  .intro .offer{margin:0;flex-direction:column;align-items:flex-start;gap:14px}
  .intro .offer__text{flex:none}
  .intro .offer a{width:100%}
}
.offer.offer--after{display:none}
.offer{display:flex;align-items:center;gap:20px;flex-wrap:wrap;margin:18px 0 0;
  padding:14px 20px;border:1px solid var(--line);border-radius:12px;background:var(--media-bg)}
.offer__text{flex:1 1 300px;min-width:0}
.offer h2{margin:0;font-size:17px;line-height:1.25}
.offer p{margin:3px 0 0;font-size:14px;color:var(--muted)}
.offer a{display:inline-flex;align-items:center;justify-content:center;min-height:44px;
  padding:0 20px;border-radius:999px;background:var(--accent);color:var(--bg);
  font-size:15px;font-weight:600;text-decoration:none;white-space:nowrap}
.offer a:hover{text-decoration:underline}
@media (max-width:560px){
  /* На телефоне первый экран занят выбором события, а приглашение прислать
     своё уезжает под список. Верхний экземпляр прячем, нижний показываем. */
  .offer--intro{display:none}
  .offer.offer--after{display:flex;margin:16px 0 0;grid-column:1/-1}
  .offer{padding:12px 14px;gap:10px}
  .offer p{display:none}
  .offer a{width:100%}
}
"""

JS = """
const params = new URLSearchParams(location.search);
const cards = [...document.querySelectorAll('.card')];
const gridEl = document.querySelector('.grid');
const chips = [...document.querySelectorAll('.chip[data-filter]')];
const dayChips = [...document.querySelectorAll('.chip[data-day]')];
// Два списка мест: районы города и населённые пункты области (он же «За городом»).
// В каждом можно отметить несколько значений; пустой список значит «не фильтровать».
// Префиксы «d:» и «g:» остались в старых ссылках, их снимаем.
const districtPicker = document.querySelector('[data-picker="district"]');
const areaPicker = document.querySelector('[data-picker="area"]');
function plain(value){
  const raw = value || '';
  const cut = raw.indexOf(':');
  return cut > 0 ? raw.slice(cut + 1) : raw;
}
function pickerValues(picker){
  if (!picker) return [];
  return [...picker.querySelectorAll('input[type="checkbox"]')]
    .filter(input => input.checked)
    .map(input => input.value);
}
// Подпись кнопки: пусто — название по умолчанию, одно значение — его имя,
// несколько — счётчик, иначе на телефоне не видно, что фильтр включён.
function updatePickerLabel(picker){
  if (!picker) return;
  const label = picker.querySelector('[data-picker-label]');
  const values = pickerValues(picker);
  if (label){
    label.textContent = values.length === 0 ? label.dataset.default
      : values.length === 1 ? (values[0] === 'city' ? 'Весь Новосибирск' : values[0])
      : 'Выбрано: ' + values.length;
  }
  picker.classList.toggle('is-set', values.length > 0);
}
[...document.querySelectorAll('.picker')].forEach(picker => {
  const label = picker.querySelector('[data-picker-label]');
  if (label) label.dataset.default = label.textContent;
  updatePickerLabel(picker);
});
const pastNote = document.querySelector('[data-past]');
const pastToggle = document.querySelector('[data-past-toggle]');
const counter = document.querySelector('[data-count]');
const empty = document.querySelector('.empty');
const controlsEl = document.querySelector('.controls');
const toggleBtn = document.querySelector('.filters-toggle');
const weekendOverEl = document.querySelector('[data-weekend-over]');
let showPast = false;

// Действия для счётчика: GoatCounter не ставит cookie и не хранит персональные
// данные, поэтому согласия посетителя не спрашиваем. Если скрипт не загрузился
// (блокировщик), track() просто ничего не делает.
function track(action, label){
  if (!window.goatcounter || !window.goatcounter.count) return;
  window.goatcounter.count({
    path: label ? action + '/' + label : action,
    title: action,
    event: true,
  });
}

// активные фильтры: из URL (?free=1) или из заранее нажатых чипов на лендинге
const active = new Set();
chips.forEach(chip => {
  const key = chip.dataset.filter;
  if (params.get(key) === '1' || chip.getAttribute('aria-current') === 'page'
      || chip.getAttribute('aria-current') === 'true') {
    active.add(key);
    chip.setAttribute('aria-current', 'true');
  }
});

// День выпуска: пусто — все дни, 'near' — сегодня и завтра, иначе ISO-дата.
let day = params.get('day') || '';
function nskDateIso(offset = 0){
  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Novosibirsk',
      year: 'numeric', month: '2-digit', day: '2-digit',
    }).formatToParts(new Date(Date.now() + offset * 86400000));
    const values = {};
    parts.forEach(part => { values[part.type] = part.value; });
    return values.year + '-' + values.month + '-' + values.day;
  } catch (e) {
    const d = new Date(Date.now() + offset * 86400000);
    return d.toISOString().slice(0, 10);
  }
}
const todayIso = nskDateIso(0);
const tomorrowIso = nskDateIso(1);
const dateChips = dayChips.filter(chip => chip.dataset.date);
const windowDates = dateChips.map(chip => chip.dataset.date).sort();
const windowStart = windowDates[0] || '';
const windowEnd = windowDates.length ? windowDates[windowDates.length - 1] : '';
const nearChip = dayChips.find(chip => chip.dataset.day === 'near');
const allChip = dayChips.find(chip => chip.dataset.day === 'all');
if (day && day !== 'near' && !dateChips.some(chip => chip.dataset.day === day)) day = '';
// Прошедшие дни не показываем в полосе дней.
dateChips.forEach(chip => { if (chip.dataset.date < todayIso) chip.hidden = true; });
if (nearChip){
  const duringHolidays = Boolean(windowStart && windowEnd && todayIso >= windowStart && todayIso <= windowEnd);
  nearChip.hidden = !duringHolidays;
  if (duringHolidays && !day) day = 'near';
} else if (windowStart && todayIso > windowStart){
  // Обычные выходные в воскресенье: суббота уже прошла.
  if (allChip) allChip.hidden = true;
  if (!day && todayIso <= windowEnd) day = todayIso;
  if (controlsEl) controlsEl.dataset.sunday = 'true';
}
function syncDayChips(){
  dayChips.forEach(c => {
    const value = c.dataset.day;
    const pressed = value === 'all' ? !day : value === day;
    c.setAttribute('aria-pressed', String(pressed));
  });
}
syncDayChips();

// Состояние из адреса: список через запятую, старые одиночные значения тоже читаются.
function restorePicker(picker, param){
  if (!picker) return;
  const raw = params.get(param) || '';
  if (!raw) return;
  const wanted = raw.split(',').map(v => plain(v.trim())).filter(Boolean);
  picker.querySelectorAll('input[type="checkbox"]').forEach(input => {
    if (wanted.includes(input.value)) input.checked = true;
  });
  updatePickerLabel(picker);
}
restorePicker(districtPicker, 'district');
restorePicker(areaPicker, 'geo');

function plural(n){
  const m = n % 100, d = n % 10;
  if (m > 10 && m < 20) return 'событий';
  if (d === 1) return 'событие';
  if (d >= 2 && d <= 4) return 'события';
  return 'событий';
}

function syncUrl(){
  ['free','child','dog','nature','outside'].forEach(k => {
    if (active.has(k)) params.set(k, '1'); else params.delete(k);
  });
  if (day) params.set('day', day); else params.delete('day');
  const districts = pickerValues(districtPicker);
  if (districts.length) params.set('district', districts.join(',')); else params.delete('district');
  const areas = pickerValues(areaPicker);
  if (areas.length) params.set('geo', areas.join(',')); else params.delete('geo');
  const q = params.toString();
  const next = q ? '?' + q : location.pathname;
  // apply() вызывается ещё и по таймеру: без сравнения адрес переписывался бы
  // каждую минуту вхолостую.
  if (next !== location.pathname + location.search) history.replaceState(null, '', next);
}

// Состояние шторки: если ни один фильтр не включён, второй строки нет вовсе —
// на телефоне остаются только дни, счётчик и кнопка. Если включён, под ней
// видны только включённые фильтры и «Сбросить», иначе непонятно, почему
// выдача короче полной.
function syncFilters(){
  if (!controlsEl) return;
  const place = pickerValues(districtPicker).length > 0 || pickerValues(areaPicker).length > 0;
  controlsEl.dataset.active = String(active.size > 0 || place);
  [districtPicker, areaPicker].forEach(updatePickerLabel);
}

// Прошедшее событие определяем по часам посетителя: сервер собрал страницу
// утром, а смотрят её вечером, и субботний концерт в воскресенье уже неактуален.
function isPast(card){
  const end = card.dataset.end;
  return Boolean(end) && new Date(end).getTime() < Date.now();
}

function updatePast(past){
  if (!pastNote || !pastToggle) return;
  pastNote.hidden = !past;
  const label = pastNote.querySelector('[data-past-label]');
  if (label) label.textContent = showPast ? 'Прошедшие события показаны.' : 'Прошедшие события скрыты.';
  pastToggle.textContent = (showPast ? 'Скрыть' : 'Показать') + ' (' + past + ')';
  pastToggle.setAttribute('aria-pressed', String(showPast));
}

function apply(animate){
  const districts = pickerValues(districtPicker);
  const areas = pickerValues(areaPicker);
  const cityWide = districts.includes('city');
  const districtNames = districts.filter(v => v !== 'city');
  let shown = 0, past = 0;
  for (const card of cards){
    const okFlags = [...active].every(k => card.dataset[k] === 'true');
    const inCity = (card.dataset.geo || 'Новосибирск') === 'Новосибирск';
    const okDistrict = !districts.length
      || (cityWide && inCity)
      || districtNames.includes(card.dataset.district || '');
    const okArea = !areas.length || areas.includes(card.dataset.geo || '');
    const okZone = okDistrict && okArea;
    const cardDays = (card.dataset.days || '').split(' ').filter(Boolean);
    const okDay = !day
      || (day === 'near'
          ? (cardDays.includes(todayIso) || cardDays.includes(tomorrowIso))
          : cardDays.includes(day));
    const matches = okFlags && okZone && okDay;
    const gone = matches && isPast(card);
    if (gone) past++;
    card.classList.toggle('card--past', gone);
    const visible = matches && (!gone || showPast);
    card.hidden = !visible;
    card.style.display = visible ? '' : 'none';
    if (visible) shown++;
  }

  // Порядок карточек не меняем: сервер отсортировал их по дням и времени, а
  // перестановка узлов после фильтрации сбивала фокус и дёргала сетку.
  if (gridEl && animate){
    gridEl.classList.remove('grid--flash');
    void gridEl.offsetWidth;
    gridEl.classList.add('grid--flash');
  }

  if (counter) {
    counter.textContent = shown === cards.length
      ? shown + ' ' + plural(shown)
      : shown + ' из ' + cards.length;
  }
  if (empty) empty.style.display = shown || past ? 'none' : 'block';
  // Воскресным вечером прошедшими оказываются все карточки. Пустая сетка
  // без объяснения выглядит как поломка: показываем прошедшее и говорим прямо.
  const allPast = past > 0 && (shown === 0 || shown === past);
  if (weekendOverEl) weekendOverEl.hidden = !allPast;
  if (allPast && !showPast) { showPast = true; return apply(animate); }
  updatePast(past);
  syncFilters();
  syncUrl();
}

chips.forEach(chip => chip.addEventListener('click', (e) => {
  // Чипы — ссылки на страницы подборок: без JS они ведут на /besplatno/ и т.д.,
  // с JS фильтруют на месте, не перезагружая страницу.
  e.preventDefault();
  const key = chip.dataset.filter;
  if (active.has(key)){
    active.delete(key);
  } else {
    active.add(key);
  }
  // Одна метка может стоять дважды: в верхней строке на телефоне и в шторке.
  // Подсветку переносим на все копии, иначе непонятно, включён фильтр или нет.
  chips.filter(c => c.dataset.filter === key).forEach(c => {
    if (active.has(key)) c.setAttribute('aria-current', 'true');
    else c.removeAttribute('aria-current');
  });
  apply(true);
  track('filter', key);
}));

dayChips.forEach(chip => chip.addEventListener('click', () => {
  const value = chip.dataset.day;
  if (value === 'all'){
    day = '';
  } else {
    // Повторное нажатие на выбранный день возвращает «Все дни».
    day = day === value ? '' : value;
  }
  syncDayChips();
  apply(true);
  track('day', day || 'all');
}));

// Выбор места: чекбоксы в раскрывающемся списке. Район города и населённый
// пункт области вместе дают пустую выдачу, поэтому один список сбрасывает другой.
function clearPicker(picker){
  if (!picker) return;
  picker.querySelectorAll('input[type="checkbox"]').forEach(input => { input.checked = false; });
  updatePickerLabel(picker);
}
[[districtPicker, areaPicker, 'district'], [areaPicker, districtPicker, 'place']]
  .forEach(([picker, other, key]) => {
    if (!picker) return;
    picker.addEventListener('change', (e) => {
      if (!e.target.matches('input[type="checkbox"]')) return;
      if (pickerValues(picker).length) clearPicker(other);
      updatePickerLabel(picker);
      apply(true);
      track(key, pickerValues(picker).join(',') || 'all');
    });
  });

document.querySelectorAll('[data-picker-reset]').forEach(btn => {
  btn.addEventListener('click', () => {
    clearPicker(btn.closest('.picker'));
    apply(true);
  });
});

document.addEventListener('click', (e) => {
  document.querySelectorAll('details.picker[open]').forEach(picker => {
    if (!picker.contains(e.target)) picker.open = false;
  });
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    document.querySelectorAll('details.picker[open]').forEach(picker => { picker.open = false; });
  }
});

if (controlsEl && toggleBtn){
  toggleBtn.addEventListener('click', () => {
    const open = controlsEl.dataset.open === 'true';
    controlsEl.dataset.open = String(!open);
    toggleBtn.setAttribute('aria-expanded', String(!open));
    toggleBtn.setAttribute('aria-label', !open ? 'Свернуть фильтры' : 'Показать фильтры');
    track('filters', !open ? 'open' : 'close');
  });
}

if (pastToggle) {
  pastToggle.addEventListener('click', () => {
    showPast = !showPast;
    if (gridEl){
      // Прошедшие после «Показать» уходят в конец сетки, а не остаются на своём
      // времени: иначе субботний вечерний концерт показывается в начале списка.
      const past = cards.filter(isPast);
      if (showPast) past.forEach(c => gridEl.appendChild(c));
      else cards.forEach(c => gridEl.appendChild(c));
    }
    apply(true);
    track('past', showPast ? 'show' : 'hide');
  });
}

// Клик по афише и по «Билеты и подробности» — главный признак того, что
// событие заинтересовало и человек ушёл к организатору.
document.querySelectorAll('.card__link').forEach(link => {
  link.addEventListener('click', () => track('click-card'));
});
document.querySelectorAll('.card__media').forEach(link => {
  link.addEventListener('click', () => track('click-poster'));
});
document.querySelectorAll('.card__report').forEach(link => {
  link.addEventListener('click', () => track('report'));
});

// Статьи: видно, ведёт ли текст людей в каталог или сразу к организатору.
const article = document.querySelector('.article');
if (article) {
  const parts = location.pathname.split('/').filter(Boolean);
  const slug = parts[parts.length - 1] || 'article';
  article.querySelectorAll('a[href]').forEach(link => {
    link.addEventListener('click', () => {
      const href = link.getAttribute('href') || '';
      track(href.startsWith('/') ? 'article-to-site' : 'article-to-source', slug);
    });
  });
}

document.querySelectorAll('[data-reset]').forEach(btn => btn.addEventListener('click', () => {
  active.clear();
  // В праздники возвращаем «сегодня и завтра», в воскресенье — воскресенье.
  if (nearChip && !nearChip.hidden) day = 'near';
  else day = controlsEl && controlsEl.dataset.sunday === 'true' ? 'sun' : '';
  showPast = false;
  chips.forEach(chip => chip.removeAttribute('aria-current'));
  syncDayChips();
  [districtPicker, areaPicker].forEach(clearPicker);
  apply(true);
}));

apply();
// Стрелка наверх: показываем после второго экрана, чтобы не мешала на первом.
const toTopBtn = document.querySelector('[data-to-top]');
if (toTopBtn) {
  const syncTop = () => { toTopBtn.hidden = window.scrollY < window.innerHeight * 1.5; };
  window.addEventListener('scroll', syncTop, { passive: true });
  syncTop();
  toTopBtn.addEventListener('click', () => {
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({ top: 0, behavior: smooth ? 'smooth' : 'auto' });
    // При плавной прокрутке последнее событие приходит раньше, чем страница
    // встаёт на место, поэтому состояние обновляем ещё раз.
    setTimeout(syncTop, smooth ? 700 : 0);
  });
  window.addEventListener('scrollend', syncTop);
}
// Время идёт: страница, открытая в браузере весь вечер, должна сама убрать
// событие, которое только что закончилось.
setInterval(apply, 60000);
// Описание события свёрнуто, а кнопка нужна только там, где текст не влезает:
// показываем её по замеру, а не всем карточкам. Порог строк разный — на
// телефоне две, на широком экране три, — но замер один и тот же.
const moreButtons = [...document.querySelectorAll('.card__more')];

function syncMore() {
  moreButtons.forEach(btn => {
    const text = btn.previousElementSibling;
    if (!text || !text.classList.contains('card__text')) return;
    if (text.classList.contains('is-open')) { btn.hidden = false; return; }
    btn.hidden = text.scrollHeight <= text.clientHeight + 4;
  });
}

moreButtons.forEach(btn => btn.addEventListener('click', () => {
  const text = btn.previousElementSibling;
  if (!text) return;
  const open = text.classList.toggle('is-open');
  btn.textContent = open ? 'Свернуть' : 'Показать полностью';
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}));

syncMore();
// Пересчитываем и на изменение размера: смена ориентации телефона и
// разворот окна меняют число строк в карточке.
let moreTimer;
window.addEventListener('resize', () => {
  clearTimeout(moreTimer);
  moreTimer = setTimeout(syncMore, 150);
});

"""

PLACEHOLDER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480">
<rect width="640" height="480" fill="#E8E2D6"/>
<text x="320" y="250" font-family="Segoe UI, sans-serif" font-size="26" fill="#1F5E4B" text-anchor="middle">Планы на выходные</text>
</svg>
"""

CURRENT_WINDOW = date_rules.issue_window(date.today())
CURRENT_TODAY = date.today()

# Статьи загружаются в build(); здесь — заглушка, чтобы page_html и подвал
# могли проверить наличие раздела до первой сборки.
ARTICLES: list = []


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Сборка статического сайта из таблицы событий")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="файл с событиями")
    parser.add_argument("--sheet", action="store_true",
                        help="читать события напрямую из Google-таблицы")
    parser.add_argument("--sheet-name", default="nsk_weekend", help="имя Google-таблицы")
    parser.add_argument("--sheet-tab", default=None, help="лист (по умолчанию events)")
    parser.add_argument("--creds", default="credentials.json", help="ключ сервисного аккаунта")
    parser.add_argument("--save-cache", default="", help="сохранить снимок таблицы в CSV")
    parser.add_argument("--out", default="dist", help="папка результата")
    parser.add_argument("--date", help="считать эту дату сегодняшней (YYYY-MM-DD)")
    parser.add_argument("--base", default="",
                        help="подпапка для GitHub Pages, например /plany-na-vyhodnye")
    parser.add_argument("--site-url", default="",
                        help="публичный адрес сайта для canonical и sitemap "
                             "(по умолчанию SITE_URL)")
    args = parser.parse_args(argv)

    global SITE_URL
    if args.site_url:
        SITE_URL = args.site_url.rstrip("/")

    today = date.fromisoformat(args.date) if args.date else date.today()
    window = date_rules.issue_window(today)
    print(f"[i] Сборка на {today:%d.%m.%Y}, период выпуска "
          f"{window.start:%d.%m}–{window.end:%d.%m}"
          + (" (праздники)" if window.is_holidays else ""))

    rows: list[dict] | None = None

    if args.sheet:
        try:
            raw = sheets_store.read_table(
                name=args.sheet_name, creds=args.creds, tab=args.sheet_tab
            )
            if not raw:
                raise RuntimeError("лист пуст")
            print(f"[+] Google Sheets: «{args.sheet_name}», строк {len(raw)}")
            rows = raw
            if args.save_cache:
                save_rows_cache(raw, Path(args.save_cache))
        except Exception as e:  # noqa: BLE001
            print(f"[!] Google Sheets недоступен ({type(e).__name__}: {e}). Беру CSV.")

    if rows is None:
        csv_path = Path(args.csv)
        if not csv_path.exists() and FALLBACK_CSV.exists():
            print(f"[i] {csv_path} не найден, беру {FALLBACK_CSV}")
            csv_path = FALLBACK_CSV
        if not csv_path.exists():
            raise SystemExit(f"Нет ни таблицы, ни {csv_path}. Сначала запустите парсер.")
        with csv_path.open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        print(f"[i] Данные из {csv_path}: строк {len(rows)}")

    closures = ClosureStore.open(args.sheet_name, args.creds)
    if closures.days:
        print(f"[i] Закрытия площадок: {closures.summary()}")
    build(rows, Path(args.out), today, base=args.base, closures=closures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

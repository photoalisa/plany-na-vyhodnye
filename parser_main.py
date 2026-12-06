"""Оркестратор парсера «Планы на выходные | Новосибирск».

Запуск:
    python parser_main.py                 # собрать и записать в Google Sheets
    python parser_main.py --csv           # без Google, только out/nsk_weekend.csv
    python parser_main.py --source ЦК19   # один источник
    python parser_main.py --no-images     # не проверять ссылки на афиши
    python parser_main.py --hide <url|id> # больше никогда не показывать это событие
    python parser_main.py --hidden        # показать, что скрыто

Что делает автоматически:
  * собирает 15 источников и убирает дубли (по названию, ссылке и площадке);
  * отбрасывает подборки, акции, вечеринки и события других городов;
  * помнит, что вы удалили руками: такие события попадают в лист `hidden`
    и больше не возвращаются (см. common/hidden.py).
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

from common import collect, pricepage, sheets
from common import review as review_store
from common.closures import ClosureStore
from common.hidden import HiddenStore
from common.model import COLUMNS
from config import (CHECK_IMAGES, ENRICH_PRICE_PAGES, PARALLEL_SOURCES,
                    PRICE_PAGES_LIMIT, PRICE_PAGES_WORKERS, SOURCES)

LOG_FILE = "run.log"
LAST_IDS = Path("data/last_ids.json")


def setup_logging(verbose: bool = False) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def pick_sources(names: list[str] | None):
    if not names:
        return SOURCES
    wanted = [n.lower() for n in names]
    picked = [
        s for s in SOURCES
        if any(w in s.name.lower() or w in s.module.lower() or w in s.domain.lower() for w in wanted)
    ]
    if not picked:
        raise SystemExit(f"[-] Источники не найдены: {', '.join(names)}")
    return picked


def load_last_ids() -> set[str]:
    if not LAST_IDS.exists():
        return set()
    try:
        return set(json.loads(LAST_IDS.read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return set()


def save_last_ids(ids: set[str]) -> None:
    LAST_IDS.parent.mkdir(parents=True, exist_ok=True)
    LAST_IDS.write_text(json.dumps(sorted(ids), ensure_ascii=False), encoding="utf-8")


def load_snapshot(store: sheets.SheetStore) -> set[str]:
    """Снимок прошлого прогона: из книги, а файл — запасной вариант.

    В облаке файл не доживает до следующего запуска, поэтому основной
    источник — служебный лист `snapshot`.
    """
    if store.sheet is not None:
        return store.snapshot_load()
    return load_last_ids()


def save_snapshot(store: sheets.SheetStore, ids: set[str]) -> None:
    if store.sheet is not None:
        store.snapshot_save(ids)
    save_last_ids(ids)


def prepare_hidden(hidden: HiddenStore, store: sheets.SheetStore) -> int:
    """До сбора помечаем то, что вы удалили из таблицы руками.

    Сравниваем список id прошлого прогона с тем, что сейчас в таблице.
    Пропавшие id попадают в hidden сразу, поэтому событие не вернётся
    даже в этом прогоне.
    """
    if store.sheet is None:
        return 0

    previous = load_snapshot(store)
    current = set(store.existing)
    if not previous:
        save_last_ids(current)
        return 0

    # Пустой лист — это почти всегда пересозданная или очищенная таблица,
    # а не «пользователь удалил всё руками». Скрывать в этом случае нельзя:
    # события пропадут навсегда и молча.
    if not current:
        print(f"[!] Лист событий пуст, а прошлый прогон помнил {len(previous)} событий. "
              f"Похоже, таблицу пересоздали или очистили — ничего не скрываю.")
        return 0

    missing = previous - current
    limit = max(5, len(previous) // 3)
    if len(missing) > limit:
        print(f"[!] Пропало {len(missing)} из {len(previous)} событий — это больше похоже "
              f"на очистку таблицы, чем на ручные удаления. Ничего не скрываю. "
              f"Если удаления были настоящими: python parser_main.py --hide <id>.")
        return 0

    # Строка могла не исчезнуть, а уехать в лист `archive`: так делают
    # move_inactive и archive_stale. Это не ручное удаление, и скрывать такие
    # события нельзя — иначе прошедшее событие выпадает из каталога навсегда
    # вместе с будущими выпусками того же источника.
    try:
        archived = store._archived_ids()
    except Exception as e:  # noqa: BLE001
        print(f"[!] Лист archive не прочитан ({type(e).__name__}) — "
              f"скрою только то, чего нет и там.")
        archived = set()
    if archived:
        moved = missing & archived
        if moved:
            print(f"[i] В архив уехали строки: {len(moved)} — их не скрываю")
        missing -= moved

    # Название и ссылку берём из снимка прошлого прогона: без них скрытие
    # работало только по id, а id меняется, если источник поправил заголовок.
    store._load_base()
    marked = 0
    for rid in missing:
        base = store.base_rows.get(rid) or []
        def cell(name: str) -> str:
            idx = COLUMNS.index(name)
            return base[idx] if len(base) > idx else ""
        if hidden.add(
            {
                "id": rid,
                "source_url": cell("source_url"),
                "title": cell("title") or "(удалено вручную из таблицы)",
                "source": cell("source"),
            },
            "удалено вручную из таблицы",
        ):
            marked += 1
    if marked:
        print(f"[+] Запомнил удалённые вручную события: {marked} — больше не появятся")
    return marked


def remember_ids(store: sheets.SheetStore, events: list[dict]) -> None:
    """Сохраняем id текущего состояния таблицы для следующего сравнения.

    В CSV-режиме снимок НЕ перезаписываем. Иначе прогон одного источника без
    доступа к Google подменял список всех событий своими, и следующее сравнение
    переставало видеть ручные удаления — удалённые события возвращались.
    """
    if store.sheet is None:
        print("[i] CSV-режим: снимок id не трогаю, чтобы не потерять ручные удаления")
        return
    save_snapshot(store, set(store.existing))


def save_review(book, queue: list[dict]) -> None:
    """Сложить незнакомые домены прогона в лист review.

    Парсер их не публикует, но и не теряет: домен появляется в очереди,
    человек подтверждает его одной командой (scripts/review_links.py).
    """
    if not queue:
        return
    store = review_store.ReviewStore(book=book)
    for item in queue:
        store.add(item.get("host", ""), item.get("reason", "unknown"),
                  item.get("url", ""), item.get("title", ""), item.get("source", ""))
    store.save()
    hosts = len({item.get("host", "") for item in queue})
    print(f"[i] В очередь проверки ссылок: {store.summary()} "
          f"(в этом прогоне доменов {hosts})")


def write_summary(build, today: date, path: Path = Path("out/summary.json")) -> None:
    """Машиночитаемый итог прогона: по нему видно, какой источник отвалился.

    Нужен для запусков в облаке: там нельзя посмотреть таблицу глазами, зато
    workflow может прочитать JSON и предупредить, если источник ответил пусто.
    """
    payload = {
        "date": today.isoformat(),
        "total_raw": build.raw_total,
        "total_valid": len(build.events),
        "sources": [
            {
                "source": stat.name,
                "raw": stat.raw,
                "relevant": stat.relevant,
                "valid": stat.valid,
                "duplicates": stat.duplicates,
                "errors": stat.error_count,
                "status": stat.status,
                "message": stat.message,
                "seconds": round(stat.seconds, 1),
            }
            for stat in build.stats
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[+] Итог прогона: {path}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Сборщик событий Новосибирска на выходные")
    parser.add_argument("--csv", action="store_true", help="не писать в Google Sheets, только CSV")
    parser.add_argument("--source", action="append", metavar="ИМЯ",
                        help="ограничить источники (можно несколько раз)")
    parser.add_argument("--no-images", action="store_true", help="не проверять ссылки на афиши")
    parser.add_argument("--no-enrich", action="store_true",
                        help="не добирать описание и афишу с билетного сайта")
    parser.add_argument("--no-price-pages", action="store_true",
                        help="не добирать цену со страниц событий")
    parser.add_argument("--refresh", action="store_true", help="игнорировать кэш страниц")
    parser.add_argument("--limit", type=int, default=0, help="ограничить число событий (тест)")
    parser.add_argument("--date", metavar="YYYY-MM-DD", help="считать эту дату «сегодня» (тест)")
    parser.add_argument("--hide", metavar="URL|ID", help="скрыть событие навсегда")
    parser.add_argument("--record-deletions", action="store_true",
                        help="запомнить строки, удалённые из таблицы вручную, и выйти")
    parser.add_argument("--hidden", action="store_true", help="показать скрытые события")
    parser.add_argument("--close", nargs=2, metavar=("ПЛОЩАДКА", "YYYY-MM-DD"),
                        help="площадка закрыта в этот день (санитарный день, ремонт)")
    parser.add_argument("--closed", action="store_true", help="показать закрытые дни площадок")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    setup_logging(args.verbose)

    today = date.fromisoformat(args.date) if args.date else date.today()
    sources = pick_sources(args.source)

    store = sheets.SheetStore(use_google=not args.csv)
    hidden = HiddenStore(book=store.book)
    # Скрытия, сделанные без доступа к таблице, лежат в data/hidden.csv.
    # При первом же прогоне с Google переносим их в лист hidden.
    if store.book is not None:
        hidden.merge_csv()
    closures = ClosureStore(book=store.book)

    if args.record_deletions:
        # Удаления из таблицы запоминаем без полного прогона: событие больше
        # не вернётся при следующем сборе.
        marked = prepare_hidden(hidden, store)
        save_snapshot(store, set(store.existing))
        print(f"[+] Запомнено удалённых: {marked}")
        return 0

    if args.closed:
        print(closures.summary())
        for line in closures.recent(30):
            print(line)
        return 0

    if args.close:
        venue, day = args.close
        added = closures.add(venue, day, "ручное закрытие")
        print("[+] Закрыто" if added else "[i] Уже было закрыто")
        return 0

    if args.hidden:
        print(hidden.summary())
        for line in hidden.recent(20):
            print(line)
        return 0

    if args.hide:
        target = args.hide.strip()
        added = hidden.add(
            {"id": target, "source_url": target, "title": "скрыто вручную", "source": "manual"},
            "скрыто вручную",
        )
        print("[+] Скрыто" if added else "[i] Уже было скрыто")
        return 0

    if args.refresh:
        shutil.rmtree(".cache/http", ignore_errors=True)
        logging.info("кэш страниц очищен")

    started = datetime.now()
    logging.info("старт: %s, источников %d, скрыто %d",
                 started.strftime("%Y-%m-%d %H:%M"), len(sources), len(hidden.keys | hidden.urls))

    prepare_hidden(hidden, store)

    build = collect.collect(
        sources,
        today=today,
        check_images=CHECK_IMAGES and not args.no_images,
        workers=PARALLEL_SOURCES,
        # titles тоже: лист `hidden` прячет событие и по названию, но в сбор
        # уходили только id и ссылки. Из-за этого удалённое возвращалось —
        # источник приходил с новой ссылкой и тем же названием.
        hidden=hidden.keys | hidden.urls | hidden.titles,
        enrich=not args.no_enrich,
    )

    events = build.events
    if args.no_images:
        # Афиши не проверялись: в таблице нельзя ставить FALSE, иначе рабочие
        # картинки прошлого прогона превратятся в заглушки на сайте.
        for ev in events:
            ev["_image_unchecked"] = True
    if args.limit:
        events = events[: args.limit]

    # Цена есть не у всех: 85 карточек из 152 показывали «Уточняйте на сайте»,
    # хотя сумма написана в тексте страницы события. Читаем только те
    # страницы, где цены нет.
    if ENRICH_PRICE_PAGES and not args.no_price_pages:
        price_stats = pricepage.fill(
            events, workers=PRICE_PAGES_WORKERS, limit=PRICE_PAGES_LIMIT
        )
        line = pricepage.summary(price_stats)
        if line:
            print(line)
        for title, label, evidence in price_stats["samples"]:
            logging.info("цена %s — %s (по: %s)", title, label, evidence)

    print()
    print(collect.summary(build))
    print()
    write_summary(build, today)
    save_review(store.book, collect.REVIEW_QUEUE)

    stats = store.upsert(events, today=today)

    # Сверка: событий, которых нет в этом прогоне, больше не должно быть в
    # таблице. Источники без ответа пропускаем, иначе сбой сайта снёс бы
    # все его события.
    live_sources = {s.name for s in build.stats if s.raw > 0}
    dropped = store.reconcile(events, sources=live_sources)
    if dropped:
        print(f"[+] Снято с публикации: {dropped} — событий больше нет в источниках")

    # Прошедшие события помечаем archived: сами по себе они не стареют, иначе
    # висят в выдаче активными, потому что ни один прогон их не трогает.
    stale = store.archive_stale(today)
    if stale:
        print(f"[+] Помечено прошедшими: {stale}")

    # Неактивные строки не держим в рабочем листе: уносим в archive.
    moved = store.move_inactive()
    if moved:
        print(f"[+] В лист archive перенесено неактивных событий: {moved}")

    if store.sheet is not None:
        for stat in build.stats:
            store.log_run(
                stat.name, stat.raw, stat.valid, 0, 0, stat.error_count, stat.message
            )

    remember_ids(store, events)

    elapsed = (datetime.now() - started).total_seconds()
    logging.info(
        "готово за %.1f c: годных %d, новых %d, обновлено %d, архив %d",
        elapsed, len(events), stats["new"], stats["updated"], stats["archived"],
    )

    if build.error_total and not events:
        logging.error("ни одного события не собрано — смотри %s", LOG_FILE)
        return 1

    empty = [s.name for s in build.stats if s.status in ("empty", "error")]
    if empty:
        logging.warning("источники без результата: %s", ", ".join(empty))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

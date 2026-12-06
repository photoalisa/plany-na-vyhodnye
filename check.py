"""Проверка парсера без Google Sheets: что собрали, что отбросили и почему.

    python check.py                     # все источники, проверка картинок
    python check.py --no-images         # быстрее, без HEAD-запросов
    python check.py --source kulturansk # один источник
    python check.py --date 2026-11-07   # проверить другую неделю
    python check.py --sample 5          # показать 5 примеров карточек

Пишет out/nsk_weekend.csv (схема v2) и out/report.txt.
"""

from __future__ import annotations

import argparse
import collections
import sys
from datetime import date
from pathlib import Path

from common import collect, model, sheets
from common.hidden import HiddenStore
from config import PARALLEL_SOURCES, SOURCES


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Проверка сбора событий")
    parser.add_argument("--source", action="append", metavar="ИМЯ")
    parser.add_argument("--no-images", action="store_true")
    parser.add_argument("--date", metavar="YYYY-MM-DD")
    parser.add_argument("--sample", type=int, default=3)
    parser.add_argument("--workers", type=int, default=PARALLEL_SOURCES)
    return parser.parse_args(argv)


def pick_sources(names):
    if not names:
        return SOURCES
    wanted = [n.lower() for n in names]
    return [s for s in SOURCES
            if any(w in s.name.lower() or w in s.module.lower() or w in s.domain.lower()
                   for w in wanted)]


def main(argv=None) -> int:
    args = parse_args(argv)
    today = date.fromisoformat(args.date) if args.date else date.today()
    sources = pick_sources(args.source)
    if not sources:
        print("[-] Источники не найдены")
        return 2

    hidden = HiddenStore()
    build = collect.collect(
        sources, today=today, check_images=not args.no_images, workers=args.workers,
        hidden=hidden.keys | hidden.urls,
    )

    report = [collect.summary(build), ""]
    events = build.events

    total_raw = build.raw_total
    print(f"\n[итог] сырых событий: {total_raw}, годных к публикации: {len(events)}")
    report.append(f"сырых: {total_raw}, годных: {len(events)}")

    if events:
        kinds = collections.Counter(e["kind"] for e in events)
        areas = collections.Counter(e["geo_area"] for e in events)
        districts = collections.Counter(e["district"] or "(не определён)" for e in events)
        sources_count = collections.Counter(e["source"] for e in events)
        with_image = sum(1 for e in events if e.get("image_ok"))
        filters = {
            "бесплатно": sum(1 for e in events if e["is_free"]),
            "для детей": sum(1 for e in events if e["is_child_friendly"]),
            "можно с детьми": sum(1 for e in events if e["is_child_ok"]),
            "с собакой": sum(1 for e in events if e["is_dog_ok"]),
            "прогулки и природа": sum(1 for e in events if e["is_nature"]),
            "за городом": sum(1 for e in events if e["is_outside_city"]),
        }

        block = [
            "",
            "РАСПРЕДЕЛЕНИЯ",
            f"  тип:     {dict(kinds)}",
            f"  территория: {dict(areas)}",
            f"  районы:  {dict(districts)}",
            f"  источники: {dict(sources_count)}",
            f"  афиши:   {with_image}/{len(events)} с рабочей ссылкой",
            f"  фильтры: {filters}",
        ]
        print("\n".join(block))
        report.extend(block)

        duplicates = collections.Counter(
            (e["_norm_title"], e["date_start"]) for e in events
        )
        dupes = {k: v for k, v in duplicates.items() if v > 1}
        report.append(f"  дубли по (название, дата): {len(dupes)}")

    # причины отказов
    reasons = collections.Counter()
    for stat in build.stats:
        for key, count in stat.errors.items():
            reasons[key] += count
    if reasons:
        block = ["", "ПРИЧИНЫ ОТКАЗОВ", "  " + str(dict(reasons.most_common()))]
        print("\n".join(block))
        report.extend(block)

    # дубли
    dup_block = ["", "ДУБЛИ", collect.duplicate_report(build)]
    print("\n".join(dup_block))
    report.extend(dup_block)

    # примеры
    if events and args.sample:
        block = ["", f"ПРИМЕРЫ ({min(args.sample, len(events))})"]
        for ev in events[: args.sample]:
            block.append(
                f"  • {ev['title'][:70]}\n"
                f"    {ev['date_start']}–{ev['date_end'] or ev['date_start']} | "
                f"{ev['kind']} | {ev['district'] or '—'} | {ev['price_text'] or '—'}\n"
                f"    {ev['source_url']}\n"
                f"    {ev['text_short'][:150]}"
            )
        print("\n".join(block))
        report.extend(block)

    out = Path("out")
    out.mkdir(exist_ok=True)
    store = sheets.SheetStore(use_google=False, csv_fallback=str(out / "nsk_weekend.csv"))
    store.upsert(events, today=today)
    (out / "report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\n[+] CSV: {out / 'nsk_weekend.csv'}\n[+] Отчёт: {out / 'report.txt'}")

    failed = [s.name for s in build.stats if s.status in ("error", "empty")]
    if failed:
        print(f"[!] Без результата: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

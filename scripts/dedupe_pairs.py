"""Сводит пары дублей, которые нашлись глазами, а не автоматикой.

Два вида:
* одно событие с двух источников (ТИЦ и НаДвиж, музей и Культура.РФ);
* постоянная экспозиция и экскурсия/программа по ней (Сузун, Олимпийская
  слава, Бердск, Музей связи): в базе оказывались две карточки одного зала.

Оставляем строку источника с меньшим prio — то есть площадку, а не агрегатор.
Перед архивацией добираем в неё цену, время и афишу, если у площадки их нет.
Убранные id пишем в лист `hidden`: иначе следующий прогон вернёт их как новые.

Запуск:
    python scripts/dedupe_pairs.py            # только показать
    python scripts/dedupe_pairs.py --apply    # перенести и убрать
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import sheets  # noqa: E402
from common.hidden import HiddenStore  # noqa: E402

# (оставить, убрать, почему)
PAIRS: list[tuple[str, str, str]] = [
    # Одно событие с двух источников.
    ("7edb3b2a878f1499", "b503cde9d48483b3",
     "«Общее дело»: ТИЦ даёт полное название и даты, НаДвиж пересказывает"),
    ("8f61f0369ae5c033", "ab6a54c34bfef3c1",
     "«Красота в дереве»: у музея 02.12–31.01, Культура.РФ сжала до выходных"),
    ("c327e5c5abe0cea8", "0be22f6bfa138c91",
     "презентация каталога: НГОНБ — организатор, у Культуры НСК нет времени и цены"),
    ("fd07b1f108cc15fb", "2907d12cce1510d3",
     "ярмарка в «Ауре»: по сайту ТРЦ с 12:00, 11:00 у НаДвижа — начало спектакля"),

    # Постоянная экспозиция и экскурсия по ней.
    ("ae76ccaced33f040", "e230a01d3457fa62",
     "Сузун, дом управляющего: экспозиция и экскурсия по ней"),
    ("d73cc9b2a1897cdb", "fd91261abeeb4cde",
     "Сузун, медеплавильный завод: экспозиция и экскурсия по ней"),
    ("d5c3ef256dd94baf", "759cdf59426a8865",
     "Сузун, монетный двор: экспозиция и экскурсия по ней"),
    ("afad346cdd3988a6", "cf1036aa62567437",
     "Сузун, музей иконы: экспозиция и экскурсия по ней"),
    ("9a219aedff294dcf", "959e998b0adce99c",
     "Олимпийская слава: в музей пускают только экскурсией"),
    ("9a219aedff294dcf", "a1c4bf2051a6922b",
     "Олимпийская слава: индивидуальная экскурсия — та же экспозиция"),
    ("ee8c6bc41930bd1c", "e1ca68372cc7f695",
     "Бердск, радиозавод: экскурсия шла с «до 16 сент», но в таблице стояла 12.12"),
    ("8683c5318f0a3d78", "2d3dc2976e393846",
     "Бердск, «Листая Книгу памяти»: программа идёт внутри этой экспозиции"),
    ("f7ed7aaf220d133f", "e0c833547d27e27e",
     "Музей связи: выставка и экскурсия по ней, одна экспозиция"),

    # Дубли выпуска 19–20 декабря 2026.
    ("fe9387704e8179cb", "0dfc636eb612c316",
     "«Дёрн»: у ручной карточки время, адрес, бесплатный вход и живой текст, у ТИЦ — заглушка"),
    ("73752297c75d518d", "ab11b06662d17c99",
     "«Рождественская история»: у ЦК19 время, цена и возраст, у Культуры НСК нет времени и цены"),
    ("6a70233fb83fcb4e", "0bcebe64e611dc37",
     "Усадьба Деда Мороза: у ручной карточки точный адрес парка, у НаДвижа «Глобус, Бугринский мост»"),
    ("2178fa50e8f2bf23", "b9a86a98ad23798b",
     "«Творцы атомного века»: у музея цена, возраст и нормальное название, у Культуры НСК битые буквы"),
    ("3d29bc687624fab4", "a4b3f2a43bc9377b",
     "Арт Ель 26.12: ручная карточка с VK полнее, НаДвиж даёт тот же вечер вторым постом"),
    ("35b35ff49237b290", "6bfed764cc56c1d4",
     "«Матрёшка Маркет»: у Гастрокорта дата 25–27 декабря и точное время, НаДвиж дублирует маркет"),
]

# Агрегаторы и общие анонсы, которые заменены отдельными карточками:
# (убрать, почему)
DROPS: list[tuple[str, str]] = [
    ("426918e03e00a135",
     "«Открытие ёлок в парках»: общий анонс пяти площадок, отдельные карточки уже есть"),
    ("d8b28ccb61366761",
     "«Техно-сказка»: общий анонс, 19.12 остаётся карточка парка «Затулинский»"),
    ("0def1420d74a83c4",
     "«Нейро-Дед»: общий анонс на два дня, 19.12 и 20.12 уже закрыты отдельными карточками"),
    ("68a20605596c076c",
     "«Идеальная зима с MF уже ждет!»: промо без события, описание — шаблонная заглушка"),
    ("6cbf4fbc8c291595",
     "«Новогодняя программа Музея Новосибирска 2027»: подборка программ, а не отдельное событие"),
    ("0849386d25c6200b",
     "«Новый год 2027 в Новосибирске. Программа мероприятий»: обзорная подборка ТИЦ, не событие"),
    ("f74e4d10887808d2",
     "«Ледовое шоу Ильи Авербуха»: удалено вручную, НаДвиж вернул шоу с новой ссылкой"),
]

# Правки в оставляемых строках: (id, {поле: значение})
FIXES: dict[str, dict[str, str]] = {
    # Экспозиция сибирской иконы — филиал в Сузуне, а не здание на Калинина.
    "afad346cdd3988a6": {
        "venue": "МТК «Сузун-завод. Монетный двор»",
        "address": "рп. Сузун, ул. Ленина, 22в",
        "geo_area": "Сузун",
        "district": "",
        "is_outside_city": "TRUE",
    },
    # Концерт в ЦК19 был ошибочно отнесён к выставкам.
    "73752297c75d518d": {
        "category": "концерт",
        "tags": "концерты",
    },
    # Сузун: у выставки нет городского района; пустая ячейка должна
    # сохраняться после прогона, иначе парсер возвращает «Центральный».
    "ea4da7974c250890": {
        "district": "",
    },
    # Сап-заплывы: площадка — протока, а не строка из описания.
    "2a6dc5810946b1ae": {
        "venue": "Протока в районе Кудряшей",
        "district": "",
    },
    # «Битва стихий» проходит в Бердске, в «Хвое»; вход свободный.
    "821bdadd35681b76": {
        "venue": "Парк-отель «Хвоя»",
        "address": "Речкуновская зона отдыха, 7",
        "district": "",
        "geo_area": "Бердск",
        "is_outside_city": "TRUE",
        "time_text": "12:00–18:00",
        "price_text": "Бесплатно",
        "is_free": "TRUE",
    },
    # Ми Маркет проходит в ТРК «Ройял Парк», а не в кинотеатре внутри него.
    "9ec39af0ed5cfebc": {
        "venue": "ТРК «Ройял Парк»",
        "time_text": "10:00–22:00",
    },
    # У Гастрокорта дата 25–27 декабря и часы работы есть в тексте анонса.
    "35b35ff49237b290": {
        "date_start": "2026-12-25",
        "time_text": "12:00–20:00",
    },
}

PLACEHOLDERS = {"", "уточняйте", "уточняйте на сайте", "цена на сайте",
                "цена на сайте источника"}
FILL = ("price_text", "is_free", "time_text", "image_url", "image_ok",
        "age", "is_child_friendly", "is_child_ok")


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    store = sheets.SheetStore(use_google=True)
    if store.sheet is None:
        print("[-] Нет доступа к таблице")
        return 2

    rows = store.rows
    idx = {c: i for i, c in enumerate(rows[0])}
    by_id = {}
    for row_idx, row in enumerate(rows[1:], start=2):
        if row and row[0].strip():
            by_id[row[0].strip()] = row_idx

    def cell(row_idx: int, name: str) -> str:
        row = rows[row_idx - 1]
        col = idx[name]
        return row[col] if len(row) > col else ""

    body: list[dict] = []
    hidden_rows: list[dict] = []
    missing: list[str] = []

    for keep, drop, why in PAIRS:
        if keep not in by_id or drop not in by_id:
            missing.append(f"{keep}/{drop}")
            continue
        k_idx, d_idx = by_id[keep], by_id[drop]
        print(f"{cell(k_idx, 'title')[:52]:54} <- {cell(d_idx, 'source')}")
        print(f"    {why}")
        if cell(k_idx, "status") != "active" or cell(d_idx, "status") != "active":
            print("    [!] строка не active — пропускаю")
            continue
        for name in FILL:
            current = cell(k_idx, name).strip()
            value = cell(d_idx, name).strip()
            if name == "price_text":
                if current.lower() not in PLACEHOLDERS or value.lower() in PLACEHOLDERS:
                    continue
            elif name == "is_free":
                if current.upper() == "TRUE" or value.upper() != "TRUE":
                    continue
            elif current or not value:
                continue
            body.append({
                "range": f"{sheets._col_letter(idx[name] + 1)}{k_idx}",
                "values": [[value]],
            })
        # У карточки площадки часто стоит заглушка «Событие музея: «…»»,
        # а у агрегатора — живой абзац. Заменяем только пустой текст или
        # такую заглушку: короткий текст, написанный человеком, не трогаем.
        current_short = cell(k_idx, "text_short").strip()
        if not current_short or current_short.startswith("Событие "):
            for name in ("text_raw", "text_short"):
                value = cell(d_idx, name).strip()
                if value:
                    body.append({
                        "range": f"{sheets._col_letter(idx[name] + 1)}{k_idx}",
                        "values": [[value]],
                    })
        body.append({
            "range": f"{sheets._col_letter(idx['status'] + 1)}{d_idx}",
            "values": [["archived"]],
        })
        hidden_rows.append({
            "id": drop,
            "source_url": cell(d_idx, "source_url"),
            "title": cell(d_idx, "title"),
            "source": cell(d_idx, "source"),
        })

    for drop, why in DROPS:
        if drop not in by_id:
            missing.append(drop)
            continue
        d_idx = by_id[drop]
        print(f"{cell(d_idx, 'title')[:52]:54} <- общий анонс, убираем")
        print(f"    {why}")
        if cell(d_idx, "status") != "active":
            print("    [!] строка не active — пропускаю")
            continue
        body.append({
            "range": f"{sheets._col_letter(idx['status'] + 1)}{d_idx}",
            "values": [["archived"]],
        })
        hidden_rows.append({
            "id": drop,
            "source_url": cell(d_idx, "source_url"),
            "title": cell(d_idx, "title"),
            "source": cell(d_idx, "source"),
        })

    for keep, values in FIXES.items():
        if keep not in by_id:
            continue
        for name, value in values.items():
            body.append({
                "range": f"{sheets._col_letter(idx[name] + 1)}{by_id[keep]}",
                "values": [[value]],
            })
        print(f"[i] правка полей: {keep} -> {', '.join(values)}")

    if missing:
        print(f"[!] не нашлись в таблице: {', '.join(missing)}")

    print(f"\nк записи: ячеек {len(body)}, дублей {len(hidden_rows)}")
    if not apply:
        print("[i] Это предпросмотр. Повтори с --apply, чтобы записать.")
        return 0

    for start in range(0, len(body), 50):
        store.sheet.batch_update(body[start:start + 50], value_input_option="USER_ENTERED")

    hidden = HiddenStore(book=store.book)
    added = sum(1 for row in hidden_rows if hidden.add(row, "дубль: сведён вручную"))
    # store.rows прочитан до правок, поэтому статусы в нём ещё старые:
    # перечитываем лист, иначе move_inactive не увидит новых archived.
    store = sheets.SheetStore(use_google=True)
    moved = store.move_inactive()
    print(f"[+] скрыто в hidden: {added}, в архив перенесено строк: {moved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

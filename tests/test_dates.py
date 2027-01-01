# -*- coding: utf-8 -*-
"""Разбор диапазонов дат: год конца не должен зависеть от даты запуска."""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common import dates
from parsers import gpntb

errors = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        errors.append(msg)


def period(raw, today=date(2027, 1, 2)):
    return dates.parse_period(raw, today=today)


# Прошедший диапазон с явным годом начала и без года у конца.
p = period("25 ноября 2026, 11:00 — до 28 ноября")
check((p.start, p.end) == (date(2026, 11, 25), date(2026, 11, 28)),
      "явный 2026 у начала: конец 28.11.2026, даже если today=02.01.2027")
check(p.kind == "long_term" and p.time_text == "11:00",
      "фестиваль остаётся длительным событием, время сохраняется")
check(not p.is_relevant(date(2027, 1, 2)),
      "завершившийся 28.11.2026 фестиваль не попадает в январский выпуск")

# Переход через Новый год без года у конца.
p = period("25 декабря 2026 — до 10 января")
check((p.start, p.end) == (date(2026, 12, 25), date(2027, 1, 10)),
      "декабрь 2026 — январь 2027: год конца увеличивается на один")

# Оба года не указаны: прежнее поведение сохраняется.
p = period("29 декабря - 10 января", today=date(2026, 12, 28))
check((p.start, p.end) == (date(2026, 12, 29), date(2027, 1, 10)),
      "без годов: диапазон по-прежнему переходит на следующий год")

# Даты начала и конца с явными годами.
p = period("4 ноября 2026 - 31 января 2027")
check((p.start, p.end) == (date(2026, 11, 4), date(2027, 1, 31)),
      "явные годы у обеих границ не меняются")

# Строка, которую теперь формирует парсер ГПНТБ, содержит год у конца.
nsk = timezone(timedelta(hours=7))
raw = gpntb._date_raw(
    datetime(2026, 11, 25, 11, 0, tzinfo=nsk),
    datetime(2026, 11, 28, 19, 0, tzinfo=nsk),
)
check(raw == "25 ноября 2026, 11:00 — до 28 ноября 2026",
      "ГПНТБ пишет год окончания явно")
p = period(raw)
check((p.start, p.end) == (date(2026, 11, 25), date(2026, 11, 28)),
      "строка ГПНТБ разбирается в правильный диапазон")

print("ошибок", len(errors))
raise SystemExit(1 if errors else 0)

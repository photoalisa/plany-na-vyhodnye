# -*- coding: utf-8 -*-
"""Окно выпуска: обычные выходные и новогодние каникулы 31.12–10.01."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from datetime import date

from common import dates, model
from scripts import build_site

errors = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        errors.append(msg)


w = dates.issue_window(date(2026, 12, 27))
check((w.start, w.end, w.kind) == (date(2026, 12, 26), date(2026, 12, 27), "weekend"),
      "27.12 — обычные выходные 26–27.12")
w = dates.issue_window(date(2026, 12, 28))
check((w.start, w.end, w.kind) == (date(2026, 12, 31), date(2027, 1, 10), "holidays"),
      "28.12 включает январский выпуск")
check(len(w.days) == 11 and w.days[0] == date(2026, 12, 31)
      and w.days[-1] == date(2027, 1, 10), "в выпуске 11 дней")
w = dates.issue_window(date(2027, 1, 11))
check((w.start, w.end, w.kind) == (date(2027, 1, 16), date(2027, 1, 17), "weekend"),
      "11.01 возвращает обычные выходные")

for raw, day, want, label in [
    ("31 декабря", date(2026, 12, 28), True, "31.12 попадает в выпуск 28.12"),
    ("30 декабря", date(2026, 12, 28), False, "30.12 не попадает в выпуск 28.12"),
    ("1 января", date(2026, 12, 28), True, "1.01 попадает в выпуск 28.12"),
    ("10 января", date(2026, 12, 28), True, "10.01 попадает в выпуск 28.12"),
    ("11 января", date(2026, 12, 28), False, "11.01 не попадает в выпуск 28.12"),
    ("1 января - 3 января", date(2027, 1, 4), False,
     "прошедший диапазон не попадает 4.01"),
]:
    got = dates.parse_period(raw, today=day).is_relevant(day)
    check(got == want, label)

ev = model.make_event(source="Тест", title="Событие", date_raw="1 января",
                      text_raw="Описание события для проверки.")
check(model.is_relevant(ev, date(2026, 12, 28)),
      "model.is_relevant использует окно выпуска")

# helpers сборки: дни, подпись и порядок карточек
win = dates.issue_window(date(2026, 12, 28))
build_site.CURRENT_WINDOW = win
build_site.CURRENT_TODAY = date(2026, 12, 28)
one = dict(title="Один день", kind="one_time", start=date(2027, 1, 5),
           end=date(2027, 1, 5), time="14:00", days=["2027-01-05"],
           category="событие")
perm = dict(title="Постоянная", kind="permanent", start=None, end=None, time="",
            days=[d.isoformat() for d in win.days], category="событие")
check([d.isoformat() for d in build_site.days_of(one, win)] == ["2027-01-05"],
      "days_of для разового события")
check(len(build_site.days_of(perm, win)) == 11,
      "days_of постоянного события — все 11 дней")
check(build_site.date_label(one) == "5 января, вт, 14:00",
      "date_label разового события")
check(build_site.date_label(perm) == "постоянная экспозиция",
      "постоянное событие не выделяется в отдельную подпись")
check([x["title"] for x in sorted([perm, one], key=build_site.sort_key)]
      == ["Один день", "Постоянная"], "сортировка: разовые раньше постоянных")
check(build_site.weekend_label(with_year=True) == "31 декабря — 10 января 2027",
      "подпись праздничного выпуска с годом")

print("ошибок", len(errors))
raise SystemExit(1 if errors else 0)

# -*- coding: utf-8 -*-
"""Сопоставление площадок в закрытиях: не скрывать чужие события по куску слова."""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.closures import ClosureStore

errors = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        errors.append(msg)


store = ClosureStore(book=None, path=Path("__closures_test_absent__.csv"))
store.days = {
    "культурно-исторический экспоцентр солнца": {"2027-01-07": "закрыто"},
    "центр межкультурного взаимодействия и развития туризма «диалог сибирь»": {
        "2027-01-03": "закрыто",
    },
    "музей природы": {"2027-01-07": "закрыто"},
}

check(not store.is_closed("Культурно", date(2027, 1, 7)),
      "«Культурно» не путается с экспоцентром Солнца")
check(not store.is_closed("Культурно", date(2027, 1, 3)),
      "«Культурно» не путается с центром «Диалог Сибирь»")
check(store.is_closed("Музей природы г. Новосибирска", date(2027, 1, 7)),
      "короткое «Музей природы» по-прежнему ловит полное название")
check(ClosureStore._same("Музей природы", "Новосибирский краеведческий музей, Музей природы"),
      "название внутри списка площадок по-прежнему ловится")
check(ClosureStore._same("Центр «Диалог Сибирь»", "ЦЕНТР «ДИАЛОГ СИБИРЬ»"),
      "регистр и кавычки не мешают точному совпадению")
check(not ClosureStore._same("Культурно-исторический экспоцентр Солнца", "Культурно"),
      "часть слова «культурно» не считается отдельным словом")

print("ошибок", len(errors))
raise SystemExit(1 if errors else 0)

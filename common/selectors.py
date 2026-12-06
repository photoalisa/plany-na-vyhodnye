"""Запасные селекторы: на одно поле несколько вариантов, срабатывает первый.

Зачем: площадки меняют вёрстку, и парсер с одним селектором молча отдаёт ноль
строк. Здесь у поля есть список вариантов от точного к общему, а какой именно
сработал — запоминается, чтобы отчёт качества показал начавшуюся деградацию
раньше, чем источник перестанет отдавать события.
"""

from __future__ import annotations

import bs4

# Ключ: подпись поля. Значение: «первый селектор -> сработавший».
FALLBACKS: dict[str, str] = {}


def pick_all(
    node: bs4.Tag,
    selectors: list[str] | tuple[str, ...],
    *,
    label: str = "",
    record: bool = True,
) -> tuple[list[bs4.Tag], str]:
    """Первый непустой набор элементов и селектор, который его дал.

    `record=False` — не запоминать срабатывание: нужно там, где запасной
    селектор законен на части страницы и вызывающий сам решит, о чём сообщать.
    """
    for sel in selectors:
        found = node.select(sel)
        if found:
            if record and label and sel != selectors[0]:
                FALLBACKS[label] = f"{selectors[0]} -> {sel}"
            return found, sel
    return [], ""


def pick(
    node: bs4.Tag,
    selectors: list[str] | tuple[str, ...],
    *,
    label: str = "",
    record: bool = True,
) -> tuple[bs4.Tag | None, str]:
    """Первый подходящий элемент и селектор."""
    items, sel = pick_all(node, selectors, label=label, record=record)
    return (items[0] if items else None), sel


def take_fallbacks() -> dict[str, str]:
    """Отдать накопленные срабатывания запасных селекторов и очистить счётчик."""
    seen = dict(FALLBACKS)
    FALLBACKS.clear()
    return seen

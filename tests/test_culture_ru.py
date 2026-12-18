"""Проверка устойчивости парсера Культуры.РФ.

    python tests/test_culture_ru.py

Сеть не нужна: проверяются повторы навигации, пропуск сбойной рубрики
и проброс ошибки источника наверх.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import collect  # noqa: E402
from parsers import culture_ru  # noqa: E402


def _html(payload: dict) -> str:
    return (
        '<html><head><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload, ensure_ascii=False)
        + "</script></head></html>"
    )


class FakePage:
    def __init__(self, result=None, by_url=None):
        self.result = result
        self.by_url = by_url or {}
        self.html = ""
        self.calls = []

    def goto(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = self.by_url.get(url.split("/")[-1].split("?")[0], self.result)
        if isinstance(result, Exception):
            raise result
        self.html = result or ""
        return None

    def content(self):
        return self.html

    def wait_for_timeout(self, ms):
        pass


def check() -> int:
    errors = 0
    culture_ru.RETRY_PAUSE = 0
    culture_ru.PAUSE = 0
    html = _html({"props": {}})

    class RetryPage(FakePage):
        def __init__(self, results):
            super().__init__()
            self.results = list(results)

        def goto(self, url, **kwargs):
            self.calls.append((url, kwargs))
            result = self.results.pop(0)
            if isinstance(result, Exception):
                raise result
            self.html = result
            return None

    p = RetryPage([TimeoutError("slow"), html])
    got = culture_ru._load_page(p, "https://example.test/list")
    ok = got == html and len(p.calls) == 2 and p.calls[0][1]["timeout"] == culture_ru.NAV_TIMEOUT_MS
    print(("ok  " if ok else "FAIL") + " повтор после таймаута")
    errors += 0 if ok else 1

    p = RetryPage([TimeoutError("slow")] * culture_ru.NAV_ATTEMPTS)
    raised = False
    try:
        culture_ru._load_page(p, "https://example.test/list")
    except RuntimeError as exc:
        raised = "https://example.test/list" in str(exc) and "TimeoutError" in str(exc)
    ok = raised and len(p.calls) == culture_ru.NAV_ATTEMPTS
    print(("ok  " if ok else "FAIL") + " ошибка после всех повторов")
    errors += 0 if ok else 1

    detail_payload = {"props": {"pageProps": {"event": {
        "places": [{
            "_id": "p1", "title": "Парк", "address": "Новосибирская обл, г Новосибирск, ул. Тестовая, 1",
        }],
        "seances": [{
            "placeId": "p1", "localeStartDate": "2026-12-19T10:00:00",
            "startDate": "2026-12-19T03:00:00", "endDate": "2026-12-19T04:00:00",
        }],
        "text": "Описание события",
    }}}}
    detail_html = _html(detail_payload)
    item = {"_id": 1, "name": "test", "title": "Тест", "topPlaceTitle": "Парк"}
    p = RetryPage([TimeoutError("slow"), detail_html])
    detail = culture_ru._load_detail(p, item, "2026-12-19", "2026-12-20")
    ok = bool(detail and detail["seances"] == 1 and detail["place"] == "Парк")
    print(("ok  " if ok else "FAIL") + " повтор карточки события")
    errors += 0 if ok else 1

    p = RetryPage([TimeoutError("slow")] * culture_ru.DETAIL_ATTEMPTS)
    raised = False
    try:
        culture_ru._load_detail(p, item, "2026-12-19", "2026-12-20")
    except RuntimeError as exc:
        raised = "карточка 1" in str(exc)
    ok = raised and len(p.calls) == culture_ru.DETAIL_ATTEMPTS
    print(("ok  " if ok else "FAIL") + " ошибка карточки после повторов")
    errors += 0 if ok else 1

    list_html = _html({"props": {"pageProps": {"events": {
        "items": [{"_id": 7, "title": "Событие", "name": "sobytie"}],
        "pagination": {"total": 1},
    }}}})
    old_rubrics = culture_ru.RUBRICS
    culture_ru.RUBRICS = [
        ("vistavki", "выставка", "выставки"),
        ("prochie", "событие", "прочее"),
    ]
    try:
        class ListPage(FakePage):
            def goto(self, url, **kwargs):
                self.calls.append((url, kwargs))
                if "/vistavki/" in url:
                    raise TimeoutError("slow")
                self.html = list_html
                return None

        p = ListPage()
        items, kinds = culture_ru._collect_list(p, "2026-12-19", "2026-12-20")
        ok = len(items) == 1 and items[0]["_id"] == 7 and kinds == {7: "prochie"}
        print(("ok  " if ok else "FAIL") + " сбойная рубрика пропущена")
        errors += 0 if ok else 1
    finally:
        culture_ru.RUBRICS = old_rubrics

    old_fetch = culture_ru._fetch_playwright
    culture_ru._fetch_playwright = lambda: (_ for _ in ()).throw(TimeoutError("boom"))
    raised = False
    try:
        culture_ru.fetch()
    except TimeoutError:
        raised = True
    finally:
        culture_ru._fetch_playwright = old_fetch
    ok = raised
    print(("ok  " if ok else "FAIL") + " ошибка источника пробрасывается наверх")
    errors += 0 if ok else 1

    fake_module = SimpleNamespace(fetch=lambda: (_ for _ in ()).throw(TimeoutError("slow")))
    with patch.object(collect.importlib, "import_module", return_value=fake_module):
        stat, events = collect._run_source(
            SimpleNamespace(name="Культура.РФ", module="parsers.culture_ru"), date.today()
        )
    ok = (
        stat.status == "error"
        and "TimeoutError" in stat.message
        and stat.raw == 0
        and events == []
    )
    print(("ok  " if ok else "FAIL") + " ошибка попадает в summary и runs")
    errors += 0 if ok else 1

    print(f"итого: случаев 7, ошибок {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(check())

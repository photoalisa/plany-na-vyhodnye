"""Скачивает афиши для OCR-прототипов в временную папку.

Запуск:
    python scripts/download_ocr_posters.py

Скачивает:
  * афишу «Афиши интересных событий» из ленты событий МФК «Сан Сити»;
  * квадратные афиши расписания со страницы parkigoroda-nsk.ru/december_parki.

Картинки не попадают в репозиторий: они складываются в
    %TEMP%/gigatool/ (Windows) или /tmp/gigatool/ (Linux / GitHub Actions).
"""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image

BASE_DIR = Path(os.environ.get("TEMP") or "/tmp") / "gigatool"
POSTER_DIR = BASE_DIR / "park_posters"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
TIMEOUT = 60


def _get(url: str) -> requests.Response:
    r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": UA})
    r.raise_for_status()
    return r


def _safe_name(url: str, fallback: str) -> str:
    name = Path(unquote(urlparse(url).path)).name or fallback
    name = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._-]+", "_", name)
    return name or fallback


def download_mfk() -> str:
    events_url = "https://mfk-suncity.ru/events/"
    page_url = "https://mfk-suncity.ru/events/33076/"
    detail_html = ""
    try:
        listing = BeautifulSoup(_get(events_url).text, "html.parser")
        for card in listing.select(".elist .event, .evlist .event"):
            a = card.select_one("h2 a")
            if a and "афиша интересных событий" in a.get_text(" ", strip=True).lower():
                page_url = urljoin(events_url, a.get("href") or "")
                break
        detail_html = _get(page_url).text
    except Exception as exc:
        print(f"[mfk] не удалось открыть {page_url}: {exc}; пробую сохранённую страницу", file=sys.stderr)

    soup = BeautifulSoup(detail_html, "html.parser") if detail_html else None
    img = soup.select_one(".article .text img") if soup else None
    if img is None and soup:
        img = soup.select_one(".article .preview img")
    if img is None or not img.get("src"):
        raise RuntimeError("на странице Сан Сити не найдена картинка афиши")

    image_url = urljoin(page_url, img.get("src"))
    data = _get(image_url).content
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    # Имя файла ожидает scripts/mfk_poster_ocr.py по умолчанию.
    dest = BASE_DIR / "mfk_poster_dec2026.jpg"
    dest.write_bytes(data)
    (BASE_DIR / "mfk_poster_url.txt").write_text(image_url + "\n", encoding="utf-8")
    (BASE_DIR / "mfk_poster_page.txt").write_text(page_url + "\n", encoding="utf-8")
    print(f"[mfk] {page_url} -> {dest} ({len(data)} байт)")
    return str(dest)


def download_parks() -> list[str]:
    page_url = "https://parkigoroda-nsk.ru/december_parki"
    html = _get(page_url).text
    soup = BeautifulSoup(html, "html.parser")
    urls: list[str] = []
    for meta in soup.select("meta[itemprop='image']"):
        u = (meta.get("content") or "").strip()
        if not u or not any(u.lower().split("?")[0].endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            continue
        u = urljoin(page_url, u)
        if u not in urls:
            urls.append(u)

    if not urls:
        raise RuntimeError("на странице парков не найдены картинки расписания")

    if POSTER_DIR.exists():
        for old in POSTER_DIR.glob("*.png"):
            old.unlink()
        for old in POSTER_DIR.glob("*.jpg"):
            old.unlink()
    POSTER_DIR.mkdir(parents=True, exist_ok=True)

    saved: list[str] = []
    for url in urls:
        try:
            r = _get(url)
            im = Image.open(io.BytesIO(r.content))
            w, h = im.size
            # Отбираем квадратные афиши, отсекая шапку и подвал страницы.
            if w < 1000 or h < 1000 or abs(w - h) > 200:
                continue
            idx = len(saved) + 1
            dest = POSTER_DIR / f"{idx:02d}_{_safe_name(url, 'poster.png')}"
            dest.write_bytes(r.content)
            saved.append(str(dest))
        except Exception as exc:
            print(f"[parks] пропуск {url}: {exc}", file=sys.stderr)

    if not saved:
        raise RuntimeError("не удалось скачать ни одной квадратной афиши парков")
    print(f"[parks] {page_url} -> {len(saved)} афиш в {POSTER_DIR}")
    return saved


def main() -> int:
    try:
        download_mfk()
    except Exception as exc:
        print(f"[mfk] ошибка: {exc}", file=sys.stderr)
    try:
        saved = download_parks()
        print(f"[parks] скачано: {len(saved)}")
    except Exception as exc:
        print(f"[parks] ошибка: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Ардшинбанк: недвижимость разбита по марзам (/Information/yerevan, /lori ...),
машины — на главной странице раздела /Information/alienated-property.

Сайт на Nuxt: содержимое лежит в <script id="__NUXT_DATA__"> массивом строк,
сами списки — HTML-таблицами внутри этих строк.
"""
from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import http
from ..models import Lot, clean, guess_category, parse_price

SOURCE = "ardshinbank"
NAME = "Ардшинбанк"
BASE = "https://ardshinbank.am"

REGIONS = {
    "yerevan": "Ереван",
    "aragatsotn": "Арагацотн",
    "ararat": "Арарат",
    "armavir": "Армавир",
    "gegharkunik": "Гегаркуник",
    "kotayk": "Котайк",
    "lori": "Лори",
    "shirak": "Ширак",
    "syunik": "Сюник",
    "tavush": "Тавуш",
    "vayots-dzor": "Вайоц Дзор",
}

TAB_CATEGORY = {
    "Բնակարաններ": "apartment",
    "Առանձնատներ": "house",
    "Հասարակական/արտադրական տարածքներ": "commercial",
    "Հողատարածքներ": "land",
}

_NUXT_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _nuxt_strings(html: str) -> list[str]:
    m = _NUXT_RE.search(html)
    if not m:
        raise ValueError("На странице Ардшинбанка не найден __NUXT_DATA__")
    return [v for v in json.loads(m.group(1)) if isinstance(v, str)]


def _row_cells(tr) -> list:
    return tr.find_all(["td", "th"], recursive=False)


def _hid(*parts: str) -> str:
    return hashlib.md5("|".join(parts).encode()).hexdigest()[:12]


def parse_region(html: str, slug: str) -> list[Lot]:
    page_url = f"{BASE}/Information/{slug}?lang=hy"
    region = REGIONS.get(slug, "")
    lots: list[Lot] = []
    current_tab = None
    for s in _nuxt_strings(html):
        t = s.strip()
        if t in TAB_CATEGORY:
            current_tab = t
            continue
        if "<table" not in s:
            continue
        soup = BeautifulSoup(s, "lxml")
        rows = soup.find_all("tr")
        if not rows or "Հասցե" not in rows[0].get_text():
            continue  # русская/английская копия таблицы — пропускаем
        for tr in rows[1:]:
            cells = _row_cells(tr)
            if len(cells) < 2:
                continue
            address = clean(cells[0].get_text()).replace("Ծ*", "").strip(" -–")
            price = parse_price(cells[-1].get_text())
            if not address or not price:
                continue
            pdf = tr.find("a", href=True)
            pdf_url = urljoin(f"{BASE}/Information/", pdf["href"]) if pdf else ""
            category = TAB_CATEGORY.get(current_tab or "") or guess_category(address)
            lots.append(
                Lot(
                    source=SOURCE,
                    source_name=NAME,
                    source_id=f"{slug}-{_hid(address)}",
                    category=category,
                    title=address,
                    address=address,
                    region=region,
                    price=price,
                    url=page_url,
                    extra={"pdf": pdf_url} if pdf_url else {},
                )
            )
    return lots


def parse_vehicles(html: str) -> list[Lot]:
    page_url = f"{BASE}/Information/alienated-property?lang=hy"
    lots: list[Lot] = []
    for s in _nuxt_strings(html):
        if "<table" not in s or "Ավտոմեքենայի մակնիշ" not in s:
            continue
        soup = BeautifulSoup(s, "lxml")
        for tr in soup.find_all("tr")[1:]:
            cells = [clean(c.get_text()) for c in _row_cells(tr)]
            if len(cells) < 5:
                continue
            _, model, year, mileage, price_txt = cells[:5]
            price = parse_price(price_txt)
            if not model or not price:
                continue
            title = f"{model}, {year}".strip(", ")
            lots.append(
                Lot(
                    source=SOURCE,
                    source_name=NAME,
                    source_id=f"car-{_hid(model, year)}",
                    category="car",
                    title=title,
                    price=price,
                    url=page_url,
                    description=f"Пробег: {mileage} км" if mileage else "",
                )
            )
    return lots


def fetch() -> list[Lot]:
    lots = parse_vehicles(http.get(f"{BASE}/Information/alienated-property?lang=hy").text)
    for slug in REGIONS:
        lots.extend(parse_region(http.get(f"{BASE}/Information/{slug}?lang=hy").text, slug))
    # одна и та же строка иногда дублируется в таблице
    unique = {lot.key: lot for lot in lots}
    return list(unique.values())

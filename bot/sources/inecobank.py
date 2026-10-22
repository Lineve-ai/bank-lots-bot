"""Инекобанк: https://www.inecobank.am/hy/useful-information/disposed-property?category=..."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import http
from ..models import Lot, clean, detect_region, guess_category, parse_price

SOURCE = "inecobank"
NAME = "Инекобанк"
BASE = "https://www.inecobank.am"
PAGE = BASE + "/hy/useful-information/disposed-property?category={}"

# значение ?category= -> наша категория (None = определить по тексту)
CATEGORY_PAGES = {
    "house": None,          # дома и квартиры вперемешку
    "land1": "land",
    "factory1": "commercial",
    "other1": None,
}


def parse(html: str, page_cat: str) -> list[Lot]:
    soup = BeautifulSoup(html, "lxml")
    fixed = CATEGORY_PAGES.get(page_cat)
    lots = []
    for card in soup.select(".propertyContentCard"):
        title_el = card.select_one("h5")
        title = clean(title_el.get_text()) if title_el else ""
        if not title:
            continue
        price_el = card.select_one("h4")
        addr_el = card.select_one("p.address")
        address = clean(addr_el.get_text()) if addr_el else ""
        img = card.select_one("img[src]")
        photo = ""
        ident = ""
        if img:
            src = img["src"]
            photo = urljoin(BASE, re.sub(r"/image/\d+w/", "/image/", src))
            m = re.search(r"/image/dA/([0-9a-f-]+)/", src)
            ident = m.group(1) if m else ""
        if not ident:
            ident = hashlib.md5((title + address).encode()).hexdigest()[:12]
        category = fixed or guess_category(title)
        if category == "other" and page_cat == "house":
            category = "house"
        lots.append(
            Lot(
                source=SOURCE,
                source_name=NAME,
                source_id=ident,
                category=category,
                title=title,
                address=address,
                region=detect_region(title, address),
                price=parse_price(price_el.get_text() if price_el else None),
                photo=photo,
                url=PAGE.format(page_cat),
            )
        )
    return lots


def fetch() -> list[Lot]:
    lots: list[Lot] = []
    for cat in CATEGORY_PAGES:
        lots.extend(parse(http.get(PAGE.format(cat)).text, cat))
    return lots

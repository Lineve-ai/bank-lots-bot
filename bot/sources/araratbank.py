"""Араратбанк: https://www.araratbank.am/hy/otarvogh-guyq/<категория>/"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import http
from ..models import Lot, clean, detect_region, parse_price

SOURCE = "araratbank"
NAME = "Араратбанк"
BASE = "https://www.araratbank.am"

CATEGORY_PAGES = {
    "apartment": "apartment",
    "house": "house",
    "mansion": "house",
    "land_areas": "land",
    "shop": "commercial",
    "industrial_buildings": "commercial",
    "public_buildings": "commercial",
    "other": "other",
}


def parse(html: str, page_slug: str) -> list[Lot]:
    soup = BeautifulSoup(html, "lxml")
    category = CATEGORY_PAGES.get(page_slug, "other")
    page_url = f"{BASE}/hy/otarvogh-guyq/{page_slug}/"
    lots = []
    for li in soup.select("li.main-list__item"):
        title = clean(li.select_one(".main-list__title").get_text() if li.select_one(".main-list__title") else "")
        if not title:
            continue
        price_el = li.select_one(".files__list-size")
        desc_el = li.select_one(".main-list__description")
        region = ""
        for item in li.select(".main-list__inner-list-item"):
            label = clean(item.select_one(".main-list__inner-list-item-title").get_text()) if item.select_one(".main-list__inner-list-item-title") else ""
            if "Մարզ" in label or "Քաղաք" in label:
                region = clean(item.select_one("strong").get_text()) if item.select_one("strong") else ""
        photo_a = li.select_one("a.inner-box__img-item[href]")
        photo = urljoin(BASE, photo_a["href"]) if photo_a else ""
        # Стабильный id: папка с фото/PDF лота, иначе хэш заголовка
        ident = ""
        m = re.search(r"/alienableproperty/\d+/(\d+)", photo or "")
        if m:
            ident = m.group(1)
        else:
            pdf = li.select_one("a[href$='.pdf']")
            m = re.search(r"/(\d+)\.pdf", pdf["href"]) if pdf else None
            ident = m.group(1) if m else hashlib.md5(title.encode()).hexdigest()[:12]
        lots.append(
            Lot(
                source=SOURCE,
                source_name=NAME,
                source_id=ident,
                category=category,
                title=title,
                address=title,
                region=detect_region(title, region) or region,
                price=parse_price(price_el.get_text() if price_el else None),
                description=clean(desc_el.get_text() if desc_el else "")[:600],
                photo=photo,
                url=page_url,
            )
        )
    return lots


def fetch() -> list[Lot]:
    lots: list[Lot] = []
    for slug in CATEGORY_PAGES:
        html = http.get(f"{BASE}/hy/otarvogh-guyq/{slug}/").text
        lots.extend(parse(html, slug))
    return lots

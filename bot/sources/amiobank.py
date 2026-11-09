"""АМИО Банк: https://amiobank.am/alienable-assets/immovable?page=N

Сайт на Next.js: все данные лежат JSON-ом в теге <script id="__NEXT_DATA__">.
"""
from __future__ import annotations

import json
import math
import re

from .. import http
from ..models import Lot, clean, detect_region, guess_category, parse_price, refine_category

SOURCE = "amiobank"
NAME = "АМИО Банк"
BASE = "https://amiobank.am"
LIST = BASE + "/alienable-assets/immovable?page={}"

_NEXT_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)


def _assets(html: str) -> dict:
    m = _NEXT_RE.search(html)
    if not m:
        raise ValueError("На странице АМИО не найден __NEXT_DATA__")
    data = json.loads(m.group(1))
    return data["props"]["pageProps"]["data"]["alienableAssets"]


def parse(html: str) -> tuple[list[Lot], int]:
    """Возвращает (лоты страницы, всего лотов)."""
    assets = _assets(html)
    total = int((assets.get("pageInfo") or {}).get("total") or 0)
    lots = []
    for node in assets.get("nodes") or []:
        title = clean(node.get("title"))
        slug = node.get("slugId")
        if not slug:
            continue
        address = clean(node.get("address"))
        desc = clean(node.get("description"))
        photo = ""
        images = node.get("images") or []
        if images:
            img = images[0]
            fmt = (img.get("formats") or {}).get("large") or (img.get("formats") or {}).get("medium") or {}
            photo = fmt.get("url") or img.get("url") or ""
        lots.append(
            Lot(
                source=SOURCE,
                source_name=NAME,
                source_id=slug,
                category=refine_category(guess_category(f"{title} {desc}"), desc),
                title=title,
                address=address,
                region=detect_region(address),
                price=parse_price(node.get("price")),
                description=desc[:600],
                photo=photo,
                url=f"{BASE}/alienable-assets/immovable/{slug}",
            )
        )
    return lots, total


def fetch() -> list[Lot]:
    lots, total = parse(http.get(LIST.format(1)).text)
    per_page = max(len(lots), 1)
    pages = min(math.ceil(total / per_page), 50) if total else 1
    for page in range(2, pages + 1):
        more, _ = parse(http.get(LIST.format(page)).text)
        if not more:
            break
        lots.extend(more)
    return lots

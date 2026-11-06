"""grav.am — витрина заложенного имущества Америабанка, раздел «Շուտով վաճառքում»
(«Скоро в продаже»). Это прямая продажа, не аукцион: обычно без цены, с контактом.

Основные разделы grav.am не берём: они повторяют аукционы Америабанка на бирже,
которые бот и так читает (например, Toyota LC300 и дом в Сари Тахе).
Сайт сделан на Wix, текст страницы есть в HTML без запуска JavaScript.
"""
from __future__ import annotations

import re
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .. import cba, http
from ..models import Lot, clean, detect_region, guess_category

SOURCE = "grav"
NAME = "grav.am"
BASE = "https://www.grav.am"

# страница раздела -> категория (None = определить по названию)
LISTS = {
    "/real-estate-sale": None,
    "/cars-sale": "car",
    "/business-sale": "commercial",
}

_ITEM_LINK = re.compile(r"^https://www\.grav\.am/[^/]+/[^/?#]+$")


def item_links(html: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    seen: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if _ITEM_LINK.match(href) and href not in seen:
            seen.append(href)
    return seen


def _lines(html: str) -> tuple[list[str], str, str]:
    soup = BeautifulSoup(html, "lxml")
    title = clean(soup.title.get_text()) if soup.title else ""
    og = soup.find("meta", attrs={"property": "og:image"})
    photo = og["content"] if og and og.get("content") else ""
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    lines = [clean(s) for s in soup.stripped_strings]
    lines = [s for s in lines if s]
    start = next((i for i, l in enumerate(lines) if "Վերադարձ" in l), None)
    if start is None:
        return [], title, photo
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("Կապ մեզ հետ")), len(lines))
    return lines[start + 1:end], title, photo


def parse_price(text: str, usd: float | None) -> tuple[int | None, str]:
    """-> (цена в драмах для сравнения или None, как показать в посте)."""
    m = re.search(
        r"գին[ը]?\s*[`՝:'’]?\s*(սկսած\s*)?(\d[\d,\. ]*\d)\s*(ԱՄՆ դոլար|դոլար|\$|ՀՀ դրամ|դրամ)",
        text, re.I,
    )
    if not m:
        return None, ""
    number = int(re.sub(r"\D", "", m.group(2)))
    prefix = "от " if m.group(1) else ""
    if "դոլար" in m.group(3) or "$" in m.group(3):
        shown = f"{prefix}{number:,} $".replace(",", " ")
        if usd:
            shown += f" (≈ {round(number * usd / 1_000_000, 1):g} млн ֏)".replace(".", ",")
        # долларовую цену не сравниваем: иначе колебания курса дадут ложные «снижения»
        return None, shown
    return number, ""


def parse_item(html: str, url: str, fixed_category: str | None, usd: float | None = None) -> Lot | None:
    lines, page_title, photo = _lines(html)
    if not lines:
        return None
    title = lines[0]
    rest = lines[1:]
    if "Նկարագրություն" in rest:
        cut = rest.index("Նկարագրություն")
        address, body = ", ".join(rest[:cut]).replace(",,", ","), rest[cut + 1:]
    elif rest and len(rest[0]) < 120 and not rest[0].startswith(title[:20]):
        address, body = rest[0], rest[1:]
    else:
        address, body = "", rest
    unique: list[str] = []
    for l in body:
        if l not in unique and l != title:
            unique.append(l)
    description = " ".join(unique)
    price, price_text = parse_price(description, usd)
    category = fixed_category or guess_category(title)
    if category == "other":
        category = guess_category(description)
    slug = unquote(url.rstrip("/").split("/", 3)[-1])
    return Lot(
        source=SOURCE,
        source_name=NAME,
        source_id=slug,
        category=category,
        title=title,
        address=address.strip(" ,"),
        region=detect_region(address, title, description),
        price=price,
        description=description[:500],
        photo=photo,
        url=url,
        extra={
            "badge": "🔜 Скоро в продаже · витрина Америабанка",
            "price_text": price_text,
            "text": description,
            "page_title": page_title,
        },
    )


def dedupe(lots: list[Lot]) -> list[Lot]:
    """На grav.am бывает, что разные ссылки открывают одну и ту же страницу
    (ссылка на BMW X6 показывает грузовики IVECO) — оставляем одну."""
    seen, out = set(), []
    for lot in lots:
        sig = (lot.title, lot.description)
        if sig not in seen:
            seen.add(sig)
            out.append(lot)
    return out


# Площадь с дробной частью: «488.19 ք.մ», «490,7 քմ» — по ней ищем тот же объект на бирже
_AREA = re.compile(r"(\d{2,4})[.,](\d{1,2})\s*ք\s*[.․]?\s*մ")  # «ք.մ», «ք․մ» (армянская точка), «քմ»


def _areas(text: str) -> set[str]:
    return {f"{a}.{b.rstrip('0') or '0'}" for a, b in _AREA.findall(text or "")}


def link_with_auctions(grav_lots: list[Lot], others: list[Lot]) -> None:
    """Если объект с grav.am уже выставлен на аукцион на бирже — пишем об этом в посте."""
    index: dict[str, Lot] = {}
    for lot in others:
        if lot.source != "borsa":
            continue
        for area in _areas((lot.extra or {}).get("text", "") + " " + lot.title):
            index.setdefault(area, lot)
    for lot in grav_lots:
        for area in _areas(lot.description):
            match = index.get(area)
            if match:
                lot.extra["auction_match"] = {"price": match.price, "url": match.url}
                break


def fetch() -> list[Lot]:
    usd = cba.usd_rate()
    lots: list[Lot] = []
    for path, category in LISTS.items():
        for url in item_links(http.get(BASE + path).text):
            lot = parse_item(http.get(url).text, url, category, usd)
            if lot:
                lots.append(lot)
    return dedupe(lots)

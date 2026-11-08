"""grav.am — витрина имущества Америабанка. Это прямая продажа, не аукцион.

Два вида разделов:
  • основные (квартиры, дома, земля, машины, бизнес) — объекты с ценой,
    часто в долларах; отдельные из них параллельно идут на аукцион на бирже;
  • «Շուտով վաճառքում» («Скоро в продаже») — обычно без цены, с контактом.
Если тот же объект есть на бирже (совпали площадь с дробью или VIN), в пост с grav.am
добавляется строка про аукцион, а отдельный пост с биржи не публикуется.
Сайт сделан на Wix, текст страницы есть в HTML без запуска JavaScript.
"""
from __future__ import annotations

import re
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .. import cba, http
from ..models import Lot, clean, detect_region, guess_category

SOURCE = "grav"
NAME = "Америабанк · grav.am"
BASE = "https://www.grav.am"

# страница раздела -> категория (None = определить по названию)
LISTS = {
    "/apartments": "apartment",
    "/privet-house": "house",
    "/land-armenia": "land",
    "/avto-cars": "car",
    "/small-business": "commercial",
    "/medium-business": "commercial",
    # «Скоро в продаже»
    "/real-estate-sale": None,
    "/cars-sale": "car",
    "/business-sale": "commercial",
}
COMING_SOON = {"/real-estate-sale", "/cars-sale", "/business-sale"}
BADGE_SALE = "🏦 Прямая продажа от Америабанка"
BADGE_SOON = "🔜 Скоро в продаже · витрина Америабанка"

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


_PRICE = re.compile(
    r"գին[ը]?\s*[`՝:'’\-–]?\s*(սկսած\s*)?(\$\s*)?(\d[\d,\. ]*\d)\s*(ԱՄՆ դոլար|դոլար|\$|ՀՀ դրամ|դրամ)?",
    re.I,
)


def _price_match(text: str) -> tuple[int, bool, str] | None:
    """-> (число, в долларах ли, «от »/"") или None."""
    for m in _PRICE.finditer(text or ""):
        cur = m.group(4) or ("$" if m.group(2) else "")
        if not cur:
            continue
        return int(re.sub(r"\D", "", m.group(3))), ("դոլար" in cur or "$" in cur), ("от " if m.group(1) else "")
    return None


def parse_price(text: str, usd: float | None) -> tuple[int | None, str]:
    """-> (цена в драмах для сравнения или None, как показать в посте)."""
    found = _price_match(text)
    if not found:
        return None, ""
    number, in_usd, prefix = found
    if in_usd:
        shown = f"{prefix}{number:,} $".replace(",", " ")
        if usd:
            shown += f" (≈ {round(number * usd / 1_000_000, 1):g} млн ֏)".replace(".", ",")
        # долларовую цену не сравниваем: иначе колебания курса дадут ложные «снижения»
        return None, shown
    return number, ""


def parse_item(html: str, url: str, fixed_category: str | None, usd: float | None = None,
               badge: str = BADGE_SOON) -> Lot | None:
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
    extra = {
        "badge": badge,
        "price_text": price_text,
        "text": description,
        "page_title": page_title,
    }
    found = _price_match(description)
    if found and found[1] and usd:
        # примерная цена в драмах — только для сравнения с рынком, не для «снижений»
        extra["price_amd_est"] = round(found[0] * usd)
    units = len(re.findall(r"հասցեում գտնվող\s+\S+\s+\S", description))
    if units >= 2:
        extra["units"] = units              # на одной странице продаётся сразу несколько помещений
    # регион — сначала по адресу и заголовку: в описании бывает «вид на Арарат»
    region = detect_region(address, title) or detect_region(description)
    return Lot(
        source=SOURCE,
        source_name=NAME,
        source_id=slug,
        category=category,
        title=title,
        address=address.strip(" ,"),
        region=region,
        price=price,
        description=description[:500],
        photo=photo,
        url=url,
        extra=extra,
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


_VIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{11,17}\b")


def _vins(text: str) -> set[str]:
    return {v for v in _VIN.findall(text or "") if re.search(r"\d", v) and re.search(r"[A-Z]", v)}


def link_with_auctions(grav_lots: list[Lot], others: list[Lot]) -> set[str]:
    """Если объект с grav.am уже выставлен на аукцион на бирже — пишем об этом в посте.
    Возвращает ключи лотов биржи, которые повторяют grav.am (их отдельно не публикуем)."""
    by_area: dict[str, Lot] = {}
    by_vin: dict[str, Lot] = {}
    for lot in others:
        if lot.source != "borsa":
            continue
        text = (lot.extra or {}).get("text", "") + " " + lot.title + " " + lot.description
        for area in _areas(text):
            by_area.setdefault(area, lot)
        for vin in _vins(text):
            by_vin.setdefault(vin, lot)
    twins: set[str] = set()
    for lot in grav_lots:
        text = (lot.extra or {}).get("text", "") or lot.description
        match = None
        if lot.category == "car":
            for vin in _vins(text):
                # на grav.am VIN бывает обрезан на символ — сравниваем по началу
                match = by_vin.get(vin) or next((l for v, l in by_vin.items() if v.startswith(vin) or vin.startswith(v)), None)
                if match:
                    break
        elif not lot.extra.get("units"):
            match = next((by_area[a] for a in _areas(text) if a in by_area), None)
        if match:
            lot.extra["auction_match"] = {"price": match.price, "url": match.url}
            twins.add(match.key)
    return twins


def fetch() -> list[Lot]:
    usd = cba.usd_rate()
    lots: list[Lot] = []
    for path, category in LISTS.items():
        badge = BADGE_SOON if path in COMING_SOON else BADGE_SALE
        for url in item_links(http.get(BASE + path).text):
            lot = parse_item(http.get(url).text, url, category, usd, badge)
            if lot:
                lots.append(lot)
    return dedupe(lots)

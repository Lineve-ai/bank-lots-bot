"""Ереванская товарная биржа (borsa.am): аукционы банков и кредитных организаций.

Списки лотов отдаются JSON-ом (DataTables): POST /lots/<раздел>.json
Поля строки: "0" код лота, "2" описание, "5" начальная цена, "6" текущая
стартовая цена (у голландских аукционов она снижается каждый день), "date".
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .. import cba, http
from ..models import Lot, clean, detect_region, guess_category, parse_price
from ..ru import building_area, land_area, land_text

SOURCE = "borsa"
NAME = "Биржа borsa.am"
BASE = "https://borsa.am"

# Префиксы кодов продавцов, которые удалось сопоставить с объявлениями биржи
SELLERS = {
    "ԱԲ": "Америабанк",
    "ԿԲ": "Центральный банк",
    "ՎՏԲ": "ВТБ-Армения",
    "ԱՄԻՕ": "АМИО Банк",
}

SECTIONS = {"realty": None, "transport": "car"}  # золото обрабатывается отдельно


def fetch_rows(section: str, page_size: int = 100) -> list[dict]:
    rows: list[dict] = []
    start = 0
    while True:
        resp = http.post(
            f"{BASE}/lots/{section}.json",
            data={"draw": "1", "start": str(start), "length": str(page_size)},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        payload = resp.json()
        batch = payload.get("data") or []
        rows.extend(batch)
        total = int(payload.get("recordsFiltered") or payload.get("recordsTotal") or 0)
        start += page_size
        if not batch or start >= total or start > 2000:
            return rows


def _seller(code: str) -> str:
    prefix = re.split(r"[\s\-_]", code.strip(), maxsplit=1)[0]
    return SELLERS.get(prefix, "")


def _hid(*parts: str) -> str:
    return hashlib.md5("|".join(parts).encode()).hexdigest()[:10]


# Колонка «Չափ. միավոր» (единица измерения): цена в таблице — за одну единицу.
_PIECE_UNITS = {"", ".", "-", "հատ", "համալիր", "լոտ", "միավոր", "կոմպլեկտ"}
_M2_UNIT = re.compile(r"ք\s*[.․]?\s*մ|մ2|м2|м²")


def _short_money(v: float) -> str:
    """2 487 252 000 -> «≈2 487 млн ֏», 45 300 000 -> «≈45,3 млн ֏».
    Без миллиардов: в Армении крупные суммы привычнее считать в миллионах."""
    if v >= 1e8:
        return f"≈{round(v / 1e6):,}".replace(",", " ") + " млн ֏"
    if v >= 1e6:
        return "≈" + f"{v / 1e6:.1f}".replace(".", ",").removesuffix(",0") + " млн ֏"
    return f"{round(v):,}".replace(",", " ") + " ֏"


def _unit_price(r: dict, desc: str, category: str) -> tuple[int | None, int | None, str, str] | None:
    """(цена лота целиком, начальная цена, цена для поста, пояснение) с учётом единицы измерения.
    None — лот не публикуем: аренда или незнакомая единица."""
    unit = clean(r.get("3")).lower()
    current, start = parse_price(r.get("6")), parse_price(r.get("5"))
    try:
        qty = float(str(r.get("4") or "1").replace(",", "."))
    except ValueError:
        qty = 1.0
    if "ամիս" in unit or "տարի" in unit:          # аренда за месяц/год — это не продажа
        return None
    if _M2_UNIT.search(unit):
        area = land_area(desc) if category == "land" else (building_area(desc) or land_area(desc))
        per_m2 = (f"{current:,}".replace(",", " ") + " ֏ за 1 м²") if current else ""
        if not area:
            return None, None, per_m2, "Площадь в описании не указана"
        # Главное в посте — цена за метр: такие участки часто продают и частями.
        # Цена лота целиком нужна боту, чтобы замечать снижения.
        whole = "Весь участок" if category == "land" else "Вся площадь"
        area_txt = land_text(area)            # как в заголовке поста: «12,4 га», «850 м²»
        parts = " · продаётся целиком или частями" if "առանձին" in desc else ""
        return (round(current * area) if current else None,
                round(start * area) if start else None,
                per_m2,
                f"{whole} {area_txt} — {_short_money(current * area)}{parts}" if current else "")
    if unit in _PIECE_UNITS:
        if unit == "հատ" and qty > 1 and qty.is_integer():
            n = int(qty)
            return (current * n if current else None, start * n if start else None, "",
                    f"{n} шт. по {current:,} ֏".replace(",", " ") if current else "")
        return current, start, "", ""
    print(f"borsa: незнакомая единица измерения «{unit}» — лот пропущен: {clean(desc)[:80]}")
    return None


def parse_items(rows: list[dict], section: str) -> list[Lot]:
    lots: list[Lot] = []
    for r in rows:
        code_full = clean(r.get("0"))
        desc = (r.get("2") or "").strip()
        current = parse_price(r.get("6"))
        if not desc or not current or desc.startswith("1․ Բորսայի") or desc.startswith("1. Բորսայի"):
            continue
        code = code_full.split(")")[0].strip()
        auction_note = clean(code_full.split(")", 1)[1]) if ")" in code_full else ""
        lines = [clean(x) for x in desc.splitlines() if clean(x)]
        title = lines[0] if lines else clean(desc)[:120]
        address = ""
        m = re.search(r"Հասցե՝\s*(.+)", desc)
        if m:
            address = clean(m.group(1))
        # тип объекта — в первой строке описания («Բնակարան, մակերեսը…»)
        category = SECTIONS.get(section) or guess_category(title.split(",")[0])
        if category == "other":
            category = guess_category(desc)
        priced = _unit_price(r, desc, category)
        if priced is None:
            continue
        current, start_price, price_text, unit_note = priced
        if not current and not price_text:
            continue
        seller = _seller(code)
        lots.append(
            Lot(
                source=SOURCE,
                source_name=f"{seller} (аукцион на бирже)" if seller else NAME,
                source_id=f"{section}-{code}-{_hid(title)}",
                category=category,
                title=title.replace("Ավտոմեքենա՝", "").strip() if category == "car" else title,
                address=address,
                region=detect_region(address, desc),
                price=current,
                start_price=start_price if start_price and current and start_price > current else None,
                description=" · ".join(lines[1:])[:500] if category == "car" else "",
                url=f"{BASE}/lots/{section}.html?lang=hy",
                extra={"auction": auction_note, "text": clean(desc),
                       **({"price_note": unit_note} if unit_note else {}),
                       **({"price_text": price_text} if price_text else {})},
            )
        )
    return lots


def _item_name(text: str) -> str:
    """'կախազարդ, кулон' -> 'кулон'; без русского перевода — как есть."""
    text = clean(text).split("/")[0]
    ru = [w.strip() for w in text.split(",") if re.search("[а-яА-Я]", w)]
    return ", ".join(ru) if ru else clean(text)


def _floats(value) -> list[float]:
    out = []
    for part in str(value or "").split("/"):
        try:
            out.append(float(part.strip().replace(",", ".")))
        except ValueError:
            pass
    return out


def _gold_seller(code: str) -> str:
    m = re.match(r"[\s'’\"«]*([Ա-և]+)", code or "")
    return m.group(1) if m else ""


_CODE_RE = re.compile(r"[Ա-և]+[\s\-_]*([\d][\d/_ ]*)")


def _code_nums(code: str) -> list[tuple[int, ...]]:
    """'ՎՏԲ_26_1781-ՎՏԲ_26_1822' -> [(26, 1781), (26, 1822)]; 'ԱՄԻՕ - 71/26' -> [(71, 26)]."""
    return [tuple(int(n) for n in re.findall(r"\d+", m)) for m in _CODE_RE.findall(code or "")]


def _gold_content(weights: list[float], probes_raw: str) -> tuple[float, bool]:
    """Граммы чистого золота и признак «есть бриллианты».

    Проба указывается через «/» для каждой части лота; бриллианты отмечены
    чистотой камня (VS2, SI1...) — их вес в каратах в золото не считаем.
    Если проб меньше, чем весов, берём самую низкую пробу (с запасом).
    """
    tokens = [t.strip() for t in str(probes_raw or "").split("/") if t.strip()]
    stones = any(not t.isdigit() for t in tokens)
    if len(tokens) == len(weights):
        pairs = [(w, int(t)) for w, t in zip(weights, tokens) if t.isdigit()]
    else:
        nums = [int(t) for t in tokens if t.isdigit()]
        low = min(nums) if nums else 0
        gold_weights = weights[: max(len(weights) - (len(tokens) - len(nums)), 0)]
        pairs = [(w, low) for w in gold_weights]
    pure = sum(w * p / 1000 for w, p in pairs if 300 <= p <= 1000)
    return pure, stones


def _verdict(ratio: float) -> str:
    pct = round(ratio * 100)
    if ratio < 0.9:
        return f"🔥 {pct}% от стоимости золота по цене ЦБ — дешевле металла"
    if ratio <= 1.1:
        return f"⚖️ {pct}% от стоимости золота по цене ЦБ — изделия по цене металла"
    return f"{pct}% от стоимости золота по цене ЦБ — дороже металла на {pct - 100}%"


def parse_gold(rows: list[dict], gold_rate: float | None = None, rate_date: str = "") -> list[Lot]:
    """Сотни мелких украшений сводим в посты по аукционам.

    - Партия «որպես մեկ միասնական միավոր» (одним лотом) — отдельный пост на партию,
      лоты партии перечислены диапазонами в коде сводной строки.
    - Остальные лоты продавца продаются по отдельности — один пост на продавца,
      с ценой самого доступного лота.
    Поле "date" у биржи — дата списка, а не торгов, поэтому в id его не используем.
    """
    bundles: list[dict] = []
    items: list[dict] = []
    for r in rows:
        code = clean(r.get("0"))
        text = r.get("2") or ""
        if not code:
            continue
        seller = _gold_seller(code)
        if "լոտերի աճուրդ" in text:
            nums = _code_nums(code)
            ranges = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            date = re.search(r"աճուրդը՝\s*(\d{2})\.(\d{2})[.․](\d{4})", text)
            bundles.append({
                "seller": seller,
                "ranges": ranges,
                "price": parse_price(r.get("8")),
                "single": "միասնական" in text,
                "date": f"{date.group(1)}.{date.group(2)}.{date.group(3)}" if date else "",
                "items": [],
            })
            continue
        weights = _floats(r.get("5")) or _floats(r.get("4"))
        pure, stones = _gold_content(weights, r.get("6"))
        stones = stones or bool(re.search(r"ադամանդ|бриллиант", text, re.I))
        nums = _code_nums(code)
        items.append({
            "seller": seller,
            "num": nums[0] if nums else (),
            "code": code,
            "name": _item_name(text),
            "grams": sum(weights) if not stones else sum(weights[:1]),
            "pure": pure,
            "stones": stones,
            "price": parse_price(r.get("8")) or 0,
            "probes": [int(t) for t in re.findall(r"\d{3}", str(r.get("6") or "")) if 300 <= int(t) <= 1000],
        })

    loose: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        home = next(
            (b for b in bundles if b["seller"] == it["seller"] and it["num"]
             and any(lo <= it["num"] <= hi for lo, hi in b["ranges"])),
            None,
        )
        (home["items"] if home else loose[it["seller"]]).append(it)

    def common(group: list[dict]) -> dict:
        probes = sorted({p for i in group for p in i["probes"]})
        gold_only = [i for i in group if not i["stones"] and i["pure"] and i["price"]]
        ratio = None
        if gold_rate and gold_only:
            ratio = sum(i["price"] for i in gold_only) / (sum(i["pure"] for i in gold_only) * gold_rate)
        return {
            "probe_txt": (f"{probes[0]}–{probes[-1]}" if len(probes) > 1 else str(probes[0])) if probes else "",
            "stones": sum(1 for i in group if i["stones"]),
            "grams": sum(i["grams"] for i in group),
            "ratio": ratio,
        }

    def num_txt(n: tuple) -> str:
        return ".".join(str(x) for x in n)

    lots: list[Lot] = []
    for b in bundles:
        group = b["items"]
        if not group or not b["ranges"]:
            continue
        info = common(group)
        seller_name = SELLERS.get(b["seller"], b["seller"])
        single = b["single"]
        details = [
            f"Дата торгов: {b['date']}" if b["date"] else "",
            f"Проба: {info['probe_txt']}" if info["probe_txt"] else "",
            f"Вес: {info['grams']:.1f} г" if info["grams"] else "",
        ]
        lots.append(Lot(
            source=SOURCE,
            source_name=f"{seller_name} (аукцион на бирже)",
            source_id=f"gold-{b['seller']}-{num_txt(b['ranges'][0][0])}-{num_txt(b['ranges'][-1][1])}",
            category="gold",
            title=(f"Партия золотых украшений (лотов: {len(group)}) — продаётся только целиком"
                   if single else f"Аукцион золотых украшений (лотов: {len(group)})"),
            price=b["price"] or sum(i["price"] for i in group) or None,
            description=" · ".join(x for x in details if x),
            url=f"{BASE}/lots/gold.html?lang=hy",
            extra={
                "gold_mode": "bundle" if single else "items",
                "gold_check": _verdict(info["ratio"]) if info["ratio"] else "",
                "stones": info["stones"],
                "rate": gold_rate, "rate_date": rate_date,
            },
        ))
    for seller, group in loose.items():
        info = common(group)
        seller_name = SELLERS.get(seller, seller)
        priced = [i for i in group if i["price"]]
        cheapest = min(priced, key=lambda i: i["price"]) if priced else None
        details = [f"Проба: {info['probe_txt']}" if info["probe_txt"] else ""]
        if cheapest:
            g_txt = f", {cheapest['grams']:g} г" if cheapest["grams"] else ""
            price_txt = f"{cheapest['price']:,}".replace(",", " ")
            details.append(f"Самый доступный лот: {cheapest['name']}{g_txt} — {price_txt} ֏")
        nums = sorted(i["num"] for i in group if i["num"])
        span = f"{num_txt(nums[0])}-{num_txt(nums[-1])}" if nums else str(len(group))
        lots.append(Lot(
            source=SOURCE,
            source_name=f"{seller_name} (аукцион на бирже)",
            source_id=f"gold-{seller}-{span}",
            category="gold",
            title=f"Аукцион золотых украшений (лотов: {len(group)}) — продаются по отдельности",
            price=cheapest["price"] if cheapest else None,
            description=" · ".join(x for x in details if x),
            url=f"{BASE}/lots/gold.html?lang=hy",
            extra={
                "gold_mode": "items",
                "gold_check": _verdict(info["ratio"]) if info["ratio"] else "",
                "stones": info["stones"],
                "rate": gold_rate, "rate_date": rate_date,
            },
        ))
    return lots


def fetch() -> list[Lot]:
    lots: list[Lot] = []
    for section in SECTIONS:
        lots.extend(parse_items(fetch_rows(section), section))
    rate, rate_date = cba.gold_rate()
    lots.extend(parse_gold(fetch_rows("gold"), rate, rate_date))
    return lots

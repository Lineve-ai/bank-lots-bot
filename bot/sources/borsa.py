"""Ереванская товарная биржа (borsa.am): аукционы банков и кредитных организаций.

Списки лотов отдаются JSON-ом (DataTables): POST /lots/<раздел>.json
Поля строки: "0" код лота, "2" описание, "5" начальная цена, "6" текущая
стартовая цена (у голландских аукционов она снижается каждый день), "date".
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .. import http
from ..models import Lot, clean, detect_region, guess_category, parse_price

SOURCE = "borsa"
NAME = "Биржа borsa.am"
BASE = "https://borsa.am"

# Префиксы кодов продавцов, которые удалось сопоставить с объявлениями биржи
SELLERS = {
    "ԱԲ": "Америабанк",
    "ԿԲ": "Центральный банк",
    "ՎՏԲ": "ВТБ-Армения",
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
        start_price = parse_price(r.get("5"))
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
                start_price=start_price if start_price and start_price > current else None,
                description=" · ".join(lines[1:])[:500] if category == "car" else "",
                url=f"{BASE}/lots/{section}.html?lang=hy",
                extra={"auction": auction_note, "date": r.get("date") or ""},
            )
        )
    return lots


def parse_gold(rows: list[dict]) -> list[Lot]:
    """Сотни мелких украшений сводим в один пост на аукцион (продавец + дата)."""
    groups: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"items": 0, "grams": 0.0, "price": 0, "probes": set(), "summary_price": None}
    )
    for r in rows:
        code = clean(r.get("0"))
        if not code:
            continue
        prefix = re.split(r"[_\s]", code, maxsplit=1)[0]
        g = groups[(prefix, r.get("date") or "")]
        if "-" in code and "լոտերի աճուրդ" in (r.get("2") or ""):
            g["summary_price"] = parse_price(r.get("8"))
            continue
        g["items"] += 1
        try:
            g["grams"] += float(str(r.get("5") or "0").replace(",", "."))
        except ValueError:
            pass
        g["price"] += parse_price(r.get("8")) or 0
        probe = clean(r.get("6"))
        if probe.isdigit():
            g["probes"].add(int(probe))
    lots = []
    for (prefix, date), g in groups.items():
        if not g["items"]:
            continue
        seller = SELLERS.get(prefix, prefix)
        probes = sorted(g["probes"])
        probe_txt = (f"{probes[0]}–{probes[-1]}" if len(probes) > 1 else str(probes[0])) if probes else ""
        date_txt = ".".join(reversed(date.split("-"))) if date else ""
        lots.append(
            Lot(
                source=SOURCE,
                source_name=f"{seller} (аукцион на бирже)",
                source_id=f"gold-{prefix}-{date}",
                category="gold",
                title=f"Аукцион золотых украшений, {g['items']} предм.",
                price=g["summary_price"] or g["price"] or None,
                description=" · ".join(
                    x for x in [
                        f"Дата торгов: {date_txt}" if date_txt else "",
                        f"Чистый вес: {g['grams']:.1f} г" if g["grams"] else "",
                        f"Проба: {probe_txt}" if probe_txt else "",
                    ] if x
                ),
                url=f"{BASE}/lots/gold.html?lang=hy",
                extra={"date": date},
            )
        )
    return lots


def fetch() -> list[Lot]:
    lots: list[Lot] = []
    for section in SECTIONS:
        lots.extend(parse_items(fetch_rows(section), section))
    lots.extend(parse_gold(fetch_rows("gold")))
    return lots

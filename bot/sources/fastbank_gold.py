"""Fast Bank: онлайн-аукционы золотых украшений на fcachurd.am.

Аукционы идут почти каждый день, по 4–6 аукционов в день, в каждом десятки лотов.
Чтобы не заваливать канал, бот делает ОДИН пост-анонс на ближайший день торгов:
сколько аукционов и лотов, время, самый доступный лот и сравнение с ценой ЦБ.
Регистрация на аукцион — до 16:00 накануне, поэтому анонс выходит заранее.

Сайт отдаёт готовый HTML (без подгрузки скриптами):
  /hy/gold-auction/upcoming                — список предстоящих аукционов
  /hy/gold-auction/lots?auction_id=N       — лоты аукциона
  /hy/gold-auction/lot-details/ID          — проба, вес, цена за грамм
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from .. import cba, http
from ..models import Lot, clean, parse_price

SOURCE = "fastbank"
NAME = "Fast Bank (аукцион fcachurd.am)"
BASE = "https://fcachurd.am"
UPCOMING = BASE + "/hy/gold-auction/upcoming"
YEREVAN = timezone(timedelta(hours=4))
SAMPLE_PER_DAY = 6   # сколько лотов открыть подробно для сравнения с ценой ЦБ
ALBUM_SIZE = 8       # сколько украшений показать в альбоме (Telegram разрешает до 10)
INTACT = "В основном целые"
# Украшения, которые интересно показать фотографией (без «разного», слитков, монет, часов)
ALBUM_CATEGORIES = ["кольца", "серьги", "цепочки", "браслеты", "кулоны", "подвески", "колье", "комплекты", "кресты"]
ITEM_NAMES = {   # категория → (рус., арм.) для подписи одного лота
    "кольца": ("Кольцо", "Մատանի"), "серьги": ("Серьги", "Ականջօղեր"), "цепочки": ("Цепочка", "Շղթա"),
    "браслеты": ("Браслет", "Թևնոց"), "кулоны": ("Кулон", "Կուլոն"), "подвески": ("Подвеска", "Կախազարդ"),
    "колье": ("Колье", "Վզնոց"), "комплекты": ("Комплект", "Կոմպլեկտ"), "кресты": ("Крестик", "Խաչ"),
}

CATEGORY_RU = {
    "Մատանիներ": "кольца", "Վզնոցներ": "колье", "Ականջօղեր": "серьги",
    "Թևնոցներ": "браслеты", "Ճարմանդներ": "застёжки", "Խառը": "разное",
    "Այլ": "другое", "Խաչեր": "кресты", "Կոմպլեկտ": "комплекты",
    "Կախազարդեր": "подвески", "Շղթաներ": "цепочки", "Կուլոններ": "кулоны",
    "Մետաղադրամներ": "монеты", "Ձուլամետաղ": "слитки", "Ժամացույցներ": "часы",
}


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def parse_upcoming(html: str) -> list[dict]:
    """-> [{id, start: datetime, participants, image}]"""
    out = []
    for card in _soup(html).select(".auction-item-2"):
        link = card.select_one('a[href*="lots?auction_id="]')
        when = card.select_one("[data-date]")
        if not link or not when:
            continue
        m = re.search(r"auction_id=(\d+)", link["href"])
        try:
            start = datetime.strptime(when["data-date"].strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        people = card.select_one("p.overrated")
        img = card.select_one("img[src]")
        out.append({
            "id": int(m.group(1)),
            "start": start,
            "participants": int(re.sub(r"\D", "", people.get_text()) or 0) if people else 0,
            "image": img["src"] if img else "",
        })
    return out


def parse_lots(html: str) -> tuple[str, list[dict]]:
    """-> (состояние: 'целые' / 'повреждённые' / 'разные', [{id, num, category, price}])"""
    soup = _soup(html)
    condition = ""
    head = soup.find(string=re.compile(r"Աճուրդ N\d+ \("))
    if head:
        t = str(head)
        condition = ("В основном повреждённые" if "հիմնականում վնասված" in t
                     else "В основном целые" if "չվնասված" in t
                     else "Разные" if "խառը" in t else "")
    lots = []
    for card in soup.select(".auction-item-2"):
        link = card.select_one('a[href*="lot-details/"]')
        amount = card.select_one(".amount")
        if not link or not amount:
            continue
        num = card.select_one(".list-item")
        title = card.select_one("h6.title")
        cat = clean(title.get_text()) if title else ""
        # «Վերագնահատված N» — банк сам помечает лот, выставленный повторно после переоценки
        over = card.select_one(".overrated")
        over_n = re.search(r"Վերագնահատված\s*(\d+)", over.get_text()) if over else None
        bids = card.select_one(".total-bids")
        # Фото лота: имя файла «…_3953-6-1.JPG» = аукцион и номер лота, где изделие выставили впервые.
        # При повторном выставлении номер лота новый, а фото старое — так видно повторы.
        img = card.select_one("img")
        photo = img.get("src", "") if img else ""
        first = re.search(r"_(\d+)-(\d+)-\d+\.\w+$", photo)
        lots.append({
            "id": int(re.search(r"lot-details/(\d+)", link["href"]).group(1)),
            "num": clean(num.get_text()).replace("Լոտ N", "").strip() if num else "",
            "category": CATEGORY_RU.get(cat, cat),
            "price": parse_price(amount.get_text()) or 0,
            "reappraised": int(over_n.group(1)) if over_n else 0,
            "bids": int(re.sub(r"\D", "", bids.get_text()) or 0) if bids else 0,
            "photo": photo,
            "first": f"{first.group(1)}/{first.group(2)}" if first else "",
        })
    return condition, lots


def parse_detail(html: str) -> dict | None:
    """Цена за грамм в пересчёте на одну пробу: «փոխակերպված 583 հարգի … 1 գրամի … ~ 27,300»."""
    box = _soup(html).select_one(".product-details-content")
    if not box:
        return None
    text = clean(box.get_text(" "))
    m = re.search(r"փոխակերպված\s+(\d{3})\s+հարգի.*?1 գրամի միջինացված արժեքը\s*~\s*([\d,]+)", text)
    if not m:
        return None
    return {
        "probe": int(m.group(1)),
        "per_gram": int(m.group(2).replace(",", "")),
        "stones": "ադամանդ" in text.split("Լոտի մեջ")[0].lower(),
    }


def parse_composition(html: str) -> str:
    """Состав лота — «583:1.1» или «583:12.35+750:3.1». Отпечаток, чтобы узнать лот под новым номером."""
    box = _soup(html).select_one(".product-details-content")
    if not box:
        return ""
    text = clean(box.get_text(" "))
    part = text.split("ըստ հարգերի", 1)[-1].split("փոխակերպված", 1)[0]
    pairs = sorted((int(p), float(w)) for p, w in re.findall(r"(\d{3})\s*-\s*(\d+(?:\.\d+)?)\s*գրամ", part))
    return "+".join(f"{p}:{w:g}" for p, w in pairs)


def parse_photo(html: str) -> str:
    """Крупное фото со страницы лота (data-mfp-src), иначе обычное."""
    img = _soup(html).select_one(".product-details-slider-wrapper img, img[data-mfp-src]")
    if not img:
        return ""
    src = img.get("data-mfp-src") or img.get("src") or ""
    return src.replace("http://", "https://", 1)


def count_items(html: str) -> int:
    """Сколько изделий в лоте: у каждого в описании свой «քաշը` … գրամ»."""
    box = _soup(html).select_one(".product-details-content")
    return len(re.findall(r"քաշը", box.get_text(" "))) if box else 0


def _first_auction(lot: dict) -> int:
    try:
        return int(lot.get("first", "").split("/")[0])
    except ValueError:
        return 0


def pick_album(auctions: list[dict], get_detail, size: int = ALBUM_SIZE) -> list[dict]:
    """Украшения для альбома дня: с фото, из понятных категорий, по одному из каждой
    категории по кругу. Сначала аукционы «в основном целые», внутри — изделия,
    выставленные впервые позже всех (их ещё меньше видели), потом подешевле."""
    pool = [(a.get("condition") == INTACT, l) for a in auctions for l in a.get("lots", [])
            if l.get("photo") and l.get("price") and l.get("category") in ALBUM_CATEGORIES]
    pool.sort(key=lambda x: (not x[0], -_first_auction(x[1]), x[1]["price"]))
    queues = {c: [l for _, l in pool if l["category"] == c] for c in ALBUM_CATEGORIES}
    picked, seen = [], set()
    while len(picked) < size and any(queues.values()):
        for c in ALBUM_CATEGORIES:
            while queues[c]:
                lot = queues[c].pop(0)
                if lot.get("first") and lot["first"] in seen:
                    continue
                seen.add(lot.get("first"))
                picked.append(lot)
                break
            if len(picked) >= size:
                break
    album = []
    for lot in picked:
        item = {"photo": lot["photo"], "category": lot["category"], "price": lot["price"],
                "url": f"{BASE}/hy/gold-auction/lot-details/{lot['id']}", "pieces": 1}
        try:
            html = get_detail(lot["id"])
            comp = parse_composition(html)
            if comp:
                parts = [c.split(":") for c in comp.split("+")]
                item["probe"] = "/".join(p for p, _ in parts)
                item["weight"] = round(sum(float(w) for _, w in parts), 2)
            d = parse_detail(html) or {}
            item["stones"] = bool(d.get("stones"))
            item["pieces"] = count_items(html) or 1
            item["photo"] = parse_photo(html) or item["photo"]
        except Exception as exc:
            print(f"fastbank альбом: лот {lot['id']} не открылся: {exc}")
        album.append(item)
    return album


def album_line(i: int, item: dict, lang: str = "ru") -> str:
    """«3. Цепочка · 583 · 4,6 г — 120 300 ֏»"""
    ru, hy = ITEM_NAMES.get(item["category"], (item["category"], item["category"]))
    name = ru if lang == "ru" else hy
    if item.get("pieces", 1) > 1:
        name += f" ({item['pieces']} шт.)" if lang == "ru" else f" ({item['pieces']} հատ)"
    parts = [name]
    if item.get("probe"):
        parts.append(item["probe"])
    if item.get("weight"):
        parts.append(f"{item['weight']:g}".replace(".", ",") + (" г" if lang == "ru" else " գ"))
    stones = " 💎" if item.get("stones") else ""
    price = f"{item['price']:,}".replace(",", " ") + " ֏"
    return f"{i}. {' · '.join(parts)}{stones} — {price}"


def ratio_text(ratios: list[float]) -> str:
    if not ratios:
        return ""
    lo, hi = round(min(ratios) * 100), round(max(ratios) * 100)
    span = f"{lo}%" if lo == hi else f"{lo}–{hi}%"
    tail = ("— дешевле металла" if hi < 90 else
            "— по цене металла" if hi <= 110 else "— дороже металла")
    return f"⚖️ Стартовые цены: {span} от стоимости золота по цене ЦБ {tail} (по {len(ratios)} лотам)"


def build_day_post(day: datetime, auctions: list[dict], gold_rate: float | None, rate_date: str,
                   album: list[dict] | None = None) -> Lot | None:
    """auctions: [{id, start, image, condition, lots, details}] — аукционы одного дня."""
    lots = [l for a in auctions for l in a["lots"] if l["price"]]
    if not lots:
        return None
    cheapest = min(lots, key=lambda l: l["price"])
    starts = sorted(a["start"] for a in auctions)
    by_condition: dict[str, int] = {}
    for a in auctions:
        if a["condition"]:
            by_condition[a["condition"]] = by_condition.get(a["condition"], 0) + len(a["lots"])
    ratios = []
    if gold_rate:
        for a in auctions:
            for d in a.get("details", []):
                if d and not d["stones"]:
                    ratios.append(d["per_gram"] / (gold_rate * d["probe"] / 1000))
    eve = (day - timedelta(days=1)).strftime("%d.%m")
    details = [
        f"Время торгов: {starts[0]:%H:%M}–{starts[-1]:%H:%M}",
        " · ".join(f"{k} — лотов: {v}" for k, v in by_condition.items()),
        f"Самый доступный лот: {cheapest['category']} — {cheapest['price']:,} ֏".replace(",", " "),
        f"Регистрация бесплатная, до 16:00 {eve}",
    ]
    return Lot(
        source=SOURCE,
        source_name=NAME,
        source_id=f"gold-day-{day:%Y-%m-%d}",
        category="gold",
        title=f"Аукционы золота на {day:%d.%m}: аукционов — {len(auctions)}, лотов — {len(lots)}",
        price=cheapest["price"],
        description=" · ".join(x for x in details if x),
        photo=album[0]["photo"] if album else next((a["image"] for a in auctions if a.get("image")), ""),
        url=UPCOMING,
        extra={
            "gold_mode": "items",
            "gold_check": ratio_text(ratios),
            "rate": gold_rate,
            "rate_date": rate_date,
            "stones": 0,
            # это анонс дня, а не один лот: «снижение» самой низкой цены ничего не значит
            "no_price_tracking": True,
            # альбом: фото украшений + нумерованный список с ценами в тексте поста
            **({"album": album} if album else {}),
        },
    )


def next_auction_day(auctions: list[dict], now: datetime) -> datetime | None:
    """Ближайший день торгов ПОСЛЕ сегодняшнего (по ереванскому времени)."""
    today = now.date()
    days = sorted({a["start"].date() for a in auctions if a["start"].date() > today})
    return datetime.combine(days[0], datetime.min.time()) if days else None


def fetch(now: datetime | None = None) -> list[Lot]:
    now = now or datetime.now(YEREVAN).replace(tzinfo=None)
    upcoming = parse_upcoming(http.get(UPCOMING).text)
    day = next_auction_day(upcoming, now)
    if not day:
        return []
    auctions = [a for a in upcoming if a["start"].date() == day.date()]
    budget = SAMPLE_PER_DAY
    for a in auctions:
        a["condition"], a["lots"] = parse_lots(http.get(f"{BASE}/hy/gold-auction/lots?auction_id={a['id']}").text)
        a["details"] = []
        if a["lots"] and budget > 0:
            first = a["lots"][0]
            a["details"].append(parse_detail(http.get(f"{BASE}/hy/gold-auction/lot-details/{first['id']}").text))
            budget -= 1
    # Лоты в аукционы добавляют постепенно: до полудня ждём, пока заполнятся все,
    # после полудня публикуем как есть — чтобы успели зарегистрироваться до 16:00.
    if any(not a["lots"] for a in auctions) and now.hour < 12:
        return []
    rate, rate_date = cba.gold_rate()
    # Тихий журнал лотов: переоценивает ли банк непроданное и дешевеет ли оно. Без постов.
    try:
        from . import fastbank_log
        fastbank_log.record(day, auctions, rate,
                            lambda lot_id: http.get(f"{BASE}/hy/gold-auction/lot-details/{lot_id}").text)
    except Exception as exc:
        print(f"fastbank журнал: ошибка {exc}")
    try:
        album = pick_album(auctions, lambda lot_id: http.get(f"{BASE}/hy/gold-auction/lot-details/{lot_id}").text)
    except Exception as exc:
        print(f"fastbank альбом: ошибка {exc}")
        album = []
    for i, item in enumerate(album, 1):
        print(f"fastbank альбом: {album_line(i, item)} · {item['photo']}")
    post = build_day_post(day, auctions, rate, rate_date, album)
    return [post] if post else []

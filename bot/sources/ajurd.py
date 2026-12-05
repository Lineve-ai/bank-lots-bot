"""Принудительные электронные аукционы Службы принудительного исполнения (ajurd.am).

С 1 января 2026 года по закону «Об исполнительном производстве» арестованное
имущество продаётся только здесь. Правила, которые важны для постов:
- старт первых торгов — 80% рыночной оценки (золото — 90%);
- если торги не состоялись, следующий круг стартует на 10% дешевле;
- после 15-го несостоявшегося круга цена больше не снижается — такие лоты
  «зависли», их бот не публикует.

Список лотов: /announcements/section?itm=<раздел>&l=<уровень>&page=N (по 50 на
страницу). Подробности (адрес, площадь, оценка, фото) — /lot-item?i=<номер>.
Подробности почти не меняются, поэтому хранятся в data/ajurd_cache.json:
на каждом запуске скачиваются только страницы новых лотов.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import cba, http
from ..models import Lot, clean, detect_region, parse_price

SOURCE = "ajurd"
NAME = "Принудительный аукцион"
BASE = "https://www.ajurd.am"
CACHE_PATH = Path(__file__).resolve().parents[2] / "data" / "ajurd_cache.json"

# (раздел сайта, уровень, категория бота). Порядок = приоритет первых постов.
# Сельхозземля (пашни, сенокосы, доли участков) — не берём: это сотни мелких долей в сёлах.
SECTIONS = [
    (22, 2, "apartment"),     # Բնակարան
    (21, 2, "house"),         # Բնակելի տուն
    (23, 2, "commercial"),    # Շինություններ
    (29, 1, "car"),           # Տրանսպորտային միջոցներ
    (35, 1, "gold"),          # Ոսկերչական իրեր
    (137, 3, "land"),         # земля под жилую застройку
    (138, 3, "land"),         # земля под общественную застройку
]

MAX_ROUND = 15              # дальше цена не снижается — лот «завис»
MAX_DETAILS_PER_RUN = 120   # остальные новые лоты подтянутся на следующих запусках
CHEAP_CAR = 1_500_000
YEREVAN = timezone(timedelta(hours=4))       # снижения цены у дешёвых машин не публикуем — их слишком много


def _num(text: str) -> float | None:
    raw = (text or "").replace("․", ".").replace(",", ".").strip()
    m = re.search(r"\d+(?:\.\d+)?", raw)
    return float(m.group(0)) if m else None


_GOLD_PART = re.compile(r"(?:/\s*(\d+(?:[.․,]\d+)?)\s*գր\S*\s*ոսկի|որից\s+ոսկի\S*\s*(\d+(?:[.․,]\d+)?)\s*գր)")


def gold_weight(weight_field: str, text: str) -> tuple[float | None, float | None, bool]:
    """-> (общий вес, вес именно золота, можно ли считать % от цены ЦБ).
    Бывает «5.8 /0․5 գր ոսկի/» — цепочка 5,8 г, а золота в ней 0,5 г, остальное
    недрагоценный металл. Если в описании есть камни или недрагоценный металл, а вес
    золота не указан отдельно — % от цены металла не считаем: он бы вышел ложно низким."""
    total = _num(weight_field)
    m = _GOLD_PART.search(f"{weight_field} {text}")
    if m:
        gold = _num(m.group(1) or m.group(2))
        return total, gold, bool(gold)
    mixed = re.search(r"ոչ\s+թանկարժեք|քար", f"{weight_field} {text}")
    return total, total, not mixed


def _fmt(v: float) -> str:
    s = f"{v:,.1f}".replace(",", " ").replace(".", ",")
    return s[:-2] if s.endswith(",0") else s


def _money(v: int) -> str:
    return f"{v:,}".replace(",", " ") + " ֏"


# ---------- список лотов ----------

_CARD = re.compile(r'<div class="auction-item-3">(.*?)(?=<div class="auction-item-3">|\Z)', re.S)


def _li(block: str, label: str) -> str:
    m = re.search(r"<strong>\s*" + re.escape(label) + r"[^<]*</strong>\s*(?:<a[^>]*>\s*)?<span[^>]*>(.*?)</span>", block, re.S)
    return clean(htmllib.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))) if m else ""


def parse_list(page: str) -> list[dict]:
    cards = []
    for m in _CARD.finditer(page):
        block = m.group(1)
        lot_id = re.search(r"lot-item\?i=(\d+)", block)
        title = re.search(r'<h6 class="title">\s*<a[^>]*>(.*?)</a>', block, re.S)
        if not lot_id or not title:
            continue
        current = re.search(r'<div class="amount">(.*?)</div>', block, re.S)
        cards.append({
            "id": lot_id.group(1),
            "title": clean(htmllib.unescape(title.group(1))),
            "start": _price(_li(block, "Մեկնարկային գին")),
            "current": _price(current.group(1) if current else ""),
            "bids": int(_num(_li(block, "Առաջարկներ")) or 0),
            "round": int(_num(_li(block, "Աճուրդ")) or 1),
        })
    return cards


def _price(text: str) -> int | None:
    """'37,503,000.00 ֏' / '560,000 դրամ' -> int (копейки отбрасываем)."""
    text = re.sub(r"\.\d{2}(?!\d)", "", text or "")
    return parse_price(text)


def keep(card: dict) -> bool:
    """Доли и «зависшие» лоты в канал не идут."""
    if "բաժնեմաս" in card["title"].lower():
        return False
    return card["round"] <= MAX_ROUND and bool(card["start"])


# ---------- страница лота ----------

def parse_detail(page: str) -> dict:
    fields: dict[str, str] = {}
    for label, value in re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>", page, re.S):
        fields[clean(htmllib.unescape(re.sub(r"<[^>]+>", " ", label)))] = clean(htmllib.unescape(re.sub(r"<[^>]+>", " ", value)))
    free = re.search(r'<td colspan="2">(.*?)(?:<hr>|</td>)', page, re.S)
    text = clean(htmllib.unescape(re.sub(r"<[^>]+>", " ", free.group(1)))) if free else ""
    photo = re.search(r'class="mainImage">\s*<a[^>]*href="([^"]+)"', page)
    dates = re.search(r"Սկիզբը/Ավարտը:\s*</strong>\s*<span>([^<]*)</span>", page)
    end = ""
    if dates and "/" in dates.group(1):
        end = clean(dates.group(1).split("/")[1]).replace("-", ".")
    return {
        "fields": fields,
        "text": text,
        "photo": (BASE + photo.group(1)) if photo and photo.group(1).startswith("/") else (photo.group(1) if photo else ""),
        "appraisal": _price(_li(page, "Գնահատման գին")),
        "end": end,
    }


def _field(fields: dict, *names: str) -> str:
    for name in names:                      # точное совпадение важнее: «Հարկ» ≠ «Հարկայնություն»
        if name in fields:
            return fields[name]
    for key, value in fields.items():
        if any(key.startswith(n) for n in names):
            return value
    return ""


def _land_m2(text: str) -> float | None:
    m = re.search(r"հողամաս\w*\s*[՝:]?\s*(\d+(?:[.,․]\d+)?)\s*ք\s*[.․]?\s*մ", text or "", re.I)
    return _num(m.group(1)) if m else None


def _summary(category: str, d: dict) -> str:
    """Армянская выжимка в том виде, который понимает bot/ru.py (площадь, комнаты, участок)."""
    f = d["fields"]
    bits = []
    area = _num(_field(f, "Մակերես"))
    if area and category != "land":
        bits.append(f"Մակերես՝ {area:g} ք.մ.")
    elif area:
        bits.append(f"Հողամասի մակերես՝ {area:g} ք.մ.")
    rooms = _field(f, "Սենյակների")
    if rooms:
        bits.append(f"{rooms} սենյակ")
    floor, floors = _field(f, "Հարկ"), _field(f, "Հարկայնություն")
    if floor and floors and category == "apartment":
        bits.append(f"հարկ {floor}/{floors}")
    land = _land_m2(d["text"])
    if land and category in ("house", "commercial"):
        bits.append(f"Հողամասի մակերես՝ {land:g} ք.մ.")
    if category == "car":
        year = _field(f, "Թողարկման տարեթիվ")
        if year:
            bits.append(f"{year}թ.")
        bits += [v for v in (_field(f, "Շարժիչ"), _field(f, "Փոխանցման տուփ"), _field(f, "Վիճակ")) if v]
    head = ", ".join(bits)
    return f"{head}. {d['text']}" if head and d["text"] else (head or d["text"])


def ends_soon(end: str, now: datetime | None = None, hours: int = 24) -> bool:
    """Торги заканчиваются меньше чем через сутки — новичкам не успеть зарегистрироваться."""
    try:
        moment = datetime.strptime(end, "%d.%m.%Y %H:%M").replace(tzinfo=YEREVAN)
    except ValueError:
        return False
    return moment - (now or datetime.now(timezone.utc)) < timedelta(hours=hours)


def _round_text(n: int) -> str:
    if n <= 1:
        return "первые торги"
    return f"{n}-й круг торгов — с каждым несостоявшимся кругом старт дешевле на 10%"


def build_lot(card: dict, detail: dict, category: str, gold_rate: float | None = None, rate_date: str = "") -> Lot:
    f = detail["fields"]
    address = _field(f, "Հասցե") or _field(f, "Գտնվելու վայրը")
    region = detect_region(address, _field(f, "Քաղաք/մարզ"), card["title"])
    price = card["start"]
    extra: dict = {
        "round": card["round"],
        "text": detail["text"],
        "footer": "Информация с сайта Службы принудительного исполнения (harkadir.am, ajurd.am). "
                  "Условия участия — на странице лота.",
    }
    notes = []
    if detail["end"]:
        notes.append(f"Торги до {detail['end']}")
    notes.append(_round_text(card["round"]))
    if card["bids"]:
        notes.append(f"ставок: {card['bids']}, сейчас {_money(card['current'])}" if card["current"] else f"ставок: {card['bids']}")
    extra["auction"] = " · ".join(notes)
    appraisal = detail.get("appraisal")
    if appraisal and price and appraisal > price:
        pct = round(100 * (appraisal - price) / appraisal)
        extra["price_note"] = f"📋 Оценка эксперта: {_money(appraisal)} — старт ниже на {pct}%"
    description = _summary(category, detail)
    title = card["title"]
    if category == "gold":
        weight, gold, countable = gold_weight(_field(f, "Կշիռ"), detail["text"])
        probe = _num(_field(f, "Հարգ"))
        scrap = "ջարդոն" in f"{title} {detail['text']}"
        gold_bits = [x for x in (f"проба {probe:g}" if probe else "", "лом" if scrap else "",
                                 f"{_fmt(weight)} г" if weight else "") if x]
        description = "Золото, " + ", ".join(gold_bits) if gold_bits else description
        if weight and gold and gold < weight:
            description += f", из них золота только {_fmt(gold)} г — остальное недрагоценный металл"
        extra["gold_mode"] = "single"
        if gold_rate and gold and countable and probe and price and 300 <= probe <= 1000:
            from .borsa import _verdict
            extra.update(gold_check=_verdict(price / (gold * probe / 1000 * gold_rate)),
                         rate=gold_rate, rate_date=rate_date)
    if detail["end"] and ends_soon(detail["end"]):
        extra["skip_new"] = True          # не публикуем как новинку; вернётся следующим кругом
    if category in ("land", "gold") or (category == "car" and (price or 0) < CHEAP_CAR):
        extra["no_price_tracking"] = True
    return Lot(
        source=SOURCE,
        source_name=NAME,
        source_id=card["id"],
        category=category,
        title=title,
        price=price,
        url=f"{BASE}/hy/lot-item?i={card['id']}",
        address=address,
        region=region,
        description=description[:600],
        photo=detail.get("photo", ""),
        extra=extra,
    )


# ---------- загрузка ----------

def _load_cache(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def fetch_cards(itm: int, level: int) -> list[dict]:
    cards: list[dict] = []
    for page in range(1, 30):
        got = parse_list(http.get(f"{BASE}/announcements/section?itm={itm}&l={level}&page={page}").text)
        new = [c for c in got if c["id"] not in {x["id"] for x in cards}]
        cards.extend(new)
        if len(got) < 50 or not new:
            return cards
    return cards


def fetch(cache_path: Path = CACHE_PATH, results_path: Path | None = None) -> list[Lot]:
    from . import ajurd_results
    cache = _load_cache(cache_path)
    active: dict = {}
    fresh: dict = {}
    lots: list[Lot] = []
    fetched = 0
    rate, rate_date = None, ""
    seen: set[str] = set()
    for itm, level, category in SECTIONS:
        if category == "gold":
            try:
                rate, rate_date = cba.gold_rate()
            except Exception:  # без курса ЦБ золото всё равно публикуем, просто без сравнения
                pass
        for card in fetch_cards(itm, level):
            if card["id"] in seen or not keep(card):
                continue
            seen.add(card["id"])
            detail = cache.get(card["id"])
            # новый круг торгов — новые даты: страницу лота перечитываем
            if detail is None or detail.get("round") != card["round"]:
                if fetched < MAX_DETAILS_PER_RUN:
                    detail = parse_detail(http.get(f"{BASE}/lot-item?i={card['id']}").text)
                    detail.update(round=card["round"], fetched=datetime.now(timezone.utc).date().isoformat())
                    fetched += 1
                elif detail is None:
                    continue
                else:
                    detail = dict(detail, end="")   # дата окончания устарела — не показываем
            fresh[card["id"]] = detail
            active[card["id"]] = ajurd_results.snapshot(card, detail, category)
            lots.append(build_lot(card, detail, category, rate, rate_date))
    _save_cache(cache_path, fresh)   # лоты, которые сняли с торгов, из кэша уходят
    # Итоги торгов: тихо, без постов. Ошибка здесь не должна мешать публикации.
    try:
        rpath = results_path or ajurd_results.RESULTS_PATH
        data = ajurd_results.load(rpath)
        n = ajurd_results.update(data, active, lambda i: http.get(f"{BASE}/lot-item?i={i}").text, rate)
        ajurd_results.save(data, rpath)
        print(f"ajurd итоги: записано {n}, отслеживается {len(data['tracking'])}, всего итогов {len(data['done'])}")
    except Exception as exc:
        print(f"ajurd итоги: ошибка {exc}")
    return lots

"""Журнал лотов Fast Bank (fcachurd.am) — тихо, без постов.

Вопросы, на которые он отвечает через 1–2 недели:
1. Выставляет ли банк непроданные лоты снова? Банк сам помечает их «Վերագնահատված N»
   (переоценён N раз), но номер лота при этом новый.
2. Дешевеют ли они? Сравниваем цену за грамм в % от цены ЦБ у лотов N=0, 1, 2…
3. Узнаются ли старые лоты под новыми номерами? Отпечаток — категория + состав
   (вес по пробам, «583:12.35+750:3.1»): у мелких одинаковых колец совпадения
   случайны, у лотов из нескольких изделий — почти наверняка тот же лот.

Каждый лот записывается один раз (по id). Страницы лотов открываются выборочно:
не больше DETAILS_PER_RUN за запуск, сначала переоценённые, затем столько же обычных.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parents[2] / "data" / "fastbank_log.json"
DETAILS_PER_RUN = 12
KEEP = 20000


def load(path: Path = LOG_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("lots", {})
    return data


def save(data: dict, path: Path = LOG_PATH) -> None:
    lots = data["lots"]
    if len(lots) > KEEP:   # самые старые — по дате торгов
        for k in sorted(lots, key=lambda k: lots[k].get("day", ""))[: len(lots) - KEEP]:
            del lots[k]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def record(day: datetime, auctions: list[dict], gold_rate: float | None, get_detail,
           path: Path = LOG_PATH, max_details: int = DETAILS_PER_RUN) -> int:
    from .fastbank_gold import parse_composition, parse_detail
    data = load(path)
    lots = data["lots"]
    today = datetime.now(timezone.utc).date().isoformat()
    for a in auctions:
        for lot in a.get("lots", []):
            entry = lots.setdefault(str(lot["id"]), {"seen": today})
            entry.update(day=day.date().isoformat(), auction=a["id"], num=lot["num"],
                         category=lot["category"], price=lot["price"],
                         reappraised=lot.get("reappraised", 0), bids=lot.get("bids", 0),
                         condition=a.get("condition", ""), photo=lot.get("photo", ""),
                         first=lot.get("first", ""))
    # выборка страниц: сначала переоценённые, затем столько же обычных
    todo = [k for k, v in lots.items() if v.get("day") == day.date().isoformat() and "composition" not in v]
    over = [k for k in todo if lots[k]["reappraised"]]
    plain = [k for k in todo if not lots[k]["reappraised"]]
    picked = over[: max_details // 2] + plain[: max_details // 2]
    picked += [k for k in over + plain if k not in picked][: max_details - len(picked)]
    opened = 0
    for k in picked:
        try:
            html = get_detail(k)
        except Exception as exc:
            print(f"fastbank журнал: лот {k} не открылся: {exc}")
            continue
        d = parse_detail(html) or {}
        e = lots[k]
        e["composition"] = parse_composition(html)
        if d:
            e.update(probe=d["probe"], per_gram=d["per_gram"], stones=d["stones"])
            if gold_rate:
                e["pct_cba"] = round(100 * d["per_gram"] / (gold_rate * d["probe"] / 1000), 1)
        opened += 1
    save(data, path)
    print(f"fastbank журнал: лотов {len(lots)}, открыто страниц {opened}")
    return opened


def summary(data: dict) -> str:
    """python -m bot.sources.fastbank_log"""
    lots = data["lots"]
    if not lots:
        return "Журнал пуст."
    by_n = defaultdict(list)
    for v in lots.values():
        by_n[v.get("reappraised", 0)].append(v)
    lines = [f"Лотов в журнале: {len(lots)}, дней торгов: {len({v.get('day') for v in lots.values()})}"]
    for n in sorted(by_n):
        group = by_n[n]
        pcts = [v["pct_cba"] for v in group if v.get("pct_cba") and not v.get("stones")]
        med = f", цена за грамм — медиана {statistics.median(pcts):.0f}% от ЦБ (по {len(pcts)})" if pcts else ""
        label = "впервые" if n == 0 else f"переоценён {n} раз"
        lines.append(f"{label}: {len(group)} лотов{med}")
    # узнаём старые лоты под новыми номерами: тот же состав и категория, раньше по дате
    first_seen = {}
    for k, v in sorted(lots.items(), key=lambda kv: kv[1].get("day", "")):
        fp = (v.get("category"), v.get("composition"))
        if v.get("composition"):
            first_seen.setdefault(fp, []).append(k)
    multi = [ids for (cat, comp), ids in first_seen.items() if len(ids) > 1 and "+" in comp]
    lines.append(f"Лоты из нескольких изделий, встреченные повторно под новым номером: {len(multi)}")
    for ids in multi[:5]:
        hist = " → ".join(f"{lots[i]['day']} {lots[i]['num']} {lots[i]['price']:,} ֏".replace(",", " ") for i in ids)
        lines.append(f"  {lots[ids[0]]['category']}, {lots[ids[0]]['composition']}: {hist}")
    # история изделий по фото: «first» = аукцион/лот первого выставления
    items = defaultdict(list)
    for v in lots.values():
        if v.get("first"):
            items[v["first"]].append(v)
    if items:
        relisted = [v for v in lots.values() if v.get("first") and v["first"] != v.get("num")]
        lines.append(f"По фото: изделий {len(items)}, лотов-повторов {len(relisted)} из "
                     f"{sum(1 for v in lots.values() if v.get('first'))}")
        ages = [v["auction"] - int(v["first"].split("/")[0]) for v in relisted]
        if ages:
            lines.append(f"Сколько аукционов назад выставлено впервые: медиана {statistics.median(ages):.0f} "
                         f"(≈6 аукционов в день), максимум {max(ages)}")
        prices = [sorted({x["price"] for x in vs}) for vs in items.values() if len(vs) > 1]
        if prices:
            cut = sum(1 for ps in prices if len(ps) > 1)
            lines.append(f"Изделий, встреченных 2+ раза: {len(prices)}, из них цена менялась у {cut}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(load()))

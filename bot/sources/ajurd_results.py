"""Итоги торгов ajurd.am — тихий сбор данных, без постов.

Зачем: понять, за сколько реально уходят лоты (золото — в % от цены ЦБ, квартиры —
в % от старта и от рынка). Это основа будущего платного тарифа для перекупщиков.

Как: каждый лот, который бот видел в активных торгах, запоминается в «tracking».
Когда лот пропадает из списка, бот один раз открывает его страницу и записывает итог
в «done»:
  sold        — торги закончились со ставками, цена = последняя ставка. После торгов на
                странице стоит «Սկիզբը: <дата>» — через 8 дней после конца торгов, при том же
                круге и старте; это НЕ новый круг (срок оплаты/оформления, по наблюдениям 11.2026);
  relisted    — ставки были, но лот снова выставлен: круг вырос или старт снизился;
  no_bids     — ставок не было;
  withdrawn   — снят с торгов, причина в «reason» (например, должник погасил долг);
  unknown     — страницу не удалось разобрать (сырые поля сохраняются).
Сырые поля страницы сохраняются всегда — правила можно уточнить задним числом.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

RESULTS_PATH = Path(__file__).resolve().parents[2] / "data" / "ajurd_results.json"
MAX_CHECKS_PER_RUN = 40
KEEP_DONE = 5000


def load(path: Path = RESULTS_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.setdefault("tracking", {})
    data.setdefault("done", [])
    fix_legacy(data)
    return data


def save(data: dict, path: Path = RESULTS_PATH) -> None:
    data["done"] = data["done"][-KEEP_DONE:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def snapshot(card: dict, detail: dict, category: str) -> dict:
    """Что нужно, чтобы потом посчитать итог: старт, оценка, вес и проба, площадь, район."""
    from .ajurd import _field, _num
    f = detail.get("fields", {})
    snap = {
        "category": category, "title": card["title"], "start": card["start"],
        "current": card["current"], "bids": card["bids"], "round": card["round"],
        "appraisal": detail.get("appraisal"), "end": detail.get("end", ""),
        "city": _field(f, "Քաղաք/մարզ"), "community": _field(f, "Համայնք"),
    }
    if category == "gold":
        snap.update(weight=_num(_field(f, "Կշիռ")), probe=_num(_field(f, "Հարգ")))
    else:
        snap["area"] = _num(_field(f, "Մակերես"))
    return snap


def _classify_after(bids: int, raw: dict, snap: dict | None) -> str:
    """Торги закончились, на странице только одна дата. Новый круг — только если вырос круг
    или снизился старт; иначе со ставками — продан."""
    from .ajurd import _num, _price
    if not bids:
        return "no_bids"
    if snap:
        new_round = int(_num(raw.get("round", "")) or 0)
        new_start = _price(raw.get("start", ""))
        if (new_round and new_round > (snap.get("round") or 0)) or \
           (new_start and snap.get("start") and new_start < snap["start"]):
            return "relisted"
    return "sold"


def fix_legacy(data: dict) -> int:
    """Записи до 24.11.2026: «sold» ошибочно считались «relisted». Пересчитываем по сырым полям."""
    fixed = 0
    for d in data["done"]:
        if d.get("outcome") == "relisted" and "/" not in d["raw"].get("dates", ""):
            kind = _classify_after(d.get("bids", 0), d["raw"], d)
            if kind != d["outcome"]:
                d["outcome"] = kind
                if kind == "sold":
                    d["deadline"] = d["raw"]["dates"]
                    _metrics(d, d.get("gold_rate"))
                fixed += 1
    return fixed


def _metrics(entry: dict, gold_rate: float | None) -> None:
    if entry["category"] == "gold" and gold_rate and entry.get("weight") and entry.get("probe"):
        metal = entry["weight"] * entry["probe"] / 1000 * gold_rate
        entry["gold_rate"] = gold_rate
        entry["start_pct_metal"] = round(100 * entry["start"] / metal, 1) if entry.get("start") else None
        if entry["outcome"] == "sold" and entry.get("final"):
            entry["final_pct_metal"] = round(100 * entry["final"] / metal, 1)
    if entry["outcome"] == "sold" and entry.get("final") and entry.get("start"):
        entry["final_pct_start"] = round(100 * entry["final"] / entry["start"], 1)


def parse_outcome(page: str, now: datetime | None = None, snap: dict | None = None) -> dict:
    from .ajurd import YEREVAN, _li, _num, _price
    now = now or datetime.now(timezone.utc)
    raw = {
        "bids": _li(page, "Առաջարկներ"), "current": _li(page, "Ընթացիկ առաջարկ"),
        "start": _li(page, "Մեկնարկային գին"), "dates": _li(page, "Սկիզբը"),
        "round": _li(page, "Աճուրդ"), "reason": _li(page, "Լոտացուցակից հանման պատճառը"),
    }
    bids = int(_num(raw["bids"]) or 0)
    out = {"raw": raw, "bids": bids, "final": _price(raw["current"]),
           "next_start_price": None, "reason": raw["reason"]}
    dates = raw["dates"]
    if raw["reason"]:
        out["outcome"] = "withdrawn"
    elif "/" in dates:
        try:
            end = datetime.strptime(dates.split("/")[1].strip(), "%d-%m-%Y %H:%M").replace(tzinfo=YEREVAN)
        except ValueError:
            end = None
        if end and end > now:
            out["outcome"] = "active"
        else:
            out["outcome"] = "sold" if bids else "no_bids"
    elif dates:
        out["outcome"] = _classify_after(bids, raw, snap)
        if out["outcome"] == "sold":
            out["deadline"] = dates
        else:
            out["next_start_price"] = _price(raw["start"])
    else:
        out["outcome"] = "unknown"
    return out


def update(data: dict, active: dict, get_page, gold_rate: float | None = None,
           now: datetime | None = None, max_checks: int = MAX_CHECKS_PER_RUN) -> int:
    """active — {id: snapshot} лотов, которые сейчас в активных торгах.
    get_page(id) -> HTML страницы лота. Возвращает число записанных итогов."""
    now = now or datetime.now(timezone.utc)
    tracking = data["tracking"]
    sold = {d["id"]: d for d in data["done"] if d.get("outcome") == "sold"}
    for lot_id, snap in active.items():
        snap["last_seen"] = now.date().isoformat()
        tracking[lot_id] = snap
        # «проданный» лот снова в торгах — победитель не оплатил (бывают ставки-пустышки)
        if lot_id in sold and not sold[lot_id].get("returned"):
            sold[lot_id]["returned"] = now.date().isoformat()
    recorded = checks = 0
    for lot_id in [i for i in tracking if i not in active]:
        if checks >= max_checks:
            break
        checks += 1
        try:
            res = parse_outcome(get_page(lot_id), now, tracking[lot_id])
        except Exception as exc:  # сайт недоступен — попробуем на следующем запуске
            print(f"ajurd итоги: лот {lot_id} не открылся: {exc}")
            continue
        if res["outcome"] == "active":
            continue          # просто не попал в список в этот раз
        entry = dict(tracking.pop(lot_id), id=lot_id, checked=now.date().isoformat(), **res)
        _metrics(entry, gold_rate)
        data["done"].append(entry)
        recorded += 1
    return recorded


def summary(data: dict) -> str:
    """Короткая сводка для чата: python -m bot.sources.ajurd_results"""
    from collections import Counter, defaultdict
    done = data["done"]
    if not done:
        return f"Итогов пока нет. Отслеживается лотов: {len(data['tracking'])}."
    lines = [f"Отслеживается: {len(data['tracking'])}, итогов: {len(done)}"]
    by_cat = defaultdict(Counter)
    for d in done:
        by_cat[d["category"]][d["outcome"]] += 1
    for cat, c in sorted(by_cat.items()):
        lines.append(f"{cat}: " + ", ".join(f"{k} {v}" for k, v in c.most_common()))
    back = sum(1 for d in done if d.get("returned"))
    if back:
        lines.append(f"«Проданные», но снова выставленные (победитель не оплатил): {back}")
    sold = [d for d in done if d["outcome"] == "sold" and d.get("final_pct_start")]
    if sold:
        pcts = sorted(d["final_pct_start"] for d in sold)
        lines.append(f"Продано со ставками: {len(sold)}, итог к старту — медиана {pcts[len(pcts)//2]}%, "
                     f"от {pcts[0]}% до {pcts[-1]}%")
    gold = sorted(d["final_pct_metal"] for d in done if d.get("final_pct_metal"))
    if gold:
        lines.append(f"Золото: итог к цене металла ЦБ — медиана {gold[len(gold)//2]}%, "
                     f"от {gold[0]}% до {gold[-1]}% ({len(gold)} лотов)")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(load()))

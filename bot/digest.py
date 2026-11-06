"""Еженедельная подборка «Лучшее за неделю».

Выходит раз в неделю, в воскресенье, при первом запуске после 11:00 по Еревану.
Берёт лоты, опубликованные за последние 7 дней (бот запоминает их в state.json):
  🔥 квартиры заметно дешевле средней по району,
  📉 самые сильные снижения цен,
  🆕 самые доступные новые квартира, дом и машина.
Ссылки ведут на посты в канале — подборку удобно пересылать, она приводит подписчиков.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from .market import evaluate
from .models import Lot
from .ru import headline
from .state import Change

YEREVAN = timezone(timedelta(hours=4))
DIGEST_WEEKDAY = 6      # 0 = понедельник … 6 = воскресенье
DIGEST_HOUR = 11        # не раньше 11:00 по Еревану
MIN_ITEMS = 3           # если интересного меньше — подборку пропускаем


def now_yerevan() -> datetime:
    return datetime.now(YEREVAN)


def record(change: Change, message_id: int | None, when: datetime | None = None) -> dict:
    """Что запомнить о только что опубликованном лоте (для подборки)."""
    lot: Lot = change.lot
    when = when or now_yerevan()
    info = {
        "ru": (headline(lot) or lot.title)[:90],
        "cat": lot.category,
        "url": lot.url,
        "msg": message_id,
    }
    ev = evaluate(lot)
    if ev:
        info["mkt"] = ev["pct"]
    if change.kind == "price_drop" and change.old_price and lot.price:
        info["drop"] = round(100 * (change.old_price - lot.price) / change.old_price)
        info["drop_at"] = when.isoformat(timespec="seconds")
    else:
        info["posted_at"] = when.isoformat(timespec="seconds")
    return info


def is_due(meta: dict, now: datetime) -> bool:
    week = now.strftime("%G-W%V")
    return now.weekday() == DIGEST_WEEKDAY and now.hour >= DIGEST_HOUR and meta.get("digest_week") != week


def _link(info: dict, channel: str) -> str:
    if info.get("msg") and channel.startswith("@"):
        return f"https://t.me/{channel[1:]}/{info['msg']}"
    return info.get("url", "")


def _money(v) -> str:
    return f"{int(v):,}".replace(",", " ") + " ֏" if v else "цена по запросу"


def _item(info: dict, channel: str, tail: str) -> str:
    e = html.escape
    name = e(info["ru"])
    url = _link(info, channel)
    name = f'<a href="{e(url, quote=True)}">{name}</a>' if url else name
    return f"• {name} — {tail}"


def _within(ts: str | None, since: datetime) -> bool:
    if not ts:
        return False
    try:
        return datetime.fromisoformat(ts) >= since
    except ValueError:
        return False


def build(lots: dict[str, dict], now: datetime, channel: str = "") -> str | None:
    since = now - timedelta(days=7)
    live = [v for v in lots.values() if v.get("active", True) and v.get("ru")]
    fresh = [v for v in live if _within(v.get("posted_at"), since)]
    sections: list[tuple[str, list[str]]] = []

    cheap = sorted((v for v in fresh if v.get("mkt") is not None and v["mkt"] <= -10), key=lambda v: v["mkt"])[:3]
    sections.append(("🔥 <b>Дешевле средней цены по району</b>",
                     [_item(v, channel, f"{_money(v.get('price'))}, на {-v['mkt']}% ниже рынка") for v in cheap]))

    drops = sorted((v for v in live if _within(v.get("drop_at"), since) and v.get("drop")),
                   key=lambda v: -v["drop"])[:3]
    sections.append(("📉 <b>Сильнее всего подешевели</b>",
                     [_item(v, channel, f"−{v['drop']}%, теперь {_money(v.get('price'))}") for v in drops]))

    cheapest = []
    for cat, label in (("apartment", "Квартира"), ("house", "Дом"), ("car", "Машина"), ("land", "Участок")):
        pool = [v for v in fresh if v.get("cat") == cat and v.get("price")]
        if pool:
            v = min(pool, key=lambda x: x["price"])
            cheapest.append(_item(v, channel, _money(v["price"])))
    sections.append(("🆕 <b>Самые доступные новинки недели</b>", cheapest))

    total = sum(len(items) for _, items in sections)
    if total < MIN_ITEMS:
        return None
    lines = [f"🏆 <b>Лучшее за неделю</b> ({since:%d.%m}–{now:%d.%m})",
             f"За неделю в канале — лотов: {len(fresh)}", ""]
    for title, items in sections:
        if items:
            lines += [title, *items, ""]
    if channel.startswith("@"):
        lines.append(f"Перешлите тем, кто ищет квартиру, дом или машину 👉 {html.escape(channel)}")
    lines.append("<i>Цены и условия уточняйте у банка.</i>")
    return "\n".join(lines)

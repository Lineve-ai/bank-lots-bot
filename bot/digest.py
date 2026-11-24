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


def record_hy(lot: Lot, message_id: int | None, when: datetime | None = None) -> dict:
    """Что запомнить о посте в армянском канале."""
    from .hy import tr
    when = when or now_yerevan()
    return {"hy": tr(lot.title)[:90], "msg_hy": message_id, "hy_at": when.isoformat(timespec="seconds")}


def is_due(meta: dict, now: datetime, lang: str = "ru") -> bool:
    week = now.strftime("%G-W%V")
    key = "digest_week" if lang == "ru" else "digest_week_hy"
    return now.weekday() == DIGEST_WEEKDAY and now.hour >= DIGEST_HOUR and meta.get(key) != week


# Подписи подборки на двух языках
TEXT = {
    "ru": {
        "name": "ru", "msg": "msg", "posted": "posted_at",
        "cheap": "🔥 <b>Дешевле средней цены по району</b>",
        "cheap_tail": "{price}, на {pct}% ниже рынка",
        "drops": "📉 <b>Сильнее всего подешевели</b>",
        "drop_tail": "−{pct}%, теперь {price}",
        "new": "🆕 <b>Самые доступные новинки недели</b>",
        "head": "🏆 <b>Лучшее за неделю</b> ({since}–{now})",
        "count": "За неделю в канале — лотов: {n}",
        "forward": "Перешлите тем, кто ищет квартиру, дом или машину 👉 {channel}",
        "tags": "#лучшее_за_неделю",
        "footer": "<i>Цены и условия уточняйте у банка.</i>",
        "no_price": "цена по запросу",
    },
    "hy": {
        "name": "hy", "msg": "msg_hy", "posted": "hy_at",
        "cheap": "🔥 <b>Վարչական շրջանի միջինից էժան</b>",
        "cheap_tail": "{price}, շուկայականից {pct}%-ով ցածր",
        "drops": "📉 <b>Ամենաշատն էժանացածները</b>",
        "drop_tail": "−{pct}%, այժմ՝ {price}",
        "new": "🆕 <b>Շաբաթվա ամենամատչելի նորույթները</b>",
        "head": "🏆 <b>Շաբաթվա լավագույնը</b> ({since}–{now})",
        "count": "Շաբաթվա ընթացքում ալիքում՝ {n} լոտ",
        "forward": "Ուղարկեք նրանց, ով բնակարան, տուն կամ մեքենա է փնտրում 👉 {channel}",
        "tags": "#շաբաթվա_լավագույնը",
        "footer": "<i>Գներն ու պայմանները ճշտեք բանկում։</i>",
        "no_price": "գինը՝ ըստ հարցման",
    },
}


def _link(info: dict, channel: str, t: dict | None = None) -> str:
    msg = info.get((t or TEXT["ru"])["msg"])
    if msg and channel.startswith("@"):
        return f"https://t.me/{channel[1:]}/{msg}"
    return info.get("url", "")


def _money(v, t: dict | None = None) -> str:
    return f"{int(v):,}".replace(",", " ") + " ֏" if v else (t or TEXT["ru"])["no_price"]


def _item(info: dict, channel: str, tail: str, t: dict | None = None) -> str:
    t = t or TEXT["ru"]
    e = html.escape
    name = e(info[t["name"]])
    url = _link(info, channel, t)
    name = f'<a href="{e(url, quote=True)}">{name}</a>' if url else name
    return f"• {name} — {tail}"


def _within(ts: str | None, since: datetime) -> bool:
    if not ts:
        return False
    try:
        return datetime.fromisoformat(ts) >= since
    except ValueError:
        return False


def build(lots: dict[str, dict], now: datetime, channel: str = "", lang: str = "ru") -> str | None:
    t = TEXT[lang]
    since = now - timedelta(days=7)
    live = [v for v in lots.values() if v.get("active", True) and v.get(t["name"])]
    fresh = [v for v in live if _within(v.get(t["posted"]), since)]
    sections: list[tuple[str, list[str]]] = []

    cheap = sorted((v for v in fresh if v.get("mkt") is not None and v["mkt"] <= -10), key=lambda v: v["mkt"])[:3]
    sections.append((t["cheap"], [_item(v, channel, t["cheap_tail"].format(price=_money(v.get("price"), t), pct=-v["mkt"]), t)
                                  for v in cheap]))

    drops = sorted((v for v in live if _within(v.get("drop_at"), since) and v.get("drop")),
                   key=lambda v: -v["drop"])[:3]
    sections.append((t["drops"], [_item(v, channel, t["drop_tail"].format(pct=v["drop"], price=_money(v.get("price"), t)), t)
                                  for v in drops]))

    cheapest = []
    for cat in ("apartment", "house", "car", "land"):
        pool = [v for v in fresh if v.get("cat") == cat and v.get("price")]
        if pool:
            v = min(pool, key=lambda x: x["price"])
            cheapest.append(_item(v, channel, _money(v["price"], t), t))
    sections.append((t["new"], cheapest))

    total = sum(len(items) for _, items in sections)
    if total < MIN_ITEMS:
        return None
    lines = [t["head"].format(since=f"{since:%d.%m}", now=f"{now:%d.%m}"), t["count"].format(n=len(fresh)), ""]
    for title, items in sections:
        if items:
            lines += [title, *items, ""]
    if channel.startswith("@"):
        lines.append(t["forward"].format(channel=html.escape(channel)))
    lines.append(t["tags"])
    lines.append(t["footer"])
    return "\n".join(lines)

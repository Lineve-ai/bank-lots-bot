"""Еженедельный пост «Итоги торгов недели: квартиры» (ajurd.am).

Выходит по субботам, при первом запуске после 11:00 по Еревану, в оба канала.
Берёт итоги, которые бот собрал за 7 дней (data/ajurd_results.json): за сколько
ушли квартиры, сколько было ставок и как итог соотносится со средней ценой по
району (Кадастр). Если за неделю не продано ни одной квартиры — пост пропускается.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta

from .market import SOURCE_NOTE, YEREVAN_APARTMENT_M2, district

WEEKDAY = 5            # 0 = понедельник … 5 = суббота
HOUR = 11
MAX_ITEMS = 10
LOT_URL = "https://www.ajurd.am/hy/lot-item?i={}"

HY_DISTRICT = {
    "Кентрон": "Կենտրոն", "Арабкир": "Արաբկիր", "Давташен": "Դավթաշեն", "Норк-Мараш": "Նորք-Մարաշ",
    "Канакер-Зейтун": "Քանաքեռ-Զեյթուն", "Нор Норк": "Նոր Նորք", "Эребуни": "Էրեբունի",
    "Аджапняк": "Աջափնյակ", "Шенгавит": "Շենգավիթ", "Аван": "Ավան",
    "Малатия-Себастия": "Մալաթիա-Սեբաստիա", "Нубарашен": "Նուբարաշեն",
}

TEXT = {
    "ru": {
        "head": "🔨 <b>Итоги торгов недели: квартиры</b> ({since}–{now})",
        "count": "Продано: {sold}", "nobid": " · без покупателя: {nobid}",
        "item": "• <b>{place}</b>{area} — старт {start} → <b>продана за {final}</b> ({pct}, {bids})",
        "per_m2": "   {per_m2} за м² — {cmp} средней по району ({avg})",
        "below": "на {n}% ниже", "above": "на {n}% выше", "equal": "на уровне",
        "link": "   <a href=\"{url}\">{label}</a>",
        "label_post": "пост в канале", "label_lot": "страница лота",
        "more": "…и ещё {n}",
        "about": ("<i>Это итоговые ставки на принудительных торгах ajurd.am. Победитель ещё должен "
                  "оплатить — иногда сделка срывается. Средняя по району — {src}.</i>"),
        "forward": "Перешлите тем, кто ищет квартиру 👉 {channel}",
        "mln": "млн", "dram": "֏", "m2": "м²", "yerevan": "Ереван",
    },
    "hy": {
        "head": "🔨 <b>Շաբաթվա աճուրդների արդյունքները՝ բնակարաններ</b> ({since}–{now})",
        "count": "Վաճառվել է՝ {sold}", "nobid": " · առանց գնորդի՝ {nobid}",
        "item": "• <b>{place}</b>{area} — մեկնարկ՝ {start} → <b>վաճառվել է {final}</b> ({pct}, {bids})",
        "per_m2": "   1 ք.մ.՝ {per_m2} — վարչական շրջանի միջինից {cmp} ({avg})",
        "below": "{n}%-ով ցածր", "above": "{n}%-ով բարձր", "equal": "նույն մակարդակում",
        "link": "   <a href=\"{url}\">{label}</a>",
        "label_post": "գրառումն ալիքում", "label_lot": "լոտի էջը",
        "more": "…և ևս {n}",
        "about": ("<i>Սրանք ajurd.am-ի հարկադիր աճուրդների վերջնական հայտերն են։ Հաղթողը դեռ պետք է "
                  "վճարի՝ երբեմն գործարքը չի կայանում։ Վարչական շրջանի միջինը՝ Կադաստրի կոմիտե, սեպտեմբեր 2026։</i>"),
        "forward": "Ուղարկեք նրանց, ով բնակարան է փնտրում 👉 {channel}",
        "mln": "մլն", "dram": "֏", "m2": "ք.մ.", "yerevan": "Երևան",
    },
}


def is_due(meta: dict, now: datetime, lang: str = "ru") -> bool:
    key = "results_week" if lang == "ru" else "results_week_hy"
    return now.weekday() == WEEKDAY and now.hour >= HOUR and meta.get(key) != now.strftime("%G-W%V")


def mark_done(meta: dict, now: datetime, lang: str = "ru") -> None:
    meta["results_week" if lang == "ru" else "results_week_hy"] = now.strftime("%G-W%V")


def _money(v: float, t: dict) -> str:
    if v >= 1_000_000:
        s = f"{v / 1e6:.1f}".replace(".", ",").removesuffix(",0")
        return f"{s} {t['mln']} {t['dram']}"
    return f"{round(v):,}".replace(",", " ") + f" {t['dram']}"


def _full(v: float, t: dict) -> str:
    return f"{round(v / 1000) * 1000:,}".replace(",", " ") + f" {t['dram']}"


def _bids_ru(n: int) -> str:
    word = "ставка" if n % 10 == 1 and n % 100 != 11 else (
        "ставки" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "ставок")
    return f"{n} {word}"


def _place(d: dict, lang: str) -> tuple[str, str]:
    """(подпись места, район Еревана по-русски или "")."""
    from .ru import _settlement
    t = TEXT[lang]
    community = d.get("community") or ""
    title_place = (d.get("title") or "").split(",", 1)[-1].strip() if "," in (d.get("title") or "") else ""
    dist = district(community) or district(d.get("title") or "")
    if dist:
        name = HY_DISTRICT[dist] if lang == "hy" else dist
        return f"{t['yerevan']}, {name}", dist
    raw = community or title_place.title()
    if lang == "hy":
        return raw, ""
    return (_settlement(raw.split()[0]) if raw else ""), ""


def _within(day: str, since: datetime) -> bool:
    try:
        return datetime.fromisoformat(day).date() > since.date()
    except (TypeError, ValueError):
        return False


def build(done: list[dict], lots_state: dict, now: datetime, channel: str = "", lang: str = "ru") -> str | None:
    t = TEXT[lang]
    since = now - timedelta(days=7)
    week = [d for d in done if d.get("category") == "apartment" and _within(d.get("checked"), since)]
    sold = sorted((d for d in week if d.get("outcome") == "sold" and d.get("final")),
                  key=lambda d: -(d.get("bids") or 0))
    if not sold:
        return None
    nobid = sum(1 for d in week if d.get("outcome") == "no_bids")
    e = html.escape
    lines = [t["head"].format(since=f"{since:%d.%m}", now=f"{now:%d.%m}"),
             t["count"].format(sold=len(sold)) + (t["nobid"].format(nobid=nobid) if nobid else ""), ""]
    for d in sold[:MAX_ITEMS]:
        place, dist = _place(d, lang)
        area = d.get("area")
        area_txt = f" · {area:g}".replace(".", ",") + f" {t['m2']}" if area else ""
        pct = d.get("final_pct_start") or 100 * d["final"] / d["start"]
        pct_txt = f"+{round(pct - 100)}%" if pct >= 100.5 else ("по старту" if lang == "ru" else "մեկնարկային գնով")
        bids = _bids_ru(d.get("bids") or 0) if lang == "ru" else f"{d.get('bids') or 0} հայտ"
        lines.append(t["item"].format(place=e(place), area=area_txt, start=_money(d["start"], t),
                                      final=_money(d["final"], t), pct=pct_txt, bids=bids))
        avg = YEREVAN_APARTMENT_M2.get(dist)
        if area and avg:
            per_m2 = d["final"] / area
            diff = round(100 * (per_m2 - avg) / avg)
            cmp_ = t["below"].format(n=-diff) if diff <= -3 else t["above"].format(n=diff) if diff >= 3 else t["equal"]
            lines.append(t["per_m2"].format(per_m2=_full(per_m2, t), cmp=cmp_, avg=_full(avg, t)))
        msg = (lots_state.get(f"ajurd:{d['id']}") or {}).get("msg" if lang == "ru" else "msg_hy")
        if msg and channel.startswith("@"):
            lines.append(t["link"].format(url=f"https://t.me/{channel[1:]}/{msg}", label=t["label_post"]))
        else:
            lines.append(t["link"].format(url=LOT_URL.format(d["id"]), label=t["label_lot"]))
    if len(sold) > MAX_ITEMS:
        lines.append(t["more"].format(n=len(sold) - MAX_ITEMS))
    lines += ["", t["about"].format(src=SOURCE_NOTE)]
    if channel.startswith("@"):
        lines.append(t["forward"].format(channel=e(channel)))
    return "\n".join(lines)

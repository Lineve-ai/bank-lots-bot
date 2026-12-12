"""Еженедельные посты «Итоги торгов недели» (ajurd.am): квартиры и машины.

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
        "tags": "#итоги_торгов #квартира",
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
        "tags": "#աճուրդի_արդյունքներ #բնակարան",
        "mln": "մլն", "dram": "֏", "m2": "ք.մ.", "yerevan": "Երևան",
    },
}


# Итог в 2,5+ раза выше старта — почти всегда опечатка в ставке (лишняя цифра) или ставка-
# пустышка: LiXiang L7 Pro, 13,6 млн старта → «156 766 222 ֏» (декабрь 2026). Показываем с пометкой.
SUSPICIOUS = 2.5
WARN = {
    "ru": "   ⚠️ Итог в разы выше обычного — похоже на опечатку в ставке или ставку-пустышку. "
          "Если победитель не заплатит, лот вернётся в торги.",
    "hy": "   ⚠️ Արդյունքը մի քանի անգամ գերազանցում է սովորականը՝ հավանաբար վրիպակ է հայտում կամ կեղծ հայտ։ "
          "Եթե հաղթողը չվճարի, լոտը կվերադառնա աճուրդ։",
}


def suspicious(d: dict) -> bool:
    return bool(d.get("start") and d.get("final") and d["final"] > SUSPICIOUS * d["start"])


def is_due(meta: dict, now: datetime, lang: str = "ru") -> bool:
    """Суббота с 11:00 — и всё воскресенье, если субботний запуск GitHub пропустил
    (суббота и воскресенье — одна ISO-неделя, так что дважды пост не выйдет)."""
    key = "results_week" if lang == "ru" else "results_week_hy"
    in_window = (now.weekday() == WEEKDAY and now.hour >= HOUR) or now.weekday() == WEEKDAY + 1
    return in_window and meta.get(key) != now.strftime("%G-W%V")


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
        if suspicious(d):
            lines.append(WARN[lang])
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
    lines.append(t["tags"])
    return "\n".join(lines)


# ---------------------------------------------------------------- машины

CAR_CHEAP_SHARE = 0.30     # «дешевле 30% оценки»
CAR_CHEAP_ROUND = 10
CAR_MAX_ACTIVE = 7

CAR_TEXT = {
    "ru": {
        "head": "🚗 <b>Итоги торгов недели: машины</b> ({since}–{now})",
        "count": "Продано: {sold} из {total} завершившихся торгов",
        "item": "• <a href=\"{url}\">{name}</a> — {round}-й круг, <b>ушла за {final}</b>{pct}, {bids}",
        "pct": " = {n}% оценки ({appr})",
        "cheap_head": "<b>Сейчас на торгах дешевле 30% оценки:</b>",
        "cheap": "• <a href=\"{url}\">{name}</a> — {start} ({n}% оценки {appr}), {round}-й круг, до {end}",
        "truck": "грузовик ",
        "about": ("<i>Торги ajurd.am по решению суда. Машины стоят на спецстоянке, осмотреть можно, "
                  "проехаться — нет. Каждый круг без покупателя старт снижается на 10%, после 15-го круга "
                  "цена больше не снижается. Победитель ещё должен оплатить.</i>"),
        "forward": "Перешлите тем, кто ищет машину 👉 {channel}",
        "tags": "#итоги_торгов #авто",
    },
    "hy": {
        "head": "🚗 <b>Շաբաթվա աճուրդների արդյունքները՝ մեքենաներ</b> ({since}–{now})",
        "count": "Վաճառվել է՝ {sold}՝ ավարտված {total} աճուրդից",
        "item": "• <a href=\"{url}\">{name}</a> — {round}-րդ փուլ, <b>վաճառվել է {final}</b>{pct}, {bids}",
        "pct": "՝ գնահատման {n}%-ը ({appr})",
        "cheap_head": "<b>Հիմա աճուրդում՝ գնահատման 30%-ից էժան․</b>",
        "cheap": "• <a href=\"{url}\">{name}</a> — {start} (գնահատման {n}%-ը՝ {appr}), {round}-րդ փուլ, մինչև {end}",
        "truck": "բեռնատար ",
        "about": ("<i>ajurd.am-ի աճուրդներ՝ դատարանի որոշմամբ։ Մեքենաները հատուկ կայանատեղիում են. "
                  "կարելի է զննել, բայց ոչ փորձարկել։ Յուրաքանչյուր փուլ առանց գնորդի մեկնարկային գինը "
                  "իջնում է 10%-ով, 15-րդ փուլից հետո գինն այլևս չի իջնում։ Հաղթողը դեռ պետք է վճարի։</i>"),
        "forward": "Ուղարկեք նրանց, ով մեքենա է փնտրում 👉 {channel}",
        "tags": "#աճուրդի_արդյունքներ #ավտո",
    },
}


def _car_name(title: str, lang: str) -> str:
    t = CAR_TEXT[lang]
    title = (title or "").strip()
    low = title.lower()
    for prefix, extra in (("բեռնատար ավտոմեքենա", t["truck"]), ("ավտոմեքենա", "")):
        if low.startswith(prefix):
            return extra + title[len(prefix):].strip(" ,`՝") or title
    return title


def _car_url(lot_id: str, lots_state: dict, channel: str, lang: str) -> str:
    msg = (lots_state.get(f"ajurd:{lot_id}") or {}).get("msg" if lang == "ru" else "msg_hy")
    if msg and channel.startswith("@"):
        return f"https://t.me/{channel[1:]}/{msg}"
    return LOT_URL.format(lot_id)


def _end_date(end: str, now: datetime) -> datetime | None:
    try:
        return datetime.strptime(end or "", "%d.%m.%Y %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        return None


def build_cars(done: list[dict], tracking: dict, lots_state: dict, now: datetime,
               channel: str = "", lang: str = "ru") -> str | None:
    t, m = CAR_TEXT[lang], TEXT[lang]
    e = html.escape
    since = now - timedelta(days=7)
    week = [d for d in done if d.get("category") == "car" and _within(d.get("checked"), since)]
    sold = [d for d in week if d.get("outcome") == "sold" and d.get("final")]
    finished = [d for d in week if d.get("outcome") in ("sold", "no_bids")]

    def share(d, key):
        return d[key] / d["appraisal"] if d.get("appraisal") else 9.0

    sold.sort(key=lambda d: share(d, "final"))
    cheap = []
    for lot_id, d in (tracking or {}).items():
        if d.get("category") != "car" or not d.get("appraisal") or not d.get("start"):
            continue
        end = _end_date(d.get("end"), now)
        if (d.get("round") or 0) >= CAR_CHEAP_ROUND and share(d, "start") <= CAR_CHEAP_SHARE and end and end > now:
            cheap.append((share(d, "start"), lot_id, d, end))
    cheap.sort(key=lambda x: x[0])
    if not sold and not cheap:
        return None

    lines = [t["head"].format(since=f"{since:%d.%m}", now=f"{now:%d.%m}")]
    if finished:
        lines.append(t["count"].format(sold=len(sold), total=len(finished)))
    lines.append("")
    for d in sold[:MAX_ITEMS]:
        pct = (t["pct"].format(n=round(100 * share(d, "final")), appr=_money(d["appraisal"], m))
               if d.get("appraisal") else "")
        bids = _bids_ru(d.get("bids") or 0) if lang == "ru" else f"{d.get('bids') or 0} հայտ"
        lines.append(t["item"].format(url=_car_url(d["id"], lots_state, channel, lang),
                                      name=e(_car_name(d.get("title"), lang)), round=d.get("round") or "?",
                                      final=_money(d["final"], m), pct=pct, bids=bids))
        if suspicious(d):
            lines.append(WARN[lang])
    if len(sold) > MAX_ITEMS:
        lines.append(m["more"].format(n=len(sold) - MAX_ITEMS))
    if cheap:
        lines += ["", t["cheap_head"]]
        for sh, lot_id, d, end in cheap[:CAR_MAX_ACTIVE]:
            lines.append(t["cheap"].format(url=_car_url(lot_id, lots_state, channel, lang),
                                           name=e(_car_name(d.get("title"), lang)), start=_money(d["start"], m),
                                           n=round(100 * sh), appr=_money(d["appraisal"], m),
                                           round=d.get("round"), end=f"{end:%d.%m}"))
        if len(cheap) > CAR_MAX_ACTIVE:
            lines.append(m["more"].format(n=len(cheap) - CAR_MAX_ACTIVE))
    lines += ["", t["about"]]
    if channel.startswith("@"):
        lines.append(t["forward"].format(channel=e(channel)))
    lines.append(t["tags"])
    return "\n".join(lines)

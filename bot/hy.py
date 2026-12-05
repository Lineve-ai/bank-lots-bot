"""Армянская версия постов — для второго канала (TELEGRAM_CHANNEL_HY).

Текст банков и так армянский, поэтому в армянском посте он идёт как есть.
Переводится только «обвязка», которую пишет сам бот: подписи, цены, флажки,
сравнение с рынком, оценка золота. Тексты, которые источники собирают по-русски
(«Аукцион золотых украшений (лотов: 12)», «Торги до 16.11.2026» и т.п.),
переводятся шаблонами из TEMPLATES. Тест проверяет, что на всех сохранённых
страницах в армянском посте не остаётся ни одной русской буквы — если источник
начнёт писать новую русскую фразу, тест подскажет, какой шаблон добавить.
"""
from __future__ import annotations

import html
import re

from .market import evaluate
from .models import SHARE_FLAG, Lot, cut_text, detect_flags
from .state import Change

CATEGORIES = {
    "apartment": "Բնակարան",
    "house": "Տուն",
    "land": "Հողամաս",
    "commercial": "Կոմերցիոն տարածք",
    "car": "Ավտոմեքենա",
    "gold": "Ոսկի",
    "other": "Այլ",
}

HASHTAGS = {
    "apartment": "#բնակարան",
    "house": "#տուն",
    "land": "#հողամաս",
    "commercial": "#կոմերցիոն",
    "car": "#ավտո",
    "gold": "#ոսկի",
    "other": "#այլ",
}

REGIONS = {
    "Ереван": "Երևան",
    "Арагацотн": "Արագածոտն",
    "Арарат": "Արարատ",
    "Армавир": "Արմավիր",
    "Гегаркуник": "Գեղարքունիք",
    "Котайк": "Կոտայք",
    "Лори": "Լոռի",
    "Ширак": "Շիրակ",
    "Сюник": "Սյունիք",
    "Тавуш": "Տավուշ",
    "Вайоц Дзор": "Վայոց Ձոր",
}

DISTRICTS = {
    "Кентрон": "Կենտրոն",
    "Арабкир": "Արաբկիր",
    "Давташен": "Դավթաշեն",
    "Норк-Мараш": "Նորք-Մարաշ",
    "Канакер-Зейтун": "Քանաքեռ-Զեյթուն",
    "Нор Норк": "Նոր Նորք",
    "Эребуни": "Էրեբունի",
    "Аджапняк": "Աջափնյակ",
    "Шенгавит": "Շենգավիթ",
    "Аван": "Ավան",
    "Малатия-Себастия": "Մալաթիա-Սեբաստիա",
    "Нубарашен": "Նուբարաշեն",
}

FLAGS = {
    "самовольная постройка": "ինքնակամ կառույց",
    "недострой": "կիսակառույց",
    "частично разрушено или разобрано": "մասամբ քանդված է",
    "нужен ремонт": "վերանորոգման կարիք ունի",
    "два свидетельства о собственности": "երկու սեփականության վկայական",
    "после ДТП": "վթարված",
    "есть неисправности": "կան անսարքություններ",
    "нужен капитальный ремонт": "կապիտալ վերանորոգման կարիք",
    "некомплектная": "ոչ լրակազմ",
    "частично разобрана": "մասամբ ապամոնտաժված",
    "коррозия кузова": "թափքի կոռոզիա",
    SHARE_FLAG: "վաճառվում է բաժնեմաս, ոչ թե ամբողջ գույքը. օգտագործել և տնօրինել "
                "հնարավոր կլինի համասեփականատերերի հետ համաձայնությամբ",
}

# Изделия на аукционах Fast Bank (обратно к армянским названиям сайта)
GOLD_ITEMS = {
    "кольца": "մատանիներ", "колье": "վզնոցներ", "серьги": "ականջօղեր", "браслеты": "թևնոցներ",
    "застёжки": "ճարմանդներ", "разное": "խառը", "другое": "այլ", "кресты": "խաչեր",
    "комплекты": "կոմպլեկտներ", "подвески": "կախազարդեր", "цепочки": "շղթաներ",
    "кулоны": "կուլոններ", "монеты": "մետաղադրամներ", "слитки": "ձուլակտորներ", "часы": "ժամացույցներ",
}

# Готовые фразы целиком (продавцы, пометки, подписи)
PHRASES = {
    "Араратбанк": "Արարատբանկ",
    "АМИО Банк": "ԱՄԻՕ Բանկ",
    "Ардшинбанк": "Արդշինբանկ",
    "Инекобанк": "Ինեկոբանկ",
    "Америабанк": "Ամերիաբանկ",
    "Центральный банк": "Կենտրոնական բանկ",
    "ВТБ-Армения": "ՎՏԲ-Հայաստան",
    "Биржа borsa.am": "Բորսա borsa.am",
    "Америабанк · grav.am": "Ամերիաբանկ · grav.am",
    "Fast Bank (аукцион fcachurd.am)": "Ֆասթ Բանկ (աճուրդ fcachurd.am)",
    "Принудительный аукцион": "Հարկադիր աճուրդ",
    "🏦 Прямая продажа от Америабанка": "🏦 Ուղղակի վաճառք Ամերիաբանկից",
    "🔜 Скоро в продаже · витрина Америабанка": "🔜 Շուտով վաճառքում · Ամերիաբանկ",
    "Информация с сайта Службы принудительного исполнения (harkadir.am, ajurd.am). "
    "Условия участия — на странице лота.":
        "Տեղեկությունը Հարկադիր կատարումն ապահովող ծառայության կայքից է (harkadir.am, ajurd.am)։ "
        "Մասնակցության պայմանները՝ լոտի էջում։",
    "Площадь в описании не указана": "Մակերեսը նկարագրության մեջ նշված չէ",
    "первые торги": "առաջին աճուրդ",
    "В основном целые": "Հիմնականում չվնասված",
    "В основном повреждённые": "Հիմնականում վնասված",
    "Разные": "Խառը",
}

_MONEY = r"[\d\s]+֏"
_NUM = r"\d+(?:[.,]\d+)?"

# (шаблон, замена) — применяются по порядку к текстам, которые источники пишут по-русски
TEMPLATES = [
    (r"^(.+) \(аукцион на бирже\)$", lambda m: f"{PHRASES.get(m[1], m[1])} (աճուրդ բորսայում)"),
    (r"🔥 (\d+)% от стоимости золота по цене ЦБ — дешевле металла",
     r"🔥 ԿԲ գնով ոսկու արժեքի \1%-ը — մետաղից էժան"),
    (r"⚖️ (\d+)% от стоимости золота по цене ЦБ — изделия по цене металла",
     r"⚖️ ԿԲ գնով ոսկու արժեքի \1%-ը — իրերը՝ մետաղի գնով"),
    (r"(\d+)% от стоимости золота по цене ЦБ — дороже металла на (\d+)%",
     r"ԿԲ գնով ոսկու արժեքի \1%-ը — մետաղից թանկ \2%-ով"),
    (r"⚖️ Стартовые цены: ([\d–]+)% от стоимости золота по цене ЦБ — (дешевле металла|по цене металла|дороже металла) \(по (\d+) лотам\)",
     lambda m: f"⚖️ Մեկնարկային գները՝ ԿԲ գնով ոսկու արժեքի {m[1]}%-ը — "
               f"{ {'дешевле металла': 'մետաղից էժան', 'по цене металла': 'մետաղի գնով', 'дороже металла': 'մետաղից թանկ'}[m[2]] }"
               f" ({m[3]} լոտի հիման վրա)"),
    (r"Аукционы золота на (\d\d\.\d\d): аукционов — (\d+), лотов — (\d+)",
     r"Ոսկու աճուրդներ \1-ին՝ աճուրդներ — \2, լոտեր — \3"),
    (r"Партия золотых украшений \(лотов: (\d+)\) — продаётся только целиком",
     r"Ոսկյա զարդերի խմբաքանակ (լոտեր՝ \1) — վաճառվում է միայն ամբողջությամբ"),
    (r"Аукцион золотых украшений \(лотов: (\d+)\) — продаются по отдельности",
     r"Ոսկյա զարդերի աճուրդ (լոտեր՝ \1) — վաճառվում են առանձին"),
    (r"Аукцион золотых украшений \(лотов: (\d+)\)", r"Ոսկյա զարդերի աճուրդ (լոտեր՝ \1)"),
    (r"Время торгов: ", "Աճուրդի ժամը՝ "),
    (r"(В основном целые|В основном повреждённые|Разные) — лотов: (\d+)",
     lambda m: f"{PHRASES[m[1]]} — լոտեր՝ {m[2]}"),
    (r"Самый доступный лот: ([^—·]+?)(, " + _NUM + r" г)? — (" + _MONEY + ")",
     lambda m: f"Ամենամատչելի լոտը՝ {GOLD_ITEMS.get(m[1].strip(), m[1].strip())}"
               f"{(m[2] or '').replace(' г', ' գ')} — {m[3]}"),
    (r"Регистрация бесплатная, до 16:00 (\d\d\.\d\d)", r"Գրանցումն անվճար է, մինչև \1-ի 16:00"),
    (r"Дата торгов: ", "Աճուրդի օրը՝ "),
    (r"Проба: ", "Հարգը՝ "),
    (r"Вес: (" + _NUM + r") г", r"Քաշը՝ \1 գ"),
    (r"Золото, проба (\d+)", r"Ոսկի, հարգը՝ \1"),
    (r", лом\b", ", ջարդոն"),
    (r", из них золота только (" + _NUM + r") г — остальное недрагоценный металл",
     r", որից ոսկի՝ ընդամենը \1 գ — մնացածը ոչ թանկարժեք մետաղ է"),
    (r"(" + _NUM + r") г\b", r"\1 գ"),
    (r"Пробег: ([\d.,\s]+) км", r"Վազքը՝ \1 կմ"),
    (r"Торги до ", "Աճուրդը մինչև "),
    (r"(\d+)-й круг торгов — с каждым несостоявшимся кругом старт дешевле на 10%",
     r"\1-րդ փուլ — յուրաքանչյուր չկայացած փուլից հետո մեկնարկային գինը 10%-ով իջնում է"),
    (r"ставок: (\d+), сейчас (" + _MONEY + ")", r"հայտեր՝ \1, ընթացիկ գինը՝ \2"),
    (r"ставок: (\d+)", r"հայտեր՝ \1"),
    (r"📋 Оценка эксперта: (" + _MONEY + r") — старт ниже на (\d+)%",
     r"📋 Փորձագետի գնահատականը՝ \1 — մեկնարկային գինը \2%-ով ցածր է"),
    (r"(" + _MONEY + r") за 1 м²", r"\1 1 մ²-ի համար"),
    (r"(Весь участок|Вся площадь) ", lambda m: "Ամբողջ հողամասը " if m[1] == "Весь участок" else "Ամբողջ մակերեսը "),
    (r" · продаётся целиком или частями", " · վաճառվում է ամբողջությամբ կամ մասերով"),
    (r"(\d+) шт\. по (" + _MONEY + ")", r"\1 հատ՝ \2-ական"),
    (r"от ([\d\s]+) \$", r"\1 $-ից"),
    (r"(\d) млн ֏", r"\1 մլն ֏"),
    (r"(" + _NUM + r") (м²|га)", lambda m: f"{m[1]} {'մ²' if m[2] == 'м²' else 'հա'}"),
]
_TEMPLATES = [(re.compile(p), r) for p, r in TEMPLATES]


def tr(text: str) -> str:
    """Русский текст источника -> армянский (фразы из PHRASES и шаблоны TEMPLATES)."""
    if not text:
        return ""
    if text in PHRASES:
        return PHRASES[text]
    for rx, repl in _TEMPLATES:
        text = rx.sub(repl, text)
    for ru, hy in PHRASES.items():
        text = text.replace(ru, hy)
    return text


def has_russian(text: str) -> bool:
    return bool(re.search(r"[А-Яа-яЁё]", text or ""))


def money(value: int | None) -> str:
    if not value:
        return "գինը՝ ըստ հարցման"
    return f"{value:,}".replace(",", " ") + " ֏"


def market_line(lot: Lot) -> str:
    ev = evaluate(lot)
    if not ev:
        return ""
    pct = ev["pct"]
    if pct <= -35:
        verdict = f"🔥 շուկայականից էժան է {-pct}%-ով — այսքան զեղչը հազվադեպ է լինում առանց պատճառի, ճշտեք բանկում"
    elif pct <= -20:
        verdict = f"🔥 շուկայականից էժան է {-pct}%-ով"
    elif pct < -5:
        verdict = f"շուկայականից ցածր է {-pct}%-ով"
    elif pct <= 5:
        verdict = "շուկայական գնով"
    else:
        verdict = f"շուկայականից թանկ է {pct}%-ով"
    usd = " (ԿԲ փոխարժեքով)" if ev["usd"] else ""
    district = DISTRICTS.get(ev["district"], ev["district"])
    return (f"📊 1 մ²՝ {money(round(ev['per_m2']))}{usd} — {verdict}։ "
            f"{district} վարչական շրջանի միջինը՝ {money(ev['avg'])} 1 մ²-ի համար "
            f"(Կադաստրի կոմիտե, սեպտեմբեր 2026)")


def flags(lot: Lot) -> list[str]:
    extra = lot.extra or {}
    found = detect_flags(" ".join([lot.title, lot.description, extra.get("text", "")]), lot.category)
    return [FLAGS[f] for f in found if f in FLAGS]


CAPTION_LIMIT = 1024


def plain_len(text: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def format_post(change: Change) -> str:
    """Армянский пост. С фото — ужимается до лимита подписи (сокращается описание)."""
    for desc_limit in (500, 300, 150, 0):
        text = _format(change, desc_limit)
        if not change.lot.photo or plain_len(text) <= CAPTION_LIMIT:
            return text
    return text


def _cut(text: str, limit: int) -> str:
    return cut_text(text, limit)


def _format(change: Change, desc_limit: int) -> str:
    lot = change.lot
    e = html.escape
    extra = lot.extra or {}
    lines: list[str] = []
    if change.kind == "price_drop":
        drop = (change.old_price or 0) - (lot.price or 0)
        pct = round(100 * drop / change.old_price) if change.old_price else 0
        lines.append(f"📉 <b>Գինն իջել է {pct}%-ով</b>")
    if extra.get("badge"):
        lines.append(f"<b>{e(tr(extra['badge']))}</b>")
    from .telegram import EMOJI
    lines.append(f"{EMOJI.get(lot.category, '📦')} <b>{CATEGORIES.get(lot.category, 'Այլ')}</b> · {e(tr(lot.source_name))}")
    lines.append("")
    lines.append(f"<b>{e(tr(lot.title))}</b>")
    if lot.address and lot.address not in lot.title:
        lines.append(f"📍 {e(lot.address)}")
    description = tr(lot.description)
    if description and desc_limit and description not in (lot.title, lot.address):
        lines.append(e(_cut(description, desc_limit)))
    lines.append("")
    gold_mode = extra.get("gold_mode")
    if gold_mode == "bundle":
        lines.append(f"💰 <b>{money(lot.price)}</b> ամբողջ խմբաքանակի համար")
    elif gold_mode == "items":
        lines.append(f"💰 մեկ լոտը՝ <b>{money(lot.price)}</b>-ից")
    elif gold_mode == "single":
        lines.append(f"💰 <b>{money(lot.price)}</b>")
    if gold_mode:
        if extra.get("gold_check"):
            lines.append(e(tr(extra["gold_check"])))
            date = f" {extra['rate_date']}-ի դրությամբ" if extra.get("rate_date") else ""
            only = "" if gold_mode == "single" else "; հաշվարկում ենք միայն առանց քարերի իրերը"
            lines.append(f"<i>ԿԲ ոսկու գինը{date}՝ {money(round(extra['rate']))} 1 գ-ի համար (999){only}</i>")
        if extra.get("stones"):
            lines.append(f"💎 Կան ադամանդներով իրեր՝ {extra['stones']}")
        if extra.get("album"):
            from .sources.fastbank_gold import album_line
            lines.append("")
            lines.append("📸 <b>Ալբոմում</b> (լուսանկարների հերթականությամբ)՝")
            lines += [f'<a href="{e(it["url"], quote=True)}">{e(album_line(i, it, "hy"))}</a>'
                      for i, it in enumerate(extra["album"], 1)]
    elif change.kind == "price_drop" and change.old_price:
        lines.append(f"💰 <s>{money(change.old_price)}</s> → <b>{money(lot.price)}</b>")
    elif lot.start_price and lot.price and lot.start_price > lot.price:
        pct = round(100 * (lot.start_price - lot.price) / lot.start_price)
        lines.append(f"💰 <b>{money(lot.price)}</b> (սկզբնական՝ {money(lot.start_price)}, −{pct}%)")
    elif extra.get("price_text"):
        lines.append(f"💰 <b>{e(tr(extra['price_text']))}</b>")
    else:
        lines.append(f"💰 <b>{money(lot.price)}</b>")
    if extra.get("price_note"):
        lines.append(e(tr(extra["price_note"])))
    match = extra.get("auction_match")
    if match:
        price_txt = f"՝ մեկնարկային գինը {money(match.get('price'))}" if match.get("price") else ""
        lines.append(f'🔨 Այս գույքն արդեն աճուրդում է բորսայում{price_txt} — <a href="{e(match["url"], quote=True)}">դիտել</a>')
    market = market_line(lot)
    if market:
        lines.append(e(market))
    found = flags(lot)
    if found:
        lines.append("⚠️ " + e(" · ".join(f[0].upper() + f[1:] for f in found)))
    if extra.get("auction"):
        lines.append(f"🔨 {e(tr(extra['auction']))}")     # у биржи эта строка и так армянская
    lines.append(f'🔗 <a href="{e(lot.url, quote=True)}">Աղբյուրը</a>')
    if extra.get("pdf"):
        lines.append(f'📄 <a href="{e(extra["pdf"], quote=True)}">Նկարագրություն (PDF)</a>')
    tags = [HASHTAGS.get(lot.category, "#այլ")]
    if lot.region in REGIONS:
        tags.append("#" + REGIONS[lot.region].replace(" ", ""))
    lines.append("")
    lines.append(" ".join(tags))
    footer = tr(extra["footer"]) if extra.get("footer") else "Տեղեկությունը վաճառողի կայքից է։ Պայմանները ճշտեք բանկում։"
    lines.append(f"<i>{e(footer)}</i>")
    return "\n".join(lines)

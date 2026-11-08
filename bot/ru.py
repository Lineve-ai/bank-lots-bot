"""Короткая русская «шапка» лота из армянского текста банка.

Переводчик не нужен: из текста вытаскиваются факты, которые понятны без языка —
тип объекта, площадь, комнаты, участок, город или район, год и пробег машины.
Армянский оригинал остаётся в посте ниже, в свёрнутой цитате.
"""
from __future__ import annotations

import re

from .models import Lot

# Города Армении (и крупные сёла, которые часто встречаются в лотах)
CITIES = {
    "Երևան": "Ереван", "Գյումրի": "Гюмри", "Վանաձոր": "Ванадзор",
    "Վաղարշապատ": "Вагаршапат (Эчмиадзин)", "Էջմիածին": "Эчмиадзин", "Աբովյան": "Абовян",
    "Կապան": "Капан", "Հրազդան": "Раздан", "Արմավիր": "Армавир", "Արտաշատ": "Арташат",
    "Իջևան": "Иджеван", "Գավառ": "Гавар", "Գորիս": "Горис", "Չարենցավան": "Чаренцаван",
    "Արարատ": "Арарат", "Մասիս": "Масис", "Աշտարակ": "Аштарак", "Արթիկ": "Артик",
    "Սևան": "Севан", "Դիլիջան": "Дилижан", "Սպիտակ": "Спитак", "Ստեփանավան": "Степанаван",
    "Ալավերդի": "Алаверди", "Սիսիան": "Сисиан", "Մարտունի": "Мартуни", "Եղվարդ": "Егвард",
    "Վարդենիս": "Варденис", "Մեծամոր": "Мецамор", "Նոր Հաճն": "Нор Ачин", "Բերդ": "Берд",
    "Եղեգնաձոր": "Ехегнадзор", "Վայք": "Вайк", "Ջերմուկ": "Джермук", "Մեղրի": "Мегри",
    "Ագարակ": "Агарак", "Քաջարան": "Каджаран", "Տաշիր": "Ташир", "Թումանյան": "Туманян",
    "Ապարան": "Апаран", "Թալին": "Талин", "Վեդի": "Веди", "Բյուրեղավան": "Бюрегаван",
    "Ծաղկաձոր": "Цахкадзор", "Նոյեմբերյան": "Ноемберян", "Այրում": "Айрум",
    "Ճամբարակ": "Чамбарак", "Մարալիկ": "Маралик", "Ախթալա": "Ахтала", "Շամլուղ": "Шамлуг",
    "Դաստակերտ": "Дастакерт", "Ախուրյան": "Ахурян", "Վաղարշավան": "Вагаршаван",
}
# название города совпадает с названием марза («Արմավիրի մարզ») — его не считаем городом
_CITY_RE = [(re.compile(re.escape(hy) + r"(?!ի\s+մարզ)(?![ա-ֆ])"), ru) for hy, ru in CITIES.items()]

_TR = {
    "ա": "а", "բ": "б", "գ": "г", "դ": "д", "ե": "е", "զ": "з", "է": "э", "ը": "ы",
    "թ": "т", "ժ": "ж", "ի": "и", "լ": "л", "խ": "х", "ծ": "ц", "կ": "к", "հ": "г",
    "ձ": "дз", "ղ": "г", "ճ": "ч", "մ": "м", "յ": "й", "ն": "н", "շ": "ш", "ո": "о",
    "չ": "ч", "պ": "п", "ջ": "дж", "ռ": "р", "ս": "с", "վ": "в", "տ": "т", "ր": "р",
    "ց": "ц", "փ": "п", "ք": "к", "օ": "о", "ֆ": "ф", "և": "ев",
}


def translit(word: str) -> str:
    """Армянское название латиницей не встречается — переводим буквы в русские."""
    w = word.lower()
    w = (w.replace("յու", "ю").replace("ու", "у").replace("յա", "я")
          .replace("յե", "е").replace("յո", "ё"))
    if w.startswith("ո"):
        w = "վո" + w[1:]                       # Ոսկեվազ -> Воскеваз
    out = "".join(_TR.get(ch, ch) for ch in w)
    out = out.replace("йу", "ю").replace("йа", "я")
    return out[:1].upper() + out[1:]


_VILLAGE = [re.compile(r"(?:գյուղ|գ\.)\s*([Ա-Ֆ][ա-ֆ\-]+)"), re.compile(r"([Ա-Ֆ][ա-ֆ\-]+)\s+գ[յ]?ուղ(?!ատնտես)")]
_COMMUNITY = [re.compile(r"համայնք\s+([Ա-Ֆ][ա-ֆ\-]+)"), re.compile(r"([Ա-Ֆ][ա-ֆ\-]+)\s+համայնք")]
_STREET = re.compile(r"^[ի]?\s*(?:\S+\s+)?(?:խճուղի|փողոց|պողոտա|նրբանցք|թաղամաս)")


def _with_region(name: str, region: str) -> str:
    return f"{name} ({region})" if region and region != name else name


def _settlement(word: str) -> str:
    for rx, ru in _CITY_RE:
        if rx.fullmatch(word):
            return ru
    return translit(word)


def place(lot: Lot) -> str:
    """«Ереван, Нор Норк» / «Гюмри (Ширак)» / «с. Привольное (Лори)» / «Лори»."""
    from .market import district     # внутри функции, чтобы не было циклического импорта
    texts = [lot.address, lot.title, lot.description]
    if lot.region == "Ереван":
        d = district(lot.address) or district(lot.title) or district(lot.description)
        return f"Ереван, {d}" if d else "Ереван"
    for t in texts:                                  # село точнее всего
        for rx in _VILLAGE:
            m = rx.search(t or "")
            if m:
                return _with_region("с. " + _settlement(m.group(1)), lot.region)
    for t in texts:                                  # «համայնք Գյումրի», «Ախուրյան համայնք»
        for rx in _COMMUNITY:
            m = rx.search(t or "")
            if m and _settlement(m.group(1)) != "Ереван":
                return _with_region(_settlement(m.group(1)), lot.region)
    for t in texts:                                  # просто название города
        for rx, ru in _CITY_RE:
            for m in rx.finditer(t or ""):
                if ru != "Ереван" and not _STREET.match(t[m.end():m.end() + 25]):
                    return _with_region(ru, lot.region)
    return lot.region


_NUM = r"(\d{1,6}(?:[.,]\d{1,5})?)"
_M2 = re.compile(_NUM + r"\s*ք\s*[.,․]?\s*մ")
_HA = re.compile(_NUM + r"\s*հա(?![ա-ֆ])")
_LAND_M2 = re.compile(r"հող(?:ամաս)?\w*\s+մակերես\w*\s*[՝:`]?\s*" + _NUM + r"\s*ք\s*[.,․/]?\s*մ", re.I)


def _num(raw: str) -> float:
    if re.fullmatch(r"\d{1,3}\.\d{3}", raw):        # «1.000 քմ» — точка разделяет тысячи
        return float(raw.replace(".", ""))
    return float(raw.replace(",", "."))


def _fmt(v: float) -> str:
    s = f"{v:,.1f}".replace(",", " ").replace(".", ",")
    return s[:-2] if s.endswith(",0") else s


def building_area(text: str) -> float | None:
    for m in _M2.finditer(text or ""):
        before = text[max(0, m.start() - 30):m.start()]
        if "հող" not in before.lower():
            v = _num(m.group(1))
            if 10 <= v <= 50_000:
                return v
    return None


def land_area(text: str) -> float | None:
    """В м²."""
    m = _HA.search(text or "")
    if m:
        return _num(m.group(1)) * 10_000
    m = _LAND_M2.search(text or "")
    return _num(m.group(1)) if m else None


def land_text(m2: float) -> str:
    if m2 >= 10_000:
        return f"{_fmt(m2 / 10_000)} га"
    return f"{_fmt(round(m2))} м²"


_COMMERCIAL = [
    (r"լցակայան|բենզալց", "заправка"), (r"հյուրանոց", "гостиница"),
    (r"հանգստյան", "зона отдыха"), (r"ռեստորանային համալիր", "ресторанный комплекс"),
    (r"ավազի հանք|հանք", "карьер"),
    (r"խանութ", "магазин"), (r"սրճարան", "кафе"), (r"ռեստորան", "ресторан"),
    (r"գրասենյակ", "офис"), (r"պահեստ", "склад"),
    (r"արտադր|գործարան", "производство"), (r"ավտոտնակ", "гараж"), (r"լվացում", "автомойка"),
    (r"դեղատուն", "аптека"), (r"վարսավիր|գեղեցկ", "салон"),
    (r"հասարակական", "нежилое помещение"), (r"ոչ բնակելի", "нежилое помещение"),
]


def _car(lot: Lot, text: str) -> str:
    name = re.sub(r"^(?:Վաճառվում\s+(?:է|են)\s+|Ավտոմեքենա\s*[՝:]?\s*)", "", lot.title.split(",")[0])
    name = re.sub(r"\s*մակնիշի.*$|\s*տրանսպորտային միջոց.*$", "", name).strip()
    bits = [name]
    year = (re.search(r"(?<!\d)((?:19|20)\d{2})\s*թ", text)
            or re.search(r"տարեթիվ\w*\s*[`՝:]?\s*((?:19|20)\d{2})", text))
    if year:
        bits.append(f"{year.group(1)} г.")
    km = re.search(r"(?:Վազք\w*|Пробег)\s*[՝:`]?\s*(\d[\d\s.,]*\d)\s*(?:կմ|км)?", text)
    if km:
        digits = re.sub(r"\D", "", km.group(1))
        if digits:
            bits.append(f"пробег {int(digits):,} км".replace(",", " "))
    return " · ".join(bits)


def headline(lot: Lot) -> str:
    """Русская строка-заголовок. Пустая — если лот и так по-русски или понять нечего."""
    extra = lot.extra or {}
    if lot.category == "gold" or extra.get("gold_mode"):
        return ""
    text = " ".join([lot.title, lot.description, extra.get("text", "")])
    if lot.category == "car":
        head = _car(lot, text)
        return "" if head == lot.title else head
    if not re.search(r"[Ա-ֆ]", lot.title):
        return ""
    where = place(lot)
    if extra.get("units"):
        return f"Несколько помещений в одном здании (объектов: {extra['units']}) · {where}"
    area = building_area(text)
    land = land_area(text)
    if lot.category == "apartment":
        head = "Квартира"
        if area:
            head += f" {_fmt(area)} м²"
        rooms = re.search(r"(\d)\s*(?:-?\s*)սենյակ", text)
        if rooms:
            head += f", {rooms.group(1)}-комн."
    elif lot.category == "house":
        head = "Дом" + (f" {_fmt(area)} м²" if area else "")
        if land:
            head += f", участок {land_text(land)}"
    elif lot.category == "land":
        size = land or area
        head = "Участок" + (f" {land_text(size)}" if size else "")
    elif lot.category == "commercial":
        low = text.lower()
        kind = next((ru for rx, ru in _COMMERCIAL if re.search(rx, low)), "коммерческая недвижимость")
        head = kind[0].upper() + kind[1:] + (f" {_fmt(area)} м²" if area else "")
        if land:
            head += f", участок {land_text(land)}"
    else:
        head = "Объект" + (f" {_fmt(area)} м²" if area else "")
    return f"{head} · {where}" if where else head

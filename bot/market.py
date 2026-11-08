"""Сравнение цены квартиры с рынком.

Источник: Кадастровый комитет РА, ежемесячный обзор рынка недвижимости
(cadastre.am/storage/files/1-ММГГГГ.pdf), таблица 3.6-2 «рыночная средняя цена
1 м² квартир в многоквартирных домах Еревана по административным районам».
Цифры за сентябрь 2026. Подписи в PDF не читаются программой, поэтому таблица
перенесена вручную — её стоит обновлять раз в несколько месяцев.

Официальные средние цены есть только для квартир в Ереване. Для регионов,
частных домов и машин таких данных нет — для них сравнение не делаем.
"""
from __future__ import annotations

import re

from .models import Lot

SOURCE_NOTE = "Кадастровый комитет, сентябрь 2026"

# ֏ за 1 м², средняя по району (строка «… միջին»)
YEREVAN_APARTMENT_M2 = {
    "Кентрон": 994_300,
    "Арабкир": 748_400,
    "Давташен": 611_400,
    "Норк-Мараш": 593_000,
    "Канакер-Зейтун": 581_000,
    "Нор Норк": 550_000,
    "Эребуни": 542_300,
    "Аджапняк": 535_000,
    "Шенгавит": 527_800,
    "Аван": 522_000,
    "Малатия-Себастия": 517_000,
    "Нубарашен": 298_000,
}

# порядок важен: «Нор Норк» и «Норк-Мараш» проверяем раньше простого «Норк»
_DISTRICTS = [
    (r"Նորք[\s\-–]*Մարաշ", "Норк-Мараш"),
    (r"Նոր[\s\-–]*Նորք", "Нор Норк"),
    (r"Քանաքեռ", "Канакер-Зейтун"),
    (r"Մալաթիա|Սեբաստիա", "Малатия-Себастия"),
    (r"Կենտրոն|փոքր կենտրոն", "Кентрон"),
    (r"Արաբկիր", "Арабкир"),
    (r"Դավ[թի]ա?շեն", "Давташен"),
    (r"Էրեբունի", "Эребуни"),
    (r"Աջափնյակ", "Аджапняк"),
    (r"Շենգավիթ", "Шенгавит"),
    (r"Նուբարաշեն", "Нубарашен"),
    (r"Ավան", "Аван"),
]

# «76 ք․մ», «95 ք,մ», «77,8 քմ», «91քմ», «89.81 քմ»
_AREA = re.compile(r"(\d{2,4}(?:[.,]\d{1,2})?)\s*ք\s*[.,․]?\s*մ")


def district(text: str) -> str:
    for pattern, name in _DISTRICTS:
        if re.search(pattern, text or ""):
            return name
    return ""


def area_m2(text: str) -> float | None:
    for raw in _AREA.findall(text or ""):
        value = float(raw.replace(",", "."))
        if 15 <= value <= 400:          # разумная площадь квартиры
            return value
    return None


def evaluate(lot: Lot) -> dict | None:
    """{per_m2, avg, pct, area, district} или None, если сравнить не с чем."""
    extra = lot.extra or {}
    price = lot.price or extra.get("price_amd_est")   # цена в $ — по курсу ЦБ
    if lot.category != "apartment" or not price or extra.get("units"):
        return None
    text = " ".join([lot.title, lot.address, lot.description, extra.get("text", "")])
    # район ищем сначала в адресе — в описании может встретиться «Կենտրոնական փողոց» и т.п.
    name = district(lot.address) or district(lot.title) or district(text)
    if not name or (lot.region and lot.region != "Ереван"):
        return None
    area = area_m2(text)
    if not area:
        return None
    per_m2 = price / area
    avg = YEREVAN_APARTMENT_M2[name]
    return {"per_m2": per_m2, "avg": avg, "pct": round((per_m2 / avg - 1) * 100),
            "area": area, "district": name, "usd": not lot.price}


def compare(lot: Lot) -> str:
    """Строка для поста или пустая строка, если сравнить не с чем."""
    ev = evaluate(lot)
    if not ev:
        return ""
    pct = ev["pct"]
    money = lambda v: f"{round(v):,}".replace(",", " ") + " ֏"
    if pct <= -35:
        verdict = f"🔥 дешевле рынка на {-pct}% — такая скидка редко бывает без причины, уточните у банка"
    elif pct <= -20:
        verdict = f"🔥 дешевле рынка на {-pct}%"
    elif pct < -5:
        verdict = f"ниже рынка на {-pct}%"
    elif pct <= 5:
        verdict = "на уровне рынка"
    else:
        verdict = f"выше рынка на {pct}%"
    usd_note = " (цена в $ по курсу ЦБ)" if ev["usd"] else ""
    return (f"📊 {money(ev['per_m2'])} за м²{usd_note} — {verdict}. "
            f"Средняя по району {ev['district']}: {money(ev['avg'])} за м² ({SOURCE_NOTE})")

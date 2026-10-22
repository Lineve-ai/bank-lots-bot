"""Единый формат лота, общий для всех источников."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

# Категории, которые публикует бот
CATEGORIES = {
    "apartment": "Квартира",
    "house": "Дом",
    "land": "Земля",
    "commercial": "Коммерция",
    "car": "Авто",
    "gold": "Золото",
    "other": "Другое",
}

HASHTAGS = {
    "apartment": "#квартира",
    "house": "#дом",
    "land": "#земля",
    "commercial": "#коммерция",
    "car": "#авто",
    "gold": "#золото",
    "other": "#другое",
}


@dataclass
class Lot:
    source: str            # код источника, напр. "araratbank"
    source_name: str       # как показывать в посте, напр. "Араратбанк"
    source_id: str         # стабильный id лота внутри источника
    category: str          # ключ из CATEGORIES
    title: str
    price: int | None      # текущая цена в драмах
    url: str               # ссылка на первоисточник
    address: str = ""
    region: str = ""
    description: str = ""
    photo: str = ""        # прямая ссылка на фото (если есть)
    start_price: int | None = None   # начальная цена (для аукционов с понижением)
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        return asdict(self)


def parse_price(text: str | None) -> int | None:
    """'21,000,000 ՀՀ դրամ' / '65․000․000' / '50 000 000 ֏' -> 21000000."""
    if not text:
        return None
    digits = re.sub(r"\D", "", str(text))
    if not digits:
        return None
    value = int(digits)
    return value if value > 0 else None


def clean(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text).replace("\xa0", " ")).strip()


# Марзы Армении и крупные города -> марз
_REGIONS = [
    (r"Արագածոտն|Աշտարակ", "Арагацотн"),
    (r"Արարատ|Արտաշատ|Մասիս", "Арарат"),
    (r"Արմավիր|Էջմիածին|Մեծամոր", "Армавир"),
    (r"Գեղարքունի|Սևան|Սեւան|Գավառ|Վարդենիս|Մարտունի|Ճամբարակ", "Гегаркуник"),
    (r"Կոտայք|Աբովյան|Հրազդան|Չարենցավան|Ծաղկաձոր|Եղվարդ|Նոր Հաճն", "Котайк"),
    (r"Լոռի|Լոռու|Վանաձոր|Սպիտակ|Ստեփանավան|Ալավերդի", "Лори"),
    (r"Շիրակ|Գյումրի|Արթիկ|Մարալիկ", "Ширак"),
    (r"Սյունիք|Կապան|Գորիս|Սիսիան|Մեղրի|Քաջարան", "Сюник"),
    (r"Տավուշ|Իջևան|Իջեւան|Դիլիջան|Նոյեմբերյան|Բերդ", "Тавуш"),
    (r"Վայոց|Եղեգնաձոր|Վայք|Ջերմուկ", "Вайоц Дзор"),
    # Ереван — последним: в адресах банков бывает «ՀՀ, ք. Երևան, Արմավիրի մարզ…»
    (r"Երևան|Երեւան|Yerevan|Ереван", "Ереван"),
]


def detect_region(*texts: str) -> str:
    joined = " ".join(t for t in texts if t)
    for pattern, name in _REGIONS:
        if re.search(pattern, joined):
            return name
    return ""


def guess_category(text: str) -> str:
    """Категория по тексту, когда источник её не даёт."""
    t = text.lower()
    if re.search(r"ավտոմեքենա|автомобил|toyota|nissan|hyundai|mercedes|bmw|kia|lexus|opel|kamaz|gaz|газ", t):
        return "car"
    if re.search(r"ոսկերչ|ոսկյա|золот", t):
        return "gold"
    if re.search(r"բնակարան|квартир|բն\.", t):
        return "apartment"
    if re.search(r"բնակելի տուն|առանձնատուն|տուն|дом", t):
        return "house"
    if re.search(r"խանութ|սրճարան|ռեստորան|հյուրանոց|գրասենյակ|արտադր|պահեստ|հասարակական|կոմերցիոն|(?<!հողա)տարածք|սպանդանոց|սպասարկման|магазин|офис", t):
        return "commercial"
    if re.search(r"հողամաս|հողատարածք|հող|земл|участ", t):
        return "land"
    return "other"

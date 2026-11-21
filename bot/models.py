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


# Конец предложения: армянская точка «։», двоеточие (на сайтах им часто заменяют «։»),
# «!», «?», или обычная точка после строчной буквы перед заглавной («…Բավարար. Տեխնիկական»).
# Сокращения вроде «ք․ Երևան» (армянская точка-разделитель) и «75 Ձ.ՈՒ.» сюда не попадают.
_SENTENCE_END = re.compile(r"[։:!?…](?=\s)|(?<=[a-zа-яёա-ֆ])\.(?=\s+[A-ZА-ЯЁԱ-Ֆ«(])")


def cut_text(text: str, limit: int) -> str:
    """Сокращает описание до limit знаков по границе предложения, чтобы пост
    не обрывался на полуслове. Если первое предложение длиннее limit — по слову с «…»."""
    if not text or len(text) <= limit:
        return text or ""
    ends = [m.end() for m in _SENTENCE_END.finditer(text, 0, limit + 1)]
    if ends:
        return text[:ends[-1]].rstrip()
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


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


# Раздел сайта говорит «квартира», а в описании продаётся частный дом с участком
_HOUSE_IN_TEXT = re.compile(r"սեփական տուն|առանձնատուն|առանձնատան|բնակելի տուն|տնամերձ հողամաս")


def refine_category(category: str, description: str) -> str:
    """Тип по описанию важнее типа из раздела сайта (АМИО кладёт дома в «Բնակարան»)."""
    low = (description or "").lower()
    if category == "apartment" and _HOUSE_IN_TEXT.search(low) and "բնակարան" not in low:
        return "house"
    return category


# Красные флажки: что в описании лота стоит знать до покупки.
# (шаблон, текст предупреждения, для каких категорий; None = для всех)
_FLAGS = [
    (r"ինքնակամ", "самовольная постройка", None),
    (r"կիսակառույց|անավարտ|незаверш|недостро", "недострой", None),
    (r"քանդված", "частично разрушено или разобрано", None),
    (r"վերանորոգման կարիք|требует ремонт", "нужен ремонт", ("apartment", "house", "commercial", "other")),
    (r"երկու սեփականության", "два свидетельства о собственности", None),
    (r"վթար", "после ДТП", ("car",)),
    (r"անսարք", "есть неисправности", ("car",)),
    (r"կապիտալ վերանորոգ", "нужен капитальный ремонт", ("car",)),
    (r"ոչ լրակազմ|բացակայում են", "некомплектная", ("car",)),
    (r"ապամոնտաժ", "частично разобрана", ("car",)),
    (r"կոռոզի", "коррозия кузова", ("car",)),
]

# Доля земли под многоквартирным домом и доля в общем имуществе дома (подъезд, крыша) —
# это есть почти у любой квартиры, флажок «продаётся доля» из-за них не нужен
_SHARED_LAND = re.compile(
    r"\(?\s*հողամասը\s+ընդհանուր\s+բաժնային\s+սեփականություն[^)]*\)?"
    r"|ընդհանուր\s+բաժնային\s+սեփականութ[^։:]{0,160}?բաժնեմաս\w*\s*(?:[՝:]|կազմում\s+է)?\s*[\d\s/]*"
)
# Продаётся доля: «բաժնեմաս» или «1/2 բաժին», «½ բաժին»
_SHARE = re.compile(r"բաժնեմաս|(?:\d+\s*/\s*\d+|[½⅓¼¾])\s*(?:-?\s*րդ\s*)?բաժ")
SHARE_FLAG = ("продаётся доля, а не объект целиком: пользоваться и распоряжаться "
              "придётся по договорённости с совладельцами")
# Флажков «есть дети среди собственников» и «живут люди» нет намеренно: продавцы почти
# никогда об этом не пишут, и редкий флажок создал бы ложное ощущение, что без него всё чисто.


def detect_flags(text: str, category: str) -> list[str]:
    if not text:
        return []
    t = _SHARED_LAND.sub(" ", text.lower())
    flags: list[str] = []
    for pattern, label, cats in _FLAGS:
        if (cats is None or category in cats) and re.search(pattern, t) and label not in flags:
            flags.append(label)
    if category != "car" and _SHARE.search(t):
        flags.append(SHARE_FLAG)
    if "нужен капитальный ремонт" in flags and "нужен ремонт" in flags:
        flags.remove("нужен ремонт")
    return flags

import json
from pathlib import Path

from bot.models import detect_region, guess_category, parse_price
from bot.sources import amiobank, araratbank, ardshinbank, borsa, inecobank
from bot.state import Change, State
from bot.telegram import format_post

FX = Path(__file__).parent / "fixtures"


def read(name):
    return (FX / name).read_text(encoding="utf-8")


def test_parse_price():
    assert parse_price("21,000,000 ՀՀ դրամ") == 21_000_000
    assert parse_price("65․000․000 ՀՀ դրամ") == 65_000_000
    assert parse_price("50 000 000 ֏") == 50_000_000
    assert parse_price("11.000.000") == 11_000_000
    assert parse_price("цена по запросу") is None
    assert parse_price("0") is None


def test_region_and_category():
    assert detect_region("Լոռու մարզ, Վանաձոր") == "Лори"
    assert detect_region("ք. Գյումրի") == "Ширак"
    assert guess_category("Բնակարան, մակերեսը՝76 ք․մ.") == "apartment"
    assert guess_category("Սրճարան, մակերեսը՝ 465,3 ք․մ.") == "commercial"
    assert guess_category("Ավտոմեքենա՝ Nissan Rogue 2.5") == "car"


def test_araratbank():
    lots = araratbank.parse(read("araratbank_apartment.html"), "apartment")
    assert len(lots) == 2
    a = lots[0]
    assert a.price == 21_000_000 and a.category == "apartment"
    assert a.region == "Ширак"
    assert a.source_id == "17912769416874"
    assert a.photo.startswith("https://www.araratbank.am/images/alienableproperty/")
    assert lots[1].price == 65_000_000


def test_inecobank():
    lots = inecobank.parse(read("inecobank_factory.html"), "factory1")
    assert [l.price for l in lots] == [92_000_000, 200_000_000]
    assert lots[0].category == "commercial"
    assert lots[0].region == "Лори"
    assert "Շինարարների" in lots[0].address
    assert lots[0].source_id == "42247009-f"
    assert "/300w/" not in lots[0].photo


def test_amiobank():
    lots, total = amiobank.parse(read("amiobank_page1.html"))
    assert total == 40 and len(lots) == 2
    assert lots[0].category == "house" and lots[0].price == 22_440_000
    assert lots[0].photo.startswith("https://static.amiobank.am/")
    assert lots[1].category == "commercial" and lots[1].region == "Сюник"


def test_ardshinbank_region():
    lots = ardshinbank.parse_region(read("ardshinbank_lori.html"), "lori")
    cats = [l.category for l in lots]
    assert cats == ["apartment", "house", "house", "land"]   # русская таблица пропущена
    assert lots[0].price == 17_000_000
    assert "Ծ*" not in lots[0].title
    assert lots[0].extra["pdf"].startswith("https://ardshinbank.am/api/files/documents/")
    assert all(l.region == "Лори" for l in lots)


def test_ardshinbank_cars():
    lots = ardshinbank.parse_vehicles(read("ardshinbank_main.html"))
    assert len(lots) == 1
    assert lots[0].category == "car" and lots[0].price == 11_000_000
    assert "Toyota" in lots[0].title


def test_borsa():
    rows = json.loads(read("borsa_rows.json"))
    realty = borsa.parse_items(rows["realty"], "realty")
    assert [l.category for l in realty] == ["commercial", "house", "apartment"]
    assert realty[0].source_name.startswith("Америабанк")
    assert realty[1].start_price == 161_500_000 and realty[1].price == 41_051_133
    assert realty[2].region == "Вайоц Дзор"
    cars = borsa.parse_items(rows["transport"], "transport")
    assert len(cars) == 1   # служебная строка биржи пропущена
    assert cars[0].category == "car" and "Nissan Rogue" in cars[0].title
    gold = borsa.parse_gold(rows["gold"])
    vtb = next(l for l in gold if "ВТБ" in l.source_name)
    assert vtb.price == 22_264_625          # вся партия одним лотом
    assert "2 шт." in vtb.title and "только целиком" in vtb.title
    assert "500–560" in vtb.description
    assert vtb.extra["gold_mode"] == "bundle"
    idb = next(l for l in gold if "ВТБ" not in l.source_name)
    assert idb.extra["gold_mode"] == "items" and "по отдельности" in idb.title
    assert idb.price == 90_000 and "кольцо, 3 г" in idb.description
    assert len(gold) == 2
    vtb_post = format_post(Change("new", vtb))
    assert "за всю партию" in vtb_post and "за грамм" not in vtb_post   # в тесте не вся партия
    vtb.extra["per_gram"] = 26_000
    assert "≈ 26 000 ֏ за грамм" in format_post(Change("new", vtb))
    assert "от <b>90 000 ֏</b> за украшение" in format_post(Change("new", idb))


def test_state_and_posts(tmp_path):
    lots = borsa.parse_items(json.loads(read("borsa_rows.json"))["realty"], "realty")
    st = State(tmp_path / "state.json")
    changes = st.diff(lots)
    assert all(c.kind == "new" for c in changes) and len(changes) == 3
    for c in changes:
        st.remember(c.lot, posted=True)
    st.save()
    st2 = State(tmp_path / "state.json")
    assert st2.diff(lots) == []
    cheaper = lots[2]
    cheaper.price = 9_000_000
    drop = st2.diff([cheaper])
    assert len(drop) == 1 and drop[0].kind == "price_drop" and drop[0].old_price == 10_200_000
    text = format_post(drop[0])
    assert "Цена снижена на 12%" in text and "<s>10 200 000 ֏</s>" in text
    assert "#квартира" in text and "#ВайоцДзор" in text
    assert len(format_post(changes[1])) < 1024   # влезает в подпись к фото


def test_region_prefers_marz_over_yerevan():
    assert detect_region("ՀՀ, ք. Երևան, Արմավիրի մարզ, ք. Արմավիր") == "Армавир"
    assert detect_region("ք. Երևան, Կենտրոն") == "Ереван"


def test_village_voskevaz_is_not_gold():
    assert guess_category("Արտադրական տարածք Վաճառվում են երկու արտադրական տարածքներ գյուղ Ոսկեվազում") == "commercial"
    assert guess_category("ոսկյա իրեր") == "gold"

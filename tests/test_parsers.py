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
    assert len(gold) == 2 and all(l.category == "gold" for l in gold)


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


def test_cba_rate():
    from bot.cba import parse_gold_rate
    assert parse_gold_rate(read("cba_xau.xml")) == (46787.0, "05.11.2026")
    assert parse_gold_rate("<Rate>abc</Rate>") == (None, "")


def test_gold_real_auctions():
    rows = json.loads(read("borsa_gold_real.json"))
    gold = {l.source_id: l for l in borsa.parse_gold(rows, 46787.0, "05.11.2026")}
    assert set(gold) == {"gold-ՎՏԲ-26.1781-26.1822", "gold-ԱՄԻՕ-71.26-80.26", "gold-ԱԳԿ-217-219"}
    vtb = gold["gold-ՎՏԲ-26.1781-26.1822"]
    assert vtb.extra["gold_mode"] == "bundle" and "только целиком" in vtb.title
    assert vtb.price == 30_086_498 and "Дата торгов: 06.11.2026" in vtb.description
    assert vtb.extra["stones"] == 2                      # два лота с бриллиантами
    # золото без камней: 5.8*.583 + 8.2*.583 + (61.9+4.0+2.8)*.583 (меньшая проба) = 48.215 г
    # цена этих лотов 2 283 454 ֏ -> 2283454 / (48.215*46787) = 101%
    assert "101%" in vtb.extra["gold_check"] and "по цене металла" in vtb.extra["gold_check"]
    amio = gold["gold-ԱՄԻՕ-71.26-80.26"]
    assert amio.source_name.startswith("АМИО Банк") and amio.extra["gold_mode"] == "bundle"
    assert "29.10.2026" in amio.description and "(лотов: 4)" in amio.title
    agk = gold["gold-ԱԳԿ-217-219"]                    # «'ԱԳԿ» и «ԱԳԿ» — один продавец
    assert agk.extra["gold_mode"] == "items" and "по отдельности" in agk.title
    assert agk.price == 84_000 and "мատанի" not in agk.description
    post = format_post(Change("new", vtb))
    assert "за всю партию" in post and "💎 Есть изделия с бриллиантами: 2" in post
    assert "Цена золота ЦБ на 05.11.2026: 46 787 ֏ за 1 г" in post
    # без цены ЦБ — пост без сравнения, но не ломается
    no_rate = borsa.parse_gold(rows)[0]
    assert no_rate.extra["gold_check"] == "" and "Цена золота ЦБ" not in format_post(Change("new", no_rate))


def test_red_flags():
    from bot.models import detect_flags
    d = json.loads(read("real_descriptions.json"))
    assert detect_flags(d["shared_land"], "apartment") == []          # общая земля дома — норма
    assert detect_flags(d["half_house"], "house") == ["продаётся доля, а не объект целиком"]
    assert detect_flags(d["selfbuilt"], "commercial") == ["самовольная постройка"]
    assert detect_flags(d["unfinished"], "commercial") == ["недострой"]
    bad = detect_flags(d["car_bad"], "car")
    assert {"после ДТП", "есть неисправности", "нужен капитальный ремонт", "некомплектная", "коррозия кузова"} <= set(bad)
    assert detect_flags(d["car_ok"], "car") == []
    lot = borsa.parse_items([{"0": "ԱԲ- Բ 26/09) ", "2": d["selfbuilt"], "5": "100", "6": "100"}], "realty")[0]
    assert "⚠️ Самовольная постройка" in format_post(Change("new", lot))


def _grav_page(item: dict) -> str:
    """Страница grav.am в упрощённом виде: тот же порядок текста, что на сайте."""
    import html as h
    body = "".join(f"<div><p><span>{h.escape(l)}</span></p></div>" for l in item["lines"])
    og = f'<meta property="og:image" content="{item["og"]}"/>' if item["og"] else ""
    return (f"<html><head><title>{h.escape(item['title'])}</title>{og}</head><body>"
            '<a href="https://www.grav.am/">Գլխավոր</a><a href="https://www.grav.am/contact">Կապ</a>'
            f"<script>var x='Կապ մեզ հետ';</script>{body}<p>Grav.am © 2023</p></body></html>")


def _grav_lots(usd=None):
    from bot.sources import grav
    pages = json.loads(read("grav_pages.json"))
    lots = []
    for path, items in pages.items():
        list_html = "".join(f'<a href="https://www.grav.am{u}">Գնիր հիմա</a>' * 2 for u in items)
        list_html += '<a href="https://www.grav.am/apartments">x</a><a href="https://www.grav.am/contact">y</a>'
        links = grav.item_links(list_html)
        assert [l.replace("https://www.grav.am", "") for l in links] == list(items)
        for url in links:
            lot = grav.parse_item(_grav_page(items[url.replace("https://www.grav.am", "")]), url, grav.LISTS[path], usd)
            lots.append(lot)
    return grav.dedupe(lots)


def test_grav_items():
    lots = {l.source_id: l for l in _grav_lots(usd=385.0)}
    assert "cars/bmw-x6" not in lots                      # ссылка на BMW открывает грузовики IVECO
    assert len(lots) == 6
    avan = lots["flat-sale/flat-sale-avan"]
    assert avan.category == "apartment" and avan.region == "Ереван" and avan.price is None
    assert avan.address == "ք. Երևան, Ավան համայնքում" and "091703333" in avan.description
    aza = lots["flat-sale/flat-sale-azatutyun"]
    assert aza.address == "Ազատության պողոտա, 1/21 շենք, թիվ 6 բնակարան"
    assert lots["flat-sale/private-house-sale-shengavit"].category == "house"
    iveco = lots["cars/iveco-cars"]
    assert iveco.category == "car" and iveco.description.count("Մաքսազերծված") == 1
    assert iveco.extra["price_text"] == "от 38 000 $ (≈ 14,6 млн ֏)" and iveco.price is None
    assert iveco.photo.startswith("https://static.wixstatic.com/")
    gas = lots["businesss-sale/business-taracq-ararat"]
    assert gas.category == "commercial" and gas.region == "Арарат"
    post = format_post(Change("new", iveco))
    assert post.startswith("<b>🔜 Скоро в продаже · витрина Америабанка</b>")
    assert "💰 <b>от 38 000 $ (≈ 14,6 млн ֏)</b>" in post
    assert "цена по запросу" in format_post(Change("new", avan))


def test_grav_price_formats():
    from bot.sources.grav import parse_price
    assert parse_price("ԳԻՆԸ` 33,000,000 ՀՀ դրամ։", None) == (33_000_000, "")
    assert parse_price("Գին` 250,000 ԱՄՆ դոլար", None) == (None, "250 000 $")
    assert parse_price("Վաճառվում է բնակարան", 385.0) == (None, "")


def test_grav_linked_with_exchange_auction():
    from bot.sources import grav
    lots = _grav_lots()
    akhuryan = next(l for l in lots if "akhuryan" in l.source_id)
    # реальный лот Америабанка на бирже — тот же дом в Ахуряне
    borsa_lot = borsa.parse_items([{
        "0": "ԱԲ- Բ 24/12)",
        "2": "Բնակելի տուն, մակերեսը՝ 488,19 ք․մ․, 36,4 ք․մ․ ավտոտնակ և 0,101 հա հողամաս: Հասցե՝ ՀՀ, Շիրակի մարզ, համայնք Ախուրյան",
        "5": "18700000", "6": "18700000"}], "realty")[0]
    grav.link_with_auctions(lots, lots + [borsa_lot])
    assert akhuryan.extra["auction_match"]["price"] == 18_700_000
    assert sum(1 for l in lots if "auction_match" in l.extra) == 1
    assert "уже на аукционе на бирже: стартовая цена 18 700 000 ֏" in format_post(Change("new", akhuryan))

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
    from bot.models import SHARE_FLAG
    from bot.models import detect_flags
    d = json.loads(read("real_descriptions.json"))
    assert detect_flags(d["shared_land"], "apartment") == []          # общая земля дома — норма
    assert detect_flags(d["half_house"], "house") == [SHARE_FLAG]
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


def test_fastbank_gold_day_digest():
    from datetime import datetime
    from bot.sources import fastbank_gold as fg
    up = fg.parse_upcoming(read("fast_upcoming.html"))
    assert [a["id"] for a in up] == [3894, 3900, 3893, 3898, 3907]
    assert up[0]["participants"] == 8 and up[0]["start"] == datetime(2026, 11, 7, 12, 30)
    # сегодня 06.11 -> анонс на 07.11; если сегодня 07.11 -> на 08.11
    assert fg.next_auction_day(up, datetime(2026, 11, 6, 8, 17)).date().isoformat() == "2026-11-07"
    assert fg.next_auction_day(up, datetime(2026, 11, 7, 8, 17)).date().isoformat() == "2026-11-08"
    assert fg.next_auction_day(up, datetime(2026, 11, 9, 8, 17)) is None
    cond, lots = fg.parse_lots(read("fast_lots_3894.html"))
    assert cond == "В основном целые" and [l["price"] for l in lots] == [40_950, 884_500, 4_892_150]
    assert lots[0]["category"] == "кольца" and lots[0]["num"] == "3894/1"
    d = fg.parse_detail(read("fast_detail_169357.html"))
    assert d == {"probe": 583, "per_gram": 27_300, "stones": False}
    day = datetime(2026, 11, 7)
    auctions = []
    for aid, first in [(3893, 169326), (3894, 169357), (3898, 169574)]:
        a = next(x for x in up if x["id"] == aid)
        a["condition"], a["lots"] = fg.parse_lots(read(f"fast_lots_{aid}.html"))
        a["details"] = [fg.parse_detail(read(f"fast_detail_{first}.html"))]
        auctions.append(a)
    lot = fg.build_day_post(day, auctions, 46787.0, "05.11.2026")
    assert lot.source_id == "gold-day-2026-11-07" and lot.price == 30_050
    assert lot.title == "Аукционы золота на 07.11: аукционов — 3, лотов — 6"
    assert "Время торгов: 12:00–14:30" in lot.description
    assert "В основном повреждённые — лотов: 3" in lot.description and "В основном целые — лотов: 3" in lot.description
    assert "Самый доступный лот: кресты — 30 050 ֏" in lot.description
    assert "до 16:00 06.11" in lot.description
    # 27 300 / (46 787 × 0,583) = 100%, 29 407 / 27 277 = 108%
    assert lot.extra["gold_check"].startswith("⚖️ Стартовые цены: 100–108% от стоимости золота по цене ЦБ — по цене металла")
    post = format_post(Change("new", lot))
    assert "💰 от <b>30 050 ֏</b> за лот" in post and "Fast Bank" in post


def test_digest_not_tracked_for_price_drops(tmp_path):
    from bot.models import Lot
    st = State(tmp_path / "s.json")
    lot = Lot(source="fastbank", source_name="x", source_id="gold-day-2026-11-07", category="gold",
              title="t", price=30_050, url="u", extra={"no_price_tracking": True})
    st.remember(lot, posted=True)
    lot.price = 20_000
    assert st.diff([lot]) == []


def test_market_comparison():
    from bot.market import area_m2, compare, district
    from bot.models import Lot
    assert district("ՀՀ, ք․ Երևան, Նորք-Մարաշ, Նոր") == "Норк-Мараш"
    assert district("ՀՀ, ք․ Երևան, Նոր Նորք, Դ․ Մալյան փողոց") == "Нор Норк"
    assert district("Երևան, Քանաքեռ-Զեյթուն Մյասնիկյան պողոտա 57/17") == "Канакер-Зейтун"
    assert area_m2("Բնակարան, մակերեսը՝76 ք․մ.։") == 76
    assert area_m2("Ընդհանուր մակերեսը կազմում է 95 ք,մ, ունի 4 սենյակ") == 95
    assert area_m2("մակերեսը կազմում է 77,8 քմ.:") == 77.8
    assert area_m2("Հողի մակերեսը 1010 ք.մ") is None          # не квартира
    # реальный лот Америабанка на бирже: Нор Норк, 155,83 м², 43 000 000 ֏
    lot = Lot(source="borsa", source_name="x", source_id="1", category="apartment",
              title="Բնակարան, մակերեսը՝ 155,83 ք․մ. և ընդհանուր բաժնային սեփականություն",
              price=43_000_000, url="u", region="Ереван",
              address="ՀՀ, ք․ Երևան, Նոր Նորք, Դ․ Մալյան փողոց, 4/1 շենք, 13")
    line = compare(lot)
    # 43 000 000 / 155,83 = 275 942 ֏/м² против 550 000 -> −50%
    assert line.startswith("📊 275 942 ֏ за м² — 🔥 дешевле рынка на 50% — такая скидка")
    assert "Средняя по району Нор Норк: 550 000 ֏" in line
    assert "📊" in format_post(Change("new", lot))
    lot.region = "Ширак"
    assert compare(lot) == ""                                      # регион — нет данных
    lot.region, lot.category = "Ереван", "house"
    assert compare(lot) == ""                                      # дома не сравниваем


def test_russian_headline():
    from bot.ru import headline, translit
    realty = borsa.parse_items(json.loads(read("borsa_rows.json"))["realty"], "realty")
    heads = [headline(l) for l in realty]
    assert "Кафе 465,3 м², участок 260 м² · Ванадзор (Лори)" in heads
    assert "Дом 243,3 м², участок 212 м² · Ереван, Кентрон" in heads
    assert "Квартира 76 м² · Вайк (Вайоц Дзор)" in heads
    ararat = araratbank.parse(read("araratbank_apartment.html"), "apartment")[0]
    assert headline(ararat) == "Квартира 95 м², 4-комн. · Гюмри (Ширак)"
    car = borsa.parse_items(json.loads(read("borsa_rows.json"))["transport"], "transport")[0]
    assert headline(car) == "Nissan Rogue 2.5 · 2015 г. · пробег 191 675 км"
    land = ardshinbank.parse_region(read("ardshinbank_lori.html"), "lori")[3]
    assert headline(land).startswith("Участок · с. Привол")          # село, а не община
    house = amiobank.parse(read("amiobank_page1.html"))[0][0]
    assert headline(house) == "Дом 252 м², участок 519 м² · Армавир"  # Ереван в адресе — ошибка банка
    gas = next(l for l in _grav_lots() if "ararat" in l.source_id)
    assert headline(gas) == "Заправка 578,1 м², участок 3 800 м² · Низами (Арарат)"  # не «Эчмиадзин» из названия трассы
    assert translit("Ոսկեվազ") == "Воскеваз"


def test_post_layout_russian_first():
    from bot.telegram import CAPTION_LIMIT, auction_ru, plain_len
    lot = araratbank.parse(read("araratbank_apartment.html"), "apartment")[0]
    post = format_post(Change("new", lot))
    head_pos = post.index("<b>Квартира 95 м², 4-комн. · Гюмри (Ширак)</b>")
    quote_pos = post.index("<blockquote expandable>🇦🇲 ")
    assert head_pos < post.index("💰") < quote_pos          # русское сверху, армянское в свёрнутой цитате
    assert "Ղանդիլյան" in post[quote_pos:]
    lot.description = "շատ երկար նկարագրություն " * 80        # длинный текст — обрезаем, чтобы фото не пропало
    assert plain_len(format_post(Change("new", lot))) <= CAPTION_LIMIT
    assert auction_ru("Աճուրդը՝ 22.10.2026թ.-ից") == "Аукцион с 22.10.2026"


def test_weekly_digest():
    from datetime import datetime
    from bot import digest
    from bot.models import Lot
    sunday = datetime(2026, 11, 8, 11, 30, tzinfo=digest.YEREVAN)
    assert digest.is_due({}, sunday)
    assert not digest.is_due({"digest_week": "2026-W45"}, sunday)        # уже выходила на этой неделе
    assert not digest.is_due({}, sunday.replace(hour=8))
    assert not digest.is_due({}, datetime(2026, 11, 7, 14, 0, tzinfo=digest.YEREVAN))
    nornork = Lot(source="borsa", source_name="x", source_id="1", category="apartment",
                  title="Բնակարան, մակերեսը՝ 155,83 ք․մ.", price=43_000_000, url="https://borsa.am",
                  region="Ереван", address="ՀՀ, ք․ Երևան, Նոր Նորք, Դ․ Մալյան փողոց")
    info = digest.record(Change("new", nornork), 120, when=sunday.replace(day=5))
    assert info["mkt"] == -50 and info["msg"] == 120 and info["ru"] == "Квартира 155,8 м² · Ереван, Нор Норк"
    car = borsa.parse_items(json.loads(read("borsa_rows.json"))["transport"], "transport")[0]
    drop = digest.record(Change("price_drop", car, old_price=3_000_000), 121, when=sunday.replace(day=6))
    assert drop["drop"] == 10 and "posted_at" not in drop
    lots = {
        "a": {**info, "price": 43_000_000, "active": True},
        "b": {**drop, "price": 2_700_000, "active": True},
        "old": {"ru": "Старый лот", "cat": "car", "price": 1, "active": True, "posted_at": "2026-10-01T10:00:00+04:00"},
    }
    text = digest.build(lots, sunday, "@bank_lots_am")
    assert text.startswith("🏆 <b>Лучшее за неделю</b> (01.11–08.11)")
    assert 'href="https://t.me/bank_lots_am/120"' in text and "на 50% ниже рынка" in text
    assert "−10%, теперь 2 700 000 ֏" in text
    assert "Старый лот" not in text                                     # старше недели
    assert digest.build({"a": lots["a"]}, sunday) is None              # мало данных — пропускаем


def _grav_main_lots(usd=385.0):
    from bot.sources import grav
    lots = []
    for path, items in json.loads(read("grav_main_pages.json")).items():
        assert path in grav.LISTS and path not in grav.COMING_SOON
        for u, item in items.items():
            lots.append(grav.parse_item(_grav_page(item), "https://www.grav.am" + u, grav.LISTS[path], usd, grav.BADGE_SALE))
    return {l.source_id: l for l in lots}


def test_grav_main_sections():
    from bot.market import compare
    from bot.ru import headline
    lots = _grav_main_lots()
    shen = lots["appartement/shengavit"]
    assert shen.price == 55_000_000 and shen.region == "Ереван"
    assert "выше рынка на 27%" in compare(shen)
    arg = lots["appartement/yerevan"]                       # «Գինը -» и «$215,000» на разных строках
    assert arg.price is None and arg.extra["price_text"] == "215 000 $ (≈ 82,8 млн ֏)"
    assert arg.region == "Ереван"                           # не «Арарат» из «вид на Арарат»
    assert "(цена в $ по курсу ЦБ) — выше рынка на 10%" in compare(arg)
    assert lots["appartement/anastas-mikoyan"].extra["price_amd_est"] == 63_525_000
    gyumri = lots["appartement/gyumri"]
    assert gyumri.extra["units"] == 4 and compare(gyumri) == ""
    assert headline(gyumri).startswith("Несколько помещений в одном здании (объектов: 4)")
    assert headline(lots["car/toyota-lc300"]) == "TOYOTA LC300 3.3 D · 2022 г. · пробег 38 699 км"
    assert headline(lots["lands/yerevan"]) == "Участок 611 м² · Ереван, Нор Норк"
    assert lots["lands/yerevan"].price == 74_000_000
    post = format_post(Change("new", lots["appartement/malatia"]))
    assert post.startswith("<b>🏦 Прямая продажа от Америабанка</b>")
    assert "💰 <b>250 000 $ (≈ 96,2 млн ֏)</b>" in post


def test_grav_twins_on_exchange_are_not_posted_twice():
    from bot.sources import grav
    lots = _grav_main_lots()
    toyota, house = lots["car/toyota-lc300"], lots["private-house/erebuni-sari-tagh"]
    exchange = borsa.parse_items([
        {"0": "ԱԲ- Ա 26/03)", "2": "Ավտոմեքենա՝ TOYOTA LC 300 3.3 D Թողարկման տարեթիվը՝ 2022թ. Նույն. համարը՝ JTAAABJ704009882X",
         "5": "33000000", "6": "33000000"},
        {"0": "ԱԲ- Բ 26/11)", "2": "Բնակելի տուն, մակերեսը՝ 471,2 ք․մ․ և 0,06126 հա հողամաս: Հասցե՝ ՀՀ, ք․ Երևան, Էրեբունի",
         "5": "120000000", "6": "120000000"},
        {"0": "ԱԲ- Բ 26/12)", "2": "Բնակարան, մակերեսը՝ 64,5 ք․մ.։ Հասցե՝ ՀՀ, ք․ Երևան, Արաբկիր",
         "5": "40000000", "6": "40000000"},
    ], "realty")
    twins = grav.link_with_auctions([toyota, house, lots["appartement/gyumri"]], exchange)
    assert twins == {exchange[0].key, exchange[1].key}        # квартира в Арабкире — отдельный лот
    assert toyota.extra["auction_match"]["price"] == 33_000_000   # VIN на grav.am обрезан — всё равно нашли
    assert house.extra["auction_match"]["price"] == 120_000_000
    assert "auction_match" not in lots["appartement/gyumri"].extra


# ---------- bot_update_8 ----------

def _row(desc, unit, qty, start, current):
    return {"0": "ԱԲ- Բ 26/20) ", "1": "1", "2": desc, "3": unit, "4": qty, "5": start, "6": current, "date": "2026-11-06"}


def test_borsa_units():
    """Цена в таблице биржи — за единицу: «1ք.մ.» — за м², «ամիս» — аренда."""
    land = _row("Հողատարածքներ, մակերեսը՝ 12,43626  հա: \nՀասցե՝ ք․ Երևան, Շենգավիթ, Նորագավիթ թաղամաս, "
                "9-րդ կիսակայարանի հարակից հողատարածքներ: Լոտերը կարող են գնվել ինչպես մեկ համալիր, "
                "այնպես էլ՝ առանձին միավորներով:\n", "1ք.մ.", "1", "20000", "20000")
    rent = _row("Տարածք կայարանի շենքում, մակերեսը՝ 261 ք․մ․:\nՀասցե՝ ք․ Երևան", "ամիս", "1", "593444", "593444")
    odd = _row("Բնակարան, մակերեսը՝ 76 ք․մ.։\nՀասցե՝ ք․ Երևան", "տոննա", "1", "100", "100")
    flat = _row("Բնակարան, մակերեսը՝ 76 ք․մ.։\nՀասցե՝ ք․ Երևան", "հատ", "1", "30000000", "25000000")
    lots = borsa.parse_items([land, rent, odd, flat], "realty")
    assert len(lots) == 2                         # аренда и незнакомая единица пропущены
    plot, apt = lots
    assert plot.category == "land" and plot.price == 2_487_252_000   # 20 000 ֏ × 124 362,6 м²
    text = format_post(Change("new", plot))
    assert "💰 <b>20 000 ֏ за 1 м²</b>" in text
    assert "Весь участок 12,4 га — ≈2 487 млн ֏ · продаётся целиком или частями" in text
    assert "Ереван, Шенгавит" in text
    assert apt.price == 25_000_000 and apt.start_price == 30_000_000


def test_amiobank_house_in_apartment_section():
    """АМИО кладёт частные дома в раздел «Բնակարան» — тип берём из описания."""
    from bot.models import refine_category
    desc = ("Վաճառվում է սեփական տուն Մալաթիա-Սեբաստիա համայնքում, ընդհանուր մակերեսը 475 ք.մ.: "
            "Ունի նաև բնակելի տուն 47.5 ք.մ., օժանդակ շինություն 28 ք.մ., լողավազան 26.8 ք.մ.: "
            "Հողամասի մակերեսը 1583 ք.մ.:")
    assert refine_category("apartment", desc) == "house"
    assert refine_category("apartment", "Բնակարան, 3 սենյակ, 76 ք.մ.") == "apartment"
    lot = __import__("bot.models", fromlist=["Lot"]).Lot(
        source="amiobank", source_name="АМИО Банк", source_id="x", category=refine_category("apartment", desc),
        title="Բնակարան", price=157_500_000, url="https://amiobank.am/x",
        address="ՀՀ, ք. Երևան, Մալաթիա-Սեբաստիա, Շահումյան, 6-րդ փողոց, 6/1 տուն", region="Ереван", description=desc)
    text = format_post(Change("new", lot))
    assert "#дом" in text and "участок 1 583 м²" in text
    assert "рынка" not in text                    # дома с квартирами не сравниваем


def test_ajurd_list_filters():
    from bot.sources import ajurd
    cards = ajurd.parse_list(read("ajurd_list_22.html"))
    assert [c["id"] for c in cards] == ["27690", "27490", "20349", "18607", "27738"]
    assert cards[1] == {"id": "27490", "title": "Բնակարան, Իջևան", "start": 10_060_200,
                        "current": 10_160_200, "bids": 1, "round": 4}
    kept = [c["id"] for c in cards if ajurd.keep(c)]
    assert kept == ["27690", "27490", "18607"]    # 54-й круг и доля пашни отброшены


def test_ajurd_apartment_post():
    from bot.sources import ajurd
    card = next(c for c in ajurd.parse_list(read("ajurd_list_22.html")) if c["id"] == "18607")
    detail = ajurd.parse_detail(read("ajurd_lot_18607.html"))
    assert detail["end"] == "16.11.2026 14:40" and detail["photo"].endswith("main_17159478856647496da4b54.jpg")
    lot = ajurd.build_lot(card, detail, "apartment")
    assert lot.region == "Ереван" and lot.price == 37_503_000 and lot.url.endswith("lot-item?i=18607")
    text = format_post(Change("new", lot))
    assert "Квартира 75,5 м², 3-комн. · Ереван, Арабкир" in text
    assert "հարկ 1/5" in lot.description
    assert "дешевле рынка на 34%" in text         # 496 728 ֏ за м² против 748 400
    assert "Самовольная постройка" in text
    assert "Торги до 16.11.2026 14:40 · 2-й круг торгов" in text
    assert "harkadir.am" in text and "у банка" not in text
    assert len(text) and ajurd.keep(card)


def test_ajurd_house_car_gold():
    from bot.sources import ajurd
    house = ajurd.build_lot({"id": "27753", "title": "Բնակելի տուն, Թալին", "start": 9_030_000,
                             "current": 9_030_000, "bids": 0, "round": 1},
                            ajurd.parse_detail(read("ajurd_lot_27753.html")), "house")
    t = format_post(Change("new", house))
    assert "Дом 293,7 м², участок 1 255 м² · Талин (Арагацотн)" in t and "Недострой" in t
    assert "первые торги" in t and "#Арагацотн" in t

    car = ajurd.build_lot({"id": "27737", "title": "Ավտոմեքենա OPEL ASTRA 1.6", "start": 560_000,
                           "current": 560_000, "bids": 0, "round": 1},
                          ajurd.parse_detail(read("ajurd_lot_27737.html")), "car")
    t = format_post(Change("new", car))
    assert "OPEL ASTRA 1.6 · 1996 г." in t
    assert "Оценка эксперта: 700 000 ֏ — старт ниже на 20%" in t
    assert car.extra.get("no_price_tracking")     # дешёвые машины: снижения не публикуем

    gold = ajurd.build_lot({"id": "27723", "title": "Ոսկյա շղթա", "start": 89_100,
                            "current": 89_600, "bids": 1, "round": 1},
                           ajurd.parse_detail(read("ajurd_lot_27723.html")), "gold", 50_000.0, "09.11.2026")
    t = format_post(Change("new", gold))
    assert "💰 <b>89 100 ֏</b>" in t and "проба 583, 3,4 г" in t
    assert "от стоимости золота по цене ЦБ" in t and "ставок: 1, сейчас 89 600 ֏" in t


def test_ajurd_cache(tmp_path, monkeypatch=None):
    """Страницы лотов скачиваются один раз; новый круг торгов — перечитываем."""
    from bot.sources import ajurd
    calls = []

    class Resp:
        def __init__(self, text):
            self.text = text

    def fake_get(url, **kw):
        calls.append(url)
        if "section?itm=22" in url and url.endswith("page=1"):
            return Resp(read("ajurd_list_22.html"))
        if "lot-item" in url:
            return Resp(read("ajurd_lot_18607.html"))
        return Resp("")

    old_get, old_sections = ajurd.http.get, ajurd.SECTIONS
    ajurd.http.get, ajurd.SECTIONS = fake_get, [(22, 2, "apartment")]
    try:
        cache = tmp_path / "ajurd_cache.json"
        lots = ajurd.fetch(cache, tmp_path / "res.json")
        assert [l.source_id for l in lots] == ["27690", "27490", "18607"]
        details = [u for u in calls if "lot-item" in u]
        assert len(details) == 3
        calls.clear()
        ajurd.fetch(cache, tmp_path / "res.json")
        assert not [u for u in calls if "lot-item" in u]   # второй раз — из кэша
    finally:
        ajurd.http.get, ajurd.SECTIONS = old_get, old_sections


def test_ajurd_ends_soon():
    from datetime import datetime, timezone
    from bot.sources import ajurd
    now = datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc)          # 13:00 в Ереване
    assert ajurd.ends_soon("09.11.2026 15:05", now)
    assert not ajurd.ends_soon("16.11.2026 15:05", now)
    assert not ajurd.ends_soon("", now)


def test_short_money_in_millions():
    from bot.sources.borsa import _short_money
    assert _short_money(2_487_252_000) == "≈2 487 млн ֏"
    assert _short_money(157_500_000) == "≈158 млн ֏"
    assert _short_money(45_300_000) == "≈45,3 млн ֏"
    assert _short_money(12_000_000) == "≈12 млн ֏"


def test_share_flag():
    from bot.models import SHARE_FLAG, detect_flags
    common = ("Բնակարան, 3 սենյակ։ Բազմաբնակարան շենքի ընդհանուր բաժնային սեփականության գույքի նկատմամբ "
              "սեփականատիրոջ բաժնեմասը կազմում է 4640/24085։ Գույքը ծանրաբեռնված է բանկի օգտին։")
    assert detect_flags(common, "apartment") == []          # доля в общем имуществе дома — не флажок
    assert detect_flags("Բնակելի տան 1/2 բաժին, 120 ք.մ.", "house") == [SHARE_FLAG]
    assert detect_flags("Բնակարանի ½ բաժնեմաս", "apartment") == [SHARE_FLAG]
    assert detect_flags("շինությունը հաշվառված է որպես ինքնակամ շինություն", "house") == ["самовольная постройка"]


# ---------- итоги торгов ajurd.am (страницы — как на сайте 10.11.2026) ----------

def _lot_page(items: str) -> str:
    return f'<div class="lotInfo"> <h1>x</h1> <ul class="lotInfoUl"> {items} </ul> <table></table>'


def _li_html(label, value, link=False):
    span = f'<span>{value}</span>'
    if link:
        span = f'<a data-id="1" id="view_bid"> {span}</a>'
    return f'<li><i class="fas"></i> <strong>{label}</strong> {span}</li>'


PAGE_RELISTED = _lot_page(_li_html("Առաջարկներ", "17 առաջարկ", True) + _li_html("Մեկնարկային գին", "10,060,200 դրամ")
                          + _li_html("Ընթացիկ առաջարկ", "11,760,200 դրամ") + _li_html("Սկիզբը:", "17-11-2026 15:19")
                          + _li_html("Աճուրդ:", "4"))
PAGE_WITHDRAWN = _lot_page(_li_html("Առաջարկներ", "0 առաջարկ") + _li_html("Մեկնարկային գին", "6,895,003 դրամ")
                           + _li_html("Ընթացիկ առաջարկ", "6,895,003 դրամ") + _li_html("Աճուրդ:", "1")
                           + _li_html("Լոտացուցակից հանման պատճառը:", "Կատարողական վարույթը կարճվել է"))
PAGE_SOLD_GOLD = _lot_page(_li_html("Առաջարկներ", "6 առաջարկ", True) + _li_html("Գնահատման գին", "99,000 դրամ")
                           + _li_html("Մեկնարկային գին", "89,100 դրամ") + _li_html("Ընթացիկ առաջարկ", "101,600 դրամ")
                           + _li_html("Սկիզբը/Ավարտը:", "02-11-2026 12:37 / 12-11-2026 12:37") + _li_html("Աճուրդ:", "1"))
PAGE_NO_BIDS = _lot_page(_li_html("Առաջարկներ", "0 առաջարկ") + _li_html("Մեկնարկային գին", "2,832,000 դրամ")
                         + _li_html("Ընթացիկ առաջարկ", "2,832,000 դրամ") + _li_html("Սկիզբը:", "12-11-2026 14:58")
                         + _li_html("Աճուրդ:", "1"))


def test_ajurd_outcomes():
    from datetime import datetime, timezone
    from bot.sources.ajurd_results import parse_outcome
    after = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)
    before = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
    # после торгов: одна дата через 8 дней, круг и старт те же — это продажа, а не новый круг
    sold_after = parse_outcome(PAGE_RELISTED, after, {"round": 4, "start": 10_060_200})
    assert sold_after["outcome"] == "sold" and sold_after["final"] == 11_760_200
    assert parse_outcome(PAGE_RELISTED, after, {"round": 3, "start": 11_178_000})["outcome"] == "relisted"
    w = parse_outcome(PAGE_WITHDRAWN, after)
    assert w["outcome"] == "withdrawn" and "կարճվել" in w["reason"]
    s = parse_outcome(PAGE_SOLD_GOLD, after)
    assert s["outcome"] == "sold" and s["final"] == 101_600 and s["bids"] == 6
    assert parse_outcome(PAGE_SOLD_GOLD, before)["outcome"] == "active"
    assert parse_outcome(PAGE_NO_BIDS, after)["outcome"] == "no_bids"


def test_ajurd_results_update():
    from datetime import datetime, timezone
    from bot.sources import ajurd_results as R
    now = datetime(2026, 11, 13, 9, 0, tzinfo=timezone.utc)
    data = {"tracking": {}, "done": []}
    gold = {"category": "gold", "title": "Ոսկյա շղթա", "start": 89_100, "current": 89_600, "bids": 1,
            "round": 1, "appraisal": 99_000, "end": "12.11.2026 12:37", "weight": 3.4, "probe": 583.0}
    flat = {"category": "apartment", "title": "Բնակարան, Իջևան", "start": 10_060_200, "current": 10_160_200,
            "bids": 1, "round": 4, "area": 60.0}
    R.update(data, {"27723": gold, "27490": flat}, lambda i: "", 47_648.0, now)
    assert set(data["tracking"]) == {"27723", "27490"} and not data["done"]
    pages = {"27723": PAGE_SOLD_GOLD, "27490": PAGE_RELISTED}
    assert R.update(data, {}, pages.__getitem__, 47_648.0, now) == 2
    assert next(d for d in data["done"] if d["id"] == "27490")["outcome"] == "sold"
    assert not data["tracking"]
    sold = next(d for d in data["done"] if d["id"] == "27723")
    assert sold["outcome"] == "sold" and sold["final_pct_start"] == 114.0
    assert sold["start_pct_metal"] == 94.3 and sold["final_pct_metal"] == 107.6   # 3,4 г × 0,583 × 47 648 ֏
    text = R.summary(data)
    assert "gold: sold 1" in text and "медиана 107.6%" in text
    # старая запись, ошибочно сохранённая как relisted, исправляется при загрузке
    legacy = {"tracking": {}, "done": [dict(flat, id="1", outcome="relisted", bids=17, final=11_760_200,
                                            raw={"dates": "17-11-2026 15:19", "round": "4", "start": "10,060,200 դրամ"})]}
    legacy["done"][0]["round"] = 4
    assert R.fix_legacy(legacy) == 1 and legacy["done"][0]["outcome"] == "sold"


def test_ajurd_results_site_down():
    from bot.sources import ajurd_results as R
    data = {"tracking": {"1": {"category": "car", "title": "x", "start": 1, "current": 1, "bids": 0, "round": 1}},
            "done": []}

    def boom(i):
        raise OSError("timeout")
    assert R.update(data, {}, boom) == 0 and "1" in data["tracking"]


def test_fastbank_log(tmp_path):
    from datetime import datetime
    from bot.sources import fastbank_gold as fg, fastbank_log as fl
    cond, lots = fg.parse_lots(read("fast_lots_3898.html"))
    assert [l["reappraised"] for l in lots][:2] == [1, 1] and lots[0]["bids"] == 0
    _, fresh = fg.parse_lots(read("fast_lots_3894.html"))
    assert fresh[0]["reappraised"] == 0
    assert fg.parse_composition(read("fast_detail_169574.html")) == "583:2.7"
    pages = {"169574": read("fast_detail_169574.html"), "169357": read("fast_detail_169357.html")}
    auctions = [{"id": 3898, "condition": cond, "lots": lots[:1]}, {"id": 3894, "condition": "", "lots": fresh[:1]}]
    log = tmp_path / "fb.json"
    assert fl.record(datetime(2026, 11, 7), auctions, 46787.0, pages.__getitem__, log) == 2
    data = fl.load(log)
    assert data["lots"]["169574"]["pct_cba"] == 107.8 and data["lots"]["169357"]["pct_cba"] == 100.1
    text = fl.summary(data)
    assert "впервые: 1 лотов, цена за грамм — медиана 100% от ЦБ" in text
    assert "переоценён 1 раз: 1 лотов, цена за грамм — медиана 108% от ЦБ" in text
    # второй запуск: страницы уже открыты — не открываем снова
    assert fl.record(datetime(2026, 11, 7), auctions, 46787.0, pages.__getitem__, log) == 0
    # фото выдаёт аукцион/лот первого выставления
    assert lots[0]["first"] == "3818/2" and lots[0]["photo"].endswith("84a614_3818-2-1.JPG")
    data = {"lots": {
        "172019": {"auction": 3953, "num": "3953/6", "first": "3953/6", "price": 99700, "day": "2026-11-17"},
        "174091": {"auction": 4001, "num": "4001/1", "first": "3953/6", "price": 99700, "day": "2026-11-25"},
        "174092": {"auction": 4001, "num": "4001/2", "first": "3683/5", "price": 13100, "day": "2026-11-25"},
    }}
    text = fl.summary(data)
    assert "По фото: изделий 2, лотов-повторов 2 из 3" in text
    assert "Изделий, встреченных 2+ раза: 1, из них цена менялась у 0" in text


def _all_fixture_lots():
    """Все лоты, которые получаются из сохранённых страниц всех источников."""
    from datetime import datetime
    from bot.sources import ajurd, fastbank_gold as fg
    rows = json.loads(read("borsa_rows.json"))
    lots = borsa.parse_items(rows["realty"], "realty") + borsa.parse_items(rows["transport"], "transport")
    lots += borsa.parse_gold(json.loads(read("borsa_gold_real.json")), 46787.0, "05.11.2026")
    lots += borsa.parse_items([
        _row("Հողատարածքներ, մակերեսը՝ 12,43626  հա: \nՀասցե՝ ք․ Երևան, Շենգավիթ: Լոտերը կարող են գնվել "
             "ինչպես մեկ համալիր, այնպես էլ՝ առանձին միավորներով:\n", "1ք.մ.", "1", "20000", "20000"),
        _row("Տարածք, մակերեսը՝ 261 ք․մ․:\nՀասցե՝ ք․ Երևան", "հատ", "3", "593444", "593444"),
        _row("Բնակարան:\nՀասցե՝ ք․ Երևան", "1ք.մ.", "1", "500000", "500000"),
    ], "realty")
    lots += araratbank.parse(read("araratbank_apartment.html"), "apartment")
    lots += inecobank.parse(read("inecobank_factory.html"), "factory1")
    lots += amiobank.parse(read("amiobank_page1.html"))[0]
    lots += ardshinbank.parse_region(read("ardshinbank_lori.html"), "lori")
    lots += ardshinbank.parse_vehicles(read("ardshinbank_main.html"))
    lots += _grav_lots(usd=385.0) + list(_grav_main_lots().values())
    up = fg.parse_upcoming(read("fast_upcoming.html"))
    auctions = []
    for aid, first in [(3893, 169326), (3894, 169357), (3898, 169574)]:
        a = next(x for x in up if x["id"] == aid)
        a["condition"], a["lots"] = fg.parse_lots(read(f"fast_lots_{aid}.html"))
        a["details"] = [fg.parse_detail(read(f"fast_detail_{first}.html"))]
        auctions.append(a)
    lots.append(fg.build_day_post(datetime(2026, 11, 7), auctions, 46787.0, "05.11.2026"))
    card = next(c for c in ajurd.parse_list(read("ajurd_list_22.html")) if c["id"] == "18607")
    lots.append(ajurd.build_lot(card, ajurd.parse_detail(read("ajurd_lot_18607.html")), "apartment"))
    for lid, title, cat, start, cur, bids, rnd in [
            ("27753", "Բնակելի տուն, Թալին", "house", 9_030_000, 9_030_000, 0, 1),
            ("27737", "Ավտոմեքենա OPEL ASTRA 1.6", "car", 560_000, 560_000, 0, 3),
            ("27723", "Ոսկյա շղթա", "gold", 89_100, 89_600, 1, 1)]:
        lots.append(ajurd.build_lot({"id": lid, "title": title, "start": start, "current": cur,
                                     "bids": bids, "round": rnd},
                                    ajurd.parse_detail(read(f"ajurd_lot_{lid}.html")), cat, 50_000.0, "09.11.2026"))
    return lots


def test_armenian_posts_have_no_russian():
    """В армянском канале не должно остаться русских слов. Если тест упал —
    источник пишет новую русскую фразу: добавьте её в bot/hy.py (PHRASES или TEMPLATES)."""
    from bot import hy
    lots = _all_fixture_lots()
    assert len(lots) > 35
    for lot in lots:
        for change in (Change("new", lot), Change("price_drop", lot, old_price=(lot.price or 1) * 2)):
            text = hy.format_post(change)
            bad = [line for line in text.split("\n") if hy.has_russian(line)]
            assert not bad, f"{lot.key}: {bad}"
            if lot.photo:
                assert hy.plain_len(text) <= hy.CAPTION_LIMIT


def test_armenian_post_layout():
    from bot import hy
    from bot.sources import ajurd
    card = next(c for c in ajurd.parse_list(read("ajurd_list_22.html")) if c["id"] == "18607")
    lot = ajurd.build_lot(card, ajurd.parse_detail(read("ajurd_lot_18607.html")), "apartment")
    text = hy.format_post(Change("new", lot))
    assert text.startswith("🏢 <b>Բնակարան</b> · Հարկադիր աճուրդ")
    assert "📊 1 մ²՝ 496 728 ֏ — 🔥 շուկայականից էժան է 34%-ով" in text
    assert "⚠️ Ինքնակամ կառույց" in text and "#բնակարան #Երևան" in text
    assert "Աճուրդը մինչև 16.11.2026 14:40 · 2-րդ փուլ" in text
    drop = hy.format_post(Change("price_drop", lot, old_price=50_000_000))
    assert drop.startswith("📉 <b>Գինն իջել է 25%-ով</b>") and "<s>50 000 000 ֏</s> → <b>37 503 000 ֏</b>" in drop


def test_second_channel_flow(tmp_path):
    """Новый лот уходит в оба канала; старые русские посты армянский канал догоняет по 6."""
    import os
    from bot import main
    rows = json.loads(read("borsa_rows.json"))
    realty = borsa.parse_items(rows["realty"], "realty")
    old = realty[1:] + araratbank.parse(read("araratbank_apartment.html"), "apartment")
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps({"lots": {l.key: {"price": l.price, "posted": True, "active": True,
                                                         "posted_at": f"2026-11-0{i + 1}T10:00:00+04:00"}
                                               for i, l in enumerate(old)}}), encoding="utf-8")
    sent = []

    class FakeChannel:
        def __init__(self, token, channel, pause=0):
            self.channel = channel

        def post(self, text, photo="", album=None):
            sent.append((self.channel, text))
            return len(sent)

    from bot import digest
    from datetime import datetime
    saved = (main.SOURCES.copy(), main.STATE_PATH, main.TelegramChannel, dict(os.environ), digest.now_yerevan)
    # обычная среда: в субботу/воскресенье в тот же запуск вышли бы ещё итоги недели и подборка
    digest.now_yerevan = lambda: datetime(2026, 11, 11, 14, 0, tzinfo=digest.YEREVAN)
    main.SOURCES.clear()
    main.SOURCES["borsa"] = lambda: realty + old[len(realty) - 1:]
    main.STATE_PATH, main.TelegramChannel = state_path, FakeChannel
    os.environ.update(TELEGRAM_BOT_TOKEN="x", TELEGRAM_CHANNEL="@lots_ru", TELEGRAM_CHANNEL_HY="@lots_hy",
                      DRY_RUN="", SOURCES="borsa", BACKLOG_HY_PER_RUN="6")
    try:
        main.run()
    finally:
        main.SOURCES.clear(); main.SOURCES.update(saved[0])
        main.STATE_PATH, main.TelegramChannel = saved[1], saved[2]
        os.environ.clear(); os.environ.update(saved[3])
        digest.now_yerevan = saved[4]
    ru = [t for c, t in sent if c == "@lots_ru"]
    hy_posts = [t for c, t in sent if c == "@lots_hy"]
    assert len(ru) == 1 and "Кафе 465,3 м²" in ru[0]                    # новый лот — по-русски
    assert hy_posts[0].startswith("🏬 <b>Կոմերցիոն տարածք</b>")          # и сразу по-армянски
    assert len(hy_posts) == 1 + len(old)                                 # + догнали старые (их меньше 6)
    data = json.loads(state_path.read_text(encoding="utf-8"))["lots"]
    assert all(v.get("posted_hy") for v in data.values())
    assert data[realty[0].key]["msg_hy"] and data[realty[0].key]["hy"].startswith("Սրճարան")


def test_armenian_weekly_digest():
    from datetime import datetime
    from bot import digest
    sunday = datetime(2026, 11, 8, 11, 30, tzinfo=digest.YEREVAN)
    lots = {
        "a": {"ru": "Квартира", "hy": "Բնակարան, Նոր Նորք", "msg_hy": 7, "hy_at": "2026-11-05T10:00:00+04:00",
              "cat": "apartment", "price": 43_000_000, "mkt": -50, "active": True},
        "b": {"ru": "Авто", "hy": "Nissan Rogue", "msg_hy": 8, "hy_at": "2026-11-06T10:00:00+04:00",
              "cat": "car", "price": 2_700_000, "drop": 10, "drop_at": "2026-11-06T10:00:00+04:00", "active": True},
    }
    text = digest.build(lots, sunday, "@lots_hy", "hy")
    assert text.startswith("🏆 <b>Շաբաթվա լավագույնը</b> (01.11–08.11)")
    assert 'href="https://t.me/lots_hy/7"' in text and "շուկայականից 50%-ով ցածր" in text
    assert "−10%, այժմ՝ 2 700 000 ֏" in text and "Ուղարկեք նրանց" in text
    assert digest.is_due({"digest_week": "2026-W45"}, sunday, "hy")       # у каналов своя отметка


def test_description_cut_at_sentence_end():
    from bot.models import cut_text
    text = ("1995թ., Բենզին, Մեխանիկական, Բավարար. Տեխնիկական անձնագրի համարը՝ YI418802, շարժիչի "
            "հզորությունը՝ 75 Ձ.ՈՒ. / 55 ԿՎՏ: Ավտոմեքենայի զննումն իրականացվել է տեսողական եղանակով, "
            "ագրեգատները ձեռք են բերել բնական մաշվածություն: Արտաքին զննության ժամանակ միշտ չէ, որ "
            "հնարավոր է հայտնաբերել թերությունները:")
    assert cut_text(text, 1000) == text
    assert cut_text(text, 230).endswith("ձեռք են բերել բնական մաշվածություն:")
    assert cut_text(text, 120).endswith("75 Ձ.ՈՒ. / 55 ԿՎՏ:")            # «Ձ.ՈՒ.» — не конец предложения
    assert cut_text(text, 60) == "1995թ., Բենզին, Մեխանիկական, Բավարար."
    assert cut_text("ք․ Երևան, Արաբկիր, Վրացական փողոց 17 շենք, բնակարան 3", 30).endswith("…")  # нет точки — по слову
    assert cut_text("Квартира на 3-м этаже. Нужен ремонт. Балкон застеклён.", 40) == "Квартира на 3-м этаже. Нужен ремонт."


def test_ajurd_sold_lot_returns():
    from bot.sources import ajurd_results as R
    data = {"tracking": {}, "done": [{"id": "27772", "category": "house", "outcome": "sold", "start": 1, "final": 9,
                                      "final_pct_start": 900.0, "raw": {"dates": "/"}}]}
    R.update(data, {"27772": {"category": "house", "title": "x", "start": 1, "current": 1, "bids": 0, "round": 2}},
             lambda i: "")
    assert data["done"][0]["returned"] and "победитель не оплатил): 1" in R.summary(data)


def test_sold_week_post():
    from datetime import datetime, timedelta, timezone
    from bot import sold_week
    from bot.hy import has_russian
    now = datetime(2026, 11, 28, 11, 30, tzinfo=timezone(timedelta(hours=4)))     # суббота
    done = [
        {"id": "26318", "category": "apartment", "outcome": "sold", "title": "ԲՆԱԿԱՐԱՆ, ԵՐԵՎԱՆ, ԱՐԱԲԿԻՐ",
         "community": "Արաբկիր", "area": 72.4, "start": 31_417_500, "final": 43_917_500, "bids": 122,
         "final_pct_start": 139.8, "checked": "2026-11-24"},
        {"id": "27751", "category": "apartment", "outcome": "sold", "title": "Բնակարան, Գորիս",
         "community": "Գորիս", "area": 48.3, "start": 11_600_000, "final": 11_700_000, "bids": 1,
         "final_pct_start": 100.9, "checked": "2026-11-23"},
        {"id": "1", "category": "apartment", "outcome": "no_bids", "title": "Բնակարան, Վայք", "checked": "2026-11-25"},
        {"id": "2", "category": "car", "outcome": "sold", "title": "x", "start": 1, "final": 2, "checked": "2026-11-25"},
        {"id": "3", "category": "apartment", "outcome": "sold", "title": "Բնակարան, Իջևան", "start": 1, "final": 2,
         "checked": "2026-11-10"},                                                        # старше недели
    ]
    lots = {"ajurd:26318": {"msg": 216, "msg_hy": 40}}
    ru = sold_week.build(done, lots, now, "@bank_lots_am")
    assert "Продано: 2 · без покупателя: 1" in ru
    assert "<b>Ереван, Арабкир</b> · 72,4 м² — старт 31,4 млн ֏ → <b>продана за 43,9 млн ֏</b> (+40%, 122 ставки)" in ru
    assert "607 000 ֏ за м² — на 19% ниже средней по району (748 000 ֏)" in ru
    assert "https://t.me/bank_lots_am/216" in ru and "lot-item?i=27751" in ru
    assert ru.endswith("#итоги_торгов #квартира")
    assert "<b>Горис</b> · 48,3 м²" in ru and "(+1%, 1 ставка)" in ru and "Իջևան" not in ru
    hy = sold_week.build(done, lots, now, "@bank_lots_hy", "hy")
    assert not has_russian(hy) and "Երևան, Արաբկիր" in hy and "https://t.me/bank_lots_hy/40" in hy
    assert sold_week.build([d for d in done if d["outcome"] != "sold"], lots, now) is None
    assert sold_week.is_due({}, now) and not sold_week.is_due({"results_week": now.strftime("%G-W%V")}, now)
    assert not sold_week.is_due({}, now - timedelta(days=1))
    assert sold_week.is_due({}, now + timedelta(hours=14))                     # воскресенье 01:30 — догоняем
    assert not sold_week.is_due({"results_week": "2026-W48"}, now + timedelta(hours=14))
    assert not sold_week.is_due({}, now + timedelta(days=2))                   # понедельник — уже нет


def test_sold_week_cars():
    from datetime import datetime, timedelta, timezone
    from bot import sold_week
    from bot.hy import has_russian
    now = datetime(2026, 11, 28, 11, 30, tzinfo=timezone(timedelta(hours=4)))
    done = [
        {"id": "27024", "category": "car", "outcome": "sold", "title": "Ավտոմեքենա MERCEDES-BENZ ML 320", "round": 11,
         "start": 641_569, "final": 860_000, "appraisal": 2_300_000, "bids": 21, "checked": "2026-11-23"},
        {"id": "26997", "category": "car", "outcome": "sold", "title": "Բեռնատար ավտոմեքենա MERCEDES-BENZ ACTROS 4850",
         "round": 10, "start": 7_188_587, "final": 7_800_000, "appraisal": None, "bids": 12, "checked": "2026-11-22"},
        {"id": "27469", "category": "car", "outcome": "sold", "title": "Ավտոմեքենա NISSAN SENTRA SV 1.8", "round": 2,
         "start": 1_680_000, "final": 2_030_000, "appraisal": 2_100_000, "bids": 7, "checked": "2026-11-23"},
        {"id": "1", "category": "car", "outcome": "no_bids", "title": "Ավտոմեքենա X", "checked": "2026-11-24"},
        {"id": "2", "category": "car", "outcome": "sold", "title": "Ավտոմեքենա OLD", "final": 5, "start": 5,
         "checked": "2026-11-01"},
    ]
    tracking = {
        "26877": {"category": "car", "title": "Ավտոմեքենա FORD FUSION 2.5", "round": 14, "start": 915_072,
                  "appraisal": 4_500_000, "end": "30.11.2026 15:00"},
        "26823": {"category": "car", "title": "Ավտոմեքենա OPEL VECTRA", "round": 9, "start": 200_000,
                  "appraisal": 1_200_000, "end": "30.11.2026 15:00"},                    # круг < 10
        "26933": {"category": "car", "title": "Ավտոմեքենա BMW 525 I", "round": 13, "start": 411_218,
                  "appraisal": 1_820_000, "end": "20.11.2026 15:00"},                    # уже закончились
    }
    ru = sold_week.build_cars(done, tracking, {"ajurd:27024": {"msg": 300}}, now, "@bank_lots_am")
    assert "Продано: 3 из 4 завершившихся торгов" in ru
    assert ("<a href=\"https://t.me/bank_lots_am/300\">MERCEDES-BENZ ML 320</a> — 11-й круг, "
            "<b>ушла за 860 000 ֏</b> = 37% оценки (2,3 млн ֏), 21 ставка") in ru
    assert ru.index("ML 320") < ru.index("SENTRA") < ru.index("ACTROS")              # дешевле от оценки — выше
    assert "грузовик MERCEDES-BENZ ACTROS 4850</a> — 10-й круг, <b>ушла за 7,8 млн ֏</b>, 12 ставок" in ru
    assert "FORD FUSION 2.5</a> — 915 072 ֏ (20% оценки 4,5 млн ֏), 14-й круг, до 30.11" in ru
    assert "OPEL VECTRA" not in ru and "BMW 525" not in ru and "OLD" not in ru
    assert ru.endswith("#итоги_торгов #авто")
    hy = sold_week.build_cars(done, tracking, {}, now, "@bank_lots_hy", "hy")
    assert not has_russian(hy) and "բեռնատար MERCEDES" in hy and "lot-item?i=27024" in hy
    assert sold_week.build_cars(done[3:], {}, {}, now) is None
    odd = {"id": "27699", "category": "car", "outcome": "sold", "title": "Ավտոմեքենա LIXIANG L7 PRO", "round": 3,
           "start": 13_608_000, "final": 156_766_222, "appraisal": 21_000_000, "bids": 20, "checked": "2026-12-08"}
    ru = sold_week.build_cars([odd], {}, {}, datetime(2026, 12, 12, 12, tzinfo=now.tzinfo))
    assert "156,8 млн ֏</b> = 747% оценки" in ru and "похоже на опечатку в ставке" in ru
    hy = sold_week.build_cars([odd], {}, {}, datetime(2026, 12, 12, 12, tzinfo=now.tzinfo), lang="hy")
    assert "վրիպակ" in hy and not has_russian(hy)
    assert not sold_week.suspicious(done[0])


def test_fastbank_album():
    from datetime import datetime
    from bot import hy as hymod
    from bot.sources import fastbank_gold as fg
    from bot.state import Change
    from bot.telegram import album_photos, format_post, plain_len, TelegramChannel
    detail = read("fast_detail_169326.html").replace(
        '<div class="product-details-content">',
        '<div class="product-details-slider-wrapper"><img src="https://fcachurd.am/assets/images/e8/small_1-1-1.JPG" '
        'data-mfp-src="http://fcachurd.am/assets/images/82/big_1-1-1.JPG"></div><div class="product-details-content">')

    def lot(i, cat, price, first, photo=True):
        return {"id": i, "num": f"4001/{i}", "category": cat, "price": price, "first": first,
                "photo": f"https://fcachurd.am/assets/images/x/{i}_{first.replace('/', '-')}-1.JPG" if photo else ""}
    auctions = [
        {"id": 4001, "condition": "В основном повреждённые", "start": datetime(2026, 11, 26, 11),
         "lots": [lot(1, "кольца", 50_000, "3990/1"), lot(2, "разное", 9_000, "3990/2"), lot(3, "серьги", 70_000, "3700/3")]},
        {"id": 4002, "condition": "В основном целые", "start": datetime(2026, 11, 26, 13),
         "lots": [lot(4, "кольца", 90_000, "3800/4"), lot(5, "кольца", 30_000, "3950/5"), lot(6, "цепочки", 120_000, "3950/6"),
                  lot(7, "кулоны", 13_000, "3950/7", photo=False), lot(8, "кольца", 30_000, "3950/5")]},   # 8 = тот же, что 5
    ]
    album = fg.pick_album(auctions, lambda _id: detail, size=5)
    cats = [a["category"] for a in album]
    # целые первыми, по одной категории по кругу, «разное» и лоты без фото — не берём, повтор изделия — тоже
    assert cats == ["кольца", "серьги", "цепочки", "кольца", "кольца"], cats
    assert album[0]["price"] == 30_000 and album[0]["photo"] == "https://fcachurd.am/assets/images/82/big_1-1-1.JPG"
    assert album[0]["probe"] == "583" and album[0]["weight"] == 1.1 and album[0]["pieces"] == 1
    assert fg.album_line(1, album[0]) == "1. Кольцо · 583 · 1,1 г — 30 000 ֏"
    assert fg.album_line(2, {**album[1], "pieces": 2, "stones": True}, "hy") == "2. Ականջօղեր (2 հատ) · 583 · 1,1 գ 💎 — 70 000 ֏"
    for a in auctions:
        a["details"] = []
    post = fg.build_day_post(datetime(2026, 11, 26), auctions, 41358.0, "25.11.2026", album)
    assert post.photo == album[0]["photo"] and len(album_photos(post)) == 5
    ru = format_post(Change("new", post))
    assert "📸 <b>В альбоме</b>" in ru and "1. Кольцо · 583 · 1,1 г — 30 000 ֏</a>" in ru and plain_len(ru) <= 1024
    hy = hymod.format_post(Change("new", post))
    assert "Ալբոմում" in hy and not hymod.has_russian(hy) and plain_len(hy) <= 1024

    calls = []

    class Fake(TelegramChannel):
        def _call(self, method, payload):
            calls.append((method, payload))
            if method == "sendMediaGroup" and "bad" in payload["media"]:
                raise RuntimeError("wrong file")
            return {"ok": True, "result": [{"message_id": 77}] if method == "sendMediaGroup" else {"message_id": 78}}
    ch = Fake("t", "@c", pause=0)
    assert ch.post("короткий", "p", ["a", "b"]) == 77
    media = json.loads(calls[-1][1]["media"])
    assert media[0]["caption"] == "короткий" and "caption" not in media[1]
    calls.clear()
    assert ch.post("x" * 1100, "p", ["a", "b"]) == 78                 # длинный текст — следом отдельным сообщением
    assert [c[0] for c in calls] == ["sendMediaGroup", "sendMessage"] and "caption" not in calls[0][1]["media"]
    calls.clear()
    assert ch.post("текст", "p", ["bad", "b"]) == 78
    assert calls[0][0] == "sendMediaGroup" and calls[1][0] == "sendPhoto"   # альбом не прошёл — обычный пост


def test_ajurd_gold_partly_not_gold():
    from bot.sources import ajurd
    from bot import hy as hymod
    from bot.state import Change
    from bot.telegram import format_post
    assert ajurd.gold_weight("5.8 /0․5 գր ոսկի/", "") == (5.8, 0.5, True)
    assert ajurd.gold_weight("5․8", "Շղթայի ընդհանուր քաշը՝ 5․8 գրամ, որից ոսկի՝ 0․5 գրամ") == (5.8, 0.5, True)
    assert ajurd.gold_weight("3․2", "Մեկ զույգ") == (3.2, 3.2, True)
    assert ajurd.gold_weight("4", "մատանի քարով") == (4.0, 4.0, False)      # с камнями — % не считаем
    detail = {"fields": {"Գտնվելու վայրը": "ք․ Երևան", "Կշիռ (գր)": "5.8 /0․5 գր ոսկի/", "Հարգ": "583"},
              "text": "Շղթայի ընդհանուր քաշը՝ 5․8 գրամ, որից ոսկի՝ 0․5 գրամ, ոչ թանկարժեք մետաղ՝ 5․3 գրամ։",
              "end": "14.12.2030 12:05", "appraisal": 15000, "photo": ""}
    card = {"id": "27871", "title": "Ոսկյա շղթա /ջարդոն/", "start": 13500, "round": 1, "bids": 0, "current": 0}
    lot = ajurd.build_lot(card, detail, "gold", 41800.0, "05.12.2026")
    ru = format_post(Change("new", lot))
    assert "лом, 5,8 г, из них золота только 0,5 г — остальное недрагоценный металл" in ru
    assert "111% от стоимости золота" in ru and "дешевле металла" not in ru
    hy = hymod.format_post(Change("new", lot))
    assert not hymod.has_russian(hy) and "որից ոսկի՝ ընդամենը 0,5 գ" in hy


def test_edit_published_post():
    from bot.telegram import TelegramChannel
    calls = []

    class Fake(TelegramChannel):
        def _call(self, method, payload):
            calls.append(method)
            if method == "editMessageCaption":
                raise RuntimeError("Telegram editMessageCaption: Bad Request: there is no caption in the message to edit")
            return {"ok": True}
    Fake("t", "@c", pause=0).edit(5, "текст")
    assert calls == ["editMessageCaption", "editMessageText"]

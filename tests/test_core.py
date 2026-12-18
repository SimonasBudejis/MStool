import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mstool import markets, steam
from mstool.deals import Deal, matches, review_reason
from mstool.skinbaron import parse
from mstool.skinport import parse_items, to_deal

FILTERS = {"include": ["AK-47"], "exclude": ["Souvenir"], "min_discount": 20,
           "max_discount": 90, "min_price": 5, "max_price": 500}


def deal(name="AK-47 | Redline", price=10.0, reference=20.0):
    return Deal("x", "k", name, price, reference, "u")


class CoreTests(unittest.TestCase):
    def test_filters(self):
        self.assertTrue(matches(deal(), FILTERS))
        self.assertFalse(matches(deal("AWP | Asiimov"), FILTERS))
        self.assertFalse(matches(deal("Souvenir AK-47"), FILTERS))
        self.assertFalse(matches(deal(price=19.0), FILTERS))
        self.assertFalse(matches(deal(reference=0), FILTERS))
        sticker = Deal("x", "k", "AK-47 fan", 10, 20, "u", "Sticker")
        self.assertFalse(matches(sticker, {**FILTERS, "exclude": ["Sticker"]}))

    def test_history_survives_a_restart(self):
        from mstool import config, scanner as s
        cfg = config.defaults()
        cfg["filters"].update(include=[], exclude=[])
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(s, "HISTORY", Path(tmp) / "history.json"), \
             mock.patch.object(s, "LOG", Path(tmp) / "events.jsonl"), \
             mock.patch.object(s, "BLACKLIST", Path(tmp) / "blacklist.json"):
            first = s.Scanner(echo=False)
            first._report(deal(), cfg, set())
            first.save_history()
            second = s.Scanner(echo=False)
            self.assertEqual([d["name"] for d in second.deals], ["AK-47 | Redline"])
            self.assertEqual(second.messages[-1]["kind"], "deal")
            second._report(deal(), cfg, set())          # same item, next run
            self.assertEqual(len(second.deals), 1)
            self.assertEqual(second.counts["matches"], 0)

    def test_stops_only_after_the_last_page_closes(self):
        from mstool import ui
        with mock.patch.object(ui.updater, "version", return_value={}):
            app = ui.App()
        self.assertFalse(any(app.tick() for _ in range(30)))   # nobody has connected yet
        app.seen("a")
        app.seen("b")
        app.bye("a")
        self.assertFalse(any(app.tick() for _ in range(30)))   # one page still open
        app.bye("b")
        app.tick()
        app.seen("c")                                          # a reload
        self.assertFalse(app.tick())
        app.bye("c")
        self.assertEqual([app.tick() for _ in range(ui.CLOSE_AFTER)][-1], True)

    def test_page_rotation_covers_the_depth(self):
        from mstool import scanner as s
        with mock.patch.object(s, "HISTORY", Path("does-not-exist.json")):
            scan = s.Scanner(echo=False)
        read = []
        for _ in range(4):
            pages = scan.next_pages("m", 3, 6)
            scan.cursors["m"] = pages[-1]
            read.append(pages)
        self.assertEqual(read, [[1, 2, 3], [1, 4, 5], [1, 6, 2], [1, 3, 4]])
        self.assertEqual(scan.next_pages("m", 3, 1), [1])

    def test_skinport_item_list(self):
        def item(name, price, quantity=1):
            return {"market_hash_name": name, "min_price": price, "suggested_price": 20,
                    "quantity": quantity, "item_page": "https://skinport.com/item/a", "version": None}

        deals = parse_items([item("AK-47 | Redline", 10), item("Sticker | X", 10),
                             item("Fever Case", 10), item("Sold out", None, 0)])
        self.assertEqual([d.category for d in deals], ["", "Sticker", "Container"])
        self.assertEqual(deals[0].discount, 50.0)

    def test_near_misses_need_review(self):
        f = {**FILTERS, "review_margin": 5}
        self.assertIn("short", review_reason(deal(price=17.0), f))        # 15% off, wants 20
        self.assertIn("maximum", review_reason(deal(price=5.0, reference=100), f))
        self.assertIn("outside", review_reason(deal(price=4.6), f))
        self.assertIsNone(review_reason(deal(), f))                       # a real match
        self.assertIsNone(review_reason(deal(price=19.0), f))             # too far off
        self.assertIsNone(review_reason(deal("AWP", price=17.0), f))      # not wanted
        self.assertIsNone(review_reason(deal(price=17.0), {**f, "review_margin": 0}))

    def test_parsers(self):
        sb = parse({"aggregatedMetaOffers": [{"id": 1, "lowestPrice": 21, "steamMarketPrice": 105.44,
                    "offerLink": "/offers/show?x=1", "extendedProductInformation": {"localizedName": "A"}}]})
        self.assertEqual((sb[0].discount, sb[0].url), (80.1, "https://skinbaron.de/en/offers/show?x=1"))
        sp = to_deal({"marketHashName": "A", "salePrice": 294, "suggestedPrice": 588, "url": "a",
                      "saleId": 7, "assetId": 3, "version": "default"})
        self.assertEqual((sp.price, sp.discount, sp.url), (2.94, 50.0, "https://skinport.com/item/a/7"))

    def test_single_offers_get_steam_names(self):
        def entry(name, type_name, offer):
            return {"id": 1, "steamMarketPrice": 100, "extendedProductInformation": {"localizedName": name},
                    "offerLink": f"/offers/show?typeName={type_name}", "singleOffer": {"itemPrice": 50, **offer}}

        deals = parse({"aggregatedMetaOffers": [
            entry("Stiletto Knife | Tiger Tooth", "Knife",
                  {"statTrakString": "StatTrak\u2122", "localizedExteriorName": "Factory New"}),
            entry("MAC-10 | Stalker", "SMG", {"souvenirString": "Souvenir", "localizedExteriorName": "Well-Worn"}),
            entry("NiKo (Foil) | Cologne 2016", "Sticker", {})]})
        self.assertEqual([d.price for d in deals], [50, 50, 50])
        self.assertEqual([d.steam_name for d in deals], [
            "\u2605 StatTrak\u2122 Stiletto Knife | Tiger Tooth (Factory New)",
            "Souvenir MAC-10 | Stalker (Well-Worn)",
            "Sticker | NiKo (Foil) | Cologne 2016"])

    def test_steam_price_list(self):
        prices = steam.parse({"A": {"last_24h": 10, "last_7d": 12, "last_30d": 11, "last_90d": 9},
                              "B": {"last_24h": None, "last_7d": 5, "last_30d": None},
                              "Nothing": {"last_24h": None, "last_7d": None}})
        self.assertEqual(sorted(prices), ["A", "B"])
        self.assertEqual(steam.price_for(prices, "A", "24h"), (10, "24-hour"))
        self.assertEqual(steam.price_for(prices, "B", "24h"), (5, "7-day"))     # falls back to a longer window
        self.assertEqual(steam.price_for(prices, "B", "30d"), (0.0, ""))        # never to a shorter one
        self.assertEqual(steam.price_for(prices, "Nothing", "7d"), (0.0, ""))
        self.assertRaises(ValueError, steam.parse, [])

    def test_steam_check_removes_and_blacklists(self):
        from mstool import config, scanner as s
        cfg = config.defaults()
        cfg["filters"].update(include=[], exclude=[])

        def found(key, name):
            return Deal("x", key, name, 10.0, 20.0, "u", steam_name=name)

        prices = {"Good": {"last_24h": 22.0}, "Bad": {"last_24h": 8.0, "last_7d": 30.0}, "Weekly": {"last_7d": 30.0}}
        loads = []

        def fetch():
            loads.append(1)
            return prices

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(s, "HISTORY", Path(tmp) / "history.json"), \
             mock.patch.object(s, "LOG", Path(tmp) / "events.jsonl"), \
             mock.patch.object(s, "BLACKLIST", Path(tmp) / "blacklist.json"):
            scan = s.Scanner(echo=False)
            seen = set()
            for key, name in [("g", "Good"), ("b", "Bad"), ("r", "Unlisted"), ("d", "Knife | Doppler"), ("w", "Weekly")]:
                scan._report(found(key, name), cfg, seen)
            cfg["steam"]["window"] = "24h"
            for _ in range(3):
                scan.check_steam(cfg, fetch, lambda: 1.1)   # 1.1 dollars to the euro
            self.assertEqual(len(loads), 1)                 # the list is read once, not per deal
            self.assertEqual({d["key"]: d["steam"] for d in scan.deals},
                             {"g": "ok", "r": "unchecked", "d": "unchecked", "w": "ok"})
            self.assertEqual(next(d for d in scan.deals if d["key"] == "g")["steam_avg"], 20.0)
            self.assertNotIn("b", [m["key"] for m in scan.messages])
            self.assertEqual((scan.counts["matches"], scan.counts["removed by steam"]), (4, 1))
            scan.save_history()
            (Path(tmp) / "history.json").unlink()   # the blacklist outlives the history
            again = s.Scanner(echo=False)
            again._report(found("b", "Bad"), cfg, set())
            self.assertEqual(again.deals, [])

    def test_marketcsgo_parser(self):
        def item(name, price, volume=3):
            return {"market_hash_name": name, "price": price, "volume": volume}

        answer = {"success": True, "currency": "EUR",
                  "items": [item("A", "9.139"), item("Sticker | B", "1.000"), item("Gone", "5.000", 0)]}
        deals = markets.parse_marketcsgo(answer, {"A": 18.28})
        self.assertEqual([(d.name, d.price, d.reference, d.category) for d in deals],
                         [("A", 9.14, 18.28, ""), ("Sticker | B", 1.0, 0, "Sticker")])
        self.assertRaises(ValueError, markets.parse_marketcsgo, {**answer, "currency": "USD"}, {})

    def test_reference_prices_include_items_out_of_stock(self):
        items = [{"market_hash_name": "A", "suggested_price": 9, "quantity": 0},
                 {"market_hash_name": "A", "suggested_price": 7, "quantity": 2},
                 {"market_hash_name": "B", "suggested_price": None, "quantity": 1}]
        self.assertEqual(markets.parse_reference(items), {"A": 7})

    def test_avan_parser_converts_dollars(self):
        deals = markets.parse_avan({"data": [
            {"id": 1, "full_name": "A (Field-Tested)", "min_sell_price": 11, "steam_price": 22, "type": "Rifle", "phase": None},
            {"id": 2, "full_name": "Nothing on sale", "min_sell_price": 0, "steam_price": 9}]}, 1.1)
        self.assertEqual([(d.price, d.reference, d.discount) for d in deals], [(10.0, 20.0, 50.0)])

    def test_tradeit_parser_uses_the_cash_price(self):
        deals = markets.parse_tradeit({"items": [
            {"name": "★ Flip Knife | Doppler Phase 4 (Factory New)", "price": 49759, "storePrice": 22000, "assetId": "7"},
            {"name": "No cash price", "price": 100}]}, 1.1,
            {"★ Flip Knife | Doppler (Factory New)": 250.0})
        self.assertEqual([(d.price, d.reference, d.steam_name) for d in deals],
                         [(200.0, 250.0, "★ Flip Knife | Doppler (Factory New)")])

    def test_old_settings_file_still_loads(self):
        from mstool import config
        cfg = config.validate({"hold": {"enabled": True, "max_active": 3}})
        self.assertNotIn("hold", cfg)
        self.assertEqual(cfg["steam"]["window"], "24h")
        old = config.validate({"steam": {"min_sales": 3, "delay_seconds": 8, "reject_percent": 30}})
        self.assertEqual(old["steam"]["reject_percent"], 30)


if __name__ == "__main__":
    unittest.main()

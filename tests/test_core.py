import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mstool import browser as browser_module
from mstool.browser import find_button, login_state, prices_in, read_auth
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
             mock.patch.object(s, "LOG", Path(tmp) / "events.jsonl"):
            first = s.Scanner(echo=False)
            first._report(deal(), cfg, None, set())
            first.save_history()
            second = s.Scanner(echo=False)
            self.assertEqual([d["name"] for d in second.deals], ["AK-47 | Redline"])
            self.assertEqual(second.messages[-1]["kind"], "deal")
            second._report(deal(), cfg, None, set())          # same item, next run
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
            pages = scan.next_pages(3, 6)
            scan.cursor = pages[-1]
            read.append(pages)
        self.assertEqual(read, [[1, 2, 3], [1, 4, 5], [1, 6, 2], [1, 3, 4]])
        self.assertEqual(scan.next_pages(3, 1), [1])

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

    def test_prices(self):
        self.assertEqual(prices_in("€1,328.96 then 1.328,96 € and €5"), [1328.96, 1328.96, 5.0])

    def test_sign_in_status(self):
        def page(answer, url="https://skinbaron.de/en"):
            return mock.Mock(url=url, evaluate=mock.Mock(return_value=answer))

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(browser_module, "AUTH_FILE", Path(tmp) / "auth.json"):
            self.assertIsNone(read_auth()["signed_in"])
            self.assertTrue(login_state(page(True)))
            self.assertTrue(read_auth()["signed_in"])
            # Steam's page or a blocked check must not overwrite what we know.
            self.assertIsNone(login_state(page(False, "https://steamcommunity.com/openid")))
            self.assertIsNone(login_state(page(None)))
            self.assertTrue(read_auth()["signed_in"])
            self.assertFalse(login_state(page(False)))
            self.assertFalse(read_auth()["signed_in"])

    def test_picks_the_button_beside_the_right_price(self):
        from playwright.sync_api import sync_playwright
        card = '<li><div><span>{}</span></div><button onclick="document.title=\'{}\'">Add to cart</button></li>'
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.set_content("<ul>" + card.format("€12.00", "a") + card.format("€9.73", "b") + "</ul>")
            find_button(page, 9.73).click()
            self.assertEqual(page.title(), "b")
            self.assertIsNone(find_button(page, 1.00))
            browser.close()


if __name__ == "__main__":
    unittest.main()

"""Sign-in and cart holds, in a normal visible browser with its own saved profile.

Nothing here disguises the browser or solves bot checks. If a check appears,
a person has to clear it in the window.
"""
import re
import time

from .config import ROOT

PROFILE = ROOT / "profile"
LOGIN_URLS = {"skinbaron": "https://skinbaron.de/en", "skinport": "https://skinport.com/signin"}
ADD_BUTTON = re.compile(r"add to cart|in den warenkorb", re.I)
ADDED = re.compile(r"added to your shopping cart|has been added to cart", re.I)
PRICE = re.compile(r"€\s?(\d(?:[\d.,]*\d)?)|(\d(?:[\d.,]*\d)?)\s?€")


def prices_in(text):
    """'€1,328.96' and '1.328,96 €' both give 1328.96."""
    found = []
    for a, b in PRICE.findall(text):
        raw = a or b
        m = re.fullmatch(r"(.*?)(?:[.,](\d{2}))?", raw)
        whole = re.sub(r"[.,]", "", m.group(1))
        found.append(float(f"{whole}.{m.group(2) or '00'}"))
    return found


def find_button(page, price):
    """Return the add-to-cart button whose own card shows exactly this price."""
    buttons = page.get_by_role("button", name=ADD_BUTTON)
    for i in range(buttons.count()):
        node = buttons.nth(i)
        for _ in range(6):
            node = node.locator("xpath=..")
            if node.get_by_role("button", name=ADD_BUTTON).count() > 1:
                break  # climbed past this item's card
            if any(abs(p - price) < 0.005 for p in prices_in(node.inner_text())):
                return buttons.nth(i)
    return None


class Browser:
    def __init__(self):
        self._pw = self.context = None

    def open(self):
        if not self.context:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self.context = self._pw.chromium.launch_persistent_context(
                str(PROFILE), headless=False, no_viewport=True)
        return self.context

    def close(self):
        if self.context:
            self.context.close()
            self._pw.stop()
            self.context = self._pw = None

    def login(self, site):
        page = self.open().new_page()
        page.goto(LOGIN_URLS[site])
        input(f"Sign in to {site} in the browser window, then press Enter here... ")
        self.close()
        print("Saved. The session is stored in the 'profile' folder; keep it private.")

    def hold(self, deal, challenge_wait):
        """Try to put the deal in the cart. Returns 'held', 'unconfirmed' or a reason."""
        page = self.open().new_page()
        page.goto(deal.url, wait_until="domcontentloaded")
        deadline = time.time() + challenge_wait
        if "just a moment" in page.title().lower():
            print("  Bot check shown. Clear it in the browser window.")
            page.bring_to_front()
        while "just a moment" in page.title().lower():
            if time.time() > deadline:
                return "bot check not cleared"
            page.wait_for_timeout(1000)
        try:
            page.get_by_role("button", name=ADD_BUTTON).first.wait_for(timeout=15000)
        except Exception:
            return "no add-to-cart button found; page left open"
        button = find_button(page, deal.price)
        if not button:
            return "no button next to the expected price; page left open"
        button.click()
        try:
            page.get_by_text(ADDED).first.wait_for(timeout=8000)
            return "held"
        except Exception:
            return "unconfirmed: check the cart in the window"

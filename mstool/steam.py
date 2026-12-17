"""What an item sold for on Steam in the last 24 hours, read without signing in.

The market's price endpoint gives the median price and the number sold. Steam's
listing pages hold more history, but refuse this tool's requests (2026-12-17).
"""
import re

import requests

URL = "https://steamcommunity.com/market/priceoverview/"
EUR = 3   # Steam's currency number


class Blocked(Exception):
    """Steam refused the request (rate limit)."""


def amount(text):
    """'1 234,56€' or '26,--€' as a number."""
    digits = re.sub(r"[^\d,]", "", str(text).replace("--", "00")).replace(",", ".")
    return float(digits) if digits else 0.0


def parse(payload):
    """(median price, number sold), both 0 if Steam has no recent sales to report."""
    if not isinstance(payload, dict):
        raise ValueError("unexpected answer from Steam")
    price = amount(payload.get("median_price", ""))
    sold = int(re.sub(r"\D", "", str(payload.get("volume", ""))) or 0)
    return (price, sold) if price and sold else (0.0, 0)


def fetch(name):
    r = requests.get(URL, params={"appid": 730, "currency": EUR, "market_hash_name": name},
                     headers={"User-Agent": "MStool/0.1"}, timeout=30)
    if r.status_code in (403, 429):
        raise Blocked(f"HTTP {r.status_code}")
    # A name Steam does not know comes back as HTTP 500 with "success": false.
    if r.status_code == 500 and '"success":false' in r.text:
        return 0.0, 0
    r.raise_for_status()
    return parse(r.json())


def unverifiable(name):
    """Why Steam's figures cannot be used for this name, or ''."""
    if not name:
        return "name unknown"
    if "Doppler" in name:
        return "Doppler phases share one Steam price"
    return ""

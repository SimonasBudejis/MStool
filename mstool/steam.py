"""Steam market prices, from csgotrader's public file (https://prices.csgotrader.app).

Steam itself answers this tool with 429 (2026-12-17), so the check reads this free
third-party file instead: Steam price averages over 24 hours, 7 days and 30 days
for about 49,000 items, in dollars, refreshed by its owner (hourly to daily).
"""
import gzip
import json

import requests

URL = "https://prices.csgotrader.app/latest/steam.json"
WINDOWS = {"24h": ("last_24h", "24-hour"), "7d": ("last_7d", "7-day"), "30d": ("last_30d", "30-day")}
ORDER = ["24h", "7d", "30d"]   # a missing figure falls back to the next longer one


def parse(payload):
    """{name: {'last_24h': dollars, ...}}; items with no figure at all are left out."""
    if not isinstance(payload, dict) or not payload:
        raise ValueError("unexpected answer from the Steam price list")
    keys = [key for key, _ in WINDOWS.values()]
    out = {}
    for name, entry in payload.items():
        prices = {k: float(entry[k]) for k in keys if isinstance(entry, dict) and entry.get(k)}
        if prices:
            out[name] = prices
    return out


def fetch_prices():
    r = requests.get(URL, headers={"User-Agent": "MStool/0.1"}, timeout=60)
    r.raise_for_status()
    try:
        payload = r.json()
    except ValueError:                    # served as a gzip file that was not unpacked on the way
        payload = json.loads(gzip.decompress(r.content))
    return parse(payload)


def price_for(prices, name, window):
    """(dollars, label) from the chosen window, else the next longer one; (0, '') if none."""
    entry = prices.get(name, {})
    for w in ORDER[ORDER.index(window):]:
        key, label = WINDOWS[w]
        if entry.get(key):
            return entry[key], label
    return 0.0, ""


def unverifiable(name):
    """Why Steam's figures cannot be used for this name, or ''."""
    if not name:
        return "name unknown"
    if "Doppler" in name:
        return "Doppler phases share one Steam price"
    return ""

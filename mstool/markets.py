"""market.csgo, Avan.Market and Tradeit: the public lists their own pages use."""
import re
import time
from urllib.parse import quote

import requests

from . import skinport
from .deals import Deal

HEADERS = {"User-Agent": "MStool/0.1"}
MARKETCSGO = "https://market.csgo.com/api/v2/prices/EUR.json"
AVAN = "https://avan.market/v1/api/users/catalog"
TRADEIT = "https://tradeit.gg/api/v2/inventory/data"
ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
TRADEIT_PAGE = 200
_rate = [0.0, 0.0]   # read at, dollars per euro


class Blocked(Exception):
    """The site refused the request (bot check or rate limit)."""


def get(url, **params):
    r = requests.get(url, params=params or None, headers=HEADERS, timeout=60)
    if r.status_code in (402, 403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r


def usd_per_euro():
    """The European Central Bank's daily rate, for the sites that price in dollars."""
    if time.time() - _rate[0] > 12 * 3600:
        found = re.search(r"currency=['\"]USD['\"]\s+rate=['\"]([\d.]+)", get(ECB).text)
        if not found:
            raise ValueError("no dollar rate in the European Central Bank's file")
        _rate[:] = time.time(), float(found.group(1))
    return _rate[1]


def without_phase(name):
    return re.sub(r" (Phase \d|Ruby|Sapphire|Black Pearl|Emerald)(?= \(|$)", "", name)


def parse_reference(items):
    """Skinport's suggested price by name, in stock or not. The lowest, if several versions."""
    out = {}
    for i in items:
        name, price = i["market_hash_name"], i.get("suggested_price")
        if price and (name not in out or price < out[name]):
            out[name] = price
    return out


def reference_prices(currency="EUR"):
    """For sites that show no price of their own to compare with."""
    return parse_reference(skinport.fetch_raw(currency))


def parse_marketcsgo(payload, reference):
    if not payload.get("success") or payload.get("currency") != "EUR":
        raise ValueError("unexpected answer from market.csgo")
    deals = []
    for i in payload["items"]:
        name, price = i["market_hash_name"], round(float(i.get("price") or 0), 2)
        if not price or not int(i.get("volume") or 0):
            continue
        deals.append(Deal(
            market="marketcsgo", key=f"marketcsgo:{name}:{price}", name=name, price=price,
            reference=reference.get(name, 0),
            url="https://market.csgo.com/en/?search=" + quote(name, safe=""),
            category=skinport.guess_category(name), steam_name=name))
    return deals


def fetch_marketcsgo(reference):
    """Everything on sale, cheapest price per name."""
    return parse_marketcsgo(get(MARKETCSGO).json(), reference)


def parse_avan(payload, rate):
    """Sale prices are in dollars; the request asks for Steam prices in dollars too."""
    deals = []
    for i in payload["data"]:
        name, usd = i.get("full_name"), float(i.get("min_sell_price") or 0)
        if not name or not usd:
            continue
        if i.get("phase") and i["phase"] not in name:
            label = f"{name} [{i['phase']}]"
        else:
            label = name
        price = round(usd / rate, 2)
        deals.append(Deal(
            market="avan", key=f"avan:{i['id']}:{i.get('phase') or ''}:{usd}", name=label, price=price,
            reference=round(float(i.get("steam_price") or 0) / rate, 2),
            url="https://avan.market/en/market/cs?name=" + quote(name, safe=""),
            category=i.get("type") or "", steam_name=without_phase(name)))
    return deals


def fetch_avan(page, price_range, rate):
    """One page (56 items) of the catalog, most profitable against Steam first."""
    low, high = price_range
    return parse_avan(get(AVAN, app_id=730, currency=1, sort=5, page=page,
                          price_min=int(low * rate), price_max=int(high * rate) + 1).json(), rate)


def parse_tradeit(payload, rate, reference):
    """'storePrice' is the cash price in the store, in dollar cents ('price' is the trade value)."""
    deals = []
    for i in payload["items"]:
        name, cents = i.get("name"), i.get("storePrice") or 0
        if not name or not cents:
            continue
        price, steam_name = round(cents / 100 / rate, 2), without_phase(name)
        deals.append(Deal(
            market="tradeit", key=f"tradeit:{i.get('assetId') or name}:{cents}", name=name, price=price,
            reference=reference.get(steam_name, 0),
            url="https://tradeit.gg/csgo/store?search=" + quote(steam_name, safe=""),
            category=skinport.guess_category(name), steam_name=steam_name))
    return deals


def fetch_tradeit(page, price_range, rate, reference):
    """One page of the store. Its price filter works on the trade value, about 1.8 times cash."""
    low, high = price_range
    return parse_tradeit(get(TRADEIT, gameId=730, offset=(page - 1) * TRADEIT_PAGE, limit=TRADEIT_PAGE,
                             sortType="Popularity", minPrice=int(low * rate),
                             maxPrice=int(high * rate * 2) + 1).json(), rate, reference)

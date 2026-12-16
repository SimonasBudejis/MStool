"""SkinBaron: reads the JSON the public market page itself loads (undocumented)."""
from urllib.parse import parse_qs, urlparse

import requests

from .deals import Deal

URL = "https://skinbaron.de/api/v2/Browsing/FilterOffers"


class Blocked(Exception):
    """The site refused the request (bot check or rate limit)."""


def parse(payload):
    deals = []
    for o in payload["aggregatedMetaOffers"]:
        price = round(float(o.get("lowestPrice") or 0), 2)
        link = o.get("offerLink")
        if not price or not link:
            continue
        deals.append(Deal(
            market="skinbaron",
            key=f"skinbaron:{o['id']}:{price}",
            name=o["extendedProductInformation"]["localizedName"],
            price=price,
            reference=round(float(o.get("steamMarketPrice") or 0), 2),
            url="https://skinbaron.de/en" + link,
            category=parse_qs(urlparse(link).query).get("typeName", [""])[0],
        ))
    return deals


def fetch(sort, page=1, price_range=None):
    """One page of the public list (60 offers, grouped by item)."""
    params = {"appId": 730, "sort": sort, "language": "en", "page": page}
    if price_range:
        params["plb"], params["pub"] = price_range
    r = requests.get(URL, params=params, headers={"User-Agent": "MStool/0.1"}, timeout=20)
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}" + (" (Cloudflare check)" if r.headers.get("cf-mitigated") else ""))
    r.raise_for_status()
    return parse(r.json())

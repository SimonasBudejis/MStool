"""SkinBaron: reads the JSON the public market page itself loads (undocumented)."""
from urllib.parse import parse_qs, urlparse

import requests

from .deals import Deal

URL = "https://skinbaron.de/api/v2/Browsing/FilterOffers"


class Blocked(Exception):
    """The site refused the request (bot check or rate limit)."""


def steam_name(name, category, offer):
    """Rebuild the name Steam uses: SkinBaron keeps wear, StatTrak and the star apart."""
    base = name.removeprefix("\u2605 ")
    if category == "Sticker" and not base.startswith("Sticker"):
        base = f"Sticker | {base}"
    extra = offer.get("statTrakString") or offer.get("souvenirString")
    if extra:
        base = f"{extra} {base}"
    if category in ("Knife", "Gloves"):
        base = f"\u2605 {base}"
    wear = offer.get("localizedExteriorName")
    return f"{base} ({wear})" if wear else base


def parse(payload):
    """Entries are either one offer (price inside it) or a group (lowest price)."""
    deals = []
    for o in payload["aggregatedMetaOffers"]:
        offer = o.get("singleOffer") or {}
        price = round(float(o.get("lowestPrice") or offer.get("itemPrice") or 0), 2)
        link = o.get("offerLink")
        if not price or not link:
            continue
        category = parse_qs(urlparse(link).query).get("typeName", [""])[0]
        name = o["extendedProductInformation"]["localizedName"]
        full = steam_name(name, category, offer)
        deals.append(Deal(
            market="skinbaron",
            key=f"skinbaron:{o['id']}:{price}",
            name=full if offer else name,
            price=price,
            reference=round(float(o.get("steamMarketPrice") or 0), 2),
            url="https://skinbaron.de/en" + link,
            category=category,
            steam_name=full,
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

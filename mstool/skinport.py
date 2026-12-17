"""Skinport: the official live sale feed, and the official list of everything on sale."""
import time

import requests
import socketio

from .deals import Deal


def to_deal(sale):
    sale_id = sale.get("saleId")
    url = (f"https://skinport.com/item/{sale['url']}/{sale_id}" if sale_id
           else f"https://skinport.com/market?search={sale['url']}")
    name = sale["marketHashName"]
    if sale.get("version") not in (None, "default"):
        name += f" [{sale['version']}]"
    return Deal(
        market="skinport",
        key=f"skinport:{sale.get('assetId')}:{sale['salePrice']}",
        name=name,
        price=sale["salePrice"] / 100,  # the feed uses cents
        reference=(sale.get("suggestedPrice") or 0) / 100,
        url=url,
        category=sale.get("category") or "",
        steam_name=sale["marketHashName"],
    )


def guess_category(name):
    """The item list has no type field, so read it off the name for the exclude words."""
    if name.startswith("Sticker"):
        return "Sticker"
    if name.startswith("Sealed Graffiti"):
        return "Graffiti"
    if name.endswith((" Case", " Capsule", " Package")):
        return "Container"
    return ""


def parse_items(items):
    """One Deal per item in stock: its cheapest offer."""
    deals = []
    for i in items:
        price = i.get("min_price")
        if not price or not i.get("quantity"):
            continue
        name = i["market_hash_name"]
        if i.get("version"):
            name += f" [{i['version']}]"
        deals.append(Deal(
            market="skinport",
            key=f"skinport-list:{name}:{price}",
            name=name,
            price=price,
            reference=i.get("suggested_price") or 0,
            url=i.get("item_page") or i.get("market_page") or "",
            category=guess_category(i["market_hash_name"]),
            steam_name=i["market_hash_name"],
        ))
    return deals


_cache = {}   # currency -> (read at, the list as sent)


def fetch_raw(currency):
    """Cached by Skinport for 5 minutes and limited to 8 requests per 5 minutes."""
    at, items = _cache.get(currency, (0, []))
    if time.time() - at < 290:
        return items
    r = requests.get("https://api.skinport.com/v1/items", params={"app_id": 730, "currency": currency},
                     headers={"Accept-Encoding": "br", "User-Agent": "MStool/0.1"}, timeout=60)
    r.raise_for_status()
    items = r.json()
    _cache[currency] = (time.time(), items)
    return items


def fetch_items(currency):
    return parse_items(fetch_raw(currency))


def start(currency, on_event, on_status):
    """Connect in a background thread. on_event(type, asset_id, Deal)."""
    # Both options are required by Skinport's feed documentation.
    sio = socketio.Client(serializer="msgpack", timestamp_requests=False)

    @sio.event
    def connect():
        on_status("feed connected")
        sio.emit("saleFeedJoin", {"currency": currency, "locale": "en", "appid": 730})

    @sio.event
    def disconnect(*_):
        on_status("feed disconnected")

    @sio.on("saleFeed")
    def sale_feed(data):
        for sale in data.get("sales", []):
            on_event(data["eventType"], sale.get("assetId"), to_deal(sale))

    sio.connect("https://skinport.com", transports=["websocket"])
    return sio

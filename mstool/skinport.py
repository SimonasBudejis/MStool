"""Skinport: the official live sale feed (no login, no polling)."""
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
    )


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

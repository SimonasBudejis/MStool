from dataclasses import dataclass


@dataclass
class Deal:
    market: str
    key: str          # stable id, used to avoid reporting twice
    name: str
    price: float
    reference: float  # the price the discount is measured against
    url: str
    category: str = ""  # e.g. Knife, Sticker, Container
    steam_name: str = ""  # the exact name Steam sells it under, if the site tells us

    @property
    def discount(self):
        if not self.reference:
            return 0.0
        return round((1 - self.price / self.reference) * 100, 1)


def wanted(deal, f):
    """Passes the include and exclude words."""
    name = f"{deal.category} {deal.name}".lower()
    include = [s.lower() for s in f["include"] if s.strip()]
    exclude = [s.lower() for s in f["exclude"] if s.strip()]
    if include and not any(s in name for s in include):
        return False
    return not any(s in name for s in exclude)


def matches(deal, f):
    return (wanted(deal, f) and f["min_price"] <= deal.price <= f["max_price"]
            and f["min_discount"] <= deal.discount <= f["max_discount"])


def review_reason(deal, f):
    """Why a near miss deserves a look by a person, or None.

    Near means: wanted item, price within 10% of the range, and discount at most
    'review_margin' points short (or suspiciously far above the maximum).
    """
    margin = f.get("review_margin", 0)
    if margin <= 0 or not deal.reference or not wanted(deal, f) or matches(deal, f):
        return None
    if not f["min_price"] * 0.9 <= deal.price <= f["max_price"] * 1.1:
        return None
    if deal.discount < f["min_discount"] - margin:
        return None
    reasons = []
    if deal.discount < f["min_discount"]:
        reasons.append(f"discount {f['min_discount'] - deal.discount:.1f} points short")
    if deal.discount > f["max_discount"]:
        reasons.append("discount above your maximum, check the price")
    if not f["min_price"] <= deal.price <= f["max_price"]:
        reasons.append("price just outside your range")
    return ", ".join(reasons) or None

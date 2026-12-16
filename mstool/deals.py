from dataclasses import dataclass


@dataclass
class Deal:
    market: str
    key: str          # stable id, used to avoid reporting or holding twice
    name: str
    price: float
    reference: float  # the price the discount is measured against
    url: str
    category: str = ""  # e.g. Knife, Sticker, Container

    @property
    def discount(self):
        if not self.reference:
            return 0.0
        return round((1 - self.price / self.reference) * 100, 1)


def matches(deal, f):
    name = f"{deal.category} {deal.name}".lower()
    include = [s.lower() for s in f["include"] if s.strip()]
    exclude = [s.lower() for s in f["exclude"] if s.strip()]
    if include and not any(s in name for s in include):
        return False
    if any(s in name for s in exclude):
        return False
    if not f["min_price"] <= deal.price <= f["max_price"]:
        return False
    return f["min_discount"] <= deal.discount <= f["max_discount"]

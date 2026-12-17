"""The scan loop, shared by the command line and the web UI."""
import json
import queue
import threading
import time

from . import config, markets, skinbaron, skinport, steam
from .deals import matches, review_reason

LOG = config.ROOT / "logs" / "events.jsonl"
HISTORY = config.ROOT / "logs" / "history.json"
BLACKLIST = config.ROOT / "logs" / "blacklist.json"   # rejected by the Steam check, for good
STEAM_CACHE_SECONDS = 1800
MARKETS = ("skinbaron", "skinport", "marketcsgo", "avan", "tradeit")
KEEP_DEALS = 1000
KEEP_NOTES = 100   # ordinary activity lines; deal and review lines are kept separately


class Scanner:
    """One scan at a time. Activity and deals are kept across scans and restarts."""

    def __init__(self, echo=True):
        self.echo = echo
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.messages, self.deals = [], []
        self.reported = {}       # item key -> None, in order; already shown, do not repeat
        self.blacklist = {}      # item key -> why it was rejected
        self.steam_cache = {}    # market name -> (read at, (median, sold))
        self.steam_tries = {}    # item key -> failed attempts
        self.next_steam = self.steam_backoff = 0
        self.steam_paused_until = 0
        self.counted = set()     # deals counted as matches in this scan
        self.dirty = False
        self.cursors = {}        # market -> last deeper page read
        self.load_history()
        self.reset()

    def load_history(self):
        try:
            data = json.loads(HISTORY.read_text(encoding="utf-8"))
            self.messages = list(data["messages"])
            self.deals = list(data["deals"])
            self.reported = dict.fromkeys(data["reported"])
        except (OSError, ValueError, KeyError, TypeError):
            pass  # first run, or a damaged file: start empty
        # Lines from the removed cart and sign-in features mean nothing now.
        self.messages = [m for m in self.messages
                         if m["kind"] != "hold" and "SkinBaron: " not in m["text"]]
        try:
            self.blacklist = dict(json.loads(BLACKLIST.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            pass
        for row in self.deals:   # deals found before the Steam check existed
            row.pop("hold", None)
            if "steam" not in row:
                name = row["name"].split(" [")[0] if row["market"] == "skinport" else ""
                row.update(steam="pending" if name else "", steam_name=name, steam_avg=0, steam_note="")

    def save_history(self):
        with self.lock:
            if not self.dirty:
                return
            data = {"messages": self.messages, "deals": self.deals, "reported": list(self.reported)[-5000:]}
            try:
                HISTORY.parent.mkdir(exist_ok=True)
                part = HISTORY.with_suffix(".part")
                part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                part.replace(HISTORY)  # never leaves a half-written file behind
                self.dirty = False
            except OSError:
                pass  # try again on the next pass

    def reset(self):
        """Per-scan figures only."""
        self.status = dict.fromkeys(MARKETS, "off")
        self.counts = {"skinport listings": 0, "items read": 0, "matches": 0, "to review": 0,
                       "removed by steam": 0}
        self.counted = set()

    def snapshot(self):
        with self.lock:
            return {
                "status": dict(self.status),
                "counts": dict(self.counts),
                "deals": [dict(d) for d in reversed(self.deals)],
                "messages": [dict(m) for m in reversed(self.messages)],
                "blacklisted": len(self.blacklist),
                "steam_paused_until": self.steam_paused_until,
            }

    def log(self, kind, **data):
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": round(time.time(), 1), "kind": kind, **data}, ensure_ascii=False) + "\n")

    def say(self, text, kind="info", url="", key=""):
        """kind: info, deal, review, warn or sold. The UI highlights by kind."""
        now = time.strftime("%H:%M:%S")
        with self.lock:
            self.messages.append({"time": time.strftime("%d.%m ") + now, "kind": kind, "text": text, "url": url, "key": key})
            found = [m for m in self.messages if m["kind"] in ("deal", "review")][-KEEP_DEALS:]
            notes = [m for m in self.messages if m["kind"] not in ("deal", "review")][-KEEP_NOTES:]
            keep = {id(m) for m in found + notes}
            self.messages = [m for m in self.messages if id(m) in keep]
            self.dirty = True
        if self.echo:
            label = "" if kind in ("info", "warn") else kind.upper() + " "
            print(now, label + text, url, flush=True)

    def set_status(self, market, text, kind="info"):
        with self.lock:
            self.status[market] = text
        self.say(f"[{market}] {text}", kind)
        self.log("status", market=market, text=text)

    def count(self, name, amount=1):
        with self.lock:
            self.counts[name] += amount

    def _report(self, deal, cfg, seen):
        if deal.key in seen or deal.key in self.blacklist:
            return
        seen.add(deal.key)
        line = f"[{deal.market}] {deal.name}  €{deal.price:.2f}  -{deal.discount}%"
        new = deal.key not in self.reported
        if not matches(deal, cfg["filters"]):
            reason = review_reason(deal, cfg["filters"])
            if reason and new:
                with self.lock:
                    self.reported[deal.key] = None
                self.count("to review")
                self.say(f"{line}  ({reason})", "review", deal.url)
                self.log("review", market=deal.market, name=deal.name, price=deal.price,
                         discount=deal.discount, url=deal.url, reason=reason)
            return
        if any(d.get("key") == deal.key for d in self.deals):
            return
        # An item first listed for review can become a deal when the criteria change.
        why = steam.unverifiable(deal.steam_name) if cfg["steam"]["enabled"] else ""
        row = {"key": deal.key, "time": time.strftime("%d.%m %H:%M:%S"), "market": deal.market,
               "name": deal.name, "price": deal.price, "discount": deal.discount, "url": deal.url,
               "steam_name": deal.steam_name, "steam_avg": 0, "steam_note": why,
               "steam": "" if not cfg["steam"]["enabled"] else "unchecked" if why else "pending"}
        with self.lock:
            self.reported[deal.key] = None
            self.deals = (self.deals + [row])[-KEEP_DEALS:]
            self.counted.add(deal.key)
            self.say(line, "deal", deal.url, deal.key)
        self.count("matches")
        self.log("deal", market=deal.market, name=deal.name, price=deal.price,
                 discount=deal.discount, url=deal.url)

    def check_steam(self, cfg, fetch=steam.fetch):
        """Check one waiting deal against Steam. At most one page request per delay."""
        st = cfg["steam"]
        if not st["enabled"]:
            return
        with self.lock:
            waiting = [d for d in self.deals if d.get("steam") == "pending"]
        if not waiting:
            return
        now = time.time()
        fresh = {n for n, (at, _) in self.steam_cache.items() if now - at < STEAM_CACHE_SECONDS}
        row = next((d for d in reversed(waiting) if d["steam_name"] in fresh), None)
        if row is None:
            if now < self.next_steam:
                return
            row = waiting[-1]   # newest first
            name = row["steam_name"]
            self.next_steam = now + st["delay_seconds"]
            try:
                found = fetch(name)
            except steam.Blocked as e:
                self.steam_backoff = min(3600, self.steam_backoff * 2 or 600)
                self.next_steam = self.steam_paused_until = now + self.steam_backoff
                self.say(f"[steam] {e}. Pausing price checks for {self.steam_backoff // 60} min", "warn")
                return
            except Exception as e:
                tries = self.steam_tries[row["key"]] = self.steam_tries.get(row["key"], 0) + 1
                self.next_steam = now + 60
                if tries >= 3:
                    self._mark(row, "unchecked", note="Steam did not answer")
                self.say(f"[steam] could not read {name} ({type(e).__name__})", "warn")
                return
            self.steam_backoff = self.steam_paused_until = 0
            self.steam_cache[name] = (now, found)
        self.judge(row, st, *self.steam_cache[row["steam_name"]][1])

    def judge(self, row, st, median, sold):
        if sold < st["min_sales"]:
            self._mark(row, "unchecked", median, f"only {sold} Steam sales in 24 hours")
        elif median <= row["price"] * (1 - st["reject_percent"] / 100):
            self._reject(row, median)
        else:
            self._mark(row, "ok", median)

    def _mark(self, row, state, average=0, note=""):
        with self.lock:
            row.update(steam=state, steam_avg=average, steam_note=note)
            self.dirty = True

    def _reject(self, row, average):
        """Steam is far cheaper, so this was never a deal: drop it and remember that."""
        key = row["key"]
        with self.lock:
            self.blacklist[key] = {"name": row["name"], "price": row["price"], "steam": average,
                                   "time": time.strftime("%d.%m.%Y %H:%M")}
            self.deals = [d for d in self.deals if d["key"] != key]
            self.messages = [m for m in self.messages if m.get("key") != key]
            self.counts["removed by steam"] += 1
            if key in self.counted:
                self.counted.discard(key)
                self.counts["matches"] -= 1
            self.dirty = True
            try:
                BLACKLIST.parent.mkdir(exist_ok=True)
                part = BLACKLIST.with_suffix(".part")
                part.write_text(json.dumps(self.blacklist, ensure_ascii=False), encoding="utf-8")
                part.replace(BLACKLIST)
            except OSError as e:
                self.say(f"Could not save the blacklist: {e}", "warn")
        self.log("rejected", name=row["name"], price=row["price"], steam=average, url=row["url"])

    def next_pages(self, market, per_read, depth):
        """Page 1 every time (that is where new top deals appear), then the next
        few deeper pages, so the whole depth gets covered over several reads."""
        pages = [1]
        cursor = self.cursors.get(market, 0)
        while len(pages) < min(per_read, depth):
            cursor = cursor + 1 if 2 <= cursor + 1 <= depth else 2
            pages.append(cursor)
        return pages

    def read_pages(self, market, settings, fetch, cfg, seen):
        """Read a few pages, three seconds apart, and report as they arrive."""
        before, read, done = dict(self.counts), 0, []
        for page in self.next_pages(market, settings["pages"], settings["depth"]):
            if done and self.stop_event.wait(3):
                break
            found = fetch(page)
            if not found:
                self.cursors[market] = 0  # past the last page: start over
                break
            done.append(page)
            if page > 1:
                self.cursors[market] = page
            read += len(found)
            self.count("items read", len(found))
            for deal in found:
                if self.stop_event.is_set():
                    break
                self._report(deal, cfg, seen)
            self.check_steam(cfg)
        self.set_status(market, f"read {read} items (page {', '.join(map(str, done)) or '-'} of up to "
                        f"{settings['depth']}): {self.counts['matches'] - before['matches']} new deals, "
                        f"{self.counts['to review'] - before['to review']} new to review")

    def read_list(self, market, items, best, cfg, seen):
        """A whole market holds thousands of matches, so report only the biggest discounts."""
        f = cfg["filters"]
        before = dict(self.counts)
        ranked = sorted((d for d in items if d.key not in self.blacklist), key=lambda d: d.discount, reverse=True)
        deals = [d for d in ranked if matches(d, f)]
        for deal in deals[:best] + [d for d in ranked if review_reason(d, f)][:10]:
            self._report(deal, cfg, seen)
        self.count("items read", len(items))
        compared = sum(bool(d.reference) for d in items)
        self.say(f"[{market}] market list: {len(items)} items ({len(items) - compared} without a price to compare), "
                 f"{len(deals)} match, showing the best {min(best, len(deals))} "
                 f"({self.counts['matches'] - before['matches']} new)")

    def pollers(self, cfg, seen):
        """[(market, seconds between reads, function that does one read)] for what is switched on."""
        f = cfg["filters"]
        price_range = (round(f["min_price"] * 0.9, 2), round(f["max_price"] * 1.1, 2))
        sb, sp, mc, av, ti = (cfg[m] for m in MARKETS)
        out = []
        if sb["enabled"]:
            out.append(("skinbaron", sb["poll_seconds"], lambda: self.read_pages(
                "skinbaron", sb, lambda page: skinbaron.fetch(sb["sort"], page, price_range), cfg, seen)))
        if sp["enabled"] and sp["market_list"]:
            out.append(("skinport list", 300, lambda: self.read_list(
                "skinport", skinport.fetch_items(sp["currency"]), sp["best"], cfg, seen)))
        if mc["enabled"]:
            def read_marketcsgo():
                items = markets.fetch_marketcsgo(markets.reference_prices())
                self.read_list("marketcsgo", items, mc["best"], cfg, seen)
                self.set_status("marketcsgo", f"read {len(items)} items")
            out.append(("marketcsgo", mc["every_seconds"], read_marketcsgo))
        if av["enabled"]:
            out.append(("avan", av["every_seconds"], lambda: self.read_pages(
                "avan", av, lambda page: markets.fetch_avan(page, price_range, markets.usd_per_euro()), cfg, seen)))
        if ti["enabled"]:
            out.append(("tradeit", ti["every_seconds"], lambda: self.read_pages(
                "tradeit", ti, lambda page: markets.fetch_tradeit(
                    page, price_range, markets.usd_per_euro(), markets.reference_prices()), cfg, seen)))
        return out

    def run(self, cfg, minutes=0):
        """Blocks until stop_event is set or the time is up."""
        self.reset()
        events = queue.Queue()
        seen, matched = set(), {}
        feed = None
        next_feed = 0.0
        pollers = self.pollers(cfg, seen)
        due, backoff = {}, {}
        end = time.time() + minutes * 60 if minutes else None
        for market in self.status:
            self.status[market] = "starting" if cfg[market]["enabled"] else "off"
        try:
            while not self.stop_event.is_set() and (not end or time.time() < end):
                self.save_history()
                now = time.time()
                if cfg["skinport"]["enabled"] and not feed and now >= next_feed:
                    try:
                        feed = skinport.start(cfg["skinport"]["currency"],
                                              lambda *e: events.put(e),
                                              lambda t: self.set_status("skinport", t))
                    except Exception as e:
                        self.set_status("skinport", f"could not connect ({type(e).__name__}), retrying in 5 min", "warn")
                        next_feed = now + 300
                for name, every, read in pollers:
                    if self.stop_event.is_set() or time.time() < due.get(name, 0):
                        continue
                    market = name.split()[0]
                    try:
                        read()
                        backoff[name] = 0
                    except Exception as e:
                        backoff[name] = min(1800, backoff.get(name, 0) * 2 or 300)
                        self.set_status(market, f"{type(e).__name__}: {e}. Backing off {backoff[name] // 60} min", "warn")
                    due[name] = time.time() + max(backoff[name], every)
                self.check_steam(cfg)
                try:
                    batch = [events.get(timeout=1)]
                except queue.Empty:
                    continue
                while not events.empty():
                    batch.append(events.get_nowait())
                for kind, asset, deal in batch:
                    if kind == "listed":
                        self.count("skinport listings")
                        self._report(deal, cfg, seen)
                        if matches(deal, cfg["filters"]):
                            matched[asset] = time.time()
                    elif kind == "sold" and asset in matched:
                        # How long good deals last: the main question for the data test.
                        seconds = round(time.time() - matched.pop(asset))
                        self.say(f"[skinport] {deal.name} sold after {seconds}s", "sold", deal.url)
                        self.log("sold", name=deal.name, seconds=seconds)
        finally:
            if feed:
                feed.disconnect()
            for market in self.status:
                self.status[market] = "off"
            self.say("Stopped. " + ", ".join(f"{k}: {v}" for k, v in self.counts.items()))
            self.save_history()

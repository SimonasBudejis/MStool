"""The scan loop, shared by the command line and the web UI."""
import json
import queue
import threading
import time

from . import config, skinbaron, skinport
from .browser import Browser, read_auth
from .deals import matches, review_reason

LOG = config.ROOT / "logs" / "events.jsonl"
HISTORY = config.ROOT / "logs" / "history.json"
KEEP_DEALS = 500
KEEP_NOTES = 100   # ordinary activity lines; deal and review lines are kept separately


class Scanner:
    """One scan at a time. Activity, deals and holds are kept across scans and restarts."""

    def __init__(self, echo=True):
        self.echo = echo
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.holds = []          # expiry time of each active hold
        self.messages, self.deals = [], []
        self.reported = {}       # item key -> None, in order; already shown, do not repeat
        self.held_keys = set()   # items tried once are never held again
        self.dirty = False
        self.cursor = 0          # last deeper SkinBaron page read
        self.load_history()
        self.reset()

    def load_history(self):
        try:
            data = json.loads(HISTORY.read_text(encoding="utf-8"))
            self.messages = list(data["messages"])
            self.deals = list(data["deals"])
            self.reported = dict.fromkeys(data["reported"])
            self.held_keys = set(data["held"])
            self.holds = [float(t) for t in data["holds"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # first run, or a damaged file: start empty

    def save_history(self):
        with self.lock:
            if not self.dirty:
                return
            data = {"messages": self.messages, "deals": self.deals, "reported": list(self.reported)[-5000:],
                    "held": list(self.held_keys), "holds": self.holds}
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
        self.status = {"skinbaron": "off", "skinport": "off"}
        self.counts = {"skinport listings": 0, "skinbaron offers": 0, "matches": 0, "to review": 0}

    def snapshot(self):
        with self.lock:
            return {
                "status": dict(self.status),
                "counts": dict(self.counts),
                "deals": [dict(d) for d in reversed(self.deals)],
                "messages": [dict(m) for m in reversed(self.messages)],
                "active_holds": sum(t > time.time() for t in self.holds),
            }

    def log(self, kind, **data):
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"time": round(time.time(), 1), "kind": kind, **data}, ensure_ascii=False) + "\n")

    def say(self, text, kind="info", url=""):
        """kind: info, deal, review, hold, warn or sold. The UI highlights by kind."""
        now = time.strftime("%H:%M:%S")
        with self.lock:
            self.messages.append({"time": time.strftime("%d.%m ") + now, "kind": kind, "text": text, "url": url})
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

    def _report(self, deal, cfg, browser, seen):
        if deal.key in seen:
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
        row = next((d for d in self.deals if d.get("key") == deal.key), None)
        if row is None:
            # An item first listed for review can become a deal when the criteria change.
            row = {"key": deal.key, "time": time.strftime("%d.%m %H:%M:%S"), "market": deal.market,
                   "name": deal.name, "price": deal.price, "discount": deal.discount,
                   "url": deal.url, "hold": ""}
            with self.lock:
                self.reported[deal.key] = None
                self.deals = (self.deals + [row])[-KEEP_DEALS:]
                self.dirty = True
            self.count("matches")
            self.say(line, "deal", deal.url)
            self.log("deal", market=deal.market, name=deal.name, price=deal.price,
                     discount=deal.discount, url=deal.url)
        hold = cfg["hold"]
        if not hold["enabled"] or deal.market != "skinbaron" or deal.key in self.held_keys:
            return
        self.holds = [t for t in self.holds if t > time.time()]
        if read_auth()["signed_in"] is False:
            result = "not held: not signed in"
        elif len(self.holds) >= hold["max_active"]:
            result = "not held: hold limit reached"
        else:
            self.held_keys.add(deal.key)
            row["hold"] = "trying..."
            try:
                result = browser.hold(deal, hold["challenge_wait_seconds"])
            except Exception as e:
                result = f"failed: {type(e).__name__}"
            if result == "held" or result.startswith("unconfirmed"):
                self.holds.append(time.time() + hold["minutes"] * 60)
        row["hold"] = result
        self.say(f"{deal.name}: {result}", "hold", deal.url)
        self.log("hold", url=deal.url, result=result)

    def check_login(self, browser):
        try:
            answer = browser.check_login()
        except Exception as e:
            self.say(f"Sign-in check failed: {type(e).__name__}", "warn")
            return
        self.say({True: "SkinBaron: signed in",
                  False: "SkinBaron: NOT signed in, so nothing will be held. Stop, sign in, start again."}
                 .get(answer, "SkinBaron: could not tell whether you are signed in"),
                 "info" if answer else "warn")

    def next_pages(self, per_read, depth):
        """Page 1 every time (that is where new top deals appear), then the next
        few deeper pages, so the whole depth gets covered over several reads."""
        pages = [1]
        cursor = self.cursor
        while len(pages) < min(per_read, depth):
            cursor = cursor + 1 if 2 <= cursor + 1 <= depth else 2
            pages.append(cursor)
        return pages

    def read_skinbaron(self, cfg, browser, seen):
        """Read a few pages, three seconds apart, and report as they arrive."""
        f, sb = cfg["filters"], cfg["skinbaron"]
        price_range = (round(f["min_price"] * 0.9, 2), round(f["max_price"] * 1.1, 2))
        before, read = dict(self.counts), 0
        pages, done = self.next_pages(sb["pages"], sb["depth"]), []
        for page in pages:
            if done and self.stop_event.wait(3):
                break
            found = skinbaron.fetch(sb["sort"], page, price_range)
            if not found:
                self.cursor = 0  # past the last page: start over
                break
            done.append(page)
            if page > 1:
                self.cursor = page
            read += len(found)
            self.count("skinbaron offers", len(found))
            for deal in found:
                if self.stop_event.is_set():
                    break
                self._report(deal, cfg, browser, seen)
        self.set_status("skinbaron", f"read {read} items (page {', '.join(map(str, done)) or '-'} of up to {sb['depth']}): {self.counts['matches'] - before['matches']} new deals, "
                        f"{self.counts['to review'] - before['to review']} new to review")

    def read_skinport_list(self, cfg, browser, seen):
        """The whole market holds thousands of matches, so report only the biggest discounts."""
        items = skinport.fetch_items(cfg["skinport"]["currency"])
        f, best = cfg["filters"], cfg["skinport"]["best"]
        before = dict(self.counts)
        ranked = sorted(items, key=lambda d: d.discount, reverse=True)
        deals = [d for d in ranked if matches(d, f)]
        for deal in deals[:best] + [d for d in ranked if review_reason(d, f)][:10]:
            self._report(deal, cfg, browser, seen)
        self.say(f"[skinport] market list: {len(items)} items, {len(deals)} match, showing the best {min(best, len(deals))} "
                 f"({self.counts['matches'] - before['matches']} new)")

    def run(self, cfg, minutes=0):
        """Blocks until stop_event is set or the time is up."""
        self.reset()
        events = queue.Queue()
        browser = Browser()  # used only from this thread
        seen, matched = set(), {}
        feed = None
        next_feed = next_poll = next_list = 0.0
        backoff = 0
        next_auth = 0.0
        holding = cfg["hold"]["enabled"] and cfg["skinbaron"]["enabled"]
        end = time.time() + minutes * 60 if minutes else None
        for market in self.status:
            self.status[market] = "starting" if cfg[market]["enabled"] else "off"
        try:
            while not self.stop_event.is_set() and (not end or time.time() < end):
                self.save_history()
                now = time.time()
                if holding and now >= next_auth:
                    self.check_login(browser)
                    next_auth = time.time() + 600
                if cfg["skinport"]["enabled"] and not feed and now >= next_feed:
                    try:
                        feed = skinport.start(cfg["skinport"]["currency"],
                                              lambda *e: events.put(e),
                                              lambda t: self.set_status("skinport", t))
                    except Exception as e:
                        self.set_status("skinport", f"could not connect ({type(e).__name__}), retrying in 5 min", "warn")
                        next_feed = now + 300
                if cfg["skinbaron"]["enabled"] and now >= next_poll:
                    try:
                        self.read_skinbaron(cfg, browser, seen)
                        backoff = 0
                    except Exception as e:
                        backoff = min(1800, backoff * 2 or 300)
                        self.set_status("skinbaron", f"{type(e).__name__}: {e}. Backing off {backoff // 60} min", "warn")
                    next_poll = time.time() + max(backoff, cfg["skinbaron"]["poll_seconds"])
                if cfg["skinport"]["enabled"] and cfg["skinport"]["market_list"] and now >= next_list:
                    next_list = time.time() + 300
                    try:
                        self.read_skinport_list(cfg, browser, seen)
                    except Exception as e:
                        next_list = time.time() + 600
                        self.say(f"[skinport] market list failed ({type(e).__name__}), retrying in 10 min", "warn")
                try:
                    kind, asset, deal = events.get(timeout=1)
                except queue.Empty:
                    continue
                if kind == "listed":
                    self.count("skinport listings")
                    self._report(deal, cfg, browser, seen)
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
            browser.close()
            for market in self.status:
                self.status[market] = "off"
            self.say("Stopped. " + ", ".join(f"{k}: {v}" for k, v in self.counts.items()))
            self.save_history()

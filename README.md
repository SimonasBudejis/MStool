# MStool (market scanning tool)

Watches five CS2 skin markets (SkinBaron, Skinport, market.csgo, Avan.Market, Tradeit) for deals that match your criteria and checks each one against the
Steam price. It never signs in, buys or pays: you buy by hand.

## Status

| Part | State |
|---|---|
| SkinBaron reading | Works (tested 2026-12-17, Linux) |
| Skinport live feed and whole-market list | Works (tested 2026-12-17, Linux) |
| market.csgo, Avan.Market, Tradeit | Work (tested and price spot-checked 2026-12-17, Linux) |
| Steam price check | Works from csgotrader's free price file (tested 2026-12-18). Steam itself refuses this tool |
| Web UI | Works (Linux; started on Windows with 0.5.1) |

Removed in 0.6.0 at the owner's request: add-to-cart and sign-in, to keep accounts out of it.
The old `profile/` folder (saved browser session) is no longer used and can be deleted.
Not done yet: mobile app notifications.

## Running it

Needs Python 3.10 or newer. The first run installs everything into `.venv` (a few minutes).

Linux:

```bash
./run.sh
```

Windows (install Python from python.org first):

```bat
run.bat
```

This opens the UI at http://127.0.0.1:8765, reachable only from your own computer. Set your
criteria, press **Save criteria**, then **Start scanning**. Criteria are locked while it runs.
Closing the last MStool tab stops the tool, including a running scan, so keep it open during long
tests. Starting it again while it is running closes the old copy first. Activity and matching deals
are kept in `logs/history.json` across scans and restarts (delete that file to start over).

For the terminal only: `./run.sh scan` (`--minutes 30` stops by itself).

## Sharing and updates

The repository has to be **public**, so the other person needs no GitHub account or git.

1. Commit and push to GitHub.
2. Run `python3 package.py` and send `dist/MStool.zip`.
3. They unzip it, install Python 3.10+ and run `run.bat` (or `sh run.sh`).

The UI shows the version and checks GitHub every 60 seconds (or on **Check now**). When it finds an
updated version it says so and enables the **Update** button.
**Update** (only while idle) installs the latest pushed commit and restarts. `config.json`
and `logs/` are kept; hand edits to program files are overwritten. Files you delete from the
repository stay behind in an unzipped copy.

Every push reaches them when they press Update, so push only what works. Anyone who can push to the
repository can run code on their computer: turn on two-factor sign-in on GitHub.

In a git clone the same button does a fast-forward pull instead.

## Settings

The first run creates `config.json`, which the UI edits. Settings stay fixed during a scan.

| Setting | Meaning |
|---|---|
| `filters.include` | Words to look for, e.g. `["AK-47", "Knife"]`. Empty means everything |
| `filters.exclude` | Words to avoid. Matched against the item type and name |
| `filters.min_discount`, `max_discount` | Wanted discount range in percent |
| `filters.min_price`, `max_price` | Price range in euro |
| `skinbaron.sort` | `BP` best deals (as in the diagram) or `NF` newest first |
| `skinbaron.poll_seconds` | How often to read the listing. Never below 30 |
| `filters.review_margin` | Near misses to flag for review, in discount points. `0` turns it off |
| `skinbaron.pages`, `depth` | Pages per read (1 to 5) and how deep to rotate (up to 100) |
| `skinport.market_list`, `best` | Read the whole market every 5 minutes; how many of the biggest discounts to show (up to 500) |
| `marketcsgo.every_seconds`, `best` | How often to read its whole price list (never below 60); biggest discounts to show |
| `avan.every_seconds`, `pages`, `depth` | How often; pages per read (56 items each); how deep to rotate (up to 50) |
| `tradeit.every_seconds`, `pages`, `depth` | How often; pages per read (up to 200 items each); how deep to rotate |
| `steam.enabled` | Check every green deal against Steam |
| `steam.window` | Steam average to use: `24h` (default), `7d` or `30d`; a missing one falls back to the next longer |
| `steam.reject_percent` | Remove the deal if the Steam average is at least this much below the site's price (20) |

"Discount" is measured against the Steam price SkinBaron shows, and against Skinport's suggested
price. The two are not the same yardstick. Avan shows its own Steam price; market.csgo and Tradeit
show none, so theirs is against Skinport's suggested price. The Steam check is a separate, stricter step.

## Steam price check

- Reads [csgotrader's Steam price file](https://prices.csgotrader.app/latest/steam.json): free, no
  key, about 49,000 items with Steam averages over 24 hours, 7 days and 30 days, in dollars
  (converted with the European Central Bank rate). Read once an hour; every waiting deal is judged at once.
- The owner asked for the average of the last 10 Steam sales. Steam's own pages and price endpoint
  answered this tool with 429 (2026-12-17, also after a 10-minute pause), so this is the substitute.
  It has no sales counts: a rarely sold item can rest on one sale.
- It is a third party's file: refreshed hourly to daily (a sudden move may not show yet), and it
  could change, move or stop. No usage terms were found. If it cannot be loaded, deals stay "checking"
  and the tool retries every 5 minutes.
- A rejected deal disappears from the activity and table and is written to
  `logs/blacklist.json`, so that listing never comes back. A cheaper relisting is a new deal.
- Not checked, and kept: any Doppler and items missing from the file.
- Checks run only while scanning, and only on green deals.
- Two checks against Steam's own median (2026-12-18) differed by about 5% and 10% from this file.
- Untried alternatives: Playwright on Steam's listing page (could give the last 10 sales, but is
  automation Steam forbids), paid price APIs (SteamWebAPI from $15 a month, others more).

## Reading the Activity list

- **Deal** (green): meets all your criteria.
- **Review** (amber): a wanted item that narrowly misses: discount up to `review_margin` points short
  or above your maximum, or price within 10% outside your range. Not checked against Steam.
- **Open** goes to the item. **Only deals and review** hides everything else.

## Data test

Every deal, rejection and error goes to `logs/events.jsonl`. When a matching Skinport item sells, the
log records how many seconds it lasted (only while the scan keeps running). Run it for a week and
look at: how often the sites refused us, and how quickly good deals disappear.

## Known limits

- SkinBaron is read from an undocumented address that can change. Each read takes page 1 plus the
  next deeper pages (`skinbaron.pages`, `skinbaron.depth`). The public list goes past page 150, so
  the default depth of 30 covers only its top part.
- market.csgo: its whole list is read; only the best `best` matches are shown. A few hundred
  items have no Skinport price to compare with and can never match. Link goes to a name search.
- Avan.Market: most profitable first, but its list stops at 50 pages (2,800 of about 15,000 items
  in the test). Its price filter is loose; the tool filters again itself.
- Tradeit: entries are groups; the price is the group's cash (`storePrice`) "from" price.
- Avan and Tradeit price in dollars, converted with the European Central Bank's daily rate. The
  site's own euro price can differ by several percent.
- The three newer lists are undocumented (market.csgo's price file aside) and can change.
- A SkinBaron entry can group several offers; the tool looks at the lowest price.
- Skinport: the live feed comes in bursts and shows new listings only. The item list covers the
  whole market, one cheapest price per item; only the best `skinport.best` matches are listed.
- Float, stickers, patterns, trade locks and payment fees are not taken into account.
- The activity and deal table keep the latest 1000 deals.
- Nothing has been run for longer than a few minutes.

## Markets looked at on 2026-12-17

| Site | Result |
|---|---|
| [market.csgo](https://market.csgo.com) | Added: price list `/api/v2/prices/EUR.json` |
| [Avan.Market](https://avan.market) | Added: catalog JSON. No terms page found |
| [Tradeit.gg](https://tradeit.gg) | Added: store inventory JSON. No bot clause seen in a keyword look at its [terms](https://tradeit.gg/tos) |
| [DMarket](https://dmarket.com) | Not added: needs an account API key |
| SkinsMonkey | Left out: its server answers "Please do not scrape the inventory" and threatens suspension; robots.txt disallows `/api` |
| CSFloat | Left out: listings need a sign-in, and its terms ban bots |
| CS.MONEY | Left out: terms ban automated access; bot check seen earlier |

## Research findings (2026-12-16)

From public docs, terms and single test requests. Check again before relying on them.

| Site | Data | Automation rules | Cart hold | Verdict |
|---|---|---|---|---|
| SkinBaron | [API](https://skinbaron.de/misc/apidoc) with key; page JSON | No bot clause found | 15 min ([terms](https://skinbaron.de/en/tos)) | Best for holding |
| Skinport | [Live feed](https://docs.skinport.com/websocket/sale-feed), REST API | No bot clause found in a keyword check | None in cart ([2021 guide](https://skinport.com/blog/how-to-buy-skins-on-skinport)); [reserved once payment starts](https://skinport.com/faq) | Best for scanning |
| CSFloat | API with login or key | [Bans bots and scraping](https://csfloat.com/legal/terms-of-service) | Unconfirmed | Ask them first |
| CS.MONEY | No public API found; page returned a Cloudflare check | [Bans automated access](https://cs.money/tos/) (from a search excerpt) | Unconfirmed | Leave out |
| SkinsMonkey | No public API found | No bot clause found; bans VPNs and proxies, mentions "utility program" | Unconfirmed | Item-for-item trades, low priority |
| Steam | Refuses scripted requests (429); prices come from csgotrader's file | [Bans all scripts and bots](https://store.steampowered.com/subscriber_agreement/) | Not needed | Anonymous only, never with an account |

- **SkinBaron API:** endpoints include `Search`, `NewestItems`, `BestDeals`, `BuyItems` (spends account
  balance) and `GetNewestSales30Days`. No add-to-cart call. Sources differ on whether a key needs
  approval ([API page](https://skinbaron.de/en/sbapi)). `Search` returns no reference price.
- **Skinport API:** `/v1/items` and `/v1/sales/history` allow 8 requests per 5 minutes combined.
  Sales history could replace the Steam price check.
- **CSFloat:** an unofficial `POST /api/v1/listings/buy` exists in third-party clients only.
- **Bot detection:** IP and User-Agent are only part of it; also connection fingerprint, browser
  checks, request behaviour and account activity. Each site's Cloudflare rules are not visible.
- **AI is not needed:** matching and clicking are plain rules.

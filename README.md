# MStool (market scanning tool)

Watches CS2 skin markets for deals that match your criteria and, on SkinBaron, can try to put
them in your cart. It is meant to scan, hold and notify. This is an early, technical first step.

## Status

| Part | SkinBaron | Skinport |
|---|---|---|
| Reading deals | Works (tested 2026-12-16, Linux) | Live feed works (tested 2026-12-16, Linux) |
| Sign-in | Written, **not tested** with a real account | Written, **not tested** |
| Web UI | Start, stop, criteria and results work (tested on Linux) | Same |
| Holding an item | Written, **never tried on the real site** | Not possible: the cart does not reserve |

Not done yet: mobile app notifications, the price check from step 4 of the diagram, other markets.
**Windows has not been tested.**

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

The **Sign in** panel shows whether SkinBaron is signed in. It is checked while the sign-in window
is open, on **Check sign-in now**, and every 10 minutes during a scan with holding on. Nothing is
held while signed out.

Sign in with the UI buttons, or from the terminal (a browser window opens; you log in yourself, the tool never sees the password):

```bash
./run.sh login skinbaron
```

## Sharing and updates

The repository has to be **public**, so the other person needs no GitHub account or git.

1. Commit and push to GitHub.
2. Run `python3 package.py` and send `dist/MStool.zip`.
3. They unzip it, install Python 3.10+ and run `run.bat` (or `sh run.sh`).

The UI shows the version and checks GitHub every 60 seconds (or on **Check now**). When it finds an
updated version it says so and enables the **Update** button.
**Update** (only while idle) installs the latest pushed commit and restarts. `config.json`, `profile/`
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
| `skinport.market_list`, `best` | Read the whole market every 5 minutes; how many of the biggest discounts to show |
| `hold.enabled` | Off by default. Turn on only after testing by hand (below) |
| `hold.max_active` | Most items held at once (up to 5) |

"Discount" is measured against the Steam price SkinBaron shows, and against Skinport's suggested
price. The two are not the same yardstick.

## Before turning on holding

1. Sign in with `login skinbaron`.
2. Add a cheap item to the cart by hand. Check from a second account that it cannot be bought.
3. Check it is released after 15 minutes.
4. Set `hold.enabled` to `true` and watch the first few holds in the browser window.

The tool clicks "Add to cart" only when the price next to the button equals the price it found.
Otherwise it leaves the page open for you. It never pays.

If Cloudflare shows a check, the tool waits for you to clear it. It does not try to get around it.

## Reading the Activity list

- **Deal** (green): meets all your criteria.
- **Review** (amber): a wanted item that narrowly misses: discount up to `review_margin` points short
  or above your maximum, or price within 10% outside your range. Never held.
- **Open** goes to the item. **Only deals and review** hides everything else.

## Data test

Every deal, hold and error goes to `logs/events.jsonl`. When a matching Skinport item sells, the
log records how many seconds it lasted (only while the scan keeps running). Run it for a week and
look at: how often the sites refused us, and how quickly good deals disappear.

## Known limits

- SkinBaron is read from an undocumented address that can change. Each read takes page 1 plus the
  next deeper pages (`skinbaron.pages`, `skinbaron.depth`), so wide coverage takes several minutes
  and may still miss items. The official API with a key is the proper fix.
- Skinport: the live feed shows new listings; the official item list (every 5 minutes) covers the
  whole market, one cheapest price per item, and the best `skinport.best` matches are shown.
- A SkinBaron entry can group several offers; the tool looks at the lowest price.
- Cloudflare challenged SkinBaron offer pages during research, so holding may need a person.
- Nothing has been run for longer than a couple of minutes.

## Research findings (2026-12-16)

From public docs, terms and single test requests. Check again before relying on them.

| Site | Data | Automation rules | Cart hold | Verdict |
|---|---|---|---|---|
| SkinBaron | [API](https://skinbaron.de/misc/apidoc) with key; page JSON | No bot clause found | 15 min ([terms](https://skinbaron.de/en/tos)) | Best for holding |
| Skinport | [Live feed](https://docs.skinport.com/websocket/sale-feed), REST API | No bot clause found in a keyword check | None in cart ([2021 guide](https://skinport.com/blog/how-to-buy-skins-on-skinport)); [reserved once payment starts](https://skinport.com/faq) | Best for scanning |
| CSFloat | API with login or key | [Bans bots and scraping](https://csfloat.com/legal/terms-of-service) | Unconfirmed | Ask them first |
| CS.MONEY | No public API found; page returned a Cloudflare check | [Bans automated access](https://cs.money/tos/) (from a search excerpt) | Unconfirmed | Leave out |
| SkinsMonkey | No public API found | No bot clause found; bans VPNs and proxies, mentions "utility program" | Unconfirmed | Item-for-item trades, low priority |
| Steam | Unofficial price endpoint | [Bans all scripts and bots](https://store.steampowered.com/subscriber_agreement/) | Not needed | Do not automate with a real account |

- **SkinBaron API:** endpoints include `Search`, `NewestItems`, `BestDeals`, `BuyItems` (spends account
  balance) and `GetNewestSales30Days`. No add-to-cart call. Sources differ on whether a key needs
  approval ([API page](https://skinbaron.de/en/sbapi)). `Search` returns no reference price.
- **Skinport API:** `/v1/items` and `/v1/sales/history` allow 8 requests per 5 minutes combined.
  Sales history could replace the Steam price check.
- **CSFloat:** an unofficial `POST /api/v1/listings/buy` exists in third-party clients only.
- **Bot detection:** IP and User-Agent are only part of it; also connection fingerprint, browser
  checks, request behaviour and account activity. Each site's Cloudflare rules are not visible.
- **AI is not needed:** matching and clicking are plain rules.

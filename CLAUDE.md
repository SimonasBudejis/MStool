# MStool

CS2 skin deal scanner for Linux and Windows. Status, settings and research
findings: `README.md` (keep it current when behaviour or findings change).

On every version bump, add an entry to the "What's new" list in `mstool/ui.html`.

## Commands

- Run the UI: `./run.sh` (Windows: `run.bat`). Terminal only: `./run.sh scan --minutes 2`
- Test: `.venv/bin/python -m unittest tests.test_core tests.test_updater`

## Layout

- `mstool/__main__.py` command line. `mstool/scanner.py` scan loop and Steam check.
- `mstool/ui.py` local server (127.0.0.1 only, Host and `X-MStool` header checks), `ui.html` page.
  Keep those checks, and render site data with `textContent`. It stops when the last page leaves
  (`/api/bye` plus polling) and a new launch replaces a running one (`/api/quit`).
- History lives in `logs/history.json`, written by `Scanner`; an item already there is not reported
  again. `logs/blacklist.json` holds deals the Steam check rejected, for good.
- `mstool/skinbaron.py` polls the public listing JSON. `mstool/skinport.py` live sale feed and item
  list. `mstool/markets.py` market.csgo, Avan.Market, Tradeit.
- `mstool/updater.py` version check and self-update (GitHub zip, or git in a clone). `package.py`
  builds the zip to share. `mstool/commit.txt` is filled by `export-subst`; leave it as is.
- `mstool/deals.py` Deal and filters. `mstool/steam.py` Steam prices from csgotrader's file.
- `config.example.json` holds the defaults and defines the allowed settings.

## Current scope

Scraping SkinBaron, Skinport, market.csgo, Avan.Market and Tradeit, plus the Steam price check. No add-to-cart and no sign-in (owner,
2026-12-17: do not risk accounts). Deferred: mobile app and notifications, DMarket (needs a key). Not to be
scraped: CSFloat, CS.MONEY, SkinsMonkey (they forbid it).

## Rules

- No bot-detection evasion: no stealth plugins, fingerprint spoofing, proxy rotation or CAPTCHA
  solving. On 403/429/challenge, back off and log it.
- No account sign-in of any kind, and no buying or payment.
- Do not load real sites in tests; use fixtures.

## Findings that shape the code

- When adding or changing a reader, audit it live: entries sent against entries kept, why any are
  dropped, and one price against the site's own page. Fixtures alone missed SkinBaron's bug.
- Tradeit: cash price is `storePrice` (USD cents); `price` is the trade value, and its price filter
  uses that. Avan: `sort=5` is most profitable; with `currency=1` both prices are USD.
- On Windows the `mstool` folder can arrive as `MStool`, and Python then reports "No module named
  mstool". `run.bat` sets `PYTHONCASEOK=1`; keep it.
- Skinport's feed needs `serializer="msgpack"` and `timestamp_requests=False` (per its docs);
  without the second, Cloudflare returns 403. Prices are in cents. Carted items are not reserved.
- SkinBaron entries are either one offer (price in `singleOffer.itemPrice`, wear and StatTrak
  apart from the name) or a group (`lowestPrice`). Reading only `lowestPrice` lost most offers.
- Steam itself answers this tool with 429 (priceoverview and listing pages, 2026-12-17/18). Do not
  imitate a browser to get past it. Prices come from `prices.csgotrader.app/latest/steam.json`
  (dollars; 24h/7d/30d averages; gzip; names are Steam market names).
- SkinBaron's public listing pages with `page=` (60 offers a page) and filters with `plb`/`pub`.
  Skinport `/v1/items` is the whole market, unpaginated, needs brotli.
- `str=` returned nothing for a skin name, so word filtering stays on our side. The API with a key is the next step.

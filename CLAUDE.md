# MStool

CS2 skin deal scanner for Linux and Windows. Status, settings and research
findings: `README.md` (keep it current when behaviour or findings change).

## Commands

- Run the UI: `./run.sh` (Windows: `run.bat`). Terminal only: `./run.sh scan --minutes 2`
- Sign in: `./run.sh login skinbaron`
- Test: `.venv/bin/python -m unittest tests.test_core tests.test_updater`

## Layout

- `mstool/__main__.py` command line. `mstool/scanner.py` scan loop; a Browser is used only by the
  thread that created it.
- `mstool/ui.py` local server (127.0.0.1 only, Host and `X-MStool` header checks), `ui.html` page.
  Keep those checks, and render site data with `textContent`. It stops when the last page leaves
  (`/api/bye` plus polling) and a new launch replaces a running one (`/api/quit`).
- History lives in `logs/history.json`, written by `Scanner`; an item already there is not reported
  again.
- `mstool/skinbaron.py` polls the public listing JSON. `mstool/skinport.py` live sale feed.
- `mstool/updater.py` version check and self-update (GitHub zip, or git in a clone). `package.py`
  builds the zip to share. `mstool/commit.txt` is filled by `export-subst`; leave it as is.
- `mstool/deals.py` Deal and filters. `mstool/browser.py` sign-in and cart hold.
- `config.example.json` holds the defaults and defines the allowed settings.

## Current scope

Scraping, sign-in and holding on SkinBaron and Skinport only. Deferred by the owner: mobile app
and notifications, price check (diagram step 4), CSFloat, CS.MONEY, SkinsMonkey.

## Rules

- No bot-detection evasion: no stealth plugins, fingerprint spoofing, proxy rotation or CAPTCHA
  solving. On 403/429/challenge, back off and log it.
- No automatic buying or payment. Holding stays opt-in and capped; never re-hold an expired item.
- Never store or print passwords or API keys. `profile/` holds a live session: never commit it.
- Do not load real sites in tests; use fixtures.

## Findings that shape the code

- On Windows the `mstool` folder can arrive as `MStool`, and Python then reports "No module named
  mstool". `run.bat` sets `PYTHONCASEOK=1`; keep it.
- Skinport's feed needs `serializer="msgpack"` and `timestamp_requests=False` (per its docs);
  without the second, Cloudflare returns 403. Prices are in cents. Carted items are not reserved.
- SkinBaron sign-in: `/api/v2/Authentication/LoginCheck` returns `loggedIn`, asked from a page in
  the saved profile; last answer is kept in `logs/auth.json`.
- SkinBaron carts hold for 15 minutes (terms of service). No cart API. Offer pages showed a
  Cloudflare check in research. The add-to-cart selector is unverified against the real page.
- SkinBaron's public listing pages with `page=` (60 offers a page) and filters with `plb`/`pub`.
  Skinport `/v1/items` is the whole market, unpaginated, needs brotli.
- `str=` returned nothing for a skin name, so word filtering stays on our side. The API with a key is the next step.

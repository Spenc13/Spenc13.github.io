# Bye Boo — Hibu website lead scanner

Finds home-service businesses (roofers, plumbers, HVAC, tree services, electricians first)
whose websites are built or hosted by Hibu, checks Yellow Book USA ads, traffic and Google
reviews, and writes each lead to one Google Sheet for a daily call list.

## Quick start (Windows)

Double-click **`start-byeboo.bat`** in the `bye-boo` folder. The first run installs everything and
opens `.env` in Notepad for your keys; run it again and Bye Boo opens at http://127.0.0.1:8765.

**Updates are automatic.** Each start checks GitHub for a newer Bye Boo; when there is one it
downloads it and replaces the program files, keeping `.env`, `data/`, `output/` and `logs/`.
With no internet it just starts the version you have. (`run.ps1` does the work.)

## Setup (Windows, by hand)

```
cd bye-boo
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
py -m playwright install chromium
copy .env.example .env
```

Fill in `.env` (it is git-ignored, never commit it):

| Key | What |
|---|---|
| `DATAFORSEO_LOGIN` / `DATAFORSEO_PASSWORD` | Hibu search (Google and Bing results) and traffic estimates |
| `GOOGLE_PLACES_API_KEY` | review counts and "Every business" discovery (Places API **(New)** must be enabled) |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | full path to the service-account JSON (keep it outside the repo) |
| `GOOGLE_SHEET_ID` | the ID in the sheet URL; share the sheet with the service account's email as Editor |

## The interface

```
py -m byeboo ui
```

Opens Bye Boo in your browser at http://127.0.0.1:8765 (this computer only). The hero video plays
when the app first opens (Skip intro, or Esc). Tabs: **Leads**, **Hot Leads**, **Ads Running**,
**Scan Review** (approve or discard results before they reach your leads and Google Sheet),
**Run Scan** (Hibu search or every business, for trades + cities, with a random-city picker by
time zone and city size; or specific websites you already know; live progress log)
and **Settings** (limits and connection checks). The first 5 columns stay frozen; click a row for
the detail drawer; call status and notes save to `data/store.json` (git-ignored) and, when the
sheet is connected, to its **Call Tracking** tab a few seconds after each change. The app is the
source of truth for that tab: change call status and notes in the app, not in the sheet.
"Sample workspace" shows fictional data, and is all you get when the page is opened without the
server running.

## Finding Hibu sites

Run Scan has two ways to find businesses:

- **Hibu search** (default): searches Google and Bing through DataForSEO's SERP API for text that
  Hibu sites carry, for each trade and city, then fingerprint-checks every result. Only sites with
  2+ strong signals count as matches. The default searches are
  `"Here's what our satisfied customers are saying..." "{trade}" "{city}"` (the phrase is on all 10
  known Hibu test sites) and `"By Hibu Websites" "{trade}" "{city}"` (visible on only a few), which
  become e.g. `"Here's what our satisfied customers are saying..." "Roofing" "Charlotte"`. Edit them
  in the Search phrases box: one search per line, Google syntax, with `{trade}` (Roofing),
  `{city}` (Charlotte) and `{state}` (NC) filled in. Each search
  costs a fraction of a cent of DataForSEO balance; the log shows the total.
- **Every business**: pulls up to 60 businesses per city from Google Places and checks each site.
  Most won't be Hibu.

Every scan saves `output/scan-report-*.csv` listing each site checked, how it was found, whether
it loaded, which Hibu signals matched, and whether the page really contains the search phrase
(`has_search_phrase`), and whether it is in the state you searched (`in_searched_state`). When a
city is entered with its state ("Cary, NC"), sites whose address is in another state are dropped
from the matches (and listed in the log). For more results, add a statewide search such as
`"Here's what our satisfied customers are saying" "{trade}" "{state}"`: it runs once per state
and pulls up to 100 results per engine. If none of the sites contain the phrase, the search
engine ignored the quotes; Bing often does this.
Google searches ask DataForSEO to unwrap Google's `google.com/goto` links (`resolve_goto_urls`),
which can make each Google search take up to a few minutes.

## Commands

```
py -m byeboo test                                  # fingerprint rules vs the known lists
py -m byeboo search --trade roofer --city "Charlotte, NC" --city "Gastonia, NC"   # Hibu search
py -m byeboo discover --trade roofer --city "Charlotte, NC" --city "Greenville, SC"
py -m byeboo scan example.com other.com            # full scan of specific domains
py -m byeboo write output\discover-YYYYMMDD-HHMMSS.json   # after you review the results
```

`scan`, `search` and `discover` never touch the sheet. They save `output/*.json` and `.csv` for review;
`write` pushes a reviewed file (Hibu matches only, unless `--include-non-hibu`).
Add `--no-ads` to skip the Ads Transparency checks.

## How each field is produced

- **Hibu fingerprint** (`byeboo/fingerprint.py`): seven strong signals ((le-)cdn.hibuwebsites.com,
  static-res-cdn.websites.hibu.com, budurl.com/hibu* footer links, /hibu-video-splash or
  /hibu-eng-menu paths, "By Hibu Websites" byline, Hibu's reports.hibu.com call-tracking script, and the search phrase "Here's what our
  satisfied customers are saying"). A match needs 2+, so the phrase alone is listed as 1 signal.
  The other review-page phrases are weak signals. Confidence: high = 3+ strong, or 2 strong + a phrase; medium = 2 strong; low = 1 strong
  (recorded, not a match).
- **Hibu since**: the Internet Archive's snapshots are searched for the first one carrying Hibu
  markers. The start date falls between the last non-Hibu and first Hibu snapshot. Dated image
  filenames, the copyright year and the first Yellow Book ad date are shown as hints only.
- **Yellow Book ads**: the Ads Transparency domain page loaded in Playwright, results read once
  loaded; 5–10 s between domains. A CAPTCHA/block stops ad checks for the rest of the run and is
  logged in `logs/byeboo.log`. Kept as its own field (ads ≠ proof of a Hibu client).
- **Own ads** (switch on Run Scan, on by default): every other advertiser on the same domain page,
  plus an advertiser-name search for the business name (US advertisers whose name matches after
  dropping Inc/LLC/punctuation). Matches by name are labelled "check it is the same business".
  Records yes/no, ad count, first and last shown (any time, so past ads count), and the
  advertisers found. The price band still uses Yellow Book ads only, as written.
- **Traffic**: DataForSEO Labs domain overview (estimated monthly organic visits). With no data it
  falls back to a *public-signal estimate* (low/moderate, with reasons) — never a number.
  Bands: low ≤ `TRAFFIC_LOW_MAX` (200), medium ≤ `TRAFFIC_MEDIUM_MAX` (1000).
- **Reviews**: Google Places API Text Search by name + city; matched by website, then phone, then
  name+city. No match = blank count + flag. Google Maps is never scraped.
- **Phones**: every number on the homepage in page order; the first is labelled the likely Hibu
  tracking number; numbers found on more than one business are flagged.
- **Owner**: only from explicit wording on about/contact/footer ("owned and operated by …",
  "Jane Smith, Owner"). Blank otherwise.
- **Price band** (`byeboo/pricing.py`): the confirmed rules, applied as written, rule shown in notes.
- **Sheet**: master `Leads` tab (append), `Hot Leads` (Hibu high/medium + low traffic),
  `Ads Running` (Yellow Book ads or own ads), `Call Tracking` (business, domain, city, phone to call,
  call status, notes, last updated; callbacks first). Dedupe by domain and phone; two businesses sharing a domain or
  phone are merged into one orange row with a merge note.

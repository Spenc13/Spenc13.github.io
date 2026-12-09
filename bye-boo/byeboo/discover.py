"""Find candidate business websites with the Google Places API (Text Search, official)."""
import re

from . import config, fetch, log, reviews

LOG = log.get("discover")
SKIP_HOSTS = re.compile(r"facebook|yelp|angi|homeadvisor|google|instagram|linkedin|nextdoor|bbb\.org|thumbtack|"
                        r"houzz|yellowpages|porch|homedepot|lowes|wix\.com|godaddysites|square\.site")
TRADE_LABEL = {"roof": "Roofing", "plumb": "Plumbing", "hvac": "HVAC", "heating": "HVAC", "air": "HVAC",
               "tree": "Tree Service", "electric": "Electrical"}


def _trade_label(q):
    for k, v in TRADE_LABEL.items():
        if k in q.lower():
            return v
    return q.title()


def places_candidates(trade, cities, max_per_city=60):
    if not config.PLACES_KEY:
        raise SystemExit("GOOGLE_PLACES_API_KEY is not set in .env")
    seen, out = set(), []
    for city in cities:
        token, n = None, 0
        while n < max_per_city:
            data = reviews.text_search(f"{trade} in {city}", token)
            for p in data.get("places", []):
                n += 1
                url = p.get("websiteUri")
                if not url:
                    continue
                d = fetch.normalize_domain(url)
                if d in seen or SKIP_HOSTS.search(d):
                    continue
                seen.add(d)
                m = re.search(r",\s*([^,]+),\s*([A-Z]{2})\s+\d{5}", p.get("formattedAddress", ""))
                out.append((d, {
                    "name": p.get("displayName", {}).get("text", ""),
                    "city": m.group(1) if m else city.split(",")[0].strip(),
                    "state": m.group(2) if m else (city.split(",")[1].strip() if "," in city else ""),
                    "trade": _trade_label(trade),
                }))
            token = data.get("nextPageToken")
            if not token:
                break
        LOG.info("%s in %s: %d with websites so far", trade, city, len(out))
    return out


# ---------------- Hibu search (DataForSEO SERP API: Google and Bing results) ----------------
# Instead of pulling every business in a city and hoping a few are Hibu, search the web for
# text that only Hibu sites carry, then confirm each result with the fingerprint check.
SERP_URL = "https://api.dataforseo.com/v3/serp/{engine}/organic/live/regular"
# "what our satisfied customers are saying" is on every known Hibu site we tested (10 of 10);
# the "By Hibu Websites" byline is visible on only a few, so it is the second search.
DEFAULT_SEARCHES = [
    '"what our satisfied customers are saying" {trade} {city}',
    '"By Hibu Websites" {trade} {city}',
]
SEARCH_TERM = {"roofer": "roofing", "plumber": "plumbing", "hvac contractor": "HVAC",
               "electrician": "electrical", "tree service": "tree service"}
NOT_A_BUSINESS = re.compile(r"(^|\.)(hibu|hibuwebsites|yext|mapquest|manta|chamberofcommerce|buildzoom|"
                            r"bizapedia|dexknows|superpages|citysearch|merchantcircle|alignable|zoominfo|"
                            r"glassdoor|indeed|reddit|youtube|pinterest|twitter|x|tiktok|wikipedia|"
                            r"birdeye|trustpilot|expertise|threebestrated|networx|fixr|homeguide|"
                            r"bing|yahoo|duckduckgo|apple|amazon)\.", re.I)


def search_term(trade):
    return SEARCH_TERM.get(trade.strip().lower(), trade.strip())


def build_queries(templates, trades, cities):
    """Fill {trade}, {city} and {state} into each search. A search without {city}
    or {state} runs once per trade instead of once per city."""
    out, seen = [], set()
    for tpl in templates:
        tpl = tpl.strip()
        if not tpl:
            continue
        per_city = "{city}" in tpl or "{state}" in tpl
        for t in (trades or [""]) if "{trade}" in tpl else [""]:
            for c in (cities or [""]) if per_city else [""]:
                city, _, state = c.partition(",")
                q = tpl.format(trade=search_term(t), city=c.strip(), state=state.strip() or city.strip())
                q = " ".join(q.split())
                if q not in seen:
                    seen.add(q)
                    out.append((q, t, c.strip()))
    return out


def serp(query, engine="google", depth=100):
    """One live search. Returns (result urls with titles, cost in USD)."""
    import requests
    if not (config.DATAFORSEO_LOGIN and config.DATAFORSEO_PASSWORD):
        raise SystemExit("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set in .env")
    r = requests.post(SERP_URL.format(engine=engine), timeout=90,
                      auth=(config.DATAFORSEO_LOGIN, config.DATAFORSEO_PASSWORD),
                      json=[{"keyword": query, "location_code": 2840, "language_code": "en", "depth": depth}])
    r.raise_for_status()
    body = r.json()
    if body.get("status_code") != 20000:
        raise RuntimeError(body.get("status_message", "DataForSEO error"))
    task = (body.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        raise RuntimeError(task.get("status_message", "DataForSEO error"))
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    hits = [(i.get("url") or "", i.get("title") or "") for i in items if i.get("type") == "organic"]
    return hits, float(task.get("cost") or 0)


def search_candidates(templates, trades, cities, engines=("google", "bing"), say=None):
    """Runs every search on every engine and returns ([(domain, hint)], summary dict).
    say(msg) gets one progress line per search."""
    say = say or LOG.info
    queries = build_queries(templates, trades, cities)
    seen, out, cost, failed = set(), [], 0.0, 0
    for q, trade, city in queries:
        for eng in engines:
            try:
                hits, c = serp(q, eng)
            except SystemExit:
                raise
            except Exception as e:  # noqa: BLE001
                if "401" in str(e):
                    raise RuntimeError(
                        "DataForSEO refused the login (401 Unauthorized). In .env, DATAFORSEO_LOGIN must be the "
                        "email you sign in with and DATAFORSEO_PASSWORD must be the API password shown at "
                        "https://app.dataforseo.com/api-access (not your website password).") from e
                failed += 1
                say(f"  {eng}: {q}  -> search failed: {e}")
                if failed >= 3 and not out:
                    raise RuntimeError(f"DataForSEO searches keep failing ({e}). Check DATAFORSEO_LOGIN, "
                                       "DATAFORSEO_PASSWORD and your account balance.") from e
                continue
            cost += c
            new = 0
            for url, title in hits:
                d = fetch.normalize_domain(url) if url else ""
                if not d or d in seen or SKIP_HOSTS.search(d) or NOT_A_BUSINESS.search(d):
                    continue
                seen.add(d)
                new += 1
                hint = {"found_by": f"{eng}: {q}"}
                if trade:
                    hint["trade"] = _trade_label(trade)
                out.append((d, hint))
            say(f"  {eng}: {q}  -> {len(hits)} results, {new} new websites")
    return out, {"searches": len(queries) * len(engines), "failed": failed, "cost": round(cost, 4)}

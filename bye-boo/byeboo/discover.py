"""Find candidate business websites with the Google Places API (Text Search, official)."""
import re

from . import config, fetch, log, reviews

LOG = log.get("discover")
# whole domain labels only, so a roofer at e.g. porchroofing.com is not skipped
SKIP_HOSTS = re.compile(r"(^|\.)(facebook|yelp|angi|homeadvisor|google|instagram|linkedin|nextdoor|bbb|thumbtack|"
                        r"houzz|yellowpages|porch|homedepot|lowes|wixsite|godaddysites|square)\.")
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
# The user's search, typed the way they run it in Google: every term in its own quotes.
# The phrase is on every known Hibu site we tested (10 of 10); the "By Hibu Websites" byline
# is visible on only a few, so it is the second search.
DEFAULT_SEARCHES = [
    '"Here\'s what our satisfied customers are saying..." "{trade}" "{city}"',
    '"By Hibu Websites" "{trade}" "{city}"',
]
SEARCH_TERM = {"roofer": "Roofing", "plumber": "Plumbing", "hvac contractor": "HVAC",
               "electrician": "Electrical", "tree service": "Tree Service"}
NOT_A_BUSINESS = re.compile(r"(^|\.)(hibu|hibuwebsites|yext|mapquest|manta|chamberofcommerce|buildzoom|"
                            r"bizapedia|dexknows|superpages|citysearch|merchantcircle|alignable|zoominfo|"
                            r"glassdoor|indeed|reddit|youtube|pinterest|twitter|x|tiktok|wikipedia|"
                            r"birdeye|trustpilot|expertise|threebestrated|networx|fixr|homeguide|"
                            r"bing|yahoo|duckduckgo|apple|amazon)\.", re.I)


def search_term(trade):
    return SEARCH_TERM.get(trade.strip().lower(), trade.strip())


def build_queries(templates, trades, cities):
    """Fill {trade}, {city} (the city name, e.g. Charlotte) and {state} (e.g. NC) into each
    search. A search without {city} or {state} runs once per trade instead of once per city."""
    out, seen = [], set()
    for tpl in templates:
        tpl = tpl.strip()
        if not tpl:
            continue
        per_city = "{city}" in tpl or "{state}" in tpl
        for t in (trades or [""]) if "{trade}" in tpl else [""]:
            for c in (cities or [""]) if per_city else [""]:
                city, _, state = c.partition(",")
                q = tpl.format(trade=search_term(t), city=city.strip(), state=state.strip())
                q = " ".join(q.split())
                if q not in seen:
                    seen.add(q)
                    out.append((q, t, c.strip()))
    return out


class Cancelled(Exception):
    """The person pressed Cancel."""


class SerpError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(f"{message} (code {code})")
        self.code = code


# account problems: stop the whole search and say how to fix it
ACCOUNT_CODES = {401: "DataForSEO refused the login (401). DATAFORSEO_LOGIN must be your DataForSEO email and "
                      "DATAFORSEO_PASSWORD the API password from https://app.dataforseo.com/api-access.",
                 40100: "DataForSEO refused the login. DATAFORSEO_LOGIN must be your DataForSEO email and "
                        "DATAFORSEO_PASSWORD the API password from https://app.dataforseo.com/api-access.",
                 402: "DataForSEO says payment is required: add balance at https://app.dataforseo.com/.",
                 40200: "DataForSEO says payment is required: add balance at https://app.dataforseo.com/.",
                 40210: "DataForSEO balance is too low: add funds at https://app.dataforseo.com/.",
                 40104: "DataForSEO needs you to verify your account first at https://app.dataforseo.com/.",
                 40201: "DataForSEO has paused your account; contact support@dataforseo.com.",
                 40203: "DataForSEO's daily cost limit was reached; raise it at https://app.dataforseo.com/api-settings.",
                 40207: "DataForSEO blocks this computer's IP; turn off or edit the IP whitelist at "
                        "https://app.dataforseo.com/api-access."}
NO_RESULTS = 40102        # the search ran and found nothing: normal for an exact phrase in a small town
ENGINE_ERROR = 40101      # Google or Bing itself returned an error for this search


def serp(query, engine="google", depth=100):
    """One live search. Returns (result urls with titles, cost in USD). Raises SerpError."""
    import requests
    if not (config.DATAFORSEO_LOGIN and config.DATAFORSEO_PASSWORD):
        raise SystemExit("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set in .env")
    r = requests.post(SERP_URL.format(engine=engine), timeout=300,
                      auth=(config.DATAFORSEO_LOGIN, config.DATAFORSEO_PASSWORD),
                      json=[dict({"keyword": query, "location_code": 2840, "language_code": "en", "depth": depth},
                                 # Google now hides result links behind google.com/goto?url=<token> wrappers
                                 # that cannot be unwrapped here; resolve_goto_urls has DataForSEO follow
                                 # them (free, up to ~40 s slower). resolve_poisoned_results swaps in the
                                 # real results when Google serves scrapers fake ones. Google only.
                                 **({"resolve_goto_urls": True, "resolve_poisoned_results": True}
                                    if engine == "google" else {}))])
    if r.status_code in (401, 402):
        raise SerpError(r.status_code, f"HTTP {r.status_code}")
    r.raise_for_status()
    body = r.json()
    if body.get("status_code") != 20000:
        raise SerpError(body.get("status_code"), body.get("status_message", "DataForSEO error"))
    task = (body.get("tasks") or [{}])[0]
    code = task.get("status_code")
    if code == NO_RESULTS:
        return [], float(task.get("cost") or 0)
    if code != 20000:
        raise SerpError(code, task.get("status_message", "DataForSEO error"))
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    hits = [(result_url(i), i.get("title") or "") for i in items if i.get("type") == "organic"]
    if engine == "google":
        for i in items:
            if i.get("type") == "organic" and _is_google(fetch.normalize_domain(result_url(i) or "x")):
                LOG.warning("unresolved Google result: url=%s domain=%s breadcrumb=%s",
                            (i.get("url") or "")[:200], i.get("domain"), i.get("breadcrumb"))
    return hits, float(task.get("cost") or 0)


def _is_google(host):
    return bool(re.search(r"(^|\.)google\.[a-z.]+$", host or ""))


def result_url(item):
    """The business's own address for one search result. Google now often hands back its own
    redirect links (google.com/goto?url=<token> or google.com/url?q=...), which made every
    result look like google.com. Falls back to the domain or the green address line Google shows
    under the title (the breadcrumb, e.g. "https://www.acmeroofing.com › reviews")."""
    from urllib.parse import parse_qs, urlparse
    url = item.get("url") or ""
    host = urlparse(url).netloc.lower()
    if not _is_google(host):
        return url
    qs = parse_qs(urlparse(url).query)
    for key in ("q", "url", "u", "adurl"):
        v = (qs.get(key) or [""])[0]
        if v.startswith("http"):
            return v
    dom = (item.get("domain") or "").lower()
    if dom and not _is_google(dom.removeprefix("www.")):
        return "https://" + dom
    crumb = (item.get("breadcrumb") or "").strip()
    m = re.match(r"(?:https?://)?([a-z0-9.-]+\.[a-z]{2,})", crumb, re.I)
    if m and not _is_google(m.group(1).lower()):
        return "https://" + m.group(1).lower()
    return url


def _one_search(q, eng):
    """Page 1 (up to 3 tries), then up to 10 pages while results keep filling them.
    Returns (hits or None, cost, error)."""
    import time
    hits, cost, err = None, 0.0, None
    for attempt in range(3):
        if attempt:
            time.sleep(4 * attempt)   # Google/Bing errors (code 40101) usually clear on a retry
        try:
            hits, c = serp(q, eng, 10)
            cost += c
            break
        except SystemExit:
            raise
        except SerpError as e:
            if e.code in ACCOUNT_CODES:
                return None, cost, e
            err = e
        except Exception as e:  # noqa: BLE001  (network trouble)
            err = e
    # more pages only while the last ask came back full: 10, then 50, then 100 results
    for depth, full in ((50, 8), (100, 45)):
        if hits is None or len(hits) < full:
            break
        try:
            more, c = serp(q, eng, depth)
            cost += c
            if len(more) <= len(hits):
                break
            hits = more
        except SystemExit:
            raise
        except SerpError as e:
            if e.code in ACCOUNT_CODES:
                return None, cost, e
            break
        except Exception:  # noqa: BLE001  keep what we have
            break
    return hits, cost, err


def search_candidates(templates, trades, cities, engines=("google", "bing"), say=None, workers=6, stop=None):
    """Runs every search on every engine (several at once) and returns ([(domain, hint)], summary).
    say(msg) gets one progress line per search. A search that fails is skipped; only
    account problems (login, balance) stop everything."""
    import concurrent.futures as cf
    say = say or LOG.info
    jobs = [(q, trade, city, eng) for q, trade, city in build_queries(templates, trades, cities) for eng in engines]
    seen, out, cost, failed = set(), [], 0.0, 0
    ok = {e: 0 for e in engines}
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(_one_search, q, eng): (q, trade, city, eng) for q, trade, city, eng in jobs}
        for f in cf.as_completed(futs):
            if stop and stop():
                for other in futs:
                    other.cancel()
                raise Cancelled()
            q, trade, city, eng = futs[f]
            hits, c, err = f.result()
            cost += c
            if isinstance(err, SerpError) and err.code in ACCOUNT_CODES:
                for other in futs:
                    other.cancel()
                raise RuntimeError(ACCOUNT_CODES[err.code]) from err
            if hits is None:
                failed += 1
                say(f"  {eng}: {q}  -> skipped, search failed: {err}")
                continue
            ok[eng] += 1
            new, dropped, repeat = 0, [], 0
            for url, title in hits:
                d = fetch.normalize_domain(url) if url else ""
                if d in seen:
                    repeat += 1
                    continue
                if not d or SKIP_HOSTS.search(d) or NOT_A_BUSINESS.search(d):
                    if d and d not in dropped:
                        dropped.append(d)
                        if re.search(r"(^|\.)google\.", d):
                            LOG.warning("result still points at Google: %s", url[:300])
                    continue
                seen.add(d)
                new += 1
                hint = {"found_by": f"{eng}: {q}"}
                if trade:
                    hint["trade"] = _trade_label(trade)
                state = city.partition(",")[2].strip()
                if state:   # the searched state, so sites from elsewhere can be dropped after loading
                    hint["want_state"] = state
                out.append((d, hint))
            extra = []
            if repeat:
                extra.append(f"{repeat} already found")
            if dropped:
                extra.append("skipped as directories/not a business: " + ", ".join(dropped))
            say(f"  {eng}: {q}  -> {len(hits)} results, {new} new websites"
                + (f" ({'; '.join(extra)})" if extra else ""))
    if jobs and not any(ok.values()):
        raise RuntimeError("Every search failed. DataForSEO may be having trouble; try again later.")
    return out, {"searches": len(jobs), "failed": failed, "cost": round(cost, 4)}

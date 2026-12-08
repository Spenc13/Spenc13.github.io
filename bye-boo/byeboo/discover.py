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

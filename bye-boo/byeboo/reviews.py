"""Google Business Profile review count via the official Google Places API (New).
No Google Maps scraping. No match -> blank count and a flag."""
import difflib
import re

import requests

from . import config, fetch, log

LOG = log.get("reviews")
URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = "places.id,places.displayName,places.formattedAddress,places.userRatingCount,places.websiteUri,places.nationalPhoneNumber"


def _norm(s):
    s = re.sub(r"\b(llc|inc|co|company|corp|the|and|&)\b", " ", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def text_search(query, page_token=None):
    body = {"textQuery": query, "regionCode": "US"}
    if page_token:
        body["pageToken"] = page_token
    r = requests.post(URL, json=body, timeout=30, headers={
        "X-Goog-Api-Key": config.PLACES_KEY,
        "X-Goog-FieldMask": FIELDS + ",nextPageToken",
    })
    r.raise_for_status()
    return r.json()


def review_count(name, city, state, domain, phones=()):
    if not config.PLACES_KEY:
        return {"review_count": "", "review_source": "", "review_flag": "no Places API key set"}
    query = " ".join(x for x in (name, city, state) if x)
    try:
        places = text_search(query).get("places", [])
    except Exception as e:  # noqa: BLE001
        LOG.warning("Places failed %s: %s", query, e)
        return {"review_count": "", "review_source": "", "review_flag": f"Places API error: {e.__class__.__name__}"}
    best, how = None, ""
    for p in places:
        if p.get("websiteUri") and fetch.normalize_domain(p["websiteUri"]) == domain:
            best, how = p, "website match"
            break
    if not best:
        digits = {re.sub(r"\D", "", x)[-10:] for x in phones}
        for p in places:
            if re.sub(r"\D", "", p.get("nationalPhoneNumber", ""))[-10:] in digits:
                best, how = p, "phone match"
                break
    if not best:
        for p in places:
            sim = difflib.SequenceMatcher(None, _norm(name), _norm(p.get("displayName", {}).get("text"))).ratio()
            in_city = city and city.lower() in (p.get("formattedAddress") or "").lower()
            if sim >= 0.75 and in_city:
                best, how = p, f"name+city match ({sim:.2f})"
                break
    if not best:
        return {"review_count": "", "review_source": "", "review_flag": f"no Places match for '{query}'"}
    return {
        "review_count": best.get("userRatingCount", 0),
        "review_source": f"Google Places API ({how}: {best.get('displayName', {}).get('text', '')})",
        "review_flag": "",
        "places_address": best.get("formattedAddress", ""),
    }

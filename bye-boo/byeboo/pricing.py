"""Price-range band. Thresholds are the user's confirmed rules, applied as written:

  Over $1,500/mo : Hibu site + Yellow Book ads + (more than one Hibu footprint OR multi-page package)
  $500-$1,500/mo : Hibu site + Yellow Book ads, OR site under 18 months old
  Under $500/mo  : Hibu site, no Yellow Book ads, site older than 18 months

Rules are checked top-down; the first that fits wins.
"Hibu footprint" = a strong fingerprint signal. "Multi-page package" = sitemap lists
MULTIPAGE_MIN_PAGES or more pages.
Confidence is low by default, medium only when 2+ pieces of evidence for the rule agree.
"""
from . import config


def assign(is_hibu, strong_count, ads_status, yb_present, sitemap_pages, months_on_hibu):
    if not is_hibu:
        return {"price_band": "", "price_confidence": "", "price_rule": "not a Hibu match"}
    ads_known = ads_status == "ok"
    ads = ads_known and yb_present == "yes"
    multipage = sitemap_pages is not None and sitemap_pages >= config.MULTIPAGE_MIN_PAGES
    age_known = months_on_hibu is not None
    young = age_known and months_on_hibu < config.HIBU_TENURE_MAX_MONTHS

    if ads and (strong_count > 1 or multipage):
        ev = ["Yellow Book ads present"]
        if strong_count > 1:
            ev.append(f"{strong_count} Hibu footprints")
        if multipage:
            ev.append(f"multi-page package ({sitemap_pages} pages)")
        band, rule = "Over $1,500/mo", "Hibu + YB ads + (>1 footprint or multi-page)"
    elif ads or young:
        ev = []
        if ads:
            ev.append("Yellow Book ads present")
        if young:
            ev.append(f"on Hibu ~{months_on_hibu} mo (<18)")
        band, rule = "$500-$1,500/mo", "Hibu + YB ads, or site <18 months old"
    elif ads_known and not ads and age_known and not young:
        ev = ["no Yellow Book ads", f"on Hibu ~{months_on_hibu} mo (>=18)"]
        band, rule = "Under $500/mo", "Hibu, no YB ads, site >18 months old"
    else:
        missing = []
        if not ads_known:
            missing.append(f"ad status unknown ({ads_status})")
        if not age_known:
            missing.append("Hibu start date unknown")
        return {"price_band": "unassigned", "price_confidence": "",
                "price_rule": "no rule fits: " + "; ".join(missing)}
    conf = "medium" if len(ev) >= 2 else "low"
    return {"price_band": band, "price_confidence": conf,
            "price_rule": f"{rule} | evidence: {'; '.join(ev)}"}

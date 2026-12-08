"""Traffic estimate: DataForSEO first, public-signal estimate as fallback."""
import requests

from . import config, log

LOG = log.get("traffic")
DFS_URL = "https://api.dataforseo.com/v3/dataforseo_labs/google/domain_rank_overview/live"


def band(value):
    if value <= config.TRAFFIC_LOW_MAX:
        return "low"
    if value <= config.TRAFFIC_MEDIUM_MAX:
        return "medium"
    return "high"


def dataforseo(domain):
    """Returns (etv, keywords) or None when there is no data / no credentials."""
    if not (config.DATAFORSEO_LOGIN and config.DATAFORSEO_PASSWORD):
        return None
    try:
        r = requests.post(
            DFS_URL,
            auth=(config.DATAFORSEO_LOGIN, config.DATAFORSEO_PASSWORD),
            json=[{"target": domain, "location_code": 2840, "language_code": "en"}],
            timeout=60,
        )
        r.raise_for_status()
        task = (r.json().get("tasks") or [{}])[0]
        if task.get("status_code") != 20000:
            LOG.warning("DataForSEO %s: %s", domain, task.get("status_message"))
            return None
        items = ((task.get("result") or [{}])[0] or {}).get("items") or []
        if not items:
            return None
        org = (items[0].get("metrics") or {}).get("organic") or {}
        return round(float(org.get("etv") or 0)), int(org.get("count") or 0)
    except Exception as e:  # noqa: BLE001
        LOG.warning("DataForSEO failed %s: %s", domain, e)
        return None


def public_signal(sitemap_pages, seo_notes, copyright_year, scan_year):
    """A rough, labelled estimate from observable site features. Not a measured number."""
    reasons = []
    if sitemap_pages is not None and sitemap_pages <= 10:
        reasons.append(f"only {sitemap_pages} pages in sitemap")
    if any("blog" in n for n in seo_notes):
        reasons.append("no blog")
    if copyright_year and scan_year - copyright_year >= 2:
        reasons.append(f"copyright {copyright_year}")
    if len(seo_notes) >= 4:
        reasons.append(f"{len(seo_notes)} SEO gaps")
    if any("schema" in n for n in seo_notes):
        reasons.append("no LocalBusiness schema")
    level = "low" if len(reasons) >= 2 else "moderate"
    return level, reasons


def estimate(domain, sitemap_pages, seo_notes, copyright_year, scan_year):
    d = dataforseo(domain)
    if d is not None:
        etv, kw = d
        return {"traffic_value": f"{etv}/mo est. organic visits ({kw} ranking keywords)",
                "traffic_band": band(etv), "traffic_source": "DataForSEO",
                "traffic_confidence": "medium"}
    level, reasons = public_signal(sitemap_pages, seo_notes, copyright_year, scan_year)
    why = "; ".join(reasons) or "few weak-site signals"
    missing = "" if config.DATAFORSEO_LOGIN else " (no DataForSEO credentials)"
    return {"traffic_value": f"{level} — {why}", "traffic_band": level,
            "traffic_source": "public-signal estimate" + missing, "traffic_confidence": "low"}

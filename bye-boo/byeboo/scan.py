"""Scan one domain into one lead row."""
import re
from datetime import date

from . import config, extract, fetch, fingerprint, log, pricing, reviews, traffic, wayback

LOG = log.get("scan")


def _sitemap_pages(base):
    xml = fetch.get_text(base.rstrip("/") + "/sitemap.xml")
    if "<loc>" not in xml:
        return None
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
    if "<sitemapindex" in xml:
        total = 0
        for child in locs[:5]:
            total += len(re.findall(r"<loc>", fetch.get_text(child)))
        return total
    return len(locs)


def _months_between(d, today):
    return (today.year - d.year) * 12 + (today.month - d.month) - (today.day < d.day)


def scan_domain(domain, hint=None, ads_checker=None, deep=True, today=None):
    """hint: optional dict from discovery (name, city, state, trade, phone).
    deep=False runs fingerprint only (used for the rule tests)."""
    today = today or date.today()
    hint = hint or {}
    domain = fetch.normalize_domain(domain)
    row = {"domain": domain, "scan_date": today.isoformat()}

    home = fetch.fetch_home(domain)
    if not home.html:
        row.update(error=f"site did not load ({home.error or 'no response'})", hibu_confidence="none", hibu_match="no")
        return row
    landed = fetch.normalize_domain(home.final_url)
    if landed != domain:
        row["redirect_note"] = f"redirects to {landed}"
        if any(x in landed for x in ("hugedomains", "godaddy", "sedo", "dan.com", "afternic")):
            row.update(error=f"parked domain (redirects to {landed})", hibu_confidence="none", hibu_match="no")
            return row
    hs = extract.soup(home.html)
    htext = extract.visible_text(hs)
    sub = fetch.find_subpages(home.final_url, extract.links(hs))
    pages = [("home", home.html, htext)]
    texts = [("home", htext)]
    for kind in ("reviews", "about", "contact", "faq"):
        if kind in sub and (deep or kind == "reviews"):
            p = fetch.get(sub[kind])
            if p.html:
                t = extract.visible_text(extract.soup(p.html))
                pages.append((kind, p.html, t))
                texts.append((kind, t))

    fp = fingerprint.detect(pages)
    in_state = extract.state_check(hint["want_state"], [t for _, t in texts]) if hint.get("want_state") else ""
    if in_state == "no":   # a match in another state: keep it in the report, but not as a lead
        fp["is_match"] = False
    row.update(
        hibu_match="yes" if fp["is_match"] else "no",
        hibu_confidence=fp["confidence"],
        hibu_signals=fp["summary"],
        hibu_strong_count=fp["strong_count"],
        has_search_phrase="yes" if fp["has_phrase"] else "no",
        in_searched_state={"yes": "yes", "no": f"no (searched {hint.get('want_state')})", "unknown": "unknown"}.get(in_state, ""),
        hibu_signal_match="yes" if fp["strong_count"] >= 2 else "no",
        final_url=home.final_url,
        fetched_via=home.via,
        found_by=hint.get("found_by", ""),
    )
    if not deep:
        return row

    phones = extract.phones_in_order(hs)
    owner, owner_src = extract.owner_name([t for t in texts if t[0] in ("about", "contact")] + [("footer/home", htext[-3000:])])
    city, state = extract.city_state(hs, htext)
    sitemap_pages = _sitemap_pages(home.final_url)
    has_robots = fetch.head_ok(home.final_url.rstrip("/") + "/robots.txt")
    seo = extract.seo_notes(hs, home.html, home.final_url, sitemap_pages, has_robots)
    cy = extract.copyright_year(htext)
    name = hint.get("name") or extract.business_name(hs, domain)
    row.update(
        business_name=name,
        # a site found by a web search: trust the page over the search's trade word
        trade=(extract.trade(hs, htext) or hint.get("trade")) if hint.get("found_by")
        else (hint.get("trade") or extract.trade(hs, htext)),
        city=hint.get("city") or city,
        state=hint.get("state") or state,
        owner_name=owner,
        owner_source=owner_src,
        phones=[extract.fmt_phone(p) for p in phones],
        sitemap_pages=sitemap_pages,
        seo_notes="; ".join(seo),
        copyright_year=cy or "",
        gatekeeper=extract.gatekeeper_notes(" ".join(t for _, t in texts), owner, sitemap_pages),
    )

    # Hibu start date (Wayback), plus hints
    months = None
    if fp["is_match"]:
        wb = wayback.hibu_since(domain)
        hints = []
        fd = extract.image_filename_dates(" ".join(h for _, h, _ in pages))
        if fd:
            hints.append(f"oldest dated image filename {fd[0]}")
        if cy:
            hints.append(f"copyright {cy}")
        if wb["first_hibu"]:
            months = _months_between(wb["first_hibu"], today)
            row["hibu_since"] = wb["first_hibu"].isoformat()
            row["hibu_tenure_le_18mo"] = "yes" if months <= config.HIBU_TENURE_MAX_MONTHS else "no"
        else:
            row["hibu_since"] = ""
            row["hibu_tenure_le_18mo"] = "unknown"
        row["site_age_notes"] = "; ".join([wb["note"]] + hints)
        row["months_on_hibu"] = months if months is not None else ""

    # Ads: Yellow Book USA, and the business's own ads (each can be switched off)
    ad = {"status": "skipped", "yb_present": "", "yb_ad_count": "", "last_shown": "", "first_shown": "", "note": "not checked"}
    if ads_checker is not None:
        ad = ads_checker.check(domain, name=row.get("business_name", ""))
    yb_on = ads_checker is not None and getattr(ads_checker, "yb", True)
    row.update(
        yb_ads=ad.get("yb_present", ""), yb_ad_count=ad.get("yb_ad_count", ""),
        yb_last_shown=ad.get("last_shown", ""), yb_first_shown=ad.get("first_shown", ""),
        own_ads=ad.get("own_present", ""), own_ad_count=ad.get("own_ad_count", ""),
        own_last_shown=ad.get("own_last_shown", ""), own_first_shown=ad.get("own_first_shown", ""),
        own_advertisers=ad.get("own_advertisers", ""),
        ads_check_status=ad["status"] + (f" ({ad['note']})" if ad.get("note") else "")
        + ("" if yb_on or ads_checker is None else " (Yellow Book check off)"),
    )

    if ad.get("first_shown") and "site_age_notes" in row:
        row["site_age_notes"] += f"; first Yellow Book ad shown {ad['first_shown']} (hint only, not the site date)"
    row.update(traffic.estimate(domain, sitemap_pages, seo, cy, today.year))
    row.update(reviews.review_count(row["business_name"], row["city"], row["state"], domain, row["phones"]))
    if row.get("places_address") and not row["city"]:
        m = re.search(r",\s*([^,]+),\s*([A-Z]{2})\s+\d{5}", row["places_address"])
        if m:
            row["city"], row["state"] = m.group(1), m.group(2)
    row.update(pricing.assign(fp["is_match"], fp["strong_count"], ad["status"] if yb_on else "skipped",
                              ad.get("yb_present"),
                              sitemap_pages, months))
    return row


def fingerprint_report(cands, quick, tag="scan"):
    """cands: [(domain, hint)], quick: matching fingerprint-only rows.
    Saves a CSV of every site checked and returns (summary lines, csv path)."""
    import csv
    from datetime import datetime
    rows = []
    for (d, h), q in zip(cands, quick):
        rows.append({
            "domain": d, "business_name": (h or {}).get("name", ""),
            "city": ", ".join(x for x in ((h or {}).get("city"), (h or {}).get("state")) if x),
            "loaded": "no" if q.get("error") else "yes", "fetched_via": q.get("fetched_via", ""),
            "problem": q.get("error", ""), "hibu_match": q.get("hibu_match", ""),
            "has_search_phrase": q.get("has_search_phrase", ""),
            "in_searched_state": q.get("in_searched_state", ""),
            "_hibu_signals_2plus": q.get("hibu_signal_match", ""),
            "hibu_confidence": q.get("hibu_confidence", ""), "signals": q.get("hibu_signals", ""),
            "redirect": q.get("redirect_note", ""), "found_by": (h or {}).get("found_by", ""),
        })
    config.OUTPUT_DIR.mkdir(exist_ok=True)
    path = config.OUTPUT_DIR / f"{tag}-report-{datetime.now():%Y%m%d-%H%M%S}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        cols = [k for k in rows[0] if not k.startswith("_")] if rows else ["domain"]
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    loaded = [r for r in rows if r["loaded"] == "yes"]
    hibu = [r for r in rows if r["hibu_match"] == "yes"]
    possible = [r for r in rows if r["hibu_confidence"] == "low" and not r["in_searched_state"].startswith("no")]
    phrase = [r for r in rows if r["has_search_phrase"] == "yes"]
    lines = [f"Checked {len(rows)} websites: {len(loaded)} loaded, {len(rows) - len(loaded)} could not load, "
             f"{len(hibu)} Hibu matches (2+ signals), {len(possible)} with only 1 Hibu signal, "
             f"{len(phrase)} actually contain \"Here's what our satisfied customers are saying\"."]
    if loaded and not phrase:
        lines.append("  None of these sites contain the search phrase, so the search engine ignored the quotes "
                     "and returned loose matches (Bing often does this).")
    away = [r for r in rows if r["in_searched_state"].startswith("no")]
    away_hibu = [r for r in away if r["_hibu_signals_2plus"] == "yes"]
    if away:
        lines.append(f"  {len(away)} sites are in another state and were dropped"
                     + (f", including Hibu sites: {', '.join(r['domain'] for r in away_hibu)}" if away_hibu else "")
                     + ".")
    for r in possible:
        lines.append(f"  1 signal only (not counted): {r['domain']} - {r['signals']}")
    lines.append(f"Every site checked is listed in {path}")
    return lines, path

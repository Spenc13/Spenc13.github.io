"""Write leads to one Google Sheet: master 'Leads' tab plus 'Hot Leads' and 'Ads Running'.

- Appends new rows to the master tab every run.
- Dedupes against existing rows by domain and phone number before writing.
- Same domain + same business name = already in the sheet -> skipped.
- Two different businesses sharing a domain or phone number -> merged into one row,
  which is colored orange so it is visibly a duplicate.
- Hot Leads and Ads Running are rebuilt from the master tab after each write.
- Call Tracking holds each lead's call status and notes. The app is the source of truth:
  the tab is rewritten from the app whenever a status or note changes.
"""
import re

from . import config, log

LOG = log.get("sheet")
MASTER, HOT, ADS, CALLS = "Leads", "Hot Leads", "Ads Running", "Call Tracking"
CALL_HEAD = ["Business name", "Domain", "City/State", "Phone to call", "Call status", "Notes", "Last updated"]
DUP_COLOR = {"red": 1.0, "green": 0.85, "blue": 0.6}
WHITE = {"red": 1.0, "green": 1.0, "blue": 1.0}


def _phones(r):
    return r.get("phones") or []


COLUMNS = [
    ("Business name", lambda r: r.get("business_name", "")),
    ("Trade", lambda r: r.get("trade", "")),
    ("City/State", lambda r: ", ".join(x for x in (r.get("city"), r.get("state")) if x)),
    ("Domain", lambda r: r.get("domain", "")),
    ("Owner name", lambda r: r.get("owner_name", "")),
    ("Owner source page", lambda r: r.get("owner_source", "")),
    ("Phones (page order)", lambda r: " | ".join(_phones(r))),
    ("Likely Hibu tracking number", lambda r: (_phones(r) or [""])[0]),
    ("Shared phone flags", lambda r: r.get("shared_phone_flags", "")),
    ("Hibu signals matched", lambda r: r.get("hibu_signals", "")),
    ("Hibu confidence", lambda r: r.get("hibu_confidence", "")),
    ("Yellow Book USA ads", lambda r: r.get("yb_ads", "")),
    ("YB ad count", lambda r: r.get("yb_ad_count", "")),
    ("YB last shown", lambda r: r.get("yb_last_shown", "")),
    ("Ads check status", lambda r: r.get("ads_check_status", "")),
    ("Google reviews", lambda r: r.get("review_count", "")),
    ("Review source", lambda r: r.get("review_source", "")),
    ("Review flag", lambda r: r.get("review_flag", "") or (
        f"over {config.REVIEW_MAX} reviews" if str(r.get("review_count", "")).isdigit()
        and int(r["review_count"]) > config.REVIEW_MAX else "")),
    ("Traffic estimate", lambda r: r.get("traffic_value", "")),
    ("Traffic band", lambda r: r.get("traffic_band", "")),
    ("Traffic source", lambda r: r.get("traffic_source", "")),
    ("Traffic confidence", lambda r: r.get("traffic_confidence", "")),
    ("Price band", lambda r: r.get("price_band", "")),
    ("Price confidence", lambda r: r.get("price_confidence", "")),
    ("Price rule / notes", lambda r: r.get("price_rule", "")),
    ("Hibu since (Wayback)", lambda r: r.get("hibu_since", "")),
    ("Hibu <= 18 months", lambda r: r.get("hibu_tenure_le_18mo", "")),
    ("Site age notes", lambda r: r.get("site_age_notes", "")),
    ("Gatekeeper", lambda r: r.get("gatekeeper", "")),
    ("Outdated SEO notes", lambda r: r.get("seo_notes", "")),
    ("Scan date", lambda r: r.get("scan_date", "")),
    ("Duplicate / merge notes", lambda r: ""),
    # added later: kept at the end so sheets made before keep their column positions
    ("Own ads (any advertiser)", lambda r: r.get("own_ads", "")),
    ("Own ad count", lambda r: r.get("own_ad_count", "")),
    ("Own ads last shown", lambda r: r.get("own_last_shown", "")),
    ("Advertisers found", lambda r: r.get("own_advertisers", "")),
]
HEAD = [c[0] for c in COLUMNS]
I = {h: i for i, h in enumerate(HEAD)}


def to_cells(r):
    return [str(f(r)) if f(r) is not None else "" for _, f in COLUMNS]


def _col(n):
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


LAST = _col(len(HEAD))


def _keys(cells):
    doms = {d.strip().lower() for d in cells[I["Domain"]].split("/") if d.strip()}
    phones = {re.sub(r"\D", "", p)[-10:] for p in cells[I["Phones (page order)"]].split("|") if re.sub(r"\D", "", p)}
    return doms, phones


def _norm_name(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _merge(old, new):
    """Merge `new` into `old` (both cell lists). Returns merged list."""
    out = list(old)
    def join(col, sep):
        parts = [p.strip() for p in old[I[col]].split(sep.strip()) if p.strip()]
        for p in (x.strip() for x in new[I[col]].split(sep.strip())):
            if p and p not in parts:
                parts.append(p)
        out[I[col]] = sep.join(parts)
    join("Business name", " / ")
    join("Domain", " / ")
    join("Phones (page order)", " | ")
    for col in HEAD:  # fill blanks from the new row
        if not out[I[col]] and new[I[col]]:
            out[I[col]] = new[I[col]]
    od, op = _keys(old)
    nd, np_ = _keys(new)
    why = []
    if od & nd:
        why.append("same domain " + ", ".join(sorted(od & nd)))
    if op & np_:
        why.append("shared phone " + ", ".join(sorted(op & np_)))
    note = f"MERGED: {new[I['Business name']]} ({new[I['Domain']]}) - {'; '.join(why)} [{new[I['Scan date']]}]"
    out[I["Duplicate / merge notes"]] = "; ".join(x for x in (old[I["Duplicate / merge notes"]], note) if x)
    return out


def _open():
    import gspread
    if not (config.SERVICE_ACCOUNT_FILE and config.SHEET_ID):
        raise SystemExit("Set GOOGLE_SERVICE_ACCOUNT_FILE and GOOGLE_SHEET_ID in .env")
    sh = gspread.service_account(filename=config.SERVICE_ACCOUNT_FILE).open_by_key(config.SHEET_ID)
    tabs = {}
    for name in (MASTER, HOT, ADS, CALLS):
        try:
            tabs[name] = sh.worksheet(name)
        except gspread.WorksheetNotFound:
            tabs[name] = sh.add_worksheet(name, rows=1000, cols=len(HEAD))
    return sh, tabs


def write(leads):
    sh, tabs = _open()
    ws = tabs[MASTER]
    values = ws.get_all_values()
    if values and values[0] and HEAD[: len(values[0])] == values[0] and len(values[0]) < len(HEAD):
        ws.update(range_name="A1", values=[HEAD])    # sheet made before new columns were added
        values[0] = HEAD
    if not values or values[0][: len(HEAD)] != HEAD:
        if values and any(values[0]):
            raise SystemExit(f"'{MASTER}' tab has a different header row; refusing to overwrite it.")
        ws.update(range_name="A1", values=[HEAD])
        values = [HEAD]
    rows = [r + [""] * (len(HEAD) - len(r)) for r in values[1:]]
    n_existing = len(rows)
    changed, skipped, added, merged = set(), [], 0, 0

    for lead in leads:
        cells = to_cells(lead)
        nd, np_ = _keys(cells)
        hit = None
        for i, r in enumerate(rows):
            d, p = _keys(r)
            if d & nd or p & np_:
                hit = i
                break
        if hit is None:
            rows.append(cells)
            added += 1
            continue
        old = rows[hit]
        same_business = (_keys(old)[0] & nd) and _norm_name(cells[I["Business name"]]) in _norm_name(old[I["Business name"]])
        if same_business:
            skipped.append(lead.get("domain"))
            continue
        rows[hit] = _merge(old, cells)
        changed.add(hit)
        merged += 1

    for i in sorted(x for x in changed if x < n_existing):
        ws.update(range_name=f"A{i + 2}:{LAST}{i + 2}", values=[rows[i]])
    if len(rows) > n_existing:
        ws.append_rows(rows[n_existing:], value_input_option="RAW")
    _color(ws, rows)
    _rebuild(tabs[HOT], rows, lambda r: r[I["Hibu confidence"]] in ("high", "medium") and r[I["Traffic band"]] == "low")
    _rebuild(tabs[ADS], rows, lambda r: r[I["Yellow Book USA ads"]] == "yes" or r[I["Own ads (any advertiser)"]] == "yes")
    ws.freeze(rows=1)
    return f"added {added}, merged {merged}, skipped {len(skipped)} already in sheet {skipped or ''}"


def _color(ws, rows):
    fmts = [{"range": f"A1:{LAST}1", "format": {"textFormat": {"bold": True}}}]
    for i, r in enumerate(rows):
        dup = bool(r[I["Duplicate / merge notes"]])
        fmts.append({"range": f"A{i + 2}:{LAST}{i + 2}", "format": {"backgroundColor": DUP_COLOR if dup else WHITE}})
    ws.batch_format(fmts)


def _rebuild(ws, rows, keep):
    sel = [r for r in rows if keep(r)]
    ws.clear()
    ws.update(range_name="A1", values=[HEAD] + sel)
    ws.freeze(rows=1)
    _color(ws, sel)


CALL_COLORS = {"Callback": {"red": 1.0, "green": 0.95, "blue": 0.82}, "Won": {"red": 0.88, "green": 0.96, "blue": 0.89},
               "Not interested": {"red": 0.93, "green": 0.93, "blue": 0.94}}


def call_rows(leads, calls):
    """leads: lead dicts from the app store; calls: {domain: {status, notes, updated}}."""
    out = []
    for r in leads:
        c = calls.get(r["domain"], {})
        domains = " / ".join([r["domain"]] + r.get("merged_domains", []))
        out.append([r.get("business_name", ""), domains,
                    ", ".join(x for x in (r.get("city"), r.get("state")) if x),
                    (r.get("phones") or [""])[0], c.get("status", "Not called"), c.get("notes", ""),
                    c.get("updated", "")])
    order = {"Callback": 0, "Not called": 1, "No answer": 2, "Won": 3, "Not interested": 4}
    out.sort(key=lambda row: (order.get(row[4], 9), row[0].lower()))
    return out


def sync_calls(leads, calls):
    """Rewrite the Call Tracking tab from the app's call statuses and notes."""
    _, tabs = _open()
    ws = tabs[CALLS]
    rows = call_rows(leads, calls)
    ws.clear()
    ws.update(range_name="A1", values=[CALL_HEAD] + rows)
    ws.freeze(rows=1)
    last = _col(len(CALL_HEAD))
    fmts = [{"range": f"A1:{last}1", "format": {"textFormat": {"bold": True}}}]
    for i, row in enumerate(rows):
        fmts.append({"range": f"A{i + 2}:{last}{i + 2}", "format": {"backgroundColor": CALL_COLORS.get(row[4], WHITE)}})
    ws.batch_format(fmts)
    return f"{len(rows)} leads"

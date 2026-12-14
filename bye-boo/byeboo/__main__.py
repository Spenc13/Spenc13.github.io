"""Bye Boo command line.

  py -m byeboo test                         fingerprint rules vs the known Hibu / non-Hibu lists
  py -m byeboo scan DOMAIN [DOMAIN ...]     full scan of given domains -> output/scan-*.json + .csv
  py -m byeboo discover --trade roofer --city "Charlotte, NC" [--city ...] [--max 60]
                                            find candidates with Google Places, keep Hibu matches, full scan
  py -m byeboo write output/scan-XXXX.json  append a reviewed scan file to the Google Sheet
  py -m byeboo ui                           open the Bye Boo interface in your browser
Add --no-ads to skip the Ads Transparency check.
"""
import argparse
import concurrent.futures as cf
import csv
import json
import sys
from datetime import datetime

from . import config, fetch, log, scan, testsets

LOG = log.get("cli")


def cmd_test(args):
    def run(d):
        return scan.scan_domain(d, deep=False)
    results = {}
    with cf.ThreadPoolExecutor(8) as ex:
        for d, r in zip(testsets.KNOWN_HIBU + testsets.KNOWN_NOT_HIBU,
                        ex.map(run, testsets.KNOWN_HIBU + testsets.KNOWN_NOT_HIBU)):
            results[d] = r
    fails = 0
    for title, group, expect in (("KNOWN HIBU (expect match)", testsets.KNOWN_HIBU, "yes"),
                                 ("KNOWN NON-HIBU (expect no match)", testsets.KNOWN_NOT_HIBU, "no")):
        print(f"\n== {title}")
        for d in group:
            r = results[d]
            if r.get("error"):
                status = "SKIP"  # unreachable/parked: can't test the rules on it
                if expect == "yes":
                    fails += 1
            else:
                ok = r.get("hibu_match") == expect
                fails += not ok
                status = "PASS" if ok else "FAIL"
            print(f"{status:5} {d:32} match={r.get('hibu_match'):3} conf={r.get('hibu_confidence'):6} "
                  f"{r.get('error') or r.get('hibu_signals', '')}")
    print(f"\n{fails} problem(s)")
    _save(list(results.values()), "test")
    return 1 if fails else 0


def _save(rows, tag):
    config.OUTPUT_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    jp = config.OUTPUT_DIR / f"{tag}-{stamp}.json"
    jp.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(jp.with_suffix(".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        for r in rows:
            w.writerow({k: "; ".join(v) if isinstance(v, list) else v for k, v in r.items()})
    print(f"saved {jp} and {jp.with_suffix('.csv')}")
    return jp


def _full_scan(items, use_ads, own_ads=True):
    """items: list of (domain, hint). Ads checks run one at a time (paced); the rest in parallel."""
    from .ads import AdChecker
    rows = []
    with cf.ThreadPoolExecutor(4) as ex:
        base = list(ex.map(lambda it: scan.scan_domain(it[0], it[1], ads_checker=None), items))
    if use_ads:
        with AdChecker(yb=True, own=own_ads) as ac:
            for (d, hint), r in zip(items, base):
                if r.get("hibu_match") == "yes":
                    r2 = scan.scan_domain(d, hint, ads_checker=_Cached(ac, d))
                    rows.append(r2)
                else:
                    rows.append(r)
    else:
        rows = base
    _flag_shared_phones(rows)
    return rows


class _Cached:
    """Runs the ad check once; lets scan_domain stay simple."""
    def __init__(self, ac, d):
        self.ac, self.d = ac, d

    @property
    def yb(self):
        return self.ac.yb

    def check(self, domain, name=""):
        return self.ac.check(domain, name=name)


def _flag_shared_phones(rows):
    seen = {}
    for r in rows:
        for p in r.get("phones") or []:
            seen.setdefault(p, set()).add(r["domain"])
    for r in rows:
        shared = [f"{p} also on {', '.join(sorted(seen[p] - {r['domain']}))}"
                  for p in r.get("phones") or [] if len(seen[p]) > 1]
        r["shared_phone_flags"] = "; ".join(shared)


def cmd_scan(args):
    items = [(fetch.normalize_domain(d), {}) for d in args.domains]
    rows = _full_scan(items, not args.no_ads)
    _print_rows(rows)
    _save(rows, "scan")


def cmd_discover(args):
    from . import discover
    cands = discover.places_candidates(args.trade, args.city, args.max)
    print(f"{len(cands)} candidate websites; fingerprinting...")
    with cf.ThreadPoolExecutor(8) as ex:
        quick = list(ex.map(lambda c: scan.scan_domain(c[0], deep=False), cands))
    hits = [(c[0], c[1]) for c, q in zip(cands, quick) if q.get("hibu_match") == "yes"]
    for line in scan.fingerprint_report(cands, quick, "discover")[0]:
        print(line)
    rows = _full_scan(hits, not args.no_ads) if hits else []
    _print_rows(rows)
    if rows:
        _save(rows, "discover")


def cmd_search(args):
    from . import discover
    cands, info = discover.search_candidates(args.search or discover.DEFAULT_SEARCHES, args.trade or [],
                                             args.city or [], args.engine or ["google", "bing"], say=print)
    print(f"{info['searches']} searches, {len(cands)} websites found, DataForSEO cost ${info['cost']:.4f}; fingerprinting...")
    if not cands:
        return
    with cf.ThreadPoolExecutor(8) as ex:
        quick = list(ex.map(lambda c: scan.scan_domain(c[0], c[1], deep=False), cands))
    hits = [c for c, q in zip(cands, quick) if q.get("hibu_match") == "yes"]
    for line in scan.fingerprint_report(cands, quick, "search")[0]:
        print(line)
    rows = _full_scan(hits, not args.no_ads) if hits else []
    _print_rows(rows)
    if rows:
        _save(rows, "search")


def cmd_write(args):
    from . import sheet
    rows = json.loads(open(args.file, encoding="utf-8").read())
    rows = [r for r in rows if r.get("hibu_match") == "yes" or args.include_non_hibu]
    print(sheet.write(rows))


def _print_rows(rows):
    for r in rows:
        print("\n" + "-" * 70)
        for k in ("business_name", "trade", "city", "state", "domain", "owner_name", "phones", "hibu_confidence",
                  "hibu_signals", "hibu_since", "site_age_notes", "yb_ads", "yb_ad_count", "yb_last_shown",
                  "own_ads", "own_ad_count", "own_last_shown", "own_advertisers",
                  "ads_check_status", "review_count", "review_source", "review_flag", "traffic_value",
                  "traffic_source", "price_band", "price_confidence", "price_rule", "gatekeeper", "seo_notes"):
            if r.get(k) not in (None, ""):
                print(f"  {k:17} {r[k]}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="byeboo")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("test")
    s = sp.add_parser("scan")
    s.add_argument("domains", nargs="+")
    s.add_argument("--no-ads", action="store_true")
    d = sp.add_parser("discover")
    d.add_argument("--trade", required=True, help="e.g. roofer, plumber, HVAC contractor, tree service, electrician")
    d.add_argument("--city", action="append", required=True, help='e.g. "Charlotte, NC" (repeatable)')
    d.add_argument("--max", type=int, default=60, help="max candidates per city")
    d.add_argument("--no-ads", action="store_true")
    f = sp.add_parser("search", help="find sites by searching Google/Bing for Hibu text, then confirm by fingerprint")
    f.add_argument("--trade", action="append", help="e.g. roofer (repeatable)")
    f.add_argument("--city", action="append", help='e.g. "Charlotte, NC" (repeatable)')
    f.add_argument("--search", action="append",
                   help='search phrase with {trade} {city} {state}, e.g. \'"By Hibu Websites" {trade} {city}\' (repeatable)')
    f.add_argument("--engine", action="append", choices=["google", "bing"])
    f.add_argument("--no-ads", action="store_true")
    u = sp.add_parser("ui")
    u.add_argument("--port", type=int, default=8765)
    u.add_argument("--no-browser", action="store_true")
    w = sp.add_parser("write")
    w.add_argument("file")
    w.add_argument("--include-non-hibu", action="store_true")
    args = ap.parse_args(argv)
    return {"test": cmd_test, "scan": cmd_scan, "discover": cmd_discover, "search": cmd_search, "write": cmd_write,
            "ui": lambda a: __import__("byeboo.server", fromlist=["run"]).run(a.port, not a.no_browser)}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())

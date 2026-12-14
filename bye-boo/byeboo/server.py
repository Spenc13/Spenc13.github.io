"""Local web interface: py -m byeboo ui  ->  http://127.0.0.1:8765

Serves byeboo/web and a small JSON API. Listens on this computer only."""
import json
import mimetypes
import re
import threading
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import config, fetch, log, scan, sheet, store

LOG = log.get("ui")
WEB = Path(__file__).resolve().parent / "web"
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("text/javascript", ".js")


# ---------------- data shaping ----------------
def _hot(cells):
    return cells["Hibu confidence"] in ("high", "medium") and cells["Traffic band"] == "low"


def shape(row, calls):
    r = dict(row)
    if r.get("merged_domains"):
        r["domain"] = " / ".join([r["domain"]] + r["merged_domains"])
    cells = {h: v for h, v in zip(sheet.HEAD, sheet.to_cells(r))}
    cells["Duplicate / merge notes"] = row.get("merge_notes", "")
    c = calls.get(row["domain"], {})
    return {
        "id": row["domain"], "cells": cells, "merged": bool(row.get("merge_notes")),
        "call_status": c.get("status", "Not called"), "notes": c.get("notes", ""),
        "hot": _hot(cells), "ads": cells["Yellow Book USA ads"] == "yes" or cells["Own ads (any advertiser)"] == "yes",
        "final_url": row.get("final_url", ""),
    }


def state():
    data = store.load()
    leads = [shape(r, data["calls"]) for r in data["leads"].values()]
    pending = [shape(r, {}) for r in data["pending"].values()]
    return {
        "columns": sheet.HEAD,
        "leads": sorted(leads, key=lambda x: x["cells"]["Scan date"], reverse=True),
        "pending": pending,
        "settings": store.current_settings(),
        "connections": connections(),
        "scan": SCAN.snapshot(),
        "call_sync": CALLS.status,
        "today": f"{datetime.now():%b} {datetime.now().day}, {datetime.now().year}",
    }


def connections(check=False):
    out = {
        "dataforseo": {"label": "DataForSEO", "what": "Hibu search and traffic estimates",
                       "configured": bool(config.DATAFORSEO_LOGIN and config.DATAFORSEO_PASSWORD)},
        "places": {"label": "Google Places", "what": "Review counts and city-wide discovery",
                   "configured": bool(config.PLACES_KEY)},
        "sheet": {"label": "Google Sheet", "what": "Leads, Hot Leads, Ads Running tabs",
                  "configured": bool(config.SERVICE_ACCOUNT_FILE and config.SHEET_ID)},
    }
    for v in out.values():
        v["status"] = "Configured" if v["configured"] else "Not connected"
    if check:
        import requests
        if out["dataforseo"]["configured"]:
            try:
                r = requests.get("https://api.dataforseo.com/v3/appendix/user_data", timeout=20,
                                 auth=(config.DATAFORSEO_LOGIN, config.DATAFORSEO_PASSWORD))
                out["dataforseo"]["status"] = "Connected" if r.ok else f"Error {r.status_code}"
            except Exception as e:  # noqa: BLE001
                out["dataforseo"]["status"] = f"Error: {e.__class__.__name__}"
        if out["places"]["configured"]:
            try:
                from . import reviews
                reviews.text_search("roofer in Charlotte, NC")
                out["places"]["status"] = "Connected"
            except Exception as e:  # noqa: BLE001
                out["places"]["status"] = f"Error: {str(e)[:60]}"
        if out["sheet"]["configured"]:
            try:
                sheet._open()
                out["sheet"]["status"] = "Connected"
            except BaseException as e:  # noqa: BLE001  (SystemExit included)
                out["sheet"]["status"] = f"Error: {str(e)[:60]}"
    return out


# ---------------- Google Sheet call-tracking sync ----------------
class CallSync:
    """Pushes call statuses/notes to the sheet's Call Tracking tab, a few seconds after the
    last edit (so typing a note doesn't send a write per keystroke)."""
    def __init__(self):
        self.timer = None
        self.lock = threading.Lock()
        self.status = ""

    def schedule(self, delay=3.0):
        if not connections()["sheet"]["configured"]:
            self.status = "Google Sheet not connected; call tracking saved on this computer only."
            return
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(delay, self._run)
            self.timer.daemon = True
            self.timer.start()

    def _run(self):
        try:
            data = store.load()
            n = sheet.sync_calls(list(data["leads"].values()), data["calls"])
            self.status = f"Call Tracking tab synced at {datetime.now():%H:%M} ({n})."
        except BaseException as e:  # noqa: BLE001
            self.status = f"Call Tracking sync failed: {e}"
            LOG.error("call sync failed: %s", e)


CALLS = CallSync()


# ---------------- background scan ----------------
class ScanJob:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.lines = []
        self.blocked = ""
        self.started = self.finished = ""
        self.cancel_requested = False

    def cancel(self):
        with self.lock:
            if not self.running or self.cancel_requested:
                return False
            self.cancel_requested = True
        self.log("Cancelling... (stopping after the step in progress)")
        return True

    def stopped(self):
        return self.cancel_requested

    def log(self, msg):
        with self.lock:
            self.lines.append(f"{datetime.now():%H:%M:%S}  {msg}")
            self.lines = self.lines[-400:]
        LOG.info(msg)

    def snapshot(self):
        with self.lock:
            return {"running": self.running, "lines": list(self.lines), "blocked": self.blocked,
                    "started": self.started, "finished": self.finished, "cancelling": self.cancel_requested}

    def start(self, trades, cities, domains, use_ads, per_city, source="search", searches=None, engines=None,
              own_ads=True):
        with self.lock:
            if self.running:
                return False
            self.running, self.lines, self.blocked, self.cancel_requested = True, [], "", False
            self.started, self.finished = datetime.now().isoformat(timespec="seconds"), ""
        threading.Thread(target=self._run, args=(trades, cities, domains, use_ads, per_city, source,
                                                         searches, engines, own_ads), daemon=True).start()
        return True

    def _run(self, trades, cities, domains, use_ads, per_city, source="search", searches=None, engines=None,
             own_ads=True):
        import concurrent.futures as cf
        from .ads import AdChecker
        from .discover import Cancelled
        rows = []
        try:
            cands = [(fetch.normalize_domain(d), {}) for d in domains if d.strip()]
            from . import discover
            searches = [x for x in (searches or discover.DEFAULT_SEARCHES) if x.strip()]
            needs_city = any("{city}" in x or "{state}" in x for x in searches)
            if source == "search" and (cities or not needs_city) and (trades or not any("{trade}" in x for x in searches)):
                engines = [e for e in (engines or ["google", "bing"]) if e in ("google", "bing")] or ["google"]
                self.log(f"Hibu search on {' and '.join(e.title() for e in engines)} (DataForSEO): "
                         f"{len(searches)} search phrase(s), {len(trades) or 1} trade(s), {len(cities) or 1} city(ies)")
                found, info = discover.search_candidates(searches, trades, cities, engines, say=self.log,
                                                         stop=self.stopped)
                self.log(f"  {info['searches']} searches, {len(found)} websites found, "
                         f"DataForSEO cost ${info['cost']:.4f}")
                cands += found
            elif source == "places" and trades and cities:
                from . import discover
                for t in trades:
                    if self.stopped():
                        raise Cancelled()
                    self.log(f"Searching Google Places: {t} in {', '.join(cities)}")
                    found = discover.places_candidates(t, cities, per_city)
                    self.log(f"  {len(found)} businesses with websites")
                    cands += found
            seen, uniq = set(), []
            for d, h in cands:
                if d not in seen:
                    seen.add(d)
                    uniq.append((d, h))
            if self.stopped():
                raise Cancelled()
            self.log(f"Fingerprinting {len(uniq)} websites...")
            with cf.ThreadPoolExecutor(8) as ex:
                quick = list(ex.map(lambda c: {"error": "cancelled"} if self.stopped()
                                    else scan.scan_domain(c[0], c[1], deep=False), uniq))
            if self.stopped():
                raise Cancelled()
            hits = [c for c, q in zip(uniq, quick) if q.get("hibu_match") == "yes"]
            for c, q in zip(uniq, quick):
                if q.get("error"):
                    self.log(f"  could not load {c[0]}: {q['error']}")
            for line in scan.fingerprint_report(uniq, quick)[0]:
                self.log(line)
            self.log(f"{len(hits)} Hibu matches: {', '.join(h[0] for h in hits) or 'none'}")
            checker = AdChecker(yb=use_ads, own=own_ads) if (use_ads or own_ads) and hits else None
            try:
                if checker:
                    checker.__enter__()
                for d, h in hits:
                    if self.stopped():
                        raise Cancelled()
                    self.log(f"Full scan: {d}")
                    r = scan.scan_domain(d, h, ads_checker=checker)
                    rows.append(r)
                    if checker and checker.blocked_reason and not self.blocked:
                        self.blocked = checker.blocked_reason
                        self.log(f"AD CHECK STOPPED: {checker.blocked_reason}")
            finally:
                if checker:
                    checker.__exit__(None, None, None)
            from .__main__ import _flag_shared_phones
            _flag_shared_phones(rows)
            store.add_pending(rows)
            self.log(f"Done. {len(rows)} results waiting in Scan Review.")
        except Cancelled:
            if rows:   # keep the businesses already fully scanned
                from .__main__ import _flag_shared_phones
                _flag_shared_phones(rows)
                store.add_pending(rows)
            self.log(f"Scan cancelled. {len(rows)} finished result(s) kept in Scan Review.")
        except BaseException as e:  # noqa: BLE001
            self.log(f"Scan failed: {e}")
            LOG.error(traceback.format_exc())
        finally:
            with self.lock:
                self.running = False
                self.finished = datetime.now().isoformat(timespec="seconds")


SCAN = ScanJob()


# ---------------- HTTP ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            return self._json(state())
        if path == "/api/scan":
            return self._json(SCAN.snapshot())
        if path == "/api/connections":
            return self._json(connections(check=True))
        self._static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            b = self._body()
            if path == "/api/scan":
                ok = SCAN.start(b.get("trades", []), b.get("cities", []), b.get("domains", []),
                                b.get("ads", True), int(b.get("per_city", 60)), b.get("source", "search"),
                                b.get("searches"), b.get("engines"), bool(b.get("own_ads", True)))
                return self._json({"started": ok, "message": "" if ok else "A scan is already running."})
            if path == "/api/scan/cancel":
                ok = SCAN.cancel()
                return self._json({"ok": ok, "message": "Cancelling the scan..." if ok else "No scan is running."})
            if path == "/api/approve":
                rows, summary = store.approve(b.get("ids", []))
                msg = f"Leads: {summary}."
                if rows and connections()["sheet"]["configured"]:
                    try:
                        msg += f" Google Sheet: {sheet.write([r for r in rows if r.get('hibu_match') == 'yes'])}."
                        CALLS.schedule(0.5)
                    except BaseException as e:  # noqa: BLE001
                        msg += f" Google Sheet write failed: {e}"
                else:
                    msg += " Google Sheet not connected; saved locally only."
                return self._json({"message": msg})
            if path == "/api/discard":
                store.discard(b.get("ids", []))
                return self._json({"message": f"Discarded {len(b.get('ids', []))}."})
            if path == "/api/call":
                c = store.set_call(b["id"], b.get("status"), b.get("notes"))
                CALLS.schedule()
                return self._json(c)
            if path == "/api/settings":
                data = store.load()
                for k, cast in store.SETTING_KEYS.items():
                    if k in b and str(b[k]).strip() != "":
                        data["settings"][k] = cast(b[k])
                store.save(data)
                store.apply_settings(data)
                return self._json({"settings": store.current_settings(), "message": "Limits saved."})
            if path == "/api/import":
                rows = b.get("rows") or []
                rows = [r for r in rows if isinstance(r, dict) and r.get("domain")]
                store.add_pending(rows)
                return self._json({"message": f"Imported {len(rows)} results into Scan Review."})
        except Exception as e:  # noqa: BLE001
            LOG.error(traceback.format_exc())
            return self._json({"error": str(e)}, 400)
        self._json({"error": "not found"}, 404)

    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (WEB / rel).resolve()
        if WEB not in f.parents or not f.is_file():
            return self._json({"error": "not found"}, 404)
        size = f.stat().st_size
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        with open(f, "rb") as fh:
            if rng:
                start = int(rng.group(1) or 0)
                end = int(rng.group(2)) if rng.group(2) else size - 1
                end = min(end, size - 1)
                fh.seek(start)
                data = fh.read(end - start + 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                data = fh.read()
                self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass


def run(port=8765, open_browser=True):
    store.apply_settings()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Bye Boo is running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

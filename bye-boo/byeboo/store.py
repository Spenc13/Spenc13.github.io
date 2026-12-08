"""Local app data (data/store.json, git-ignored): leads, pending scan results,
call tracking and settings overrides."""
import json
import re
import threading

from . import config

PATH = config.ROOT / "data" / "store.json"
_lock = threading.RLock()
SETTING_KEYS = {
    "TRAFFIC_LOW_MAX": float, "TRAFFIC_MEDIUM_MAX": float, "REVIEW_MAX": int,
    "HIBU_TENURE_MAX_MONTHS": int, "ADS_DELAY_MIN": float, "ADS_DELAY_MAX": float,
}


def _empty():
    return {"leads": {}, "pending": {}, "calls": {}, "settings": {}}


def load():
    with _lock:
        if PATH.exists():
            data = json.loads(PATH.read_text(encoding="utf-8"))
            for k, v in _empty().items():
                data.setdefault(k, v)
            return data
        return _empty()


def save(data):
    with _lock:
        PATH.parent.mkdir(exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
        tmp.replace(PATH)


def apply_settings(data=None):
    """Push saved setting overrides onto the config module."""
    data = data or load()
    for k, cast in SETTING_KEYS.items():
        if k in data["settings"]:
            setattr(config, k, cast(data["settings"][k]))


def current_settings():
    return {k: getattr(config, k) for k in SETTING_KEYS}


def _phones(r):
    return {re.sub(r"\D", "", p)[-10:] for p in r.get("phones") or [] if re.sub(r"\D", "", p)}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def add_pending(rows):
    with _lock:
        data = load()
        for r in rows:
            if r.get("domain"):
                data["pending"][r["domain"]] = r
        save(data)


def approve(domains):
    """Move pending rows into leads with dedupe/merge. Returns (approved rows, summary)."""
    with _lock:
        data = load()
        rows = [data["pending"].pop(d) for d in domains if d in data["pending"]]
        added = merged = refreshed = 0
        for r in rows:
            hit = None
            for key, old in data["leads"].items():
                same_dom = r["domain"] == key or r["domain"] in old.get("merged_domains", [])
                if same_dom or (_phones(r) & _phones(old)):
                    hit = key
                    break
            if hit is None:
                data["leads"][r["domain"]] = r
                added += 1
                continue
            old = data["leads"][hit]
            if r["domain"] == hit and _norm(r.get("business_name")) == _norm(old.get("business_name")):
                keep = {k: old[k] for k in ("merge_notes", "merged_domains") if k in old}
                data["leads"][hit] = {**r, **keep}
                refreshed += 1
                continue
            shared = sorted(_phones(r) & _phones(old))
            why = "same domain" if r["domain"] == hit else f"shared phone {', '.join(shared)}"
            names = [n for n in (old.get("business_name"), r.get("business_name")) if n]
            old["business_name"] = " / ".join(dict.fromkeys(" / ".join(names).split(" / ")))
            old["phones"] = list(dict.fromkeys((old.get("phones") or []) + (r.get("phones") or [])))
            if r["domain"] != hit:
                old.setdefault("merged_domains", [])
                if r["domain"] not in old["merged_domains"]:
                    old["merged_domains"].append(r["domain"])
            note = f"MERGED: {r.get('business_name')} ({r['domain']}) - {why} [{r.get('scan_date')}]"
            old["merge_notes"] = "; ".join(x for x in (old.get("merge_notes"), note) if x)
            merged += 1
        save(data)
    return rows, f"added {added}, merged {merged}, refreshed {refreshed}"


def discard(domains):
    with _lock:
        data = load()
        for d in domains:
            data["pending"].pop(d, None)
        save(data)


def set_call(domain, status=None, notes=None):
    with _lock:
        data = load()
        c = data["calls"].setdefault(domain, {"status": "Not called", "notes": ""})
        if status is not None:
            c["status"] = status
        if notes is not None:
            c["notes"] = notes
        from datetime import datetime
        c["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        save(data)
        return c

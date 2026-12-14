"""Commands behind the Prospects (review + brief) and Library tabs.

Kept free of Qt so the tests can drive it directly. `post(kind, data)` sends an
event to the page; opening folders/files is passed in as `open_path`.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from . import library, prospects

log = logging.getLogger(__name__)


def _review_payload(rec: dict) -> dict:
    """What the review screen needs (the raw extraction stays on disk)."""
    return {k: rec.get(k) for k in ("call", "created", "match", "target", "changes", "turns", "hubspot_record")}


def pr_state(cfg: dict, post: Callable) -> None:
    post("pr_state", {"pending": prospects.list_pending(cfg), "prospects": prospects.list_prospects(cfg)})


def lib_state(cfg: dict, post: Callable, report: dict | None = None) -> None:
    units = library.load_units(cfg)
    counts = {"approved": 0, "draft": 0, "retired": 0, "bad": 0}
    for u in units:
        if u.errors:
            counts["bad"] += 1
        elif u.status in counts:
            counts[u.status] += 1
    built = ""
    try:
        import json
        built = json.loads(library.index_path(cfg).read_text(encoding="utf-8")).get("built_at", "")
    except (OSError, ValueError):
        pass
    order = {"draft": 0, "approved": 1, "retired": 2}
    units.sort(key=lambda u: (0 if u.errors else 1, order.get(u.status, 3), u.id))
    post("lib_state", {"units": [u.summary() for u in units], "counts": counts, "built_at": built,
                       "dir": str(library.lib_dir(cfg)), "report": report})


def handle(cfg: dict, cmd: str, msg: dict, post: Callable, open_path: Callable[[Path], None]) -> bool:
    """Run one pr_*/lib_* command. Returns False if the command isn't ours."""
    toast = lambda text, level="info": post("toast", {"level": level, "text": text})
    call = str(msg.get("call") or "")
    try:
        if cmd == "pr_init":
            pr_state(cfg, post)
        elif cmd == "pr_open":
            rec = prospects.load_pending(cfg, call)
            if rec:
                post("pr_review", _review_payload(rec))
            else:
                toast("That review is no longer waiting.", "error")
                pr_state(cfg, post)
        elif cmd == "pr_retarget":
            rec = prospects.load_pending(cfg, call)
            if not rec:
                return True
            choice = msg.get("slug") or None
            if choice and choice not in {p["slug"] for p in prospects.list_prospects(cfg)}:
                toast("Unknown prospect.", "error")
                return True
            rec = prospects.retarget(cfg, rec, choice, str(msg.get("new_name") or "").strip() or None)
            prospects.save_pending(cfg, rec)
            post("pr_review", _review_payload(rec))
        elif cmd == "pr_apply":
            rec = prospects.load_pending(cfg, call)
            if not rec:
                toast("That review is no longer waiting.", "error")
                return True
            try:
                res = prospects.apply_review(cfg, rec, msg.get("decisions") or {})
            except ValueError as e:
                toast(str(e), "error")
                post("pr_review", _review_payload(rec))
                return True
            prospects.discard_pending(cfg, call)
            toast(f"Saved {res['written']} field(s) for {res['slug']}. Rev Ops summary updated.")
            post("pr_done", {"call": call, "slug": res["slug"]})
            pr_state(cfg, post)
            post("pr_brief", prospects.brief(cfg, res["slug"]))
        elif cmd == "pr_discard":
            prospects.discard_pending(cfg, call)
            toast("Discarded. Nothing was written for that call.")
            pr_state(cfg, post)
            post("pr_brief_clear", {})
        elif cmd == "pr_brief":
            s = prospects.slug(str(msg.get("slug") or ""))
            if (prospects.prospect_dir(cfg, s) / "profile.json").exists():
                post("pr_brief", prospects.brief(cfg, s))
        elif cmd == "pr_open_folder":
            s = msg.get("slug")
            d = prospects.prospect_dir(cfg, prospects.slug(s)) if s else prospects.root(cfg)
            d.mkdir(parents=True, exist_ok=True)
            open_path(d)
        elif cmd == "lib_init":
            lib_state(cfg, post)
        elif cmd == "lib_status":
            u = library.set_status(cfg, str(msg.get("id") or ""), str(msg.get("status") or ""))
            rep = library.build_index(cfg)
            toast(f"{u.id} is now {u.status}. {rep['indexed']} unit(s) live for coaching.")
            lib_state(cfg, post, rep)
        elif cmd == "lib_rebuild":
            rep = library.build_index(cfg)
            bad = len(rep["invalid"])
            toast(f"Index rebuilt: {rep['indexed']} approved unit(s) live" + (f", {bad} need fixing." if bad else "."),
                  "error" if bad else "info")
            lib_state(cfg, post, rep)
        elif cmd == "lib_open_folder":
            d = library.lib_dir(cfg)
            d.mkdir(parents=True, exist_ok=True)
            open_path(d)
        elif cmd == "lib_open_file":
            uid = str(msg.get("id") or "")
            for u in library.load_units(cfg):
                if u.id == uid:
                    open_path(library.lib_dir(cfg) / u.path)
                    break
        else:
            return False
    except (KeyError, ValueError, OSError) as e:
        log.exception("%s failed", cmd)
        toast(f"Couldn't do that: {e}", "error")
    return True

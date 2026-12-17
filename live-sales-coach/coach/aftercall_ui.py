"""Breakdowns and Trends tabs: commands from the page (ac_*, tr_*) and their replies.

Qt-free so it can be tested. `submit(coro, done)` runs a coroutine on the asyncio loop and
calls done(result_or_exception) when it finishes.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import aftercall, docs_out, drive, hubspot_summary, repstats
from .config import get
from .storage import calls_root
from .versions import DocStore, StaleEdit

log = logging.getLogger(__name__)
Post = Callable[[str, dict], None]


def _read(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _turns(call_dir: Path) -> list[dict]:
    p = call_dir / "transcript.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def notes_text(record: dict | None) -> str:
    from .livenotes import SECTIONS, TAG_LABELS
    if not record:
        return ""
    rows = []
    for k, lbl in SECTIONS:
        items = [e for e in record.get("entries", []) if e.get("section") == k and not e.get("removed")]
        if items:
            rows.append(f"{lbl}: " + "; ".join(
                f"[{e['time']}] {e['text']}" + (f" ({TAG_LABELS.get(e.get('tag'), '')})" if e.get("tag") else "")
                + (" (rep's note)" if e.get("edited_by") == "rep" else "") for e in items))
    return "\n".join(rows)


def typed_text(call_dir: Path) -> str:
    p = call_dir / "typed.jsonl"
    if not p.exists():
        return ""
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return "\n".join(f"[{r.get('call_time', '')}] {r.get('text', '')}" for r in rows)


def call_inputs(call_dir: Path) -> dict:
    m = _read(call_dir / "metrics.json", {}) or {}
    meta = dict(m.get("meta") or {})
    meta["call"] = call_dir.name
    return {"turns": _turns(call_dir), "snap": m, "meta": meta,
            "notes": _read(call_dir / "live_notes.json", None), "typed": typed_text(call_dir)}


async def generate_for(engine, call_dir: Path, rep: str, note: str = "") -> str:
    """Generate (or regenerate) the breakdown for a saved call. Returns the new version id."""
    inp = call_inputs(call_dir)
    if not inp["turns"]:
        raise ValueError("No transcript saved for this call")
    inp["meta"].setdefault("rep", rep)
    inp["meta"]["rep"] = inp["meta"].get("rep") or rep
    data = await aftercall.generate(engine, inp["turns"], inp["snap"], inp["meta"],
                                    notes_text(inp["notes"]), (inp["meta"] or {}).get("outcome"), inp["typed"],
                                    note)
    if inp["notes"]:
        data["notes"] = inp["notes"].get("entries", [])
    store = DocStore(call_dir, "breakdown")
    return store.add_generated(data, by="ai")


class AfterCall:
    def __init__(self, cfg: dict, post: Post, submit=None, engine_factory=None, who: str | None = None) -> None:
        self.cfg = cfg
        self.post = post
        self.submit = submit
        self.engine_factory = engine_factory
        self.who = who or get(cfg, "rep_name", "Rep")
        self.busy: set[str] = set()

    # ---- helpers ------------------------------------------------------------
    def calls_dir(self) -> Path:
        return calls_root(get(self.cfg, "storage.calls_dir", "calls"))

    def call_dir(self, name: str) -> Path:
        p = (self.calls_dir() / name).resolve()
        if p.parent != self.calls_dir().resolve() or not p.is_dir():
            raise KeyError(f"No saved call named {name}")
        return p

    def _status(self, d: Path) -> str:
        if d.name in self.busy:
            return "working"
        s = DocStore(d, "breakdown")
        if not s.exists():
            return "none"
        idx = s.index()
        if idx.get("choice_pending"):
            return "choose"
        cur = idx.get("current")
        meta = next((v for v in idx["versions"] if v["id"] == cur), {})
        return "approved" if meta.get("approved") else "review"

    def list_calls(self) -> list[dict]:
        root = self.calls_dir()
        out = []
        for d in sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")),
                        reverse=True) if root.exists() else []:
            meta = (_read(d / "metrics.json", {}) or {}).get("meta") or {}
            out.append({"name": d.name, "title": meta.get("title") or d.name, "started": meta.get("started", ""),
                        "length": meta.get("length", ""), "status": self._status(d)})
        return out[:200]

    def doc_payload(self, name: str) -> dict:
        d = self.call_dir(name)
        store = DocStore(d, "breakdown")
        base = {"call": name, "status": self._status(d), "drive": drive.status(self.cfg),
                "hubspot_write": hubspot_summary.write_enabled(self.cfg)}
        if not store.exists():
            return base | {"index": None, "data": None}
        idx, data = store.load()
        hs = data.get("hubspot") or {}
        return base | {"index": idx, "data": data, "turns": _turns(d),
                       "hubspot_body": hubspot_summary.body(hs) if hs and not hs.get("error") else ""}

    def _post_doc(self, name: str) -> None:
        self.post("ac_doc", self.doc_payload(name))

    def _toast(self, text: str, level: str = "info") -> None:
        self.post("toast", {"text": text, "level": level})

    # ---- commands ---------------------------------------------------------------
    def handle(self, cmd: str, msg: dict, open_path=None) -> bool:
        try:
            return self._handle(cmd, msg, open_path)
        except StaleEdit as e:
            self._toast(str(e), "error")
            if msg.get("call"):
                self._post_doc(msg["call"])
            return True
        except (KeyError, ValueError, OSError) as e:
            self._toast(str(e).strip("'\""), "error")
            return True

    def _handle(self, cmd: str, msg: dict, open_path) -> bool:
        if cmd == "ac_list":
            self.post("ac_list", {"calls": self.list_calls()})
        elif cmd == "ac_open":
            self._post_doc(msg["call"])
        elif cmd == "ac_edit":
            d = self.call_dir(msg["call"])
            DocStore(d, "breakdown").edit(list(msg["path"]), msg.get("value"), self.who, msg.get("rev"))
            self._post_doc(msg["call"])
        elif cmd == "ac_choose":
            DocStore(self.call_dir(msg["call"]), "breakdown").choose(msg["version"], self.who, msg.get("rev"))
            self._post_doc(msg["call"])
            self.post("ac_list", {"calls": self.list_calls()})
        elif cmd == "ac_view_version":
            d = self.call_dir(msg["call"])
            idx, data = DocStore(d, "breakdown").load(msg["version"])
            self.post("ac_doc", self.doc_payload(msg["call"]) | {"data": data, "viewing": msg["version"]})
        elif cmd == "ac_regenerate":
            self.regenerate(msg["call"])
        elif cmd == "ac_approve":
            self.approve(msg["call"], msg.get("rev"), bool(msg.get("hubspot")), bool(msg.get("drive", True)))
        elif cmd == "ac_open_file":
            d = self.call_dir(msg["call"])
            target = Path(msg["path"]).resolve() if msg.get("path") else d
            if d.resolve() not in (target, *target.parents):
                raise ValueError("Can only open files in this call's folder")
            if open_path:
                open_path(target)
        elif cmd == "tr_init":
            self.post_trends(msg.get("rep"))
        else:
            return False
        return True

    # ---- generate / approve -----------------------------------------------------
    def generate(self, name: str) -> None:
        """Start a breakdown for a saved call (called automatically after each saved call)."""
        self.regenerate(name)

    def regenerate(self, name: str) -> None:
        d = self.call_dir(name)
        if name in self.busy:
            return
        if self.submit is None or self.engine_factory is None:
            raise ValueError("Claude isn't available")
        self.busy.add(name)
        self.post("ac_busy", {"call": name, "busy": True})

        def done(res):
            self.busy.discard(name)
            self.post("ac_busy", {"call": name, "busy": False})
            if isinstance(res, Exception):
                self._toast(f"Breakdown failed: {res}", "error")
            else:
                idx = DocStore(d, "breakdown").index()
                if idx.get("choice_pending"):
                    self._toast(f"New version {res} saved beside your edited one. Choose which to keep.")
                else:
                    self._toast(f"Breakdown ready ({res}). Review it before it's saved or shared.")
            self.post("ac_list", {"calls": self.list_calls()})
            self._post_doc(name)

        self.submit(generate_for(self.engine_factory(), d, self.who), done)

    def approve(self, name: str, rev, hubspot: bool, to_drive: bool) -> dict:
        d = self.call_dir(name)
        store = DocStore(d, "breakdown")
        vid = store.approve(self.who, rev)
        idx, data = store.load()                    # re-read after approving
        out_dir = d / "outputs"
        files = docs_out.write_outputs(data, out_dir, vid)
        store.record("outputs", self.who, {"version": vid, **files})
        row = repstats.record_from(data, prospect=self._prospect_for(d))
        repstats.upsert(self.cfg, data.get("rep") or self.who, row)
        results = {"files": files}
        hs = data.get("hubspot") or {}
        if hubspot and hs and not hs.get("error"):
            res = hubspot_summary.write(self.cfg, hs, approved=True)
            store.record("hubspot_write", self.who, res)
            results["hubspot"] = res
        if to_drive and drive.enabled(self.cfg):
            paths = [Path(files["docx"]), Path(files["pdf"])]
            if self.submit is not None:
                async def up():
                    return await asyncio.to_thread(drive.publish, self.cfg, data.get("rep") or self.who, paths)

                def done(res):
                    if isinstance(res, Exception):
                        store.record("drive_upload", self.who, {"error": str(res)})
                        self._toast(f"Google Drive upload failed: {res}", "error")
                    else:
                        store.record("drive_upload", self.who, res)
                        self._toast("Uploaded to Google Drive (your folder and the master folder).")
                    self._post_doc(name)
                self.submit(up(), done)
        self._toast(f"Approved {vid}. Saved Word and PDF copies." +
                    (" " + results["hubspot"].get("reason", "Written to HubSpot.") if "hubspot" in results else ""))
        self._post_doc(name)
        self.post("ac_list", {"calls": self.list_calls()})
        return results

    def _prospect_for(self, d: Path) -> str | None:
        ex = _read(d / "extraction.json", {}) or {}
        m = ex.get("match") or {}
        return m.get("slug") or m.get("new_name") or None

    def post_trends(self, rep: str | None = None) -> None:
        rep = rep or self.who
        self.post("tr_state", repstats.summary(self.cfg, rep) | {"reps": repstats.reps(self.cfg) or [rep]})

    # ---- uploads: a recording or transcript runs through the same pipeline --------------
    def ingest_rows(self, rows: list[dict], rep_label: str, title: str) -> str:
        """Save an uploaded call as a call folder (transcript, turns, metrics) and return its name."""
        from .metrics import Metrics
        from .prospects import turns_from
        from .transcript import PROSPECT, REP, Transcript, Utterance, fmt_clock
        tr, m = Transcript(), Metrics()
        for i, r in enumerate(rows):
            nxt = rows[i + 1]["t"] if i + 1 < len(rows) else r["t"] + len(r["text"].split()) / 2.7
            dur = max(0.5, min(float(nxt) - float(r["t"]), len(r["text"].split()) / 1.5))
            u = Utterance(REP if r["speaker"] == rep_label else PROSPECT, r["text"], float(r["t"]), dur)
            tr.add(u)
            m.add_utterance(u)
        end = tr.last_end()
        m.tick(end)
        m.finalize()
        stamp = datetime.now()
        root = self.calls_dir()
        name = stamp.strftime("%Y-%m-%d_%H-%M") + "_upload"
        n = 2
        while (root / name).exists():
            name = stamp.strftime("%Y-%m-%d_%H-%M") + f"_upload{n}"
            n += 1
        d = root / name
        d.mkdir(parents=True)
        (d / "transcript.txt").write_text(tr.text() + "\n", encoding="utf-8")
        with open(d / "transcript.jsonl", "w", encoding="utf-8") as f:
            for t in turns_from(tr):
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
        snap = m.snapshot()
        meta = {"title": title, "mode": "upload", "started": stamp.isoformat(timespec="seconds"),
                "length": fmt_clock(end), "rep": self.who}
        (d / "metrics.json").write_text(json.dumps({"meta": meta, **snap}, indent=2), encoding="utf-8")
        return name

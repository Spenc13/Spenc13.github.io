"""Per-rep statistics and progression. No targets and no grades.

Recorded for every approved call breakdown (stats/<rep>.jsonl, local, gitignored):
  talk-to-listen ratio, pace (rep words per minute), questions asked (total and open-ended
  share), key moments by type, outcome (stage reached, next step agreed), and time from
  first call to demo where it applies.

Baseline = the rep's first five recorded calls. Until then: "building baseline", no trend.
After that, each statistic is compared only with that rep's own baseline.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .config import APP_DIR, get

BASELINE_CALLS = 5
STATS = [
    # key, label, unit, direction: +1 = higher reads as improving, -1 = lower, 0 = no direction (just "higher/lower")
    ("talk_ratio", "Talk ratio (rep %)", "%", 0),
    ("pace_wpm", "Pace", "wpm", 0),
    ("questions_total", "Questions asked", "", +1),
    ("open_share", "Open-ended share", "%", +1),
    ("next_step_rate", "Next step agreed", "%", +1),
    ("stage_index", "Stage reached", "", +1),
]
STAGE_ORDER = ["no conversation", "opening", "discovery", "pain found", "presented", "objection open",
               "next step set", "closed"]
MOMENT_TYPES = ["hesitation", "buying_signal", "side_conversation", "strong_interest"]
CHANGE = 0.10        # a change of 10% or more against the baseline counts as a move


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "rep").lower()).strip("-") or "rep"


def root(cfg: dict) -> Path:
    p = Path(get(cfg, "stats.dir", "stats") or "stats")
    return p if p.is_absolute() else APP_DIR / p


def path(cfg: dict, rep: str) -> Path:
    return root(cfg) / f"{slug(rep)}.jsonl"


def record_from(d: dict, prospect: str | None = None) -> dict:
    """One row from an approved breakdown."""
    m = d.get("metrics") or {}
    q = m.get("questions") or {}
    res = d.get("result") or {}
    counts = {k: 0 for k in MOMENT_TYPES}
    for x in d.get("key_moments") or []:
        if x.get("type") in counts:
            counts[x["type"]] += 1
    stage = res.get("stage") or ""
    return {
        "call": d.get("call"),
        "date": d.get("date") or "",
        "rep": d.get("rep") or "",
        "prospect": prospect or None,
        "talk_ratio": (m.get("talk_ratio") or {}).get("rep_pct"),
        "pace_wpm": m.get("pace_wpm"),
        "questions_total": q.get("total"),
        "open_share": q.get("open_share_pct"),
        "moments": counts,
        "stage": stage,
        "stage_index": STAGE_ORDER.index(stage) if stage in STAGE_ORDER else None,
        "next_step_agreed": bool(res.get("next_step_agreed")),
        "next_step": res.get("next_step") or "",
        "demo_set": bool(res.get("next_step_agreed")) and bool(re.search(r"\b(demo|meeting|presentation|walk ?through)\b",
                                                                         res.get("next_step") or "", re.I)),
        "commitments": [f["item"] for f in d.get("followups") or []][:8],
    }


def load(cfg: dict, rep: str) -> list[dict]:
    p = path(cfg, rep)
    if not p.exists():
        return []
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    return sorted(rows, key=lambda r: (r.get("date") or "", r.get("call") or ""))


def upsert(cfg: dict, rep: str, row: dict) -> None:
    """Add or replace this call's row (a re-approved breakdown replaces its old row)."""
    rows = [r for r in load(cfg, rep) if r.get("call") != row.get("call")] + [row]
    rows.sort(key=lambda r: (r.get("date") or "", r.get("call") or ""))
    p = path(cfg, rep)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _val(r: dict, key: str):
    if key == "next_step_rate":
        return 100.0 if r.get("next_step_agreed") else 0.0
    v = r.get(key)
    return float(v) if isinstance(v, (int, float)) else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def time_to_demo(rows: list[dict]) -> list[dict]:
    """Per prospect: days from the first recorded call to the call that set a demo."""
    first, out = {}, []
    for r in rows:
        p = r.get("prospect")
        if not p or not r.get("date"):
            continue
        first.setdefault(p, r["date"])
        if r.get("demo_set") and not any(o["prospect"] == p for o in out):
            d0, d1 = date.fromisoformat(first[p]), date.fromisoformat(r["date"])
            out.append({"prospect": p, "first_call": first[p], "demo_call": r["date"], "days": (d1 - d0).days})
    return out


def summary(cfg: dict, rep: str) -> dict:
    rows = load(cfg, rep)
    n = len(rows)
    ready = n >= BASELINE_CALLS
    base_rows, recent = rows[:BASELINE_CALLS], rows[BASELINE_CALLS:][-BASELINE_CALLS:]
    stats, improving, not_improving, moved = [], [], [], []
    for key, label, unit, direction in STATS:
        series = [{"call": r.get("call"), "date": r.get("date"), "value": _val(r, key)} for r in rows]
        base = _mean(_val(r, key) for r in base_rows) if ready else None
        now = _mean(_val(r, key) for r in recent) if ready and recent else None
        trend = None
        if base is not None and now is not None:
            change = (now - base) / abs(base) if base else (1.0 if now > 0 else 0.0)
            if abs(change) < CHANGE:
                trend = "steady"
            elif direction == 0:
                trend = "higher" if change > 0 else "lower"
            else:
                trend = "improving" if change * direction > 0 else "not improving"
            if trend == "improving":
                improving.append(label)
            elif trend in ("not improving", "steady") and direction:
                not_improving.append(label)
            elif trend in ("higher", "lower"):
                moved.append(f"{label} {trend}")
        stats.append({"key": key, "label": label, "unit": unit, "series": series,
                      "baseline": None if base is None else round(base, 1),
                      "recent": None if now is None else round(now, 1), "trend": trend})
    if not ready:
        line = f"Building baseline: {n} of {BASELINE_CALLS} calls recorded."
    elif not recent:
        line = "Baseline set from the first five calls. Trends start with the next call."
    else:
        bits = []
        if improving:
            bits.append("Improving: " + ", ".join(improving) + ".")
        if not_improving:
            bits.append("Not improving yet: " + ", ".join(not_improving) + ".")
        if moved:
            bits.append("Changed: " + ", ".join(moved) + ".")
        line = " ".join(bits) or "No clear change against the baseline yet."
    moments = [{"call": r.get("call"), "date": r.get("date"), **{k: (r.get("moments") or {}).get(k, 0)
                                                                 for k in MOMENT_TYPES}} for r in rows]
    by_prospect: dict[str, list] = {}
    for r in rows:
        if r.get("prospect"):
            by_prospect.setdefault(r["prospect"], []).append(
                {"call": r.get("call"), "date": r.get("date"), "stage": r.get("stage"),
                 "next_step": r.get("next_step"), "commitments": r.get("commitments") or []})
    return {"rep": rep, "calls": n, "baseline_ready": ready, "baseline_calls": BASELINE_CALLS,
            "line": line, "stats": stats, "moments": moments, "moment_types": MOMENT_TYPES,
            "prospects": [{"prospect": k, "calls": v} for k, v in sorted(by_prospect.items())],
            "time_to_demo": time_to_demo(rows)}


def reps(cfg: dict) -> list[str]:
    r = root(cfg)
    out = []
    for p in sorted(r.glob("*.jsonl")) if r.exists() else []:
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()[:1] if x.strip()]
        out.append(rows[0].get("rep") if rows else p.stem)
    return out

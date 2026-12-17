"""After-call breakdown: the main product.

Runs automatically when a call ends. The rep reviews it before it is saved or shared.
Sections, in order:
  1. Result in one line (stage, next step agreed or not, biggest reason)
  2. Timeline of segments (opening, discovery, pain, presentation, objections, close):
     time range, what happened, a rating and its reason
  3. Key moments (5 to 8): timestamp, quote, what happened next
  4. Metrics (talk ratio, question mix, pace, objections handled)
  5. Follow-up checklist (promises, what to send, who to contact, what to confirm, by when)

No playbook check, no action steps, no practice drill, no letter grades, no overall score.
Every claim cites transcript turns; a claim whose citations don't check out is dropped.
"""
from __future__ import annotations

import re

from . import hubspot_summary

SEGMENTS = [("opening", "Opening"), ("discovery", "Discovery"), ("pain", "Pain"),
            ("presentation", "Presentation"), ("objections", "Objections"), ("close", "Close")]
SEGMENT_LABELS = dict(SEGMENTS)
RATINGS = ["worked", "mixed", "did not work"]
MOMENT_TYPES = ["hesitation", "buying_signal", "strong_interest", "side_conversation",
                "objection", "commitment", "turning_point"]
MOMENT_LABELS = {"hesitation": "Hesitation", "buying_signal": "Buying signal", "strong_interest": "Strong interest",
                 "side_conversation": "Side conversation", "objection": "Objection", "commitment": "Commitment",
                 "turning_point": "Turning point"}
FOLLOWUP_KINDS = ["promise", "send", "contact", "confirm"]
FOLLOWUP_LABELS = {"promise": "Promise", "send": "Send", "contact": "Contact", "confirm": "Confirm"}
STAGES = ["no conversation", "opening", "discovery", "pain found", "presented", "objection open",
          "next step set", "closed"]
MIN_MOMENTS, MAX_MOMENTS = 5, 8

_cites = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "result": {"type": "object", "properties": {
            "stage": {"type": "string", "enum": STAGES},
            "next_step_agreed": {"type": "boolean"},
            "next_step": {"type": "string"},
            "biggest_reason": {"type": "string"},
            "cites": _cites,
        }, "required": ["stage", "next_step_agreed", "next_step", "biggest_reason", "cites"],
            "additionalProperties": False},
        "segments": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string", "enum": [k for k, _ in SEGMENTS]},
            "start": {"type": "string"},
            "end": {"type": "string"},
            "what_happened": {"type": "string"},
            "rating": {"type": "string", "enum": RATINGS},
            "reason": {"type": "string"},
            "cites": _cites,
        }, "required": ["name", "start", "end", "what_happened", "rating", "reason", "cites"],
            "additionalProperties": False}},
        "key_moments": {"type": "array", "items": {"type": "object", "properties": {
            "turn": {"type": "string"},
            "type": {"type": "string", "enum": MOMENT_TYPES},
            "quote": {"type": "string"},
            "what_happened_next": {"type": "string"},
            "next_turn": {"type": "string"},
        }, "required": ["turn", "type", "quote", "what_happened_next", "next_turn"], "additionalProperties": False}},
        "objections": {"type": "array", "items": {"type": "object", "properties": {
            "objection": {"type": "string"},
            "turn": {"type": "string"},
            "response": {"type": "string"},
            "response_turn": {"type": "string"},
            "handled": {"type": "string", "enum": ["handled", "partly", "not handled"]},
        }, "required": ["objection", "turn", "response", "response_turn", "handled"], "additionalProperties": False}},
        "followups": {"type": "array", "items": {"type": "object", "properties": {
            "item": {"type": "string"},
            "kind": {"type": "string", "enum": FOLLOWUP_KINDS},
            "owner": {"type": "string", "enum": ["rep", "prospect", "both"]},
            "due": {"type": "string"},
            "cites": _cites,
        }, "required": ["item", "kind", "owner", "due", "cites"], "additionalProperties": False}},
    },
    "required": ["result", "segments", "key_moments", "objections", "followups"],
    "additionalProperties": False,
}

RULES = (
    "Write the after-call breakdown for this sales call. Turns are numbered (T0001...).\n"
    "Evidence rules (strict):\n"
    "- Every claim cites the turn IDs it comes from. No claim without a turn that shows it.\n"
    "- No praise without evidence: say something went well only when a cited turn shows it.\n"
    "- Quotes are copied word for word from the cited turn.\n"
    "- Use the prospect's own words for their goals and problems.\n"
    "Content rules:\n"
    "- result: the stage the call reached, whether a next step was agreed (what, day, time), and the single "
    "biggest reason for the result.\n"
    "- segments: only the parts the call actually had, in order. start and end are turn IDs. rating is "
    "worked / mixed / did not work, with a one-sentence reason that cites turns.\n"
    f"- key_moments: {MIN_MOMENTS} to {MAX_MOMENTS} moments (fewer only if the call was very short). turn is "
    "where it happened, next_turn is the turn that shows what happened next (empty if nothing followed).\n"
    "- objections: each concern the prospect raised, the response the rep used, and whether it was handled.\n"
    "- followups: everything promised or needed after the call: promises, what to send, who to contact, what "
    "to confirm, and by when (as said on the call; empty if no time was said).\n"
    "Do NOT include: letter grades, scores, an overall score, targets, a playbook check, action steps, "
    "advice for next time, or practice drills. Describe what happened; don't coach.\n"
    "Plain, short sentences."
)


def prompt(turns: list[dict], notes_text: str = "", outcome: dict | None = None, typed: str = "",
           note: str = "") -> str:
    from .prospects import turns_text
    parts = [RULES]
    if note:
        parts.append(note)
    if outcome:
        parts.append("Outcome tracker during the call (may be incomplete): " + str(outcome))
    if notes_text:
        parts.append("Live notes taken during the call (the rep's notes are marked; they are ground truth):\n"
                     + notes_text)
    if typed:
        parts.append("The rep typed these during the call (ground truth):\n" + typed)
    parts.append("Transcript:\n" + turns_text(turns))
    return "\n\n".join(parts)


# ------------------------------------------------------------------ validation
def _words(s: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]+", " ", (s or "").lower().replace("\u2019", "'")).split()


def quote_in(quote: str, text: str) -> bool:
    q, t = _words(quote), _words(text)
    if not q:
        return False
    if " ".join(q) in " ".join(t):
        return True
    # Light tolerance for punctuation or filler differences: 85% of the quote's words in order.
    i = hits = 0
    for w in q:
        j = i
        while j < len(t) and t[j] != w:
            j += 1
        if j < len(t):
            hits += 1
            i = j + 1
    return hits / len(q) >= 0.85


class Turns:
    def __init__(self, turns: list[dict]) -> None:
        self.by_id = {t["id"]: t for t in turns}
        self.order = [t["id"] for t in turns]

    def ref(self, tid: str) -> dict | None:
        t = self.by_id.get(str(tid or "").strip())
        return {"id": t["id"], "time": t["time"], "t": t["t"]} if t else None

    def refs(self, ids) -> list[dict]:
        out, seen = [], set()
        for i in ids or []:
            r = self.ref(i)
            if r and r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
        return out


def build(raw: dict, turns: list[dict], snap: dict, meta: dict) -> dict:
    """Validate the model output against the transcript and attach timestamps."""
    T = Turns(turns)
    dropped: list[str] = []

    res = raw.get("result") or {}
    rcites = T.refs(res.get("cites"))
    result = {
        "stage": res.get("stage") if res.get("stage") in STAGES else "",
        "next_step_agreed": bool(res.get("next_step_agreed")),
        "next_step": str(res.get("next_step") or "").strip(),
        "biggest_reason": str(res.get("biggest_reason") or "").strip() if rcites else "",
        "cites": rcites,
    }
    if not rcites and res.get("biggest_reason"):
        dropped.append("result reason (no valid citation)")

    segments = []
    for s in raw.get("segments") or []:
        a, b = T.ref(s.get("start")), T.ref(s.get("end"))
        cites = T.refs(s.get("cites"))
        if not a or not b or s.get("name") not in SEGMENT_LABELS:
            dropped.append(f"segment {s.get('name')} (bad time range)")
            continue
        if b["t"] < a["t"]:
            a, b = b, a
        seg = {"name": s["name"], "label": SEGMENT_LABELS[s["name"]], "start": a, "end": b,
               "what_happened": str(s.get("what_happened") or "").strip(),
               "rating": s.get("rating") if s.get("rating") in RATINGS else "",
               "reason": str(s.get("reason") or "").strip(), "cites": cites}
        if not cites:                      # a rating needs evidence
            seg["rating"], seg["reason"] = "", ""
            dropped.append(f"{seg['label']} rating (no valid citation)")
        segments.append(seg)
    segments.sort(key=lambda x: x["start"]["t"])

    moments = []
    for m in raw.get("key_moments") or []:
        r = T.ref(m.get("turn"))
        if not r or m.get("type") not in MOMENT_TYPES:
            dropped.append("moment (bad turn)")
            continue
        quote = str(m.get("quote") or "").strip()
        if not quote_in(quote, T.by_id[r["id"]]["text"]):
            dropped.append(f"moment at {r['time']} (quote not in that turn)")
            continue
        moments.append({**r, "type": m["type"], "label": MOMENT_LABELS[m["type"]], "quote": quote,
                        "speaker": T.by_id[r["id"]]["speaker"],
                        "what_happened_next": str(m.get("what_happened_next") or "").strip(),
                        "next": T.ref(m.get("next_turn"))})
    moments.sort(key=lambda x: x["t"])
    moments = moments[:MAX_MOMENTS]

    objections = []
    for o in raw.get("objections") or []:
        r = T.ref(o.get("turn"))
        if not r:
            dropped.append("objection (bad turn)")
            continue
        objections.append({"objection": str(o.get("objection") or "").strip(), "raised": r,
                           "response": str(o.get("response") or "").strip(),
                           "response_at": T.ref(o.get("response_turn")),
                           "handled": o.get("handled") if o.get("handled") in ("handled", "partly", "not handled")
                           else "not handled"})

    followups = []
    for f in raw.get("followups") or []:
        cites = T.refs(f.get("cites"))
        if not cites or f.get("kind") not in FOLLOWUP_KINDS or not str(f.get("item") or "").strip():
            dropped.append("follow-up (no valid citation)")
            continue
        followups.append({"item": str(f["item"]).strip(), "kind": f["kind"], "label": FOLLOWUP_LABELS[f["kind"]],
                          "owner": f.get("owner") or "rep", "due": str(f.get("due") or "").strip(),
                          "cites": cites, "done": False})

    return {
        "schema": 1,
        "call": meta.get("call", ""),
        "title": meta.get("title", ""),
        "rep": meta.get("rep", ""),
        "date": (meta.get("started") or "")[:10],
        "started": meta.get("started", ""),
        "length": meta.get("length", ""),
        "result": result,
        "segments": segments,
        "key_moments": moments,
        "metrics": metrics_from(snap, objections),
        "followups": followups,
        "dropped": dropped,
    }


def metrics_from(snap: dict, objections: list[dict]) -> dict:
    q = int(snap.get("questions") or 0)
    o = int(snap.get("open_questions") or 0)
    rep = snap.get("rep_share_pct")
    return {
        "talk_ratio": {"rep_pct": rep, "prospect_pct": None if rep is None else 100 - rep,
                       "rep_seconds": snap.get("rep_talk_seconds"), "prospect_seconds": snap.get("prospect_talk_seconds")},
        "questions": {"total": q, "open": o, "closed": max(0, q - o),
                      "open_share_pct": round(100 * o / q) if q else None},
        "pace_wpm": snap.get("rep_wpm"),
        "objections": objections,
        "objections_raised": len(objections),
        "objections_handled": sum(1 for x in objections if x["handled"] == "handled"),
        "objections_partly": sum(1 for x in objections if x["handled"] == "partly"),
    }


# ------------------------------------------------------------------ output helpers
def result_line(d: dict) -> str:
    r = d.get("result") or {}
    step = ("Next step agreed: " + (r.get("next_step") or "yes")) if r.get("next_step_agreed") else "No next step agreed"
    bits = [f"Stage: {r.get('stage') or 'unknown'}", step]
    if r.get("biggest_reason"):
        bits.append("Biggest reason: " + r["biggest_reason"])
    return ". ".join(bits) + "."


def cite_text(cites: list[dict]) -> str:
    return ", ".join(c["time"] for c in cites or [])


def sections(d: dict) -> list[dict]:
    """The five sections as plain rows. Word, PDF and Markdown are all built from this."""
    m = d.get("metrics") or {}
    tr, qs = m.get("talk_ratio") or {}, m.get("questions") or {}
    seg_rows = [[f"{s['start']['time']}–{s['end']['time']}", s["label"], s["what_happened"],
                 (s["rating"].capitalize() + (": " + s["reason"] if s["reason"] else "")) if s["rating"] else "–",
                 cite_text(s["cites"])] for s in d.get("segments") or []]
    mom_rows = [[x["time"], x["label"], f"\u201c{x['quote']}\u201d ({x['speaker']})",
                 x["what_happened_next"] + (f" ({x['next']['time']})" if x.get("next") else "")]
                for x in d.get("key_moments") or []]
    met_rows = [
        ["Talk ratio", f"Rep {tr.get('rep_pct', '–')}% · Prospect {tr.get('prospect_pct', '–')}%"
         if tr.get("rep_pct") is not None else "–"],
        ["Question mix", f"{qs.get('total', 0)} questions: {qs.get('open', 0)} open, {qs.get('closed', 0)} closed"],
        ["Pace", f"{m['pace_wpm']} words per minute" if m.get("pace_wpm") else "–"],
        ["Objections handled", f"{m.get('objections_handled', 0)} handled, {m.get('objections_partly', 0)} partly, "
                               f"of {m.get('objections_raised', 0)} raised"],
    ]
    for o in m.get("objections") or []:
        met_rows.append([f"Objection ({o['raised']['time']})",
                         f"{o['objection']}. Response: {o['response'] or '–'}"
                         + (f" ({o['response_at']['time']})" if o.get("response_at") else "") + f". {o['handled'].capitalize()}."])
    fu_rows = [["☑" if f.get("done") else "☐", f["label"], f["item"], f.get("owner", ""), f.get("due") or "–",
                cite_text(f["cites"])] for f in d.get("followups") or []]
    return [
        {"title": "Result", "text": result_line(d), "cites": cite_text((d.get("result") or {}).get("cites"))},
        {"title": "Timeline", "head": ["Time", "Segment", "What happened", "Rating and reason", "Cited"], "rows": seg_rows},
        {"title": "Key moments", "head": ["Time", "Type", "Quote", "What happened next"], "rows": mom_rows},
        {"title": "Metrics", "head": ["Metric", "Value"], "rows": met_rows},
        {"title": "Follow-up checklist", "head": ["", "Type", "Item", "Owner", "By when", "Cited"], "rows": fu_rows},
    ]


def to_markdown(d: dict) -> str:
    out = [f"# Call breakdown: {d.get('title') or d.get('call')}",
           f"{d.get('rep', '')} · {d.get('date', '')} · {d.get('length', '')}", ""]
    for sec in sections(d):
        out.append(f"## {sec['title']}")
        if "text" in sec:
            out.append(sec["text"] + (f" ({sec['cites']})" if sec.get("cites") else ""))
        elif sec["rows"]:
            out.append("| " + " | ".join(sec["head"]) + " |")
            out.append("|" + "---|" * len(sec["head"]))
            for r in sec["rows"]:
                out.append("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |")
        else:
            out.append("None.")
        out.append("")
    return "\n".join(out)


FORBIDDEN = re.compile(
    r"\b(letter grade|grade[ds]?\b|overall score|score[ds]?\b|/ ?100\b|playbook check|action steps?|"
    r"practice drill|drills?\b|targets?\b)", re.I)


def forbidden_terms(text: str) -> list[str]:
    """Words that must not appear in any breakdown output (grades, targets, playbook checks, drills)."""
    return sorted({m.group(0).lower() for m in FORBIDDEN.finditer(text or "")})


# ------------------------------------------------------------------ pipeline
async def generate(engine, turns: list[dict], snap: dict, meta: dict, notes_text: str = "",
                   outcome: dict | None = None, typed: str = "", note: str = "") -> dict:
    """One breakdown request plus one HubSpot-summary request; both validated against the transcript."""
    raw = await engine._json_request(prompt(turns, notes_text, outcome, typed, note), SCHEMA, 16000, "medium")
    data = build(raw, turns, snap, meta)
    try:
        hs_raw = await engine._json_request(hubspot_summary.prompt(turns, notes_text, typed),
                                            hubspot_summary.SCHEMA, 6000, "low")
        data["hubspot"] = hubspot_summary.build(hs_raw, turns)
    except Exception as e:                      # the breakdown stands on its own
        data["hubspot"] = {"error": f"HubSpot summary not generated ({type(e).__name__})"}
    return data

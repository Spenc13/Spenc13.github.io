"""HubSpot call summary: one short summary per call for the contact or deal record.

Content: next step (what, date, time, format); deadline or timing pressure; decision-maker
and approvals (and how long approval takes); blockers; open questions to answer before the
next call; what to send and by when; open objections with the response used; the
prospect's stated goal in their own words.

It is shown in the review screen first. Nothing is written to HubSpot unless the write is
turned on (hubspot.enabled AND hubspot.write_call_summaries) and the rep approves it.
Phone numbers and emails are always stripped from the body.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request

from .config import get

log = logging.getLogger(__name__)

_cites = {"type": "array", "items": {"type": "string"}}
SCHEMA = {
    "type": "object",
    "properties": {
        "next_step": {"type": "object", "properties": {
            "what": {"type": "string"}, "date": {"type": "string"}, "time": {"type": "string"},
            "format": {"type": "string"}, "cites": _cites},
            "required": ["what", "date", "time", "format", "cites"], "additionalProperties": False},
        "timing_pressure": {"type": "object", "properties": {"text": {"type": "string"}, "cites": _cites},
                            "required": ["text", "cites"], "additionalProperties": False},
        "decision": {"type": "object", "properties": {
            "decision_maker": {"type": "string"}, "approvals": {"type": "string"},
            "approval_time": {"type": "string"}, "cites": _cites},
            "required": ["decision_maker", "approvals", "approval_time", "cites"], "additionalProperties": False},
        "blockers": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "cites": _cites}, "required": ["text", "cites"], "additionalProperties": False}},
        "open_questions": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "cites": _cites}, "required": ["text", "cites"], "additionalProperties": False}},
        "to_send": {"type": "array", "items": {"type": "object", "properties": {
            "what": {"type": "string"}, "by_when": {"type": "string"}, "cites": _cites},
            "required": ["what", "by_when", "cites"], "additionalProperties": False}},
        "open_objections": {"type": "array", "items": {"type": "object", "properties": {
            "objection": {"type": "string"}, "response_used": {"type": "string"}, "cites": _cites},
            "required": ["objection", "response_used", "cites"], "additionalProperties": False}},
        "stated_goal": {"type": "object", "properties": {"quote": {"type": "string"}, "turn": {"type": "string"}},
                        "required": ["quote", "turn"], "additionalProperties": False},
    },
    "required": ["next_step", "timing_pressure", "decision", "blockers", "open_questions", "to_send",
                 "open_objections", "stated_goal"],
    "additionalProperties": False,
}

RULES = (
    "Write a short CRM call summary for the HubSpot record of this prospect. Turns are numbered (T0001...).\n"
    "Only what was said on the call; leave a field empty (\"\") when the call didn't cover it. Cite the turn IDs "
    "for every item. Keep each item under 20 words.\n"
    "- next_step: what was agreed, the date, the time, and the format (phone, Google Meet, in person).\n"
    "- timing_pressure: any deadline or timing pressure the prospect mentioned.\n"
    "- decision: who decides, who else must approve, and how long approval takes.\n"
    "- blockers: what could stop the deal.\n"
    "- open_questions: what the rep must answer before the next call.\n"
    "- to_send: what the rep promised to send and by when.\n"
    "- open_objections: objections still open, with the response the rep used.\n"
    "- stated_goal: the prospect's goal in their own words: copy the quote word for word and give its turn.\n"
    "Never include phone numbers or email addresses."
)


def prompt(turns: list[dict], notes_text: str = "", typed: str = "") -> str:
    from .prospects import turns_text
    parts = [RULES]
    if notes_text:
        parts.append("Live notes from the call:\n" + notes_text)
    if typed:
        parts.append("Typed by the rep during the call (ground truth):\n" + typed)
    parts.append("Transcript:\n" + turns_text(turns))
    return "\n\n".join(parts)


def build(raw: dict, turns: list[dict]) -> dict:
    from .aftercall import Turns, quote_in
    from .prospects import redact
    T = Turns(turns)

    def items(arr, keys):
        out = []
        for x in arr or []:
            cites = T.refs(x.get("cites"))
            row = {k: str(x.get(k) or "").strip() for k in keys}
            if cites and any(row.values()):
                out.append({**row, "cites": cites})
        return out

    ns = raw.get("next_step") or {}
    ns_c = T.refs(ns.get("cites"))
    dec = raw.get("decision") or {}
    dec_c = T.refs(dec.get("cites"))
    tp = raw.get("timing_pressure") or {}
    tp_c = T.refs(tp.get("cites"))
    goal = raw.get("stated_goal") or {}
    g_ref = T.ref(goal.get("turn"))
    g_ok = bool(g_ref and quote_in(goal.get("quote", ""), T.by_id[g_ref["id"]]["text"]))
    data = {
        "next_step": {k: str(ns.get(k) or "").strip() for k in ("what", "date", "time", "format")} | {"cites": ns_c}
        if ns_c else {"what": "", "date": "", "time": "", "format": "", "cites": []},
        "timing_pressure": {"text": str(tp.get("text") or "").strip(), "cites": tp_c} if tp_c else {"text": "", "cites": []},
        "decision": {k: str(dec.get(k) or "").strip() for k in ("decision_maker", "approvals", "approval_time")}
        | {"cites": dec_c} if dec_c else {"decision_maker": "", "approvals": "", "approval_time": "", "cites": []},
        "blockers": items(raw.get("blockers"), ["text"]),
        "open_questions": items(raw.get("open_questions"), ["text"]),
        "to_send": items(raw.get("to_send"), ["what", "by_when"]),
        "open_objections": items(raw.get("open_objections"), ["objection", "response_used"]),
        "stated_goal": {"quote": str(goal.get("quote") or "").strip(), "at": g_ref} if g_ok else {"quote": "", "at": None},
        "record": {"object": "contact", "id": ""},
        "write": {"approved": False, "written": None},
    }
    return redact(data)


def body(d: dict) -> str:
    """Plain-text note body for HubSpot. Phones and emails stripped."""
    from .prospects import redact
    ns, dec, tp = d.get("next_step") or {}, d.get("decision") or {}, d.get("timing_pressure") or {}
    lines = ["Call summary (Live Sales Coach)"]
    step = " · ".join(x for x in (ns.get("what"), ns.get("date"), ns.get("time"), ns.get("format")) if x)
    lines.append("Next step: " + (step or "none agreed"))
    if tp.get("text"):
        lines.append("Timing: " + tp["text"])
    who = "; ".join(x for x in (
        dec.get("decision_maker") and f"Decides: {dec['decision_maker']}",
        dec.get("approvals") and f"Approvals: {dec['approvals']}",
        dec.get("approval_time") and f"Approval takes: {dec['approval_time']}") if x)
    if who:
        lines.append("Decision: " + who)

    def block(title, rows):
        if rows:
            lines.append(title + ":")
            lines.extend("- " + r for r in rows)

    block("Blockers", [b["text"] for b in d.get("blockers") or []])
    block("Open questions before next call", [q["text"] for q in d.get("open_questions") or []])
    block("To send", [s["what"] + (f" (by {s['by_when']})" if s.get("by_when") else "") for s in d.get("to_send") or []])
    block("Open objections", [o["objection"] + (f" (response used: {o['response_used']})" if o.get("response_used") else "")
                              for o in d.get("open_objections") or []])
    g = d.get("stated_goal") or {}
    if g.get("quote"):
        lines.append(f"Their goal, in their words: \u201c{g['quote']}\u201d")
    return redact("\n".join(lines))


# ------------------------------------------------------------------ the write (off by default)
ASSOC = {"contact": 202, "deal": 214}       # HubSpot-defined note-to-object association types


def write_enabled(cfg: dict) -> bool:
    return bool(get(cfg, "hubspot.enabled", False)) and bool(get(cfg, "hubspot.write_call_summaries", False))


def write(cfg: dict, summary: dict, approved: bool, opener=urllib.request.urlopen) -> dict:
    """Write the summary as a Note on the contact or deal. Only when turned on AND approved."""
    if not write_enabled(cfg):
        return {"written": False, "reason": "HubSpot write is off (hubspot.enabled and hubspot.write_call_summaries)"}
    if not approved:
        return {"written": False, "reason": "Not approved"}
    rec = summary.get("record") or {}
    obj, rid = rec.get("object", "contact"), str(rec.get("id") or "").strip()
    if obj not in ASSOC or not rid.isdigit():
        return {"written": False, "reason": "Add the HubSpot contact or deal record ID first"}
    token = os.environ.get("HUBSPOT_TOKEN", "")
    if not token:
        return {"written": False, "reason": "HUBSPOT_TOKEN is not set"}
    payload = {
        "properties": {"hs_timestamp": int(time.time() * 1000), "hs_note_body": body(summary).replace("\n", "<br>")},
        "associations": [{"to": {"id": rid}, "types": [
            {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": ASSOC[obj]}]}],
    }
    req = urllib.request.Request("https://api.hubapi.com/crm/v3/objects/notes", method="POST",
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with opener(req, timeout=20) as r:
            out = json.loads(r.read().decode() or "{}")
        return {"written": True, "note_id": out.get("id"), "object": obj, "record_id": rid}
    except urllib.error.HTTPError as e:
        return {"written": False, "reason": f"HubSpot refused the write ({e.code})"}
    except OSError as e:
        return {"written": False, "reason": f"Couldn't reach HubSpot ({type(e).__name__})"}

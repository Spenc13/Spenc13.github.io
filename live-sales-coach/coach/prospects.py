"""Prospect folders, the post-call field merge, the review step, and Rev Ops records.

    prospects/
      <business-slug>/
        profile.json          current value of every field + the calls/lines that support it
        locks.json            fields Spencer locked (never changed by a later call)
        field-log.jsonl       every change, confirmation, rejection, and lock (audit trail)
        calls.jsonl           one line per call: date, sentiment, outcome (stored per call, never merged)
        revops_research.json  the Rev Ops record (no phone numbers or emails)
      _pending/<call>.json    extractions waiting for review (nothing is written until review is done)
      rev-ops-summary.json    counts across all prospects, rebuilt after each review

Merge rules (one place: propose()):
  empty field + evidence  -> "fill"      (accept, edit, or reject)
  same value              -> "same"      (kept; this call is added as supporting evidence)
  different value         -> "conflict"  (never overwritten silently: Spencer picks one)
  locked field            -> "locked"    (never changed; shown as a suggestion only)
  missing in this call    -> nothing     (the field is left alone)
  list field              -> "list_add"  (new items merged in, duplicates dropped)
  sentiment / outcome     -> "per_call"  (stored per call in calls.jsonl)
"""
from __future__ import annotations

import difflib
import json
import re
import time
from collections import Counter
from pathlib import Path

import yaml

from .config import APP_DIR, get

PHONE = re.compile(r"(?<!\w)(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\w)")
EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
CONTACT_KEYS = re.compile(r"phone|email|e_mail|mobile|cell|fax", re.I)
SKIP = re.compile(r"\b(?:llc|inc|co|corp|company|the|and|&)\b")


def redact(v):
    """Strip phone numbers and email addresses from any value (strings, lists, dicts)."""
    if isinstance(v, str):
        return EMAIL.sub("[email removed]", PHONE.sub("[phone removed]", v))
    if isinstance(v, list):
        return [redact(x) for x in v]
    if isinstance(v, dict):
        return {k: redact(x) for k, x in v.items() if not CONTACT_KEYS.search(str(k))}
    return v


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:60] or "unknown"


def root(cfg: dict) -> Path:
    p = Path(get(cfg, "prospects.dir", "prospects"))
    return p if p.is_absolute() else APP_DIR / p


# ------------------------------------------------------------------ fields
def load_fields(cfg: dict) -> list[dict]:
    p = Path(get(cfg, "prospects.fields_file", "prospect_fields.yaml"))
    p = p if p.is_absolute() else APP_DIR / p
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out = []
    for f in data.get("fields") or []:
        if not isinstance(f, dict) or not f.get("key"):
            continue
        key = re.sub(r"[^a-z0-9_]", "_", str(f["key"]).lower())
        if CONTACT_KEYS.search(key):
            continue                                   # never phone/email fields
        typ = f.get("type", "text") if f.get("type") in ("text", "number", "list", "per_call") else "text"
        out.append({"key": key, "label": f.get("label") or key.replace("_", " ").title(), "type": typ,
                    "hint": f.get("hint", ""), "revops": bool(f.get("revops", False))})
    return out


def _norm(v) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).strip()


def _num(v):
    text = str(v or "").replace(",", "").lower()
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    if m:
        return float(m.group())
    for w in re.findall(r"[a-z]+", text):
        if w in NUM_WORDS:
            return float(NUM_WORDS[w])
    return None


def same_value(a, b, typ: str = "text") -> bool:
    if typ == "number":
        na, nb = _num(a), _num(b)
        if na is not None and nb is not None:
            return na == nb
    return _norm(a) == _norm(b)


def _item_key(x: str) -> str:
    return _norm(x)


# ------------------------------------------------------------------ transcript turns
def turns_from(transcript) -> list[dict]:
    """Numbered turns (T0001...) for evidence. Typed lines are included as Spencer (typed)."""
    from .transcript import LABELS, fmt_clock
    rows = []
    for i, u in enumerate(transcript.finals, 1):
        who = "Spencer (typed)" if u.typed else LABELS[u.speaker]
        text = u.text + "".join(f" [{LABELS[s]}: {t}]" for s, t in u.asides)
        rows.append({"id": f"T{i:04d}", "t": round(u.t, 1), "time": fmt_clock(u.t), "speaker": who, "text": text})
    return rows


def turns_text(turns: list[dict]) -> str:
    return "\n".join(f"{r['id']} [{r['time']}] {r['speaker']}: {r['text']}" for r in turns)


# ------------------------------------------------------------------ extraction
def extraction_schema(fields: list[dict]) -> dict:
    return {
        "type": "object",
        "properties": {"fields": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "enum": [f["key"] for f in fields]},
                "value": {"type": "string"},
                "items": {"type": "array", "items": {"type": "string"}},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number"},
            },
            "required": ["key", "value", "items", "evidence", "confidence"],
            "additionalProperties": False}}},
        "required": ["fields"],
        "additionalProperties": False,
    }


def extraction_prompt(fields: list[dict], turns: list[dict], typed_note: str = "") -> str:
    spec = "\n".join(f"- {f['key']} ({f['type']}): {f['hint'] or f['label']}" for f in fields)
    return (
        "You are the notetaker for a finished sales call (Spencer at Olly Olly, local digital marketing for roofing, "
        "remodeling, and pool businesses, calling a business owner). Extract the fields below from THIS call only.\n"
        "Rules:\n"
        "- Only what was actually said in the call. Omit a field that wasn't discussed (don't output it at all).\n"
        "- Every field needs evidence: the turn IDs (like T0012) of the lines that support it. No evidence, no field.\n"
        "- text/number/per_call fields: put the answer in value (short, in the prospect's terms) and leave items "
        "empty. list fields: put each item in items (short phrases) and leave value empty.\n"
        "- confidence from 0 to 1: 0.9+ when said plainly, 0.6 to 0.8 when implied or partly heard, below 0.5 "
        "when it's a guess (prefer to omit).\n"
        "- Lines labeled Spencer (typed) are ground truth and override the transcript.\n"
        "- Never extract phone numbers or email addresses.\n\n"
        f"Fields:\n{spec}\n\n" + (typed_note + "\n\n" if typed_note else "") +
        f"Transcript (turn ID, time, speaker, text):\n{turns_text(turns)}"
    )


NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
             "fifty": 50, "hundred": 100, "thousand": 1000, "grand": 1000, "k": 1000}


def _support_tokens(text: str) -> set[str]:
    from .library import tokens
    toks = set(tokens(text)) | set(re.findall(r"\d+", text.replace(",", "")))
    toks |= {str(NUM_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in NUM_WORDS}
    return toks


def supported(value, cited_text: str) -> bool:
    """Does the cited text share a content word (or number) with the value?"""
    vals = value if isinstance(value, list) else [value]
    have = _support_tokens(cited_text)
    return all(_support_tokens(str(v)) & have for v in vals if str(v).strip())


def validate_extraction(raw: dict, turns: list[dict], fields: list[dict]) -> dict:
    """Keep only fields with real evidence. Returns {key: {value|items, evidence, confidence, quotes}}."""
    ids = {r["id"]: r for r in turns}
    by_key = {f["key"]: f for f in fields}
    out: dict = {}
    for f in (raw or {}).get("fields", []):
        key = f.get("key")
        fd = by_key.get(key)
        if not fd:
            continue
        ev = [e for e in dict.fromkeys(str(x).strip().upper() for x in f.get("evidence") or []) if e in ids]
        if not ev:
            continue                                     # no valid evidence: not a fact from this call
        conf = f.get("confidence")
        conf = max(0.0, min(1.0, float(conf))) if isinstance(conf, (int, float)) else 0.5
        entry = {"evidence": ev, "confidence": round(conf, 2),
                 "quotes": [f"{i} [{ids[i]['time']}] {ids[i]['speaker']}: {ids[i]['text']}" for i in ev[:3]]}
        if fd["type"] == "list":
            items = [redact(str(x).strip()) for x in f.get("items") or [] if str(x).strip()]
            if not items and str(f.get("value") or "").strip():
                items = [redact(str(f["value"]).strip())]
            seen, uniq = set(), []
            for it in items:
                k = _item_key(it)
                if k and k not in seen:
                    seen.add(k)
                    uniq.append(it)
            if not uniq:
                continue
            entry["items"] = uniq
            if key in out:                               # same key twice: merge
                for it in uniq:
                    if _item_key(it) not in {_item_key(x) for x in out[key]["items"]}:
                        out[key]["items"].append(it)
                out[key]["evidence"] = list(dict.fromkeys(out[key]["evidence"] + ev))
                continue
        else:
            val = redact(str(f.get("value") or "").strip())
            if not val and f.get("items"):
                val = redact(", ".join(str(x) for x in f["items"]))
            if not val or "[phone removed]" == val or "[email removed]" == val:
                continue
            entry["value"] = val
            if key in out and out[key]["confidence"] >= entry["confidence"]:
                continue
        if fd["type"] != "per_call":
            cited = " ".join(ids[i]["text"] for i in entry["evidence"])
            ok = supported(entry.get("items") or entry.get("value"), cited)
            if not ok and key == "vertical":
                from .library import VERTICAL_WORDS
                words = VERTICAL_WORDS.get(str(entry.get("value", "")).lower(), ())
                ok = any(re.search(r"\b" + re.escape(w) + r"\b", cited.lower()) for w in words)
            if not ok:
                entry["weak_evidence"] = True              # cited lines don't mention it: flag it in review
                entry["confidence"] = min(entry["confidence"], 0.4)
        out[key] = entry
    return out


# ------------------------------------------------------------------ prospect folder IO
def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _append_jsonl(p: Path, rows: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read_jsonl(p: Path) -> list[dict]:
    try:
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError):
        return []


def prospect_dir(cfg: dict, s: str) -> Path:
    return root(cfg) / slug(s)


def load_profile(cfg: dict, s: str) -> dict:
    return _read_json(prospect_dir(cfg, s) / "profile.json", {"slug": slug(s), "fields": {}})


def load_locks(cfg: dict, s: str) -> dict:
    return _read_json(prospect_dir(cfg, s) / "locks.json", {})


def load_calls(cfg: dict, s: str) -> list[dict]:
    return _read_jsonl(prospect_dir(cfg, s) / "calls.jsonl")


def field_value(profile: dict, key: str):
    f = (profile.get("fields") or {}).get(key) or {}
    return f.get("items") if "items" in f else f.get("value")


def list_prospects(cfg: dict) -> list[dict]:
    r = root(cfg)
    if not r.exists():
        return []
    out = []
    for d in sorted(r.iterdir()):
        if not d.is_dir() or d.name.startswith((".", "_")) or not (d / "profile.json").exists():
            continue
        p = _read_json(d / "profile.json", {})
        calls = _read_jsonl(d / "calls.jsonl")
        out.append({"slug": d.name, "business_name": p.get("business_name") or d.name,
                    "owner_name": field_value(p, "owner_name") or "", "vertical": field_value(p, "vertical") or "",
                    "city": field_value(p, "city") or "", "calls": len(calls),
                    "last_call": calls[-1].get("date", "") if calls else "",
                    "last_outcome": (calls[-1].get("outcome") or {}).get("value", "") if calls else "",
                    "hubspot_record_id": p.get("hubspot_record_id", "")})
    out.sort(key=lambda x: x["last_call"], reverse=True)
    return out


# ------------------------------------------------------------------ matching a call to a prospect
def _name_score(a: str, b: str) -> float:
    na, nb = SKIP.sub(" ", _norm(a)).split(), SKIP.sub(" ", _norm(b)).split()
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, " ".join(na), " ".join(nb)).ratio()


def match_prospect(cfg: dict, extraction: dict, call_info: dict | None = None) -> dict:
    """matched (clear), new (no similar prospect), or unclear (ask Spencer)."""
    info = call_info or {}
    biz = (extraction.get("business_name") or {}).get("value") or (info.get("glossary") or {}).get("Company") or ""
    owner = (extraction.get("owner_name") or {}).get("value") or (info.get("glossary") or {}).get("Prospect") or ""
    record = info.get("hubspot_record") or ""
    cands = []
    for p in list_prospects(cfg):
        score = 0.0
        if record and p.get("hubspot_record_id") == record:
            score = 1.0
        else:
            score = _name_score(biz, p["business_name"]) if biz else 0.0
            if owner and p["owner_name"] and _norm(owner) == _norm(p["owner_name"]):
                score = min(1.0, score + 0.2) if biz else 0.75
        if score >= 0.45:
            cands.append({"slug": p["slug"], "business_name": p["business_name"], "owner_name": p["owner_name"],
                          "score": round(score, 2)})
    cands.sort(key=lambda c: -c["score"])
    best = cands[0]["score"] if cands else 0.0
    second = cands[1]["score"] if len(cands) > 1 else 0.0
    if best >= 0.9 and best - second >= 0.1:
        state = "matched"
    elif best < 0.6 and biz:
        state = "new"
    else:
        state = "unclear"
    return {"state": state, "slug": cands[0]["slug"] if state == "matched" else None,
            "new_name": biz, "candidates": cands[:5], "hubspot_record": record}


# ------------------------------------------------------------------ the merge rules
def propose(profile: dict, locks: dict, extraction: dict, fields: list[dict]) -> list[dict]:
    changes = []
    cur_fields = profile.get("fields") or {}
    for fd in fields:
        key, typ = fd["key"], fd["type"]
        ex = extraction.get(key)
        if not ex:
            continue                                         # missing in this call: leave it alone
        base = {"key": key, "label": fd["label"], "type": typ, "evidence": ex["evidence"],
                "confidence": ex["confidence"], "quotes": ex.get("quotes", []),
                "weak_evidence": bool(ex.get("weak_evidence"))}
        locked = bool(locks.get(key))
        cur = cur_fields.get(key) or {}
        if typ == "per_call":
            changes.append({**base, "kind": "per_call", "current": None, "proposed": ex["value"]})
        elif typ == "list":
            have = list(cur.get("items") or [])
            have_keys = {_item_key(x) for x in have}
            new_items = [x for x in ex["items"] if _item_key(x) not in have_keys]
            if not new_items:
                changes.append({**base, "kind": "same", "current": have, "proposed": have})
            elif locked:
                changes.append({**base, "kind": "locked", "current": have, "proposed": new_items})
            else:
                changes.append({**base, "kind": "list_add", "current": have, "proposed": new_items})
        else:
            old = cur.get("value")
            new = ex["value"]
            if old not in (None, "") and same_value(old, new, typ):
                changes.append({**base, "kind": "same", "current": old, "proposed": old})
            elif locked:
                changes.append({**base, "kind": "locked", "current": old, "proposed": new})
            elif old in (None, ""):
                changes.append({**base, "kind": "fill", "current": None, "proposed": new})
            else:
                changes.append({**base, "kind": "conflict", "current": old, "proposed": new})
    for i, c in enumerate(changes, 1):
        c["id"] = f"c{i}"
    return changes


NEEDS_DECISION = ("fill", "conflict", "list_add", "per_call")


def missing_decisions(changes: list[dict], decisions: dict) -> list[str]:
    return [c["label"] for c in changes
            if c["kind"] in NEEDS_DECISION and (decisions.get(c["id"]) or {}).get("action") not in
            ("accept", "edit", "reject")]


# ------------------------------------------------------------------ pending reviews
def pending_dir(cfg: dict) -> Path:
    return root(cfg) / "_pending"


def save_pending(cfg: dict, rec: dict) -> Path:
    p = pending_dir(cfg) / f"{rec['call']}.json"
    _write_json(p, rec)
    return p


def list_pending(cfg: dict) -> list[dict]:
    d = pending_dir(cfg)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json"), reverse=True):
        r = _read_json(p, None)
        if r:
            out.append({"call": r["call"], "created": r.get("created", ""),
                        "business": (r.get("match") or {}).get("new_name") or "",
                        "match_state": (r.get("match") or {}).get("state"),
                        "changes": sum(1 for c in r.get("changes", []) if c["kind"] != "same")})
    return out


def load_pending(cfg: dict, call: str) -> dict | None:
    return _read_json(pending_dir(cfg) / f"{Path(call).name}.json", None)


def discard_pending(cfg: dict, call: str) -> None:
    try:
        (pending_dir(cfg) / f"{Path(call).name}.json").unlink()
    except OSError:
        pass


def build_pending(cfg: dict, call: str, call_dir: str, turns: list[dict], extraction: dict,
                  call_info: dict | None = None, slug_choice: str | None = None) -> dict:
    """Match the call and propose changes against the matched prospect (or an empty one)."""
    fields = load_fields(cfg)
    m = match_prospect(cfg, extraction, call_info)
    target = slug_choice or m["slug"]
    profile = load_profile(cfg, target) if target else {"fields": {}}
    locks = load_locks(cfg, target) if target else {}
    return {"call": call, "call_dir": call_dir, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "match": m, "target": target, "extraction": extraction,
            "changes": propose(profile, locks, extraction, fields), "turns": turns,
            "hubspot_record": (call_info or {}).get("hubspot_record") or ""}


def retarget(cfg: dict, rec: dict, slug_choice: str | None, new_name: str | None = None) -> dict:
    """Spencer picked a different prospect (or 'new'): recompute the proposals against it."""
    fields = load_fields(cfg)
    if slug_choice:
        profile, locks = load_profile(cfg, slug_choice), load_locks(cfg, slug_choice)
        rec["target"] = slug(slug_choice)
    else:
        profile, locks = {"fields": {}}, {}
        rec["target"] = None
        if new_name:
            rec["match"]["new_name"] = new_name
    rec["match"]["state"] = "chosen"
    rec["changes"] = propose(profile, locks, rec["extraction"], fields)
    return rec


# ------------------------------------------------------------------ applying a finished review
def apply_review(cfg: dict, rec: dict, decisions: dict) -> dict:
    """Write everything Spencer approved. Raises ValueError if the review isn't complete."""
    if rec["match"].get("state") == "unclear" and not rec.get("target"):
        raise ValueError("Choose which prospect this call belongs to (or create a new one) first.")
    missing = missing_decisions(rec["changes"], decisions)
    if missing:
        raise ValueError("Review isn't finished. Decide on: " + ", ".join(missing))
    name = rec.get("target")
    if not name:
        biz = rec["match"].get("new_name") or ""
        for c in rec["changes"]:
            d = decisions.get(c["id"]) or {}
            if c["key"] == "business_name" and d.get("action") in ("accept", "edit"):
                biz = d.get("value") if d.get("action") == "edit" else c["proposed"]
        if not biz:
            raise ValueError("This call needs a business name to create a prospect folder.")
        name = slug(biz)
    pdir = prospect_dir(cfg, name)
    profile = load_profile(cfg, name)
    locks = load_locks(cfg, name)
    profile.setdefault("fields", {})
    profile.setdefault("created", time.strftime("%Y-%m-%d %H:%M:%S"))
    profile["slug"] = pdir.name
    if rec.get("hubspot_record") and not profile.get("hubspot_record_id"):
        profile["hubspot_record_id"] = rec["hubspot_record"]
    call, now = rec["call"], time.strftime("%Y-%m-%d %H:%M:%S")
    log, per_call = [], {}
    written = 0
    for c in rec["changes"]:
        d = decisions.get(c["id"]) or {}
        action = d.get("action") or ("accept" if c["kind"] == "same" else "reject")
        key = c["key"]
        evidence = {"call": call, "turns": c["evidence"]}
        entry = {"time": now, "call": call, "field": key, "kind": c["kind"], "confidence": c["confidence"],
                 "evidence": c["evidence"]}
        if c["kind"] == "locked" or locks.get(key):
            log.append({**entry, "action": "kept_locked", "old": c["current"], "suggested": c["proposed"]})
            continue
        if action == "reject":
            log.append({**entry, "action": "rejected", "old": c["current"], "suggested": c["proposed"]})
            if d.get("lock"):
                locks[key] = True
                log.append({**entry, "action": "locked", "value": c["current"]})
            continue
        value = d.get("value") if action == "edit" else c["proposed"]
        value = redact(value)
        if c["type"] == "per_call":
            per_call[key] = {"value": value, "evidence": c["evidence"], "confidence": c["confidence"]}
            log.append({**entry, "action": "stored_per_call", "new": value})
            continue
        f = profile["fields"].setdefault(key, {})
        if c["type"] == "list":
            items = value if isinstance(value, list) else [x.strip() for x in str(value).split(",") if x.strip()]
            have = list(f.get("items") or [])
            keys = {_item_key(x) for x in have}
            added = [x for x in items if _item_key(x) not in keys]
            f["items"] = have + added
            f.setdefault("evidence", []).append(evidence)
            f["updated"] = now
            log.append({**entry, "action": "confirmed" if c["kind"] == "same" else "list_added",
                        "new": added, "edited": action == "edit"})
        else:
            old = f.get("value")
            f["value"] = value
            f.setdefault("evidence", []).append(evidence)
            f["updated"] = now
            act = "confirmed" if c["kind"] == "same" else ("filled" if old in (None, "") else "changed")
            log.append({**entry, "action": act, "old": old, "new": value, "edited": action == "edit"})
        if c["kind"] != "same":
            written += 1
        if d.get("lock"):
            locks[key] = True
            log.append({**entry, "action": "locked", "value": value})
    if field_value(profile, "business_name"):
        profile["business_name"] = field_value(profile, "business_name")
    profile.setdefault("business_name", rec["match"].get("new_name") or pdir.name)
    profile["updated"] = now
    _write_json(pdir / "profile.json", profile)
    _write_json(pdir / "locks.json", locks)
    _append_jsonl(pdir / "field-log.jsonl", log)
    _append_jsonl(pdir / "calls.jsonl", [{"call": call, "date": now, "call_dir": rec.get("call_dir", ""), **per_call}])
    rr = write_revops(cfg, pdir.name)
    summary = rebuild_summary(cfg)
    from .hubspot_hook import push
    hub = push(cfg, rr)                                   # off by default: never writes
    discard_pending(cfg, call)
    return {"slug": pdir.name, "written": written, "log_entries": len(log), "summary": summary, "hubspot": hub}


# ------------------------------------------------------------------ pre-call brief
def _minus(items: list[str], remove: list[str]) -> list[str]:
    gone = [_norm(x) for x in remove]
    return [x for x in items if not any(_name_score(x, g) >= 0.75 for g in gone)]


def brief(cfg: dict, s: str) -> dict:
    p = load_profile(cfg, s)
    calls = load_calls(cfg, s)
    fv = lambda k: field_value(p, k)
    last = calls[-1] if calls else {}
    return {
        "slug": slug(s), "business_name": p.get("business_name") or s,
        "owner_name": fv("owner_name") or "", "vertical": fv("vertical") or "", "city": fv("city") or "",
        "calls": len(calls), "last_call": last.get("date", ""),
        "last_outcome": (last.get("outcome") or {}).get("value", ""),
        "last_sentiment": (last.get("sentiment") or {}).get("value", ""),
        "next_appointment": fv("next_appointment") or "",
        "open_questions": fv("open_questions") or [],
        "unresolved_objections": _minus(fv("open_objections") or [], fv("resolved_objections") or []),
        "promised_follow_ups": fv("promised_follow_ups") or [],
        "pending_approvals": fv("pending_approvals") or [],
        "key_facts": {k: fv(k) for k in ("crew_size", "jobs_needed_per_month", "avg_job_profit", "marketing_spend",
                                          "lead_sources", "pain_points", "decision_makers") if fv(k)},
        "locked": sorted(k for k, v in load_locks(cfg, s).items() if v),
    }


def brief_text(b: dict) -> str:
    def sec(title, items):
        return f"{title}: " + ("; ".join(items) if items else "none") + "\n"
    facts = "; ".join(f"{k.replace('_', ' ')}: {', '.join(v) if isinstance(v, list) else v}"
                      for k, v in b["key_facts"].items())
    return (f"Pre-call brief for {b['business_name']} (follow-up call; {b['calls']} earlier call(s), last outcome: "
            f"{b['last_outcome'] or 'unknown'}).\n"
            + (f"Owner: {b['owner_name']}. " if b["owner_name"] else "")
            + (f"Next appointment on file: {b['next_appointment']}.\n" if b["next_appointment"] else "")
            + sec("Open questions", b["open_questions"]) + sec("Unresolved objections", b["unresolved_objections"])
            + sec("Promised follow-ups", b["promised_follow_ups"]) + sec("Pending approvals", b["pending_approvals"])
            + (f"Known facts: {facts}\n" if facts else "")
            + "Don't re-ask what's already known; close the open loops above.")


def find_for_call(cfg: dict, call_info: dict | None) -> str | None:
    """Before a call: the prospect folder for this dialer/HubSpot record or company name, if one is clear."""
    info = call_info or {}
    rec = info.get("hubspot_record")
    company = (info.get("glossary") or {}).get("Company") or ""
    best, score = None, 0.0
    for p in list_prospects(cfg):
        if rec and p.get("hubspot_record_id") == rec:
            return p["slug"]
        if company:
            sc = _name_score(company, p["business_name"])
            if sc > score:
                best, score = p["slug"], sc
    return best if score >= 0.9 else None


# ------------------------------------------------------------------ Rev Ops
def write_revops(cfg: dict, s: str) -> dict:
    """revops_research.json: business + owner name, research fields, call history. No phones or emails;
    the HubSpot record is linked by ID only."""
    fields = load_fields(cfg)
    p = load_profile(cfg, s)
    calls = load_calls(cfg, s)
    fv = lambda k: field_value(p, k)
    rec_id = p.get("hubspot_record_id") or ""
    portal = str(get(cfg, "hubspot.portal_id", "") or "")
    record = {
        "business_name": p.get("business_name") or s,
        "owner_name": fv("owner_name") or "",
        "hubspot_record_id": rec_id,
        "hubspot_record_url": (f"https://app.hubspot.com/contacts/{portal}/record/"
                               f"{'0-2' if rec_id.startswith('company:') else '0-1'}/{rec_id.split(':')[-1]}"
                               if rec_id and portal else ""),
        "research": {f["key"]: fv(f["key"]) for f in fields
                     if f["revops"] and f["type"] != "per_call" and f["key"] not in ("business_name", "owner_name")
                     and fv(f["key"]) not in (None, "", [])},
        "calls": [{"date": c.get("date", ""), "outcome": (c.get("outcome") or {}).get("value", ""),
                   "sentiment": (c.get("sentiment") or {}).get("value", "")} for c in calls],
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    record = redact(record)
    _write_json(prospect_dir(cfg, s) / "revops_research.json", record)
    return record


def _bucket(v: str) -> str:
    return " ".join(str(v or "").strip().split()).title() or "Unknown"


OUTCOME_WORDS = (("demo", "Demo set"), ("otf", "Went OTF"), ("on the fly", "Went OTF"), ("follow", "Follow-up set"),
                 ("not interested", "Not interested"), ("no decision", "No decision"))


def _outcome(v: str) -> str:
    low = str(v or "").lower()
    for w, label in OUTCOME_WORDS:
        if w in low:
            return label
    return _bucket(v)


def rebuild_summary(cfg: dict) -> dict:
    by_vertical, by_city, by_objection, by_outcome, latest = Counter(), Counter(), Counter(), Counter(), Counter()
    n = 0
    r = root(cfg)
    for d in sorted(r.iterdir()) if r.exists() else []:
        if not d.is_dir() or d.name.startswith((".", "_")):
            continue
        rr = _read_json(d / "revops_research.json", None)
        if not rr:
            continue
        n += 1
        res = rr.get("research") or {}
        by_vertical[_bucket(res.get("vertical"))] += 1
        by_city[_bucket(res.get("city"))] += 1
        for k in ("open_objections", "resolved_objections"):
            for o in res.get(k) or []:
                by_objection[_bucket(o)] += 1
        for c in rr.get("calls") or []:
            by_outcome[_outcome(c.get("outcome"))] += 1
        if rr.get("calls"):
            latest[_outcome(rr["calls"][-1].get("outcome"))] += 1
    summary = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "prospects": n,
               "by_vertical": dict(by_vertical.most_common()), "by_city": dict(by_city.most_common()),
               "by_objection": dict(by_objection.most_common()), "by_outcome_all_calls": dict(by_outcome.most_common()),
               "by_latest_outcome": dict(latest.most_common())}
    _write_json(r / "rev-ops-summary.json", redact(summary))
    return summary

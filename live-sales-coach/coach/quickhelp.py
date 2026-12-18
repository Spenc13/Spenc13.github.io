"""Quick Help: four on-call buttons that each return one "Say this" line and a short note.

  Quick Tip       what to do or say next, right now
  Quick Question  one question to ask next (never a close, unless the rep picks the close version)
  Expand On That  build on what the prospect just said (allowed during rapport)
  Ask Coach       the rep's own question, answered the same way

Each request is logged to coach.jsonl in the call folder (kind, prompt label, reply, latency).
"""
from __future__ import annotations

import re

KINDS = {
    "tip": "Quick Tip",
    "question": "Quick Question",
    "close": "Quick Question: close",
    "expand": "Expand On That",
    "ask": "Ask Coach",
}

NO_CLOSE = (
    "Do NOT suggest a close: no asking for the appointment, a demo, a time, a meeting, or a commitment. "
    "The rep has not asked for one."
)

ASKS = {
    "tip": "Give the rep the single most useful thing to say next, right now. " + NO_CLOSE,
    "question": "Give the rep ONE question to ask next that moves discovery forward. " + NO_CLOSE,
    "close": ("The rep chose to close. Give ONE closing question that asks for the next step (a specific day and "
              "time, or an either/or choice of two times). If no recap of their pain was given yet, open with one "
              "short sentence recapping it in their words."),
    "expand": ("Help the rep build on what the prospect said last: one line that picks up their exact words and "
               "invites them to say more. Rapport is fine here; stay on their topic. " + NO_CLOSE),
    "ask": "The rep asked you: \"{q}\". Answer with the line they should say. " + NO_CLOSE,
}

FORMAT = (
    "Reply with exactly two lines and nothing else:\n"
    "SAY: <the rep's exact spoken words, first person, 8 to 30 words, at most one question>\n"
    "NOTE: <why, in under 12 words>"
)

_SAY = re.compile(r"^\s*\**\s*say(?: this)?\s*\**\s*[:\-–—]\s*(.*)$", re.I)
_NOTE = re.compile(r"^\s*\**\s*note\s*\**\s*[:\-–—]\s*(.*)$", re.I)

MAX_NOTE_WORDS = 11


def build_prompt(kind: str, recent: str, summary: str = "", stage: str = "", context: str = "",
                 question: str = "") -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown Quick Help kind: {kind}")
    ask = ASKS[kind].replace("{q}", question.strip().replace('"', "'"))
    parts = []
    if stage:
        parts.append(f"Call stage right now: {stage}.")
    parts.append("Call summary so far:\n" + (summary.strip() or "(call just started)"))
    parts.append("Last part of the call:\n" + (recent.strip() or "(nothing transcribed yet)"))
    if context:
        parts.append(context.strip())
    parts.append(ask)
    parts.append(FORMAT)
    return "\n\n".join(parts)


def _clean(s: str) -> str:
    return s.strip().strip("*").strip().strip('"\u201c\u201d').strip()


def parse(text: str) -> dict:
    """{"say": ..., "note": ...}. A partial stream returns what's there so far.
    The note is cut to under 12 words."""
    say, note = "", ""
    cur = None
    for line in (text or "").splitlines():
        m = _SAY.match(line)
        if m:
            cur, say = "say", m.group(1)
            continue
        m = _NOTE.match(line)
        if m:
            cur, note = "note", m.group(1)
            continue
        if cur == "say" and line.strip():
            say += " " + line.strip()
        elif cur == "note" and line.strip():
            note += " " + line.strip()
    if not say and not note and text and ":" not in text[:12]:
        say = text                      # model ignored the labels: treat it all as the line
    words = _clean(note).split()
    note = " ".join(words[:MAX_NOTE_WORDS])
    return {"say": _clean(say), "note": note}


CLOSE_WORDS = re.compile(
    r"\b(appointment|demo|schedule|calendar|book (?:a|you|it)|set (?:up )?a time|what time works|"
    r"(?:monday|tuesday|wednesday|thursday|friday)\b.*\b(?:at|or)\b|\d{1,2}(?::\d\d)?\s?(?:am|pm))",
    re.I,
)


def looks_like_close(say: str) -> bool:
    return bool(CLOSE_WORDS.search(say or ""))

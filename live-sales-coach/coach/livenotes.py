"""Live notes panel: short, timestamped notes taken during the call, each linked to its
transcript line. The rep can add, edit, or remove any entry; edits are marked as theirs.

Nothing here is written to a prospect file. The notes are saved with the call
(live_notes.json) and feed the after-call breakdown and review.
"""
from __future__ import annotations

import itertools
import re
from datetime import datetime

from .metrics import count_questions
from .transcript import REP, fmt_clock

SECTIONS = [
    ("business", "Business"),
    ("marketing", "Marketing today"),
    ("pain", "Pain and goals"),
    ("decision", "Decision and money"),
    ("objections", "Objections"),
    ("questions", "Questions asked"),
    ("commitments", "Commitments"),
    ("moments", "Moments"),
]
SECTION_KEYS = [k for k, _ in SECTIONS]
MOMENT_TAGS = ["hesitation", "buying_signal", "side_conversation", "strong_interest"]
TAG_LABELS = {"hesitation": "Hesitation", "buying_signal": "Buying signal",
              "side_conversation": "Side conversation", "strong_interest": "Strong interest"}

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {"notes": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "section": {"type": "string", "enum": [k for k in SECTION_KEYS if k != "questions"]},
            "text": {"type": "string"},
            "line": {"type": "integer"},
            "tag": {"type": "string", "enum": [""] + MOMENT_TAGS},
        },
        "required": ["section", "text", "line", "tag"],
        "additionalProperties": False,
    }}},
    "required": ["notes"],
    "additionalProperties": False,
}

EXTRACT_RULES = (
    "You take live notes for a sales rep during a call. From the NEW lines only, write short notes "
    "(under 15 words each, plain words, no full sentences needed) for these sections:\n"
    "- business: what the prospect's business is and does (size, trades, area, crews)\n"
    "- marketing: how they get jobs today, what they spend, who does it\n"
    "- pain: problems and goals, in the prospect's words where possible\n"
    "- decision: who decides, approvals, budget, money talk\n"
    "- objections: concerns or pushback the prospect raised\n"
    "- commitments: anything either side agreed or promised to do\n"
    "- moments: notable moments, with a tag: hesitation, buying_signal, side_conversation, strong_interest\n"
    "Rules: cite the line number (the L number) each note comes from. Only facts said on the call; never guess. "
    "Side conversations (someone else in the room, personal errands, unrelated tangents) are ONLY a moment "
    "tagged side_conversation: never write them as business notes. Skip anything already in the existing notes. "
    "Leave tag empty except for moments. Return an empty list if nothing new is worth noting."
)

_ids = itertools.count(1)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (s or "").lower()).strip()


class LiveNotes:
    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.questions_open = 0
        self.questions_closed = 0
        self._seen_lines: set[int] = set()

    # ---- questions (counted locally, no model) -------------------------------
    def count_rep_line(self, u) -> None:
        if u.speaker != REP or u.typed or u.id in self._seen_lines:
            return
        self._seen_lines.add(u.id)
        total, open_ = count_questions(u.text)
        self.questions_open += open_
        self.questions_closed += total - open_

    # ---- entries -------------------------------------------------------------
    def _new(self, section: str, text: str, t: float, line: int | None, source: str, tag: str = "") -> dict:
        e = {
            "id": f"n{next(_ids)}",
            "section": section,
            "text": text.strip(),
            "t": round(float(t), 1),
            "time": fmt_clock(t),
            "line": line,
            "source": source,            # "ai" | "rep"
            "tag": tag if section == "moments" else "",
            "side": tag == "side_conversation",
            "edited_by": None,
            "edited_at": None,
            "original": None,
            "removed": False,
        }
        self.entries.append(e)
        return e

    def add_extracted(self, items: list[dict], lines: dict[int, object], side_ids: set | None = None) -> list[dict]:
        """Add model notes. Each must cite a line it was given; duplicates are skipped."""
        added = []
        have = {(e["section"], _norm(e["text"])) for e in self.entries if not e["removed"]}
        for it in items or []:
            sec = it.get("section")
            text = str(it.get("text") or "").strip()
            line = it.get("line")
            u = lines.get(line) if isinstance(line, int) else None
            if sec not in SECTION_KEYS or sec == "questions" or not text or u is None:
                continue
            tag = it.get("tag") or ""
            if sec == "moments" and tag not in MOMENT_TAGS:
                continue
            if tag == "side_conversation" or u.id in (side_ids or ()):
                sec, tag = "moments", "side_conversation"     # never a business note
            key = (sec, _norm(text))
            if key in have:
                continue
            have.add(key)
            added.append(self._new(sec, text, u.t, u.id, "ai", tag))
        return added

    def add_manual(self, section: str, text: str, t: float, line: int | None = None, tag: str = "") -> dict:
        if section not in SECTION_KEYS or section == "questions":
            raise ValueError("Pick a section")
        if not text.strip():
            raise ValueError("Empty note")
        e = self._new(section, text, t, line, "rep", tag if tag in MOMENT_TAGS else "")
        e["edited_by"] = "rep"
        e["edited_at"] = datetime.now().isoformat(timespec="seconds")
        return e

    def edit(self, note_id: str, text: str | None = None, remove: bool = False, who: str = "rep") -> dict:
        for e in self.entries:
            if e["id"] == note_id:
                if remove:
                    e["removed"] = True
                elif text is not None and text.strip() and text.strip() != e["text"]:
                    if e["original"] is None and e["source"] == "ai":
                        e["original"] = e["text"]
                    e["text"] = text.strip()
                else:
                    return e
                e["edited_by"] = who
                e["edited_at"] = datetime.now().isoformat(timespec="seconds")
                return e
        raise KeyError(note_id)

    # ---- output ----------------------------------------------------------------
    def snapshot(self) -> dict:
        live = [e for e in self.entries if not e["removed"]]
        return {
            "sections": [{"key": k, "label": lbl, "entries": [e for e in live if e["section"] == k]}
                         for k, lbl in SECTIONS],
            "questions": {"open": self.questions_open, "closed": self.questions_closed,
                          "total": self.questions_open + self.questions_closed},
            "tags": TAG_LABELS,
        }

    def to_record(self) -> dict:
        return {"entries": self.entries, "questions": self.snapshot()["questions"]}

    def text_for_prompt(self) -> str:
        rows = []
        for k, lbl in SECTIONS:
            items = [e for e in self.entries if e["section"] == k and not e["removed"]]
            if items:
                rows.append(f"{lbl}: " + "; ".join(
                    f"[{e['time']}] {e['text']}" + (f" ({TAG_LABELS[e['tag']]})" if e["tag"] else "")
                    + (" (rep's note)" if e["edited_by"] == "rep" else "") for e in items))
        return "\n".join(rows)


def extraction_prompt(new_lines: list, existing: str, context_lines: list | None = None) -> str:
    def fmt(u):
        who = "Rep (typed)" if u.typed else ("Rep" if u.speaker == REP else "Prospect")
        return f"L{u.id} [{fmt_clock(u.t)}] {who}: {u.text}"

    parts = [EXTRACT_RULES]
    if context_lines:
        parts.append("Earlier lines (context only, don't note these again):\n" + "\n".join(fmt(u) for u in context_lines))
    parts.append("Existing notes:\n" + (existing or "(none)"))
    parts.append("NEW lines:\n" + "\n".join(fmt(u) for u in new_lines))
    return "\n\n".join(parts)

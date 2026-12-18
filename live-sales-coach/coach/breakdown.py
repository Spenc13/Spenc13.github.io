"""Reading uploaded calls: audio (transcribed by Deepgram, speakers diarized), transcripts
(.txt), or saved calls from calls/. The rep's speaker is guessed and can be swapped.

Uploaded calls then run through the same after-call breakdown as live calls (aftercall.py).
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from .config import APP_DIR, get

AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".webm", ".flac", ".mp4", ".mov", ".wma"}
TEXT_EXT = {".txt", ".md"}
_ids = itertools.count(1)

CATEGORIES = ["intro", "rapport", "discovery_question", "pain", "revenue_gap", "value", "objection",
              "presentation", "decision_maker", "time_set", "confirmation", "pain_recap", "closing",
              "pacing", "talk_ratio", "other"]


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "rep").lower()).strip("-")
    return s or "rep"


def root(cfg: dict) -> Path:
    p = Path(get(cfg, "breakdown.dir", "breakdowns"))
    return p if p.is_absolute() else APP_DIR / p


def _clock(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


# ---------------------------------------------------------------- reading calls
_OURS = re.compile(r"^\[(\d{1,3}):(\d{2})\]\s+([^:]{1,40}):\s?(.*)$")
_LABELED = re.compile(r"^(?:\[?(\d{1,3}):(\d{2})(?::\d{2})?\]?\s*[-–]?\s*)?([A-Z][\w .'-]{0,30}):\s+(.+)$")
REP_CUES = re.compile(r"\b(?:olly olly|this is \w+ (?:with|from)|calling (?:from|with)|my name is|"
                      r"thanks for (?:taking|making|picking)|reason (?:for|i'?m) (?:my )?call)", re.I)


def parse_text(text: str) -> list[dict]:
    """Lines -> [{t, speaker, text}] for our format or generic "Name: text" transcripts."""
    rows: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _OURS.match(line) or _LABELED.match(line)
        if m:
            mm, ss, who, body = m.groups()
            t = int(mm) * 60 + int(ss) if mm is not None else (rows[-1]["t"] if rows else 0)
            who = who.strip()
            if who.lower().startswith("spencer (typed)"):
                continue
            rows.append({"t": t, "speaker": who, "text": body.strip()})
        elif rows:
            rows[-1]["text"] += " " + line
    return rows


def guess_rep(rows: list[dict], rep_name: str = "") -> str | None:
    """Which speaker label is the rep: 'Rep' if present, the rep's name, intro cues, or most questions."""
    labels = [r["speaker"] for r in rows]
    if not labels:
        return None
    uniq = list(dict.fromkeys(labels))
    for want in ("Rep", "Spencer", rep_name.split(" ")[0] if rep_name else ""):
        for u in uniq:
            if want and u.lower() == want.lower():
                return u
    score: Counter = Counter()
    for r in rows[:40]:
        if REP_CUES.search(r["text"]):
            score[r["speaker"]] += 3
        score[r["speaker"]] += r["text"].count("?") * 0.5
    return score.most_common(1)[0][0] if score else uniq[0]


def normalize(rows: list[dict], rep_label: str | None) -> str:
    """Our standard transcript: [mm:ss] Rep/Prospect: text (anyone not the rep is the prospect side)."""
    out = []
    for r in rows:
        who = "Rep" if r["speaker"] == rep_label else ("Prospect" if r["speaker"] != "Prospect" else "Prospect")
        out.append(f"[{_clock(r['t'])}] {who}: {r['text']}")
    return "\n".join(out)


def deepgram_transcribe(path: Path, model: str = "nova-3", timeout: float = 600) -> list[dict]:
    """Prerecorded transcription with diarization (blocking; run in a thread)."""
    key = os.environ.get("DEEPGRAM_API_KEY")
    if not key:
        raise RuntimeError("DEEPGRAM_API_KEY not set: audio can't be transcribed (transcripts still work)")
    q = urllib.parse.urlencode({"model": model, "smart_format": "true", "punctuate": "true",
                                "diarize": "true", "utterances": "true"})
    data = path.read_bytes()
    ctype = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".wav": "audio/wav",
             ".ogg": "audio/ogg", ".webm": "audio/webm", ".flac": "audio/flac"}.get(path.suffix.lower(), "audio/*")
    req = urllib.request.Request(f"https://api.deepgram.com/v1/listen?{q}", data=data, method="POST",
                                 headers={"Authorization": f"Token {key}", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    utts = (body.get("results") or {}).get("utterances") or []
    return [{"t": float(u.get("start", 0)), "speaker": f"Speaker {int(u.get('speaker', 0)) + 1}",
             "text": (u.get("transcript") or "").strip()} for u in utts if (u.get("transcript") or "").strip()]


def load_call_folder(folder: Path) -> tuple[list[dict], str]:
    text = (folder / "transcript.txt").read_text(encoding="utf-8")
    title = folder.name
    try:
        meta = json.loads((folder / "metrics.json").read_text(encoding="utf-8")).get("meta", {})
        title = f"{meta.get('title') or 'Call'} ({folder.name})"
    except (OSError, json.JSONDecodeError):
        pass
    return parse_text(text), title


async def load_upload(path: Path, rep_name: str, cfg: dict) -> dict:
    """One call ready for analysis: rows, rep label guess, speakers with sample lines."""
    path = Path(path)
    if path.is_dir():
        rows, title = load_call_folder(path)
        source = "past call"
    elif path.suffix.lower() in AUDIO_EXT:
        rows = await asyncio.to_thread(deepgram_transcribe, path, get(cfg, "stt.model", "nova-3"))
        title, source = path.stem, "recording"
    else:
        rows = parse_text(path.read_text(encoding="utf-8", errors="replace"))
        title, source = path.stem, "transcript"
    if not rows:
        raise RuntimeError(f"No conversation found in {path.name}")
    rep = guess_rep(rows, rep_name)
    speakers = []
    for s in dict.fromkeys(r["speaker"] for r in rows):
        lines = [r["text"] for r in rows if r["speaker"] == s and len(r["text"].split()) >= 4][:2]
        speakers.append({"label": s, "sample": " / ".join(lines)[:220]})
    return {"id": next(_ids), "title": title, "source": source, "path": str(path), "rows": rows,
            "rep": rep, "speakers": speakers, "minutes": round((rows[-1]["t"] if rows else 0) / 60, 1)}

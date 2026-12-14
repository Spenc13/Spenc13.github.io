"""The coaching library: small approved units the live coach retrieves from.

Each unit is one Markdown file in library/ (any subfolder): one fact, one
objection response, one talk track... with front matter:

    ---
    id: obj-price-too-expensive-01
    type: objection_response      # fact | objection_response | talk_track | question | proof | policy
    verticals: [roofing, remodeling, pool]     # or [all]
    stages: [discovery, presenting, confirming]   # or [all]
    triggers: ["too expensive", "can't afford", "what does it cost"]
    status: approved              # draft | approved | retired  (only approved is retrievable)
    source_file: offer-reference.md
    version: 1
    ---
    The unit's text: what the coach may use.

tools/build_index.py (or the Library tab's Rebuild button) validates every unit
and writes library/.index/index.json with the approved units only. Retrieval is
fully local: filter by stage and vertical, match triggers, then re-rank by
similarity (TF-IDF vectors over the unit text and triggers) and keep the top 4.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import APP_DIR, get

TYPES = ("fact", "objection_response", "talk_track", "question", "proof", "policy")
STATUSES = ("draft", "approved", "retired")
VERTICALS = ("roofing", "remodeling", "pool")
STAGES = ("discovery", "presenting", "confirming")
REQUIRED = ("id", "type", "verticals", "stages", "triggers", "status", "source_file", "version")

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
_WORD = re.compile(r"[a-z0-9$%']+")
_STOP = set("""a an the and or but if then so of to in on at by for with from up down out over under is are was were be
been being am do does did doing have has had having i me my we our you your he him his she her it its they them
their this that these those there here what which who whom when where why how all any both each few more most other
some such no nor not only own same than too very can will just should now yeah okay ok um uh like know really
gonna got get just well oh hey sure right""".split())

VERTICAL_WORDS = {
    "roofing": ("roof", "roofs", "roofing", "roofer", "shingle", "shingles", "gutter", "gutters", "hail",
                "storm damage", "metal roof", "reroof", "re-roof"),
    "remodeling": ("remodel", "remodels", "remodeling", "remodeler", "kitchen", "kitchens", "bathroom", "bath",
                   "cabinets", "renovation", "renovations", "basement", "addition", "countertops"),
    "pool": ("pool", "pools", "spa", "hot tub", "liner", "gunite", "fiberglass pool", "pool builder", "pool service"),
}


def lib_dir(cfg: dict) -> Path:
    p = Path(get(cfg, "retrieval.library_dir", "library"))
    return p if p.is_absolute() else APP_DIR / p


def index_path(cfg: dict) -> Path:
    return lib_dir(cfg) / ".index" / "index.json"


def _stem(w: str) -> str:
    w = w.strip("'")
    for suf in ("ing", "ers", "ies", "ed", "es", "er", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 1]


# ------------------------------------------------------------------ units
@dataclass
class Unit:
    id: str
    type: str
    verticals: list[str]
    stages: list[str]
    triggers: list[str]
    status: str
    source_file: str
    version: int
    text: str
    path: str = ""
    errors: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {"id": self.id, "type": self.type, "verticals": self.verticals, "stages": self.stages,
                "triggers": self.triggers, "status": self.status, "source_file": self.source_file,
                "version": self.version, "text": self.text, "path": self.path, "errors": self.errors}


def _as_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


def parse_unit(path: Path, root: Path | None = None) -> Unit:
    raw = path.read_text(encoding="utf-8")
    rel = str(path.relative_to(root)) if root else path.name
    m = _FRONT.match(raw.replace("\r\n", "\n"))
    errors: list[str] = []
    meta: dict = {}
    body = raw
    if not m:
        errors.append("no front matter (the file must start with --- ... ---)")
    else:
        try:
            meta = yaml.safe_load(m.group(1)) or {}
            if not isinstance(meta, dict):
                raise ValueError("front matter isn't key: value pairs")
        except Exception as e:
            errors.append(f"front matter can't be read: {e}")
            meta = {}
        body = m.group(2)
    for k in REQUIRED:
        if k not in meta:
            errors.append(f"missing {k}")
    u = Unit(
        id=str(meta.get("id") or path.stem).strip(),
        type=str(meta.get("type") or "").strip(),
        verticals=[v.lower() for v in _as_list(meta.get("verticals"))],
        stages=[s.lower() for s in _as_list(meta.get("stages"))],
        triggers=_as_list(meta.get("triggers")),
        status=str(meta.get("status") or "draft").strip().lower(),
        source_file=str(meta.get("source_file") or "").strip(),
        version=int(meta.get("version") or 1) if str(meta.get("version") or "1").isdigit() else 1,
        text=body.strip(),
        path=rel,
    )
    if u.type and u.type not in TYPES:
        errors.append(f"type '{u.type}' isn't one of: {', '.join(TYPES)}")
    if u.status not in STATUSES:
        errors.append(f"status '{u.status}' isn't one of: {', '.join(STATUSES)}")
    bad_v = [v for v in u.verticals if v not in VERTICALS + ("all",)]
    if bad_v:
        errors.append(f"unknown vertical(s): {', '.join(bad_v)} (use {', '.join(VERTICALS)} or all)")
    bad_s = [s for s in u.stages if s not in STAGES + ("all",)]
    if bad_s:
        errors.append(f"unknown stage(s): {', '.join(bad_s)} (use {', '.join(STAGES)} or all)")
    if not u.text:
        errors.append("no text below the front matter")
    elif len(u.text.split()) > 180:
        errors.append(f"{len(u.text.split())} words: keep a unit to one fact or one response (under ~150 words)")
    u.errors = errors
    return u


def load_units(cfg: dict) -> list[Unit]:
    root = lib_dir(cfg)
    if not root.exists():
        return []
    units = []
    for p in sorted(root.rglob("*.md")):
        if any(part.startswith(".") or part.startswith("_") for part in p.relative_to(root).parts) \
                or p.name.lower() == "readme.md":
            continue
        try:
            units.append(parse_unit(p, root))
        except OSError:
            continue
    seen: dict[str, Unit] = {}
    for u in units:
        if u.id in seen:
            u.errors.append(f"duplicate id (also in {seen[u.id].path})")
        else:
            seen[u.id] = u
    return units


def set_status(cfg: dict, unit_id: str, status: str) -> Unit:
    """Change one unit's status in its file (and bump version when approving an edited draft)."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    for u in load_units(cfg):
        if u.id == unit_id:
            p = lib_dir(cfg) / u.path
            raw = p.read_text(encoding="utf-8")
            new, n = re.subn(r"(?m)^status:\s*\S+.*$", f"status: {status}", raw, count=1)
            if not n:
                raise ValueError(f"{u.path} has no status line")
            p.write_text(new, encoding="utf-8")
            return parse_unit(p, lib_dir(cfg))
    raise KeyError(unit_id)


# ------------------------------------------------------------------ index
def build_index(cfg: dict) -> dict:
    """Validate every unit and index the approved ones. Returns a report."""
    units = load_units(cfg)
    approved = [u for u in units if u.status == "approved" and not u.errors]
    df: Counter = Counter()
    docs = []
    for u in approved:
        toks = tokens(u.text + " " + " ".join(u.triggers) * 2)
        docs.append((u, Counter(toks)))
        df.update(set(toks))
    n = max(1, len(docs))
    idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
    entries = []
    for u, tf in docs:
        vec = {t: (1 + math.log(c)) * idf[t] for t, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        entries.append({**{k: v for k, v in u.summary().items() if k != "errors"},
                        "vec": {t: round(v / norm, 5) for t, v in vec.items()}})
    index = {"built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "count": len(entries), "idf": idf, "units": entries}
    p = index_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return {
        "indexed": len(entries),
        "draft": sum(1 for u in units if u.status == "draft" and not u.errors),
        "retired": sum(1 for u in units if u.status == "retired"),
        "invalid": [{"id": u.id, "path": u.path, "errors": u.errors} for u in units if u.errors],
        "path": str(p),
    }


def index_is_stale(cfg: dict) -> bool:
    p = index_path(cfg)
    if not p.exists():
        return True
    built = p.stat().st_mtime
    root = lib_dir(cfg)
    return any(f.stat().st_mtime > built for f in root.rglob("*.md") if ".index" not in f.parts)


# ------------------------------------------------------------------ retrieval
@dataclass
class Hit:
    id: str
    type: str
    text: str
    score: float
    trigger: str = ""


class Library:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.top_k = int(get(cfg, "retrieval.top_k", 4))
        self.threshold = float(get(cfg, "retrieval.threshold", 0.2))
        self.trigger_boost = float(get(cfg, "retrieval.trigger_boost", 0.35))
        self.units: list[dict] = []
        self.idf: dict = {}
        self.built_at = ""
        self.load()

    def load(self) -> None:
        p = index_path(self.cfg)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.units = [u for u in data.get("units", []) if u.get("status") == "approved"]
        self.idf = data.get("idf", {})
        self.built_at = data.get("built_at", "")

    def __len__(self) -> int:
        return len(self.units)

    def _qvec(self, text: str) -> dict:
        tf = Counter(tokens(text))
        vec = {t: (1 + math.log(c)) * self.idf.get(t, 0.0) for t, c in tf.items() if t in self.idf}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def search(self, query: str, stage: str | None, vertical: str | None) -> list[Hit]:
        if not self.units or not query.strip():
            return []
        q = self._qvec(query)
        low = " " + " ".join(_WORD.findall(query.lower())) + " "
        hits = []
        for u in self.units:
            st = u.get("stages") or ["all"]
            if stage and stage in STAGES and "all" not in st and stage not in st:
                continue
            vs = u.get("verticals") or ["all"]
            if vertical and "all" not in vs and vertical not in vs:
                continue
            sim = sum(w * u["vec"].get(t, 0.0) for t, w in q.items())
            trig = ""
            for tr in u.get("triggers") or []:
                phrase = " " + " ".join(_WORD.findall(tr.lower())) + " "
                if phrase.strip() and phrase in low:
                    trig = tr
                    break
            score = sim + (self.trigger_boost if trig else 0.0)
            if score >= self.threshold:
                hits.append(Hit(u["id"], u.get("type", ""), u.get("text", ""), round(score, 3), trig))
        hits.sort(key=lambda h: -h.score)
        return hits[: self.top_k]


def detect_vertical(text: str) -> str | None:
    """roofing / remodeling / pool from what's been said (None until it's clear)."""
    low = (text or "").lower()
    counts = {v: sum(len(re.findall(r"\b" + re.escape(w) + r"\b", low)) for w in words)
              for v, words in VERTICAL_WORDS.items()}
    best = max(counts, key=counts.get)
    others = max(c for v, c in counts.items() if v != best)
    return best if counts[best] >= 2 and counts[best] >= 2 * max(1, others) else None


def context_text(hits: list[Hit], needs_fact: bool) -> str:
    if hits:
        return ("Approved library units for this moment (Spencer's company-approved facts and responses). Use "
                "ONLY these for any fact, number, price, guarantee, result, or feature; don't add facts that "
                "aren't here:\n" + "\n".join(f"[{h.id}] ({h.type}) {h.text}" for h in hits))
    if needs_fact:
        return ("No approved library unit matches this moment. If answering needs a specific fact (price, terms, "
                "guarantee, results, a feature, a policy), don't guess: the line should say Spencer will confirm "
                "that with leadership and get back to them, then keep the conversation moving.")
    return ""

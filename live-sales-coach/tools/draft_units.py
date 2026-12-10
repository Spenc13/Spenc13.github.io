"""Draft library units from a document, for you to review and approve.

    python tools/draft_units.py prompts/offer-reference.md
    python tools/draft_units.py prompts/playbook-hormozi-miner-voss.md --vertical roofing

Claude splits the document into small units (one fact or one response each) and
writes them to library/drafts/ with status: draft. Nothing is used by the coach
until you approve it (Library tab, or set status: approved).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from coach.config import get, keys_status, load_config, load_env  # noqa: E402
from coach.library import STAGES, TYPES, VERTICALS, lib_dir, load_units  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {"units": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "type": {"type": "string", "enum": list(TYPES)},
            "verticals": {"type": "array", "items": {"type": "string", "enum": list(VERTICALS) + ["all"]}},
            "stages": {"type": "array", "items": {"type": "string", "enum": list(STAGES) + ["all"]}},
            "triggers": {"type": "array", "items": {"type": "string"}},
            "text": {"type": "string"},
        },
        "required": ["id", "type", "verticals", "stages", "triggers", "text"],
        "additionalProperties": False}}},
    "required": ["units"],
    "additionalProperties": False,
}

PROMPT = (
    "Split this sales document into small library units for a live sales coach at Olly Olly (local digital "
    "marketing for roofing, remodeling, and pool businesses). Each unit is ONE fact, ONE objection response, "
    "ONE talk track, ONE discovery question, ONE proof point, or ONE policy, under 120 words, in plain spoken "
    "words. Copy facts (prices, terms, guarantees, numbers) exactly as written; never invent or round them. "
    "Skip anything that isn't useful on a live call. For each unit give: an id (lowercase-dashes with a prefix: "
    "fact-, obj-, talk-, q-, proof-, policy-), type, verticals (or [all]), stages it fits (discovery, presenting, "
    "confirming, or [all]), and 3 to 6 triggers: words or short phrases a prospect might actually say that "
    "should pull it up.\n\nDocument ({name}):\n{doc}"
)


def _yaml_list(xs: list[str]) -> str:
    return "[" + ", ".join(json.dumps(x) if any(c in x for c in ",:'\"[]") else x for x in xs) + "]"


async def draft(path: Path, vertical: str | None) -> list[dict]:
    from anthropic import AsyncAnthropic
    cfg = load_config()
    client = AsyncAnthropic(max_retries=2, timeout=120.0)
    msg = await client.messages.create(
        model=get(cfg, "coach.model", "claude-sonnet-5-5"), max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": PROMPT.format(name=path.name, doc=path.read_text(encoding="utf-8"))}],
    )
    text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
    units = json.loads(text)["units"]
    if vertical:
        for u in units:
            u["verticals"] = [vertical]
    return units


def write_units(units: list[dict], source: str, out: Path, existing: set[str]) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for u in units:
        uid = re.sub(r"[^a-z0-9-]+", "-", u["id"].lower()).strip("-") or "unit"
        base, n = uid, 2
        while uid in existing:
            uid, n = f"{base}-{n}", n + 1
        existing.add(uid)
        body = (f"---\nid: {uid}\ntype: {u['type']}\nverticals: {_yaml_list(u['verticals'] or ['all'])}\n"
                f"stages: {_yaml_list(u['stages'] or ['all'])}\ntriggers: {_yaml_list(u['triggers'])}\n"
                f"status: draft\nsource_file: {source}\nversion: 1\n---\n{u['text'].strip()}\n")
        p = out / f"{uid}.md"
        p.write_text(body, encoding="utf-8")
        written.append(p)
    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--vertical", choices=VERTICALS)
    args = ap.parse_args()
    load_env()
    if not keys_status()["anthropic"]:
        print("ANTHROPIC_API_KEY is not set (see .env.example).")
        return 1
    src = Path(args.file)
    cfg = load_config()
    units = asyncio.run(draft(src, args.vertical))
    written = write_units(units, src.name, lib_dir(cfg) / "drafts", {u.id for u in load_units(cfg)})
    print(f"Wrote {len(written)} draft unit(s) to {lib_dir(cfg) / 'drafts'}")
    print("Review them in the app's Library tab and approve the ones that are right.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Run a replay in the terminal without the desktop window (for quick checks)."""
from __future__ import annotations

import asyncio
import json
import sys

from .config import load_prompts
from .session import CallSession


def run_headless(cfg: dict, replay_path: str, verbose: bool = False) -> int:
    prompts = load_prompts()
    mode = "replay_wav" if replay_path.lower().endswith(".wav") else "replay_text"
    last_coach: dict = {}
    printed: dict = {}

    def emit(kind: str, data: dict) -> None:
        if kind == "line" and data.get("final"):
            if printed.get(data["id"]) == data["text"]:
                return
            printed[data["id"]] = data["text"]
            who = "Rep     " if data["speaker"] == "rep" else "Prospect"
            print(f"  [{data['t']}] {who} {data['text']}")
        elif kind == "signal":
            print(f"    >> local trigger: {data['kind']} / {data['label']}")
        elif kind == "coach" and data.get("state") in ("done", "error"):
            if data["state"] == "error":
                print(f"    !! coach: {data['error']}")
            else:
                print(f"    ** COACH ({data.get('latency_s')}s): Say this next: {data.get('say')}")
                print(f"       Tactic: {data.get('tactic')} | Watch-out: {data.get('watch')}")
            last_coach.update(data)
        elif kind == "health":
            print(f"    -- health: stt={data['stt']['state']} coach={data['coach']['state']} {data['coach']['message']}")
        elif kind == "quick_help" and data.get("state") in ("done", "error"):
            print(f"    ** {data.get('label')}: {data.get('say') or data.get('error')} ({data.get('note', '')})")
        elif kind == "summary" and data.get("state") == "saved":
            print(f"\nSaved to {data.get('dir')}")
        elif kind == "aftercall":
            if data.get("state") == "ready":
                print(f"=== After-call breakdown ready for review: {data.get('call')} ({data.get('version')}) ===")
                print("Open the app's Breakdowns tab to review and approve it.")
            elif data.get("state") == "error":
                print(f"    !! breakdown: {data.get('error')}")
        elif kind == "metrics" and verbose:
            print(f"    .. talk {data.get('rep_share_pct')}% rep, {data.get('rep_wpm')} wpm, {data.get('questions')} questions")
        elif kind == "toast":
            print(f"    -- {data['text']}")

    async def main() -> None:
        print("Reminder: on real calls, tell the prospect the call is recorded.\n")
        s = CallSession(cfg, prompts, emit, mode, replay_path)
        await s.start()
        await s.wait_ended()
        m = s.metrics.snapshot()
        print("\n=== Metrics ===")
        print(json.dumps({k: m[k] for k in ("rep_share_pct", "rep_wpm", "questions", "objection_count")
                          if k in m}, indent=2))

    asyncio.run(main())
    sys.stdout.flush()
    return 0

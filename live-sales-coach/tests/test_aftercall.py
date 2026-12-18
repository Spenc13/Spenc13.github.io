"""Quiet on-call mode, Quick Help, live notes, the after-call breakdown, review and versions,
Word/PDF output, HubSpot summary, Google Drive folders, and per-rep statistics.
Offline: no API keys, no network."""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from coach import aftercall, docs_out, drive, hubspot_summary, quickhelp, repstats  # noqa: E402
from coach.aftercall_ui import AfterCall  # noqa: E402
from coach.config import Prompts, load_config  # noqa: E402
from coach.livenotes import LiveNotes  # noqa: E402
from coach.session import CallSession  # noqa: E402
from coach.transcript import PROSPECT, REP, Utterance  # noqa: E402
from coach.versions import DocStore, StaleEdit  # noqa: E402

PROMPTS = Prompts(instructions="INSTRUCTIONS", playbook="PLAYBOOK", offer="OFFER")
QH_REPLY = "SAY: What does a slow month cost you right now?\nNOTE: Puts a number on the pain before you pitch anything here"
TURN = re.compile(r"^(T\d{4}) \[(\d\d:\d\d)\] ([^:]+): (.*)$", re.M)


# ---------------------------------------------------------------- a fake Claude
class _Stream:
    def __init__(self, text):
        self.text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    @property
    def text_stream(self):
        async def gen():
            for i in range(0, len(self.text), 9):
                await asyncio.sleep(0)
                yield self.text[i:i + 9]
        return gen()

    async def get_final_message(self):
        class M:
            stop_reason, model, usage = "end_turn", "claude-sonnet-5-5", None
        return M()


def fake_breakdown(content: str, bad: bool = True) -> dict:
    """A breakdown built from the real turns in the prompt, plus (bad=True) claims that must be dropped."""
    turns = TURN.findall(content)
    ids = [t[0] for t in turns]
    pro = [t for t in turns if t[2] == "Prospect"]
    n = len(ids)
    seg = lambda name, a, b: {"name": name, "start": ids[a], "end": ids[b], "what_happened": f"{name} happened",
                              "rating": "mixed", "reason": "see cited turn", "cites": [ids[a]]}
    moments = [{"turn": t[0], "type": "hesitation", "quote": " ".join(t[3].split()[:6]),
                "what_happened_next": "the rep answered", "next_turn": ids[min(ids.index(t[0]) + 1, n - 1)]}
               for t in pro[:6]]
    out = {
        "result": {"stage": "discovery", "next_step_agreed": False, "next_step": "",
                   "biggest_reason": "No time was asked for", "cites": [ids[-1]]},
        "segments": [seg("opening", 0, 1), seg("discovery", 2, n - 1)],
        "key_moments": moments,
        "objections": [{"objection": "send me something", "turn": pro[-1][0], "response": "agreed to send",
                        "response_turn": ids[-1], "handled": "not handled"}],
        "followups": [{"item": "Send pricing", "kind": "send", "owner": "rep", "due": "this afternoon",
                       "cites": [ids[-2]]}],
    }
    if bad:
        out["key_moments"].append({"turn": "T9999", "type": "hesitation", "quote": "never said",
                                   "what_happened_next": "", "next_turn": ""})
        out["key_moments"].append({"turn": ids[0], "type": "strong_interest", "quote": "words nobody said at all",
                                   "what_happened_next": "", "next_turn": ""})
        out["followups"].append({"item": "Invented promise", "kind": "promise", "owner": "rep", "due": "",
                                 "cites": ["T9999"]})
        out["segments"].append({"name": "close", "start": ids[-1], "end": ids[-1], "what_happened": "x",
                                "rating": "worked", "reason": "praise with no evidence", "cites": []})
    return out


def fake_hubspot(content: str) -> dict:
    turns = TURN.findall(content)
    pro = [t for t in turns if t[2] == "Prospect"]
    return {"next_step": {"what": "", "date": "", "time": "", "format": "", "cites": []},
            "timing_pressure": {"text": "Busy season", "cites": [pro[0][0]]},
            "decision": {"decision_maker": "Owner", "approvals": "", "approval_time": "", "cites": [pro[0][0]]},
            "blockers": [{"text": "Time; call 555-201-3344 or mike@roof.com", "cites": [pro[-1][0]]}],
            "open_questions": [], "to_send": [{"what": "Pricing", "by_when": "today", "cites": [turns[-2][0]]}],
            "open_objections": [{"objection": "Send me something", "response_used": "Agreed to send",
                                 "cites": [pro[-1][0]]}],
            "stated_goal": {"quote": " ".join(pro[0][3].split()[:5]), "turn": pro[0][0]}}


class _Messages:
    def __init__(self, stream_text=QH_REPLY, bad=True):
        self.stream_text = stream_text
        self.bad = bad
        self.calls = []

    def stream(self, **kw):
        self.calls.append(kw)
        return _Stream(self.stream_text)

    async def create(self, **kw):
        self.calls.append(kw)
        content = kw["messages"][0]["content"]
        if "after-call breakdown" in content:
            body = fake_breakdown(content, self.bad)
        elif "CRM call summary" in content:
            body = fake_hubspot(content)
        elif "live notes" in content:
            lines = re.findall(r"^L(\d+) \[[^\]]+\] Prospect: (.*)$", content, re.M)
            body = {"notes": [{"section": "pain", "text": lines[0][1][:40], "line": int(lines[0][0]), "tag": ""}]
                    if lines else []}
        else:
            body = {}

        class B:
            type = "text"
            text = json.dumps(body)

        class M:
            stop_reason = "end_turn"
            content = [B()]
        return M()


class _Client:
    def __init__(self, **kw):
        self.messages = _Messages(**kw)

        class Beta:
            pass
        self.beta = Beta()
        self.beta.messages = self.messages


def _cfg(tmp_path):
    cfg = load_config()
    cfg["storage"]["calls_dir"] = str(tmp_path / "calls")
    cfg["stats"]["dir"] = str(tmp_path / "stats")
    cfg["prospects"]["dir"] = str(tmp_path / "prospects")
    cfg["prospects"]["notetaker"] = False
    cfg["retrieval"]["enabled"] = False
    cfg["replay"]["speed"] = 40
    cfg["call_filter"]["min_minutes"] = 0
    cfg["call_filter"]["auto_save_minutes"] = 0
    cfg["live_notes"]["every_seconds"] = 0
    return cfg


def _replay(cfg, sample, client, during=None):
    events = []

    async def run():
        s = CallSession(cfg, PROMPTS, lambda k, d: events.append((k, d)), "replay_text", str(sample))
        s.engine.client = client
        s.engine.style_notes = ""
        await s.start()
        if during:
            await during(s)
        await asyncio.wait_for(s.wait_ended(), timeout=60)
        return s
    return asyncio.run(run()), events


# ---------------------------------------------------------------- 1. on-call mode
def test_quick_help_parse_note_under_12_words_and_close_filter():
    p = quickhelp.parse("SAY: \"What does a slow month cost you?\"\nNOTE: one two three four five six seven eight nine ten "
                        "eleven twelve thirteen")
    assert p["say"] == "What does a slow month cost you?" and len(p["note"].split()) < 12
    assert quickhelp.parse("SAY: What do")["say"] == "What do"          # partial stream
    assert quickhelp.parse("")["say"] == ""
    assert quickhelp.looks_like_close("Does Thursday at 10 or Friday at 2 work better?")
    assert quickhelp.looks_like_close("Can we set up a time for a quick demo?")
    assert not quickhelp.looks_like_close("What does a slow month cost you?")
    assert "Do NOT suggest a close" in quickhelp.build_prompt("tip", "x")
    assert "Do NOT suggest a close" in quickhelp.build_prompt("expand", "x")
    assert "Do NOT suggest a close" not in quickhelp.build_prompt("close", "x")
    assert 'asked you: "what do I say about price?"' in quickhelp.build_prompt("ask", "x", question="what do I say about price?")
    with pytest.raises(ValueError):
        quickhelp.build_prompt("pitch", "x")


def test_quiet_mode_has_no_cards_and_quick_help_is_logged(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["aftercall"]["auto"] = False
    client = _Client()

    async def during(s):
        await asyncio.sleep(0.6)
        await s.quick_help("tip")
        await s._qh_task
        await s.quick_help("ask", "what do I say about price?")
        await s._qh_task
        client.messages.stream_text = "SAY: Does Thursday at 10 or Friday at 2 work better?\nNOTE: asks for the time"
        await s.quick_help("question")
        await s._qh_task
        await s.quick_help("close")
        await s._qh_task

    s, events = _replay(cfg, ROOT / "samples" / "roofing_send_me_something.txt", client, during)
    # No automatic coaching cards in quiet mode.
    assert not [d for k, d in events if k == "coach" and d.get("state") in ("streaming", "done")]
    qh = [d for k, d in events if k == "quick_help"]
    assert all(d.get("say") for d in qh if d["state"] in ("streaming", "done"))      # never an empty card
    done = [d for d in qh if d["state"] == "done"]
    assert [d["kind"] for d in done] == ["tip", "ask", "close"]
    assert done[0]["say"] == "What does a slow month cost you right now?" and len(done[0]["note"].split()) < 12
    assert any(d["state"] == "empty" and d["kind"] == "question" for d in qh)        # close filtered out
    rows = [json.loads(x) for x in (Path(s.store.dir) / "coach.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["kind"] for r in rows] == ["tip", "ask", "question", "close"]
    assert rows[2]["close_filtered"] and all("latency_ms" in r and r["call_time"] for r in rows)
    reqs = [c for c in client.messages.calls if "stream" not in c and "SAY:" in c["messages"][0]["content"]]
    assert reqs and reqs[0]["thinking"] == {"type": "between_tools"} and reqs[0]["max_tokens"] <= 400


def test_stage_alert_is_one_card_per_stage_change(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["coach"]["stage_alerts"] = True
    events = []

    async def run():
        s = CallSession(cfg, PROMPTS, lambda k, d: events.append((k, d)), "replay_text")
        s.engine.client = _Client()
        s.running = True
        s.set_stage("presenting")
        s.set_stage("presenting")             # no change: no second card
        await asyncio.sleep(0.2)
        return s
    asyncio.run(run())
    stage = [d for k, d in events if k == "quick_help" and d["kind"] == "stage" and d["state"] == "done"]
    assert len(stage) == 1 and stage[0]["label"] == "Stage: Presenting"


def test_live_notes_cite_lines_tag_side_talk_and_mark_rep_edits():
    n = LiveNotes()
    u1 = Utterance(PROSPECT, "We run three crews and mostly do storm work.", 12, 4)
    u2 = Utterance(PROSPECT, "Hang on, my kid needs a ride to practice.", 30, 3)
    u3 = Utterance(REP, "What does a slow month cost you? Does that make sense?", 40, 3)
    lines = {u.id: u for u in (u1, u2)}
    added = n.add_extracted([
        {"section": "business", "text": "Three crews, storm work", "line": u1.id, "tag": ""},
        {"section": "business", "text": "Kid needs a ride", "line": u2.id, "tag": ""},     # side talk
        {"section": "pain", "text": "Invented", "line": 99999, "tag": ""},                  # no such line
        {"section": "business", "text": "three crews, storm work!", "line": u1.id, "tag": ""},  # duplicate
    ], lines, side_ids={u2.id})
    assert len(added) == 2
    biz, side = added
    assert biz["section"] == "business" and biz["time"] == "00:12" and biz["line"] == u1.id and biz["source"] == "ai"
    assert side["section"] == "moments" and side["tag"] == "side_conversation" and side["side"]
    n.edit(biz["id"], "Three crews, mostly storm and insurance work")
    assert biz["edited_by"] == "rep" and biz["original"] == "Three crews, storm work" and biz["edited_at"]
    n.add_manual("commitments", "Send pricing today", 41.0)
    n.count_rep_line(u3)
    n.count_rep_line(u3)                                # counted once
    snap = n.snapshot()
    assert [s["key"] for s in snap["sections"]] == ["business", "marketing", "pain", "decision", "objections",
                                                    "questions", "commitments", "moments"]
    assert snap["questions"] == {"open": 1, "closed": 0, "total": 1}
    assert "(rep's note)" in n.text_for_prompt()
    n.edit(side["id"], remove=True)
    assert all(e["id"] != side["id"] for s in n.snapshot()["sections"] for e in s["entries"])
    with pytest.raises(ValueError):
        n.add_manual("questions", "x", 1)


# ---------------------------------------------------------------- 2. the breakdown (three verticals)
@pytest.mark.parametrize("sample", ["roofing_send_me_something.txt", "remodeler_too_expensive.txt",
                                    "pool_burned_by_agency.txt"])
def test_practice_replays_every_breakdown_timestamp_matches_the_transcript(tmp_path, sample):
    cfg = _cfg(tmp_path)
    s, events = _replay(cfg, ROOT / "samples" / sample, _Client())
    ready = [d for k, d in events if k == "aftercall" and d["state"] == "ready"]
    assert ready, [d for k, d in events if k == "aftercall"]
    call_dir = Path(cfg["storage"]["calls_dir"]) / ready[0]["call"]
    idx, data = DocStore(call_dir, "breakdown").load()
    turns = {t["id"]: t for t in (json.loads(x) for x in (call_dir / "transcript.jsonl").read_text(encoding="utf-8").splitlines())}

    refs = []
    refs += data["result"]["cites"]
    for sg in data["segments"]:
        refs += [sg["start"], sg["end"], *sg["cites"]]
    for m in data["key_moments"]:
        refs.append(m)
        if m.get("next"):
            refs.append(m["next"])
        assert aftercall.quote_in(m["quote"], turns[m["id"]]["text"])          # quotes are real
    for f in data["followups"]:
        refs += f["cites"]
    for o in data["metrics"]["objections"]:
        refs.append(o["raised"])
    assert refs
    for r in refs:
        assert r["id"] in turns and turns[r["id"]]["time"] == r["time"], r            # every timestamp checks out
    # Claims without valid evidence were dropped, including praise with no citation.
    assert all(m["id"] != "T9999" for m in data["key_moments"])
    assert not any(f["item"] == "Invented promise" for f in data["followups"])
    close = [sg for sg in data["segments"] if sg["name"] == "close"]
    assert close and close[0]["rating"] == "" and close[0]["reason"] == ""
    assert len(data["dropped"]) >= 4
    assert len(data["key_moments"]) <= aftercall.MAX_MOMENTS
    # Section order and content.
    assert [x["title"] for x in aftercall.sections(data)] == ["Result", "Timeline", "Key moments", "Metrics",
                                                              "Follow-up checklist"]
    assert set(data["metrics"]) >= {"talk_ratio", "questions", "pace_wpm", "objections_handled"}
    # No grades, scores, targets, playbook checks, or drills anywhere in the output.
    md = aftercall.to_markdown(data)
    assert aftercall.forbidden_terms(md) == []
    assert "scores" not in json.dumps(data) and "overall" not in data
    # The HubSpot summary is generated for review, with phones and emails stripped.
    hs = data["hubspot"]
    body = hubspot_summary.body(hs)
    assert "555" not in body and "@" not in body and "[phone removed]" in body
    assert hs["write"] == {"approved": False, "written": None}
    # Live notes were taken during the call and saved with it (not to a prospect file).
    notes = json.loads((call_dir / "live_notes.json").read_text(encoding="utf-8"))
    assert notes["entries"] and all(e["line"] for e in notes["entries"])
    assert not (Path(cfg["prospects"]["dir"])).exists() or not any(Path(cfg["prospects"]["dir"]).glob("*/profile.json"))


def test_forbidden_terms_catch_grades_and_playbook_checks():
    assert aftercall.forbidden_terms("Overall score: 81/100. Grade: B+. Playbook check. Action steps. Drill.")
    assert aftercall.forbidden_terms("Stage: discovery. Next step agreed: demo Thursday at 2.") == []


# ---------------------------------------------------------------- 3. review, versions, Word and PDF
def test_human_edit_survives_regeneration_and_user_chooses(tmp_path):
    store = DocStore(tmp_path, "breakdown")
    v1 = store.add_generated({"result": {"biggest_reason": "AI text"}, "followups": [{"item": "a"}]})
    rev = store.index()["rev"]
    store.edit(["result", "biggest_reason"], "My own words", who="Spencer Faircloth", base_rev=rev)
    with pytest.raises(StaleEdit):                                   # an edit against an old revision
        store.edit(["followups", 0, "item"], "b", who="Spencer Faircloth", base_rev=rev)
    v2 = store.add_generated({"result": {"biggest_reason": "New AI text"}, "followups": []})
    idx, cur = store.load()
    assert idx["current"] == v1 and idx["choice_pending"]            # the edited version stays current
    assert cur["result"]["biggest_reason"] == "My own words"
    assert store.load(v2)[1]["result"]["biggest_reason"] == "New AI text"   # saved beside it
    with pytest.raises(ValueError):
        store.approve("Spencer Faircloth")                           # choose first
    log = idx["log"]
    edit = [e for e in log if e["action"] == "edit"][0]
    assert edit["who"] == "Spencer Faircloth" and edit["when"] and edit["old"] == "AI text"
    store.choose(v2, "Spencer Faircloth")
    assert store.load()[0]["current"] == v2 and not store.index()["choice_pending"]
    assert (tmp_path / "breakdown_v1.json").exists()                 # nothing deleted
    v3 = store.add_generated({"x": 1})                               # unedited current: new one takes over
    assert store.index()["current"] == v3


def test_word_and_pdf_from_the_same_data_and_hand_edits_kept(tmp_path):
    from docx import Document
    data = {"title": "Roofing", "rep": "Spencer Faircloth", "date": "2026-12-17", "length": "04:10",
            "result": {"stage": "discovery", "next_step_agreed": False, "next_step": "", "biggest_reason": "No ask",
                       "cites": [{"id": "T0002", "time": "00:05", "t": 5}]},
            "segments": [{"name": "opening", "label": "Opening", "start": {"id": "T0001", "time": "00:00", "t": 0},
                          "end": {"id": "T0002", "time": "00:05", "t": 5}, "what_happened": "Intro",
                          "rating": "worked", "reason": "He asked why they took the call",
                          "cites": [{"id": "T0001", "time": "00:00", "t": 0}]}],
            "key_moments": [], "followups": [],
            "metrics": aftercall.metrics_from({"questions": 4, "open_questions": 3, "rep_share_pct": 40,
                                               "rep_wpm": 180}, [])}
    out = docs_out.write_outputs(data, tmp_path, "v1")
    docx_p, pdf_p = Path(out["docx"]), Path(out["pdf"])
    assert docx_p.exists() and pdf_p.read_bytes()[:4] == b"%PDF"
    text = "\n".join(p.text for p in Document(str(docx_p)).paragraphs)
    text += "\n".join(c.text for t in Document(str(docx_p)).tables for r in t.rows for c in r.cells)
    for heading in ("Result", "Timeline", "Key moments", "Metrics", "Follow-up checklist"):
        assert heading in text
    assert "00:00–00:05" in text and "3 open, 1 closed" in text
    assert aftercall.forbidden_terms(text) == []
    # Regenerating the same version rewrites an untouched file...
    again = docs_out.write_outputs(data, tmp_path, "v1")
    assert again["docx"] == out["docx"]
    # ...but never a file someone edited by hand: the new one goes beside it.
    doc = Document(str(docx_p))
    doc.add_paragraph("My manager's comment")
    doc.save(str(docx_p))
    third = docs_out.write_outputs(data, tmp_path, "v1")
    assert third["docx"] != out["docx"] and "(2)" in third["docx"]
    assert "My manager's comment" in "\n".join(p.text for p in Document(str(docx_p)).paragraphs)


def test_review_tab_commands_approve_outputs_and_stats(tmp_path):
    cfg = _cfg(tmp_path)
    s, events = _replay(cfg, ROOT / "samples" / "remodeler_too_expensive.txt", _Client(bad=False))
    call = [d for k, d in events if k == "aftercall" and d["state"] == "ready"][0]["call"]
    posted = []
    ac = AfterCall(cfg, lambda k, d: posted.append((k, d)), who="Spencer Faircloth")
    ac.handle("ac_list", {})
    lst = [d for k, d in posted if k == "ac_list"][-1]["calls"]
    assert lst[0]["name"] == call and lst[0]["status"] == "review"
    ac.handle("ac_open", {"call": call})
    doc = [d for k, d in posted if k == "ac_doc"][-1]
    assert doc["data"]["key_moments"] and doc["turns"] and doc["hubspot_write"] is False
    rev = doc["index"]["rev"]
    ac.handle("ac_edit", {"call": call, "path": ["followups", 0, "item"], "value": "Send pricing by 3 pm", "rev": rev})
    ac.handle("ac_edit", {"call": call, "path": ["result", "next_step"], "value": "x", "rev": rev})   # stale
    assert any(k == "toast" and "changed since you opened it" in d["text"] for k, d in posted)
    doc = [d for k, d in posted if k == "ac_doc"][-1]
    assert doc["data"]["followups"][0]["item"] == "Send pricing by 3 pm"
    ac.handle("ac_approve", {"call": call, "rev": doc["index"]["rev"], "hubspot": True})
    doc = [d for k, d in posted if k == "ac_doc"][-1]
    assert doc["status"] == "approved"
    outs = [e for e in doc["index"]["log"] if e["action"] == "outputs"][0]["detail"]
    assert Path(outs["docx"]).exists() and Path(outs["pdf"]).exists()
    hs = [e for e in doc["index"]["log"] if e["action"] == "hubspot_write"][0]["detail"]
    assert hs["written"] is False and "off" in hs["reason"]          # write stays off until enabled
    rows = repstats.load(cfg, "Spencer Faircloth")
    assert len(rows) == 1 and rows[0]["call"] == call
    ac.handle("tr_init", {})
    tr = [d for k, d in posted if k == "tr_state"][-1]
    assert tr["calls"] == 1 and not tr["baseline_ready"] and "Building baseline: 1 of 5" in tr["line"]
    # Editing after approval sends it back to review.
    ac.handle("ac_edit", {"call": call, "path": ["result", "next_step"], "value": "Call back Friday",
                          "rev": doc["index"]["rev"]})
    assert [d for k, d in posted if k == "ac_doc"][-1]["status"] == "review"


# ---------------------------------------------------------------- 4. HubSpot summary (write off until enabled)
def test_hubspot_write_only_when_enabled_and_approved():
    turns = [{"id": "T0001", "t": 0, "time": "00:00", "speaker": "Prospect",
              "text": "I want my phone ringing again by spring, call me at 555-201-3344"}]
    hs = hubspot_summary.build({"stated_goal": {"quote": "I want my phone ringing again by spring", "turn": "T0001"},
                                "next_step": {"what": "Demo", "date": "Thursday", "time": "2 pm", "format": "Google Meet",
                                              "cites": ["T0001"]}}, turns)
    hs["record"] = {"object": "contact", "id": "12345"}
    cfg = load_config()
    assert hubspot_summary.write(cfg, hs, approved=True)["written"] is False         # off by default
    cfg["hubspot"]["enabled"] = True
    assert hubspot_summary.write(cfg, hs, approved=True)["written"] is False         # summaries switch still off
    cfg["hubspot"]["write_call_summaries"] = True
    assert hubspot_summary.write(cfg, hs, approved=False)["reason"] == "Not approved"
    sent = []

    class R:
        def __init__(self, req):
            sent.append(req)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"id": "987"}'

    import os
    os.environ["HUBSPOT_TOKEN"] = "test-token"
    try:
        res = hubspot_summary.write(cfg, hs, approved=True, opener=lambda req, timeout=20: R(req))
    finally:
        os.environ.pop("HUBSPOT_TOKEN")
    assert res == {"written": True, "note_id": "987", "object": "contact", "record_id": "12345"}
    payload = json.loads(sent[0].data)
    assert payload["associations"][0]["to"]["id"] == "12345"
    assert payload["associations"][0]["types"][0]["associationTypeId"] == 202
    body = payload["properties"]["hs_note_body"]
    assert "Demo · Thursday · 2 pm · Google Meet" in body and "555" not in body


# ---------------------------------------------------------------- 3b. Google Drive folders
def test_drive_rep_folder_and_master_copy_new_files_only(tmp_path):
    class Exec:
        def __init__(self, v):
            self.v = v

        def execute(self):
            return self.v

    class Files:
        def __init__(self):
            self.made, self.uploads = [], []

        def list(self, q, **kw):
            name = re.search(r"name = '([^']+)'", q).group(1)
            return Exec({"files": [f for f in self.made if f["name"] == name]})

        def create(self, body, media_body=None, fields=None):
            f = {"id": f"id{len(self.made) + len(self.uploads)}", **body}
            (self.uploads if media_body is not None else self.made).append(f)
            return Exec(f | {"webViewLink": "https://drive/" + f["id"]})

    class Svc:
        def __init__(self):
            self.f = Files()

        def files(self):
            return self.f

    cfg = load_config()
    p = tmp_path / "Breakdown.pdf"
    p.write_bytes(b"%PDF-1.4")
    assert drive.publish(cfg, "Spencer Faircloth", [p])["uploaded"] is False          # off by default
    cfg["google_drive"]["enabled"] = True
    svc = Svc()
    out = drive.publish(cfg, "Spencer Faircloth", [p], svc=svc)
    out2 = drive.publish(cfg, "Spencer Faircloth", [p], svc=svc)
    names = [f["name"] for f in svc.f.made]
    assert names == ["Live Sales Coach", "Spencer Faircloth - Breakdowns", "Manager - All Breakdowns"]   # made once
    assert len(svc.f.uploads) == 4                                    # rep + master copy, each time a new file
    rep_id, master_id = svc.f.made[1]["id"], svc.f.made[2]["id"]
    assert [u["parents"][0] for u in svc.f.uploads] == [rep_id, master_id, rep_id, master_id]
    assert out["files"][0]["rep"] and out["files"][0]["master"] and out2["uploaded"]


# ---------------------------------------------------------------- 5. per-rep statistics
def test_rep_baseline_trends_and_time_to_demo(tmp_path):
    cfg = load_config()
    cfg["stats"]["dir"] = str(tmp_path)

    def bd(i, q, agreed, prospect=None, step=""):
        return repstats.record_from({
            "call": f"c{i}", "date": f"2026-12-{i + 1:02d}", "rep": "Pat",
            "result": {"stage": "next step set" if agreed else "discovery", "next_step_agreed": agreed, "next_step": step},
            "metrics": {"talk_ratio": {"rep_pct": 50}, "pace_wpm": 190,
                        "questions": {"total": q, "open": q // 2, "open_share_pct": 50}},
            "key_moments": [{"type": "hesitation"}, {"type": "buying_signal"}], "followups": [{"item": "Send deck"}]},
            prospect=prospect)

    for i in range(4):
        repstats.upsert(cfg, "Pat", bd(i, 4, False, "acme-roofing" if i == 0 else None))
    s = repstats.summary(cfg, "Pat")
    assert not s["baseline_ready"] and s["line"] == "Building baseline: 4 of 5 calls recorded."
    assert all(st["trend"] is None and st["baseline"] is None for st in s["stats"])
    repstats.upsert(cfg, "Pat", bd(4, 4, False))
    repstats.upsert(cfg, "Pat", bd(4, 4, False))                      # re-approval replaces, doesn't add
    assert repstats.summary(cfg, "Pat")["calls"] == 5
    for i in range(5, 8):
        repstats.upsert(cfg, "Pat", bd(i, 8, True, "acme-roofing" if i == 7 else None, "Demo Thursday at 2"))
    s = repstats.summary(cfg, "Pat")
    st = {x["key"]: x for x in s["stats"]}
    assert s["baseline_ready"] and st["questions_total"]["baseline"] == 4 and st["questions_total"]["recent"] == 8
    assert st["questions_total"]["trend"] == "improving" and st["next_step_rate"]["trend"] == "improving"
    assert st["talk_ratio"]["trend"] == "steady" and "Improving: Questions asked" in s["line"]
    assert s["time_to_demo"] == [{"prospect": "acme-roofing", "first_call": "2026-12-01",
                                  "demo_call": "2026-12-08", "days": 7}]
    assert s["moments"][0]["hesitation"] == 1 and s["prospects"][0]["prospect"] == "acme-roofing"
    blob = json.dumps(s).lower()
    assert "target" not in blob and "grade" not in blob and "score" not in blob

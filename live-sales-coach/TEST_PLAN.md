# Test plan: before live use

About 45 minutes, on the computer and headset you'll use for calls. Tick each box. If a step fails, check README → Troubleshooting.

## A. Setup (5 min)

- [ ] `pytest -q` passes (offline, no keys or audio needed).
- [ ] `python main.py --replay samples/roofing_send_me_something.txt --headless` prints the transcript and ends with "After-call breakdown ready for review". This confirms both keys and the prompt files.
- [ ] `calls/<newest>/` has `transcript.txt`, `transcript.jsonl`, `metrics.json`, `live_notes.json`, and `breakdown.json` + `breakdown_v1.json`. None contain an API key.

## B. Quiet on-call mode (10 min)

Run `python main.py` and replay any sample.

- [ ] No coaching cards appear on their own. The **Listening** pill is always visible.
- [ ] Press **Quick Tip**, **Quick Question**, **Expand On That**, and type a question for **Ask Coach**. Each card is one "Say this" line plus a note under 12 words, with no fragments or empty cards.
- [ ] Most Quick Help cards show **under 2.0 s**. `calls/<newest>/coach.jsonl` has one row per request.
- [ ] Only **Question: close** ever suggests a time or appointment. **Expand On That** works during rapport.
- [ ] Turn on **Stage alerts**: a stage change brings at most one card.
- [ ] **Live notes** fill in with times. Clicking a time jumps to that transcript line. Edit one entry and add one of your own: both show as yours. A side conversation shows under **Moments** as *side conversation*, not under Business.
- [ ] Nothing new appears in `prospects/` until you finish a review.

## C. Three practice replays: timestamps (10 min)

Replay roofing, remodel, and pool. For each breakdown in the **Breakdowns** tab:

- [ ] Sections in order: Result, Timeline, Key moments (5–8), Metrics, Follow-up checklist.
- [ ] **Click every time chip.** Each one lands on a transcript line that says what the breakdown claims. Write down any that don't.
- [ ] Every key-moment quote appears word for word in the line it cites.
- [ ] No letter grades, overall score, targets, playbook check, action steps, or practice drill anywhere: the review screen, the Word file, the PDF, or the HubSpot summary.

## D. Edit, regenerate, approve (5 min)

- [ ] Edit two fields in a breakdown. **Edit history** shows who and when.
- [ ] Press **Regenerate**. Your edited version stays current, a new version is saved beside it, and a banner asks which to keep. Choose yours. Your edits are still there.
- [ ] **Approve and save.** `outputs/` in the call folder has a `.docx` and a `.pdf` with the same content.
- [ ] Open the `.docx`, change a word, and save it. Approve again after another edit. Your hand-edited Word file is untouched, and the new one is saved as `... (2).docx`.

## E. Second call for the same prospect (5 min)

- [ ] Finish the prospect review for one replay. Replay the same sample with one fact changed (for example, a different number of trucks).
- [ ] In review, it shows as a **Conflict**, with the old value kept until you choose. A **locked** field is shown but never changed.
- [ ] Open `prospects/<slug>/revops_research.json` and `prospects/rev-ops-summary.json`. **No phone numbers or emails**, and the HubSpot record is linked by ID.

## F. Google Drive and HubSpot (5 min, optional until connected)

- [ ] With `google_drive.enabled: true`, approve a breakdown. Drive has `Live Sales Coach/<rep> - Breakdowns/` with both files, and a copy in `Manager - All Breakdowns/`.
- [ ] With `hubspot.write_call_summaries: false`, approving with the HubSpot box ticked writes nothing (the review screen says HubSpot write is off).
- [ ] Turn it on, use a **test contact**, set its record ID, tick the box, and approve. One note appears on that contact with the next step, decision-maker, blockers, open questions, what to send, objections, and their goal in their words. No phone numbers or emails.

## G. Audio and a practice call (10 min)

- [ ] `python main.py --list-devices` shows your headset mic and a loopback device.
- [ ] On a **Live call**, your voice shows as **Rep** and a colleague (or a video through the call speaker) shows as **Prospect**. Only **You** moves when you talk.
- [ ] Call a teammate on Meet or your dialer. Say the recording notice. Use each Quick Help button once. End the call: the breakdown appears for review.
- [ ] **Trends:** after five approved calls, the tab stops saying "Building baseline" and shows the baseline on each chart.

## Go / no-go

Go live only if:
- [ ] Every breakdown timestamp you checked matched the transcript.
- [ ] Quick Help was under 2 seconds on most requests and never suggested a close unprompted.
- [ ] Nothing was saved or written anywhere before you approved it.
- [ ] Both speakers were labeled correctly.
- [ ] You're comfortable saying the recording notice.

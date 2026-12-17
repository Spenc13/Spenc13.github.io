# Live Sales Coach

A desktop app for Olly Olly sales calls. It listens to a live call (Google Meet, or a softphone or dialer on your PC), transcribes both sides, and stays quiet during the call: it shows a **Listening** status, a **live notes** panel, and four **Quick Help** buttons you press when you want a line. When you hang up it writes an **after-call breakdown** that you review, edit, and approve before anything is saved or shared.

- **Shell:** Python + PySide6 (QtWebEngine), showing `web/live-call-coach.html`
- **Speech-to-text:** Deepgram streaming. Your mic is labeled **Rep** and the call audio is labeled **Prospect**.
- **Coach:** Claude (Anthropic Messages API), using your coach instructions, playbook, and offer reference, with prompt caching
- **Saved locally:** `calls/YYYY-MM-DD_HH-MM/` with `transcript.txt`, `transcript.jsonl`, `coach.jsonl` (Quick Help requests), `metrics.json`, `live_notes.json`, and the breakdown versions (`breakdown.json`, `breakdown_v1.json`, ...)
- **External destinations (both off until you connect them):** Google Drive (approved breakdowns, Word + PDF) and HubSpot (one short call summary per call, written only after you approve it)
- **No grades, no overall score, no targets, no playbook check.** Every claim in a breakdown cites a transcript time.

---

## 1. Install (Windows 10/11)

You need Python 3.11 or newer from python.org. Check "Add python.exe to PATH" during install.

Open **PowerShell** in this folder (`live-sales-coach`):

```bash
python -m venv .venv
```

```bash
.venv\Scripts\activate
```

```bash
pip install -r requirements.txt
```

This installs PySide6, the Anthropic SDK, websockets, sounddevice, PyAudioWPatch (WASAPI loopback), pynput (global hotkey), python-docx and reportlab (Word and PDF breakdowns), and the Google API client (Drive upload).

On macOS, use `source .venv/bin/activate` instead. PyAudioWPatch is skipped there automatically.

## 2. Add your private files

These files are **gitignored on purpose**. This repository is public (it hosts your GitHub Pages site), and these files hold Olly Olly pricing and your photo. Download them from Google Drive and save them here:

| Save as | From Drive |
|---|---|
| `prompts/coach-instructions.md` | coach-instructions.md (download as Markdown or plain text) |
| `prompts/playbook-hormozi-miner-voss.md` | playbook-hormozi-miner-voss.md |
| `prompts/offer-reference.md` | offer-reference.md |
| `prompts/discovery-questions.md` (optional) | discovery-questions.md, your discovery question bank |
| `web/spencer.png` | spencer.png |

The coach instructions are sent **verbatim** as the system prompt: everything below the `-----` line, as the file itself says. The playbook and offer reference are sent as context with every request. If a prompt file is missing, the app tells you and won't start a call. If `spencer.png` is missing, the avatar shows your initials.

## 3. API keys

Copy `.env.example` to `.env` and fill in both keys:

```
DEEPGRAM_API_KEY=...      # console.deepgram.com → API Keys (free credit to start)
ANTHROPIC_API_KEY=...     # console.anthropic.com → API Keys
```

`.env` is gitignored. Keys are read from the environment only. They are never written to code, logs, or call files.

## 4. Audio routing

**Wear a headset.** If the prospect comes out of your laptop speakers, your mic hears them too, and their words also show up as "Rep."

### Windows (WASAPI loopback, no extra software)

- **Rep:** your default microphone, or set `audio.mic_device` in `config.yaml`.
- **Prospect:** a loopback recording of whatever your **default output device** plays. Google Meet in Chrome or Edge, Zoom, and softphones (RingCentral, Dialpad, Aircall, Google Voice, Teams) all play through it.

If calls play through a device that isn't your default (for example, Meet set to a USB headset), name it:

```bash
python main.py --list-devices
```

Then set `audio.loopback_device: "Headset Earphone"` in `config.yaml`. Use part of the name shown next to `LOOPBACK`.

**Phone calls**
- **Softphone or dialer on the PC:** works as-is through loopback.
- **Physical cell phone:** the PC can't hear it. Use Windows **Phone Link** (Bluetooth calling routes call audio through the PC), or forward calls to a softphone or Google Voice on the PC.

### macOS (BlackHole)

1. Install BlackHole 2ch (`brew install blackhole-2ch`, or download it from existential.audio).
2. Open **Audio MIDI Setup** → **+** → **Create Multi-Output Device**. Tick your headset **and** BlackHole 2ch, and set your headset as the clock source.
3. In Meet or your dialer, set **Speaker** to the Multi-Output Device. You still hear the call, and BlackHole gets a copy.
4. In `config.yaml`, set `audio.loopback_device: "BlackHole 2ch"`. Leave `mic_device` blank or set it to your headset mic.
5. The first run asks for **Microphone** permission. The global hotkey needs **Accessibility** permission for Terminal or Python.

## 5. Run

```bash
python main.py
```

1. Pick **Live call** (or a replay) in the dropdown and press **Start call**.
2. The **recording notice** appears. Tick "I will tell the prospect this call is recorded" to enable Start, and say the line it shows (a shorter mid-call version appears if you're joining partway through). **If your dialer already announces recording on every call,** also tick **"Don't ask again."** From then on, Start begins right away, and with the dialer link coaching **starts by itself when the prospect picks up**. Turn the prompt back on in **Call menu → Ask before each recording** (or set `recording.consent_mode` in `config.yaml`). Each call's `metrics.json` records which applied (`consent_basis`).
3. Talk. The app stays **quiet**: no coaching cards pop up. The **Listening** pill shows it's hearing the call. When you want help, press one of the **Quick Help** buttons (see below). Turn on **Stage alerts** (next to the stage bar) if you want at most one card each time the call changes stage. You can also:
   - Type in the bar at the top: what you said, what they said, or what the transcript missed. It's saved as ground truth and never triggers a card.
   - Press **Ctrl+Shift+Space** (Cmd+Shift+Space on Mac) from any app to ask about the last ~20 seconds.
4. Press **End call**. The call is saved to `calls/` and the **after-call breakdown** is written automatically. A **Needs review** badge appears on the **Breakdowns** tab.

**Past calls** (header button) lists every saved call, newest first. Open one to read the breakdown (marked *Draft* until you approve it), the stats, the Quick Help requests, and the transcript, or **Open folder**.

**Stay on top** (header checkbox or the View menu) keeps the window above Meet. The window remembers its size and position, so it reopens on your second monitor.

## 6. HubSpot / Aloware dialer link (optional, recommended)

The `extension/` folder has **Olly Coach Bridge**, a small Chrome extension that runs alongside Olly Phone. With it:
- **When the prospect picks up,** the coach pops up with "They picked up: (number)" and the recording notice. One click starts coaching. Unanswered calls never record.
- **When you hang up,** coaching ends and the summary runs automatically.

Install it from `chrome://extensions` → Developer mode → **Load unpacked** → choose the `extension` folder. Full steps are in [`extension/README.md`](extension/README.md). The header shows **Dialer: linked** when it's working.

### Quick Help (during the call)

Four buttons, each returning **one "Say this" line** and a **note under 12 words**, aimed at **under 2 seconds**:

| Button | What you get |
|---|---|
| **Quick Tip** | the single best next line for this moment |
| **Quick Question** | one discovery question that fits what they just said |
| **Expand On That** | a line that gets them to say more about their last point (allowed during rapport) |
| **Question: close** | the only button that may ask for a time or appointment |
| **Ask Coach** | type a question (for example "how do I answer the contract question?") and press the button or Enter |

- **No surprise closes.** Every button except *Question: close* is told not to suggest scheduling, and a reply that tries anyway is dropped.
- **No empty or half cards.** If nothing useful comes back, the card says so instead of showing a fragment.
- **Logged:** each request, its reply, and how long it took go to the call's `coach.jsonl`.
- Uses your approved library units when they fit. Settings: `quick_help.*` in `config.yaml` (model and how many seconds of transcript it reads).

### Live notes

The **Live notes** panel fills in as you talk, every ~20 seconds (`live_notes.every_seconds`), using a fast model:

- Sections: **Business, Marketing today, Pain and goals, Decision and money, Objections, Questions asked** (open and closed counts, counted locally), **Commitments, Moments** (tagged hesitation, buying signal, side conversation, strong interest).
- **Every entry has a timestamp linked to its transcript line.** Click the time to jump to it.
- **Edit any entry** during the call (click it), or add your own with the box at the bottom. Edits and your own notes are marked as yours, and the after-call breakdown treats them as yours.
- **Side conversations are tagged, not written up as business notes.**
- **Nothing goes into a prospect file during the call.** Notes are saved with the call (`live_notes.json`) and reviewed after it.

### Call stages

The coach works out which stage the call is in (Cold / Discovery, Presenting, Confirming, Side conversation). The current stage shows under the header, and **one click pins it** (**Auto** hands it back). With **Stage alerts** on, a stage change brings one Quick Tip card for the new stage, never more.

Want the old always-on cards back? Set `coach.quiet_mode: false` (and `coach.live_mode: true` for a line after every prospect turn) in `config.yaml`.

### Typing during the call

The box at the top is always available. Type **what you said, what they said, what the transcript missed, or a question**. It's treated as **ground truth**, logged in the transcript as **"You (typed)"**, and used by Quick Help, live notes, and the breakdown. Each typed line is also saved to `typed.jsonl` in the call folder, with the call time and stage.

### Names (pre-call glossary)

When you call from a HubSpot record, the companion extension reads the contact's **name and company** from the open record. The coach uses **only confirmed names**: from HubSpot, or names you type, such as "His name is Fred Terry". Names it merely hears in the transcript are never trusted. The names are also passed to speech-to-text, which helps it spell them.

### Coach notes (selling style)

- **Anytime:** type how you sell in **Coach notes** (for example, "I never give pricing before budget").
- **After each call:** the coach proposes notes from the transcript, **each citing the [mm:ss] it came from**, plus anything you typed. **Approve, edit, or reject** each one.
- **Saved only on approval:** nothing is saved during a call. Approved notes go to `notes/spencer-selling-style.md`, which is kept on this computer (it's gitignored), and load into every future call, separate from the playbook.
- **The transcript wins:** if a note conflicts with the transcript, it's **flagged** and can't be approved until you edit it. Edited notes are re-checked against the transcript before they're saved.

### Transcript rules

- **Lines are sorted by audio time,** and consecutive lines from the same speaker merge into one turn.
- **Backchannels** ("mhmm", "yeah", "right?") aren't turns. They show as a small aside on the other person's line and don't count toward talk time.
- **Questions:** only **real questions** count. Tag questions and fragments don't. Each is counted as open (what, how, why...) or closed.
- **Pace meter:** shows your words per minute against **170–220 wpm** (`metrics.wpm_target`). It's a live meter only. Breakdowns and stats report your pace without a target.
- **The outcome follows one path at a time.**

### Landing the plane

Every call should end with one outcome. The **Landing the plane** panel is **hidden until you click ✈ Land the plane**. The coach only suggests it after about **3 minutes off the sale** (rapport doesn't count). It tracks the outcome in the background either way, for the breakdown:

| Path | What has to happen |
|---|---|
| **Set the demo** | ① a date and time, by phone or Google Meet ② decision maker confirmed (they're the only one, or the other person gets on the invite) ③ ask them to accept the calendar invite and to give reasonable notice if they need to reschedule |
| **Go OTF** | they have time now, and you send a Google Meet link |
| **Off the phone** | no time within 48 business hours, so set a later date; or not interested, so close politely |

How it works:
- **Automatic ticks:** a background check reads the conversation and ticks items as they're actually agreed (details like "Thu 2pm · Google Meet" or "Also needs: his partner" appear under them). **Click any item** to tick or untick it yourself. Your choice wins.
- **The coach steers toward the close.** Every suggested line knows what's still missing.
- **"Before you hang up"** (Confirming stage): if you start saying goodbye ("talk soon", "thanks for your time") with something missing, the coach fires a card with the exact line to close the loop.
- **✈ Land it** asks for the closing line any time.
- **Saved with the call:** the outcome feeds the breakdown's result line and follow-up checklist, and shows as a badge in **Past calls** (for example "✓ Demo set: Thu 2pm").

Practice it with `samples/set_demo_practice.txt`, where Spencer forgets the reschedule ask.

### Google Meet

The same extension also watches **Google Meet**:
- **When you join a meeting,** the coach pops up with "You joined: Google Meet · (meeting name)".
- **When you leave,** coaching ends and the call is saved, unless it went nowhere.

Meet doesn't announce recording the way your dialer does, so **Meet calls always show the recording notice**, even with "Don't ask again" on for the dialer. If your Meets are recorded by Meet itself (Meet tells everyone when recording or note-taking starts), set `recording.meet_consent_mode: announced` in `config.yaml` to skip it.

**If the other person isn't transcribed on Meet,** Meet is probably playing through a different speaker than the app records. After about 25 seconds, the app warns you and names the device it's listening to. Fix it either way:
- In Meet: **⋮ → Settings → Audio → Speakers**, choose that device (or your Windows default).
- In `config.yaml`: set `audio.loopback_device` to the speaker Meet uses (see `python main.py --list-devices`).

### On-the-fly (OTF) presentations: phone to Meet

If you're being coached on an Aloware call and move the prospect onto a Google Meet, **coaching carries straight over**: no prompt, no restart, one saved call. Hanging up the phone after you've joined the Meet doesn't stop it. Coaching ends when you leave the Meet.

If nothing is running yet, **Ctrl+Shift+Space starts coaching from any app** (the same as clicking Start call). The recording notice is a single button, and **Enter** confirms it.

### Starting partway through a call

You can press **Start call** at any point. If the dialer shows the call was answered more than 15 seconds earlier, the call is marked **Partial call (joined at m:ss)**. Quick Help and the breakdown are told the beginning wasn't heard, so a "missing" intro isn't counted against you, and the caller's number is kept even if you canceled the "They picked up" prompt.

### Which calls are saved

- **An appointment was set** (a demo date and time agreed, or you went OTF): saved, however short.
- **3 minutes or longer:** saved automatically.
- **Between 2 and 3 minutes:** the summary panel asks **Save call** or **Don't save**.
- **Under 2 minutes** (no answer, voicemail, a quick hang-up): not saved, and no summary is written. **Save anyway** still keeps one right after it ends.

Right before deciding, the coach runs one last check, so a set made in the final seconds still counts. Change the times under `call_filter` in `config.yaml` (`min_minutes`, `auto_save_minutes`, `keep_if_set`).

### Reading the room (when they want off the phone)

The coach tries to keep good conversations going, but it takes the hint:

- **They say once they have to go** ("I'm on a job", "bad time", "I gotta run") or that they're not interested: an amber **Wrap it up** card. No new discovery questions. It offers one quick callback time, or just a warm wrap if a time is already set.
- **They say it again**, repeat that they're not interested, tell you to stop calling, or get upset: a **Wrap it up · Time to end the call** card with one polite line to end the call (no question, no rebuttal). After that the coach stays quiet for the rest of the call.
- **The appointment is set and you start saying goodbye:** the coach stops. No "one more question". Anything still unticked stays visible in the Landing the plane panel, but it won't push you.
- **If the prospect re-engages** and starts sharing real detail again, the coach picks back up.
- **After the call:** the breakdown doesn't count it against you that you ended a call the prospect wanted to end.

### After-call breakdown (the main product)

When a call ends, the breakdown is written automatically. **Nothing is saved to a prospect file, Drive, or HubSpot until you review and approve it.** Open it in the **Breakdowns** tab.

**Sections, in this order:**
1. **Result** in one line: stage reached, whether a next step was agreed, and the biggest reason.
2. **Timeline:** opening, discovery, pain, presentation, objections, close, each with its time range, what happened, and a rating (*worked / mixed / did not work*) with the reason.
3. **Key moments** (5 to 8): timestamp, the exact quote, and what happened next.
4. **Metrics:** talk ratio, question mix (open and closed), pace, objections handled.
5. **Follow-up checklist:** promises, what to send, who to contact, what to confirm, and by when.

**Evidence rules.** Every claim cites a transcript time. Click a time chip to jump to that line in the transcript under the breakdown. Claims whose citation or quote isn't in the transcript are **dropped**, and the breakdown says how many. No praise without evidence. **No letter grades, no overall score, no targets, no playbook check, no action steps, no practice drills.**

**Editing and versions**
- Click any text to edit it. Every edit is logged with who changed it and when (**Edit history** at the bottom).
- **Regenerate** never overwrites your edits. If the current version has your edits, the new one is saved **beside it** (`breakdown_v2.json`, ...) and a banner asks which version to keep. Every change re-reads the file first, so an edit made in another window isn't lost.
- Older versions stay readable in the version menu.

**Approve and save** does, in order:
1. Writes **Word (.docx, the editable copy)** and **PDF (the shareable copy)** to `outputs/` in the call folder, both from the same data. If you edited a Word file by hand, it's kept and the new one is saved as `... (2).docx` beside it.
2. Records the rep's stats for **Trends**.
3. Writes the **HubSpot call summary**, only if HubSpot writing is turned on *and* you ticked **Write the summary to HubSpot**.
4. Uploads both files to **Google Drive** (rep folder + manager master folder), if Drive is connected.

**Uploaded calls:** **+ Recording or transcript** takes an MP3, M4A, WAV, MP4, or a `.txt`/`.md` transcript and runs it through the same breakdown and review.

### HubSpot call summary

Shown in the review screen, below the breakdown, and editable like the rest. It holds: the **next step** (what, date, time, format); deadline or timing pressure; the **decision-maker and approvals** (and how long approval takes); blockers; open questions to answer before the next call; what to send and by when; open objections with the response used; and the **prospect's goal in their own words**. Phone numbers and emails are removed.

Enter the **HubSpot record** (contact or deal, and its numeric ID) in the review screen. The summary is written as a **note on that record**, only after you approve it. See *Connect HubSpot* below to turn writing on.

### Trends

The **Trends** tab, in this order:
1. **Key moments by type:** hesitations, buying signals, side conversations, and strong interest per call.
2. **Prospect progress:** each prospect's stage and commitments across calls, and the days from first call to demo where it applies.
3. **Rep progression:** one chart per statistic (talk ratio, pace, questions asked, open-ended share, next step agreed, stage reached) with the **baseline** marked.

- **Baseline = each rep's first five recorded calls.** Until a rep has five, the tab says **"Building baseline"** and shows no trend.
- After that, one short line names which statistics are improving and which aren't, compared only with **that rep's own history**. No targets, no grades, no ranking.
- Stats are saved per rep in `stats/<rep>.jsonl` (gitignored), one row per approved call.

### Coaching library (RAG)

Live cards use only facts and responses **you have approved**. Each piece of approved content is one small Markdown file (a "unit") in `library/`. The full format and workflow are in [`library/README.md`](library/README.md), and there are examples in `library/_examples/`.

```markdown
---
id: obj-send-me-info-01
type: objection_response        # fact, objection_response, talk_track, question, proof, policy
verticals: [all]                # roofing, remodeling, pool, or all
stages: [discovery]             # discovery, presenting, objection, confirming, or all
triggers: [send me something, email me]
status: draft                   # draft → approved → retired
source_file: playbook-hormozi-miner-voss.md
version: 1
---
Happy to. So I send the right thing and not a generic brochure: ...
```

- **Only `status: approved` units are used.** Drafts and retired units are never shown in coaching.
- **Make drafts from a document:** `python tools/draft_units.py prompts/offer-reference.md` splits it into draft units in `library/drafts/`. Read each one, fix the wording, then approve it.
- **Approve in the app:** the **Library** tab lists every unit, with filters and search. **Approve**, **Back to draft**, **Retire**, and **Open file** are there. Each change rebuilds the index. Units with errors (a missing field, a duplicate ID, an unknown type) are flagged **Needs fixing** and can't be approved.
- **Rebuild from the command line:** `python tools/build_index.py` checks every unit and prints what's live, what's a draft, and what needs fixing. The app also rebuilds the index at the start of a call if any file changed.
- **How a card picks units:** the search uses the last thing the prospect said, your two lines before it, the call stage, and the vertical. It filters by stage and vertical, boosts units whose triggers match, ranks by text similarity, and keeps the top 4 that clear the threshold (`retrieval.*` in `config.yaml`). Everything runs on this computer.
- **On the card:** a small **Library:** line shows which unit IDs it used. They are also saved in `coach.jsonl`.
- **Nothing fits:** if the prospect asks for a fact and no approved unit clears the threshold, the card tells you to confirm with leadership. It won't guess.
- **Vertical:** detected from the conversation (roofing, remodeling, or pool). You can pin it with the selector in the health bar.
- While `retrieval.facts_only_from_library` is on and the library has approved units, `offer-reference.md` is no longer sent as a source of facts.

### Prospect notes (post-call notetaker and review)

After a call is saved, the notetaker reads the full transcript once and proposes updates for that prospect. **Nothing is written until you finish the review.**

1. **Saved with the call:** `transcript.jsonl` (one numbered turn per line, T0001, T0002, ...) and `extraction.json` (every field it found, with the turn IDs that support it and a confidence score). A field citing a line that doesn't exist is dropped. A field whose cited lines don't mention it is marked as weak evidence, and its confidence is capped at 40%.
2. **Which prospect:** it matches by HubSpot record ID first (from the dialer link), then by company name and owner name. If the match is unclear, it asks you to choose an existing prospect or create a new one.
3. **Review:** a **Review prospect updates** button appears on the summary, and the **Prospects** tab shows a badge. For each field you see the current value, the proposed value, the confidence, and evidence chips. Click a chip to jump to that line in the transcript. For each one, choose **Accept**, **Edit**, or **Reject**. Conflicts offer **Use new value** or **Keep current**. Tick **Lock** to keep a field from ever changing again. **Finish review and save** stays disabled until every field is decided.
4. **Merge rules:**

| Case | What happens |
|---|---|
| Empty field | **Fill**: you accept, edit, or reject it |
| Same value as before | **Same**: nothing changes; the call is added as supporting evidence |
| Different value | **Conflict**: never overwritten without your choice |
| Locked field (`locks.json`) | **Locked**: shown for reference, never changed |
| Not mentioned on this call | Left alone |
| Lists (pain points, objections, follow-ups...) | Merged and de-duplicated; you approve the new items |
| Sentiment and outcome | Stored per call in `calls.jsonl`, never merged |

5. **Saved per prospect** in `prospects/<business-slug>/`: `profile.json`, `locks.json`, `calls.jsonl`, `field-log.jsonl` (every accepted, edited, rejected, or locked decision, with the call and evidence), and `revops_research.json`.
6. **Pre-call brief:** click a prospect in the **Prospects** tab to see open questions, unresolved objections, promised follow-ups, pending approvals, and the last outcome. When you call that prospect again, the coach loads the brief automatically.

The fields are defined in `prospect_fields.yaml`. Add, rename, or remove fields there (type `text`, `number`, `list`, or `per_call`, a label, a hint for the notetaker, and whether Rev Ops counts it). Contact fields such as phone numbers and emails are never allowed.

### Rev Ops records

- Each approved review writes `prospects/<slug>/revops_research.json`: business name, owner name, vertical, city, services, the Rev Ops fields, outcomes, and the HubSpot record ID (`contact:123` or `company:123`). If you set `hubspot.portal_id` in `config.yaml`, it also includes a link to the record.
- **No phone numbers or emails.** They are stripped from every value, and contact keys are dropped before anything is written.
- `prospects/rev-ops-summary.json` is rebuilt after every approval, with counts by vertical, city, objection, and outcome (all calls, and each prospect's latest outcome).
- **HubSpot:** Rev Ops records are not sent to HubSpot. The only HubSpot write is the approved call summary (below).

### Connect Google Drive

Approved breakdowns are uploaded as new files through the Drive API with the **drive.file** scope, so the app can only see and change files it created. It never depends on editing files you made by hand.

1. In Google Cloud Console, create a project, enable the **Google Drive API**, and create an **OAuth client ID** of type **Desktop app**.
2. Download its JSON and save it in this folder as `google-client-secret.json` (gitignored).
3. In `config.yaml`, set `google_drive.enabled: true`.
4. Approve a breakdown. The first time, a browser window asks you to allow access. The token is saved to `.google-token.json` (gitignored).

Folder layout (names are set under `google_drive` in `config.yaml`):

```
Live Sales Coach/
  Manager - All Breakdowns/        a copy of every rep's breakdowns
  Spencer Faircloth - Breakdowns/  one folder per rep
```

### Connect HubSpot

1. In HubSpot: **Settings → Integrations → Private Apps → Create**. Give it the scopes `crm.objects.contacts.write`, `crm.objects.deals.write`, and the read scopes for both.
2. Put the token in `.env`: `HUBSPOT_TOKEN=...` (never in `config.yaml` or the repo).
3. In `config.yaml`, set both `hubspot.enabled: true` and `hubspot.write_call_summaries: true`. With either off, nothing is written.
4. In the review screen, set the record (contact or deal + ID), tick **Write the summary to HubSpot**, and approve.

## 7. Replay mode (practice without a live call)

Replays run through the same pipeline as a live call: transcript, Quick Help, live notes, saving, and the after-call breakdown. The dropdown lists the samples, or choose **Replay a file…**

```bash
python main.py --replay samples/roofing_send_me_something.txt
```

```bash
python main.py --replay samples/remodeler_too_expensive.txt --speed 2
```

```bash
python main.py --replay samples/pool_burned_by_agency.txt --headless
```

`--headless` prints the call in the terminal with no window and writes the breakdown draft. Use it for a quick check of your keys and prompts, then review the draft in the app.

| Sample | What it tests |
|---|---|
| `roofing_send_me_something.txt` | Roofer tries to end the call with "send me something"; Spencer sends pricing too early |
| `remodeler_too_expensive.txt` | Remodeler says "too expensive," asks for month-to-month, and has to check with her husband |
| `pool_burned_by_agency.txt` | Pool owner burned by an agency asks for a guarantee, then shows buying signals |

In each sample, Spencer makes realistic mistakes, so you can see whether the breakdown catches them, with the right timestamps.

**Your own scripts:** one line per turn, starting `Rep:` or `Prospect:`. Add `[pause 2]` for silence, and `# title: ...` to name the script.

**Recordings:** `--replay mycall.wav` streams a 16-bit WAV to Deepgram in real time. A **stereo** file uses the left channel as Rep and the right as Prospect. A **mono** file uses Deepgram diarization, which assumes the first voice is Rep.

**Cost per call:** Quick Help requests only when you press a button, live notes about every 20 seconds on Haiku, and two requests after the call (breakdown and HubSpot summary). Prompts are cached.

## 8. Latency

Each Quick Help card shows how long it took (target **under 2 seconds**), and `coach.jsonl` logs the time to the first word and to the full reply. To keep it fast:
- `quick_help.model` can name a faster model (default: `coach.model`).
- `coach.thinking: between_tools` keeps extended thinking off for these short requests.
- `stt.endpointing_ms` sets how long Deepgram waits after speech stops before finalizing (default 300 ms).
- **Prompt caching:** the instructions, playbook, and offer reference are cached after the first request.

## 9. What's measured (no grades)

All numbers come from the transcript: talk-to-listen ratio (Deepgram word timings), pace (your words per minute), questions (real questions only, split open and closed), objections handled (an objection the breakdown shows you answered, with the turn cited), stage reached, and whether a next step was agreed. There are **no letter grades, no overall score, and no targets** in the breakdown, the Word or PDF files, the HubSpot summary, or Trends.

## 10. What leaves your computer

- **Deepgram:** audio from your mic and from the call, for transcription.
- **Anthropic:** the prompt files and recent transcript with each Quick Help request; new transcript lines for live notes; the full transcript once after the call for the breakdown and HubSpot summary, and once for the prospect notetaker.
- **Google Drive** (only when connected): the approved Word and PDF breakdowns.
- **HubSpot** (only when turned on): one approved call summary per call, as a note on the record you chose.
- **Nothing else.** The call engine, notes, library, prospects, stats, and breakdown drafts stay on this computer, in gitignored folders. Check your company's policy and your state's recording-consent rules. Some states require every party's consent.

## 11. When something is down

The header has a status pill for each service.
- **Speech-to-text down** (bad key, no network): the pill turns red. The app reconnects with backoff, and the other audio side keeps transcribing.
- **Coach down** (no key, API error, rate limit): the Quick Help card says so. The transcript, metrics, and saving keep running. If the breakdown can't be written, the call is still saved and you can press **Regenerate** later.
- **Refusals:** server-side fallback is on (`coach.server_fallback`), so a declined request is retried on a fallback model automatically.

## 12. Speech-to-text provider

Deepgram is built in. The STT layer is pluggable (`coach/stt/`): subclass `SpeechStream` and register it in `make_stream()`. I couldn't confirm that Wispr Flow has a public streaming API for system audio. It's a dictation app, and the only "API" found was an unofficial, reverse-engineered SDK. If you get official API access, it can be added as a provider.

## 13. Configuration

Settings live in `config.yaml`, and each one is commented there. The main ones:
- `coach.model`: default `claude-sonnet-5-5`
- `coach.transcript_window_minutes`: 4
- `coach.quiet_mode` / `coach.stage_alerts`: quiet on-call mode and the optional stage alert
- `quick_help.*`, `live_notes.*`, `aftercall.auto`
- `google_drive.*`, `hubspot.*`, `stats.dir`
- `triggers.*`: only used when quiet mode is off
- `hotkey.*`: the key combination, global or window-only, and lookback seconds
- `audio.*`: devices and backend
- `window.stay_on_top`

## 14. Tests

```bash
pytest -q
```

The tests run offline, with no keys or audio. Besides the earlier coverage (parsing, metrics, request shape, replay saving, library, notetaker, second-call conflict, locks, Rev Ops without phone numbers or emails), `tests/test_aftercall.py` covers: quiet mode with no cards, Quick Help logging and the close filter, the stage alert, live notes with transcript links, **three practice replays (roofing, remodel, pool) with every breakdown timestamp checked against the transcript**, edit-then-regenerate keeping the edit, Word and PDF output, the HubSpot write staying off until enabled and approved, Drive folders, rep baselines and trends, and **no grades, targets, or playbook checks in any output**. See [`TEST_PLAN.md`](TEST_PLAN.md) for the manual checks before live use.

## Troubleshooting

- **"Missing prompt files":** see step 2.
- **The window freezes ("Not responding"):** the app records what was happening. Let it unfreeze, or close it, then open **View → Open logs folder (for troubleshooting)** and send `freeze-log.txt` and `coach.log`. They contain only code locations, timings, and errors: no transcript, names, or keys. If it freezes when you press **Start call**, try `follow_call_audio: false` under `audio` in `config.yaml`. The app then opens only your default speaker instead of every speaker.
- **The other person isn't transcribed, or your own voice shows up as Prospect (Bluetooth headsets especially):** on Windows the app **listens to every speaker and follows the one playing the other person**. When it switches, a toast says "Call audio is playing on …". That covers Bluetooth headsets that switch to a separate "Hands-Free" speaker during calls, and Meet or Aloware set to a different speaker. A speaker that only carries your own voice (sidetone) is ignored. To choose by hand, use **Call audio** in the transcript header. It shows 🔊 next to whichever speaker has sound. If you connected the headset after opening the app, use **View → Rescan audio devices** between calls.
- **Prospect side is silent:** run `--list-devices`, make sure Meet or your dialer plays through the device named in `loopback_device` (or your default output on Windows), and check that call volume isn't muted.
- **Your words show up as Prospect:** your voice is getting into the PC's sound output. The app filters out repeats of what you just said, and the **You / Them meters** in the transcript header show it live: while you talk, only **You** should move. If **Them** moves too, fix it at the source:
  1. **Windows "Listen to this device":** Settings → System → Sound → More sound settings → **Recording** tab → your headset mic → **Properties** → **Listen** tab. Untick **Listen to this device**.
  2. **Headset sidetone:** in your headset's app (Jabra Direct, Poly Lens, Logitech G HUB, and similar), turn sidetone off. Or use the headset's own hardware sidetone if it has one.
  3. **Same mic everywhere:** make Windows' default input the headset mic Aloware uses (Settings → System → Sound → Input), or name it in `audio.mic_device`.
  4. **Echo from the prospect's speakerphone** can't be fixed on your side. The echo filter catches most of it.
- **The other person's lines are missing and the transcript header says "N echo lines hidden":** your mic is also hearing them, usually because they're in the same room during a test. Click **Show all** to turn the echo filter off for that call, or test from separate rooms. Real prospects aren't in your room, so this doesn't happen on real calls. Short replies, and replies that start after you finish talking, are never hidden.
- **You just plugged in or switched a headset:** use **View → Rescan audio devices** (between calls).
- **Labels are backwards on a call:** click **⇄ Swap** in the transcript header. It flips past lines, stats, and everything after for that call. If it happens on every call, your two devices are reversed: run `python main.py --list-devices` and set `audio.mic_device` and `audio.loopback_device` explicitly.
- **The hotkey only works when the app has focus:** pynput couldn't register a global hotkey. The pill says "(window only)". On macOS, grant Accessibility permission.
- **Fonts look different offline:** the page uses Inter from Google Fonts and falls back to Segoe UI.

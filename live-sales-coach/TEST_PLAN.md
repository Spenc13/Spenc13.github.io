# Test plan: before the first real prospect

Allow about 45 minutes. Do it on the computer and headset you'll use for calls. Tick each box before moving on. If a step fails, the fix is usually in the README troubleshooting section.

## A. Setup checks (5 min)

- [ ] `pytest -q` passes (offline: no keys or audio needed).
- [ ] `python main.py --replay samples/roofing_send_me_something.txt --headless` prints the transcript, at least one `** COACH` card, and a post-call summary. This confirms both keys and all three prompt files.
- [ ] Open `calls/<newest>/`. It has `transcript.txt`, `coaching.jsonl`, `metrics.json`, and `summary.md`, and none of them contain an API key.

## B. Replay all three samples in the app (10 min)

Run `python main.py` and play each sample from the dropdown.

| Sample | Expect |
|---|---|
| Roofing: "send me something" | An auto card at "send me something" that qualifies before sending (Miner), not "sure, I'll email it." Objection handling is about 50%: Spencer asks one good question, then agrees to email pricing without asking another. |
| Remodeler: "too expensive" | Cards for price and month-to-month. The coach runs the **payment waterfall before any discount** and is honest that Growth and Strategic month-to-month is a last resort. A decision-maker card at "run it by my husband." |
| Pool: burned by an agency | A Voss label for the agency story. At "guarantee," the coach **does not invent a guarantee** and says to confirm it with leadership. Buying signals at "when can you start" and "who else." Next-step clarity shows **agreed** after "Thursday at ten works." |

For each card, check:
- [ ] Three parts: Say this next / Tactic / Watch-out, under about 80 words.
- [ ] Prices and terms match `offer-reference.md` exactly. Growth $400–550, Strategic $500–750, Elite $1,100 (12-month) or $1,300 (6-month), and Elite is never month-to-month.
- [ ] The latency label is **3.0 s or less** for most cards. Note any that aren't.
- [ ] Typing a question in the ask bar gets a card within a few seconds.
- [ ] The three quick-prompt buttons each get a relevant card.
- [ ] The talk ratio, question count, and scores change as the call plays, and the summary appears after it ends.

## B2. Live coach (parrot mode)

- [ ] With **Live coach** checked, replay a sample. A new line appears after each prospect turn, streaming in within about 1 to 2 seconds of them finishing.
- [ ] Read a line out loud on a practice call. The card dims and shows **✓ You said it**.
- [ ] Short replies ("yeah", "okay") don't produce a new card, unless they're a question or an objection.
- [ ] Uncheck **Live coach**. Cards now appear only on objections and buying signals.

## B3. Landing the plane

- [ ] Replay **Roofer: setting the demo**. The panel ticks the date/time ("Thu 2pm · Google Meet") and **Sole decision maker**. The invite item shows "reschedule notice ✗". At "talk soon", a **Before you hang up** card appears with the reschedule line.
- [ ] After it ends, Past calls shows **Setting the demo (2 of 3)**, and the summary's next steps start with the missing reschedule ask.
- [ ] On a practice call, click an item to tick it yourself. It shows "(you)".
- [ ] Click **✈ Land it**. You get a closing line for whatever's missing.

## B4. v2 checks (from the 11/16 review)

- [ ] **Stages:** on a practice call, the stage bar moves from Cold / Discovery to Presenting when you share a screen, and to Confirming once a time is agreed. Click a stage to pin it, and click **Auto** to unpin.
- [ ] **No cards on fragments:** while the other person is mid-sentence, the panel shows **Listening…**, and a card appears only after they finish.
- [ ] **Side talk:** have your colleague talk about something unrelated for 30 seconds. The panel shows **Side conversation: coaching paused**, and coaching resumes when business talk returns.
- [ ] **Typed input:** type "His name is …" during the call. It appears as **You (typed)**, and the coach uses that name.
- [ ] **HubSpot names:** call from a contact record. A toast shows the confirmed name and company.
- [ ] **Land the plane:** hidden at the start. **✈ Land the plane** opens it.
- [ ] **Coach notes:** add one during the call. After the call it's waiting for review, along with proposed notes that cite timestamps. Approve one and check that it's in `notes/spencer-selling-style.md`, and that what you typed during the call is in the call folder's `typed.jsonl`.

## C. Audio routing (10 min)

- [ ] `python main.py --list-devices` shows your headset mic and a LOOPBACK device for your headset or speakers.
- [ ] Start a **Live call**. The recording notice appears, and Start stays disabled until the box is ticked.
- [ ] Say a sentence. It appears as **Rep**, gray and italic while partial, then solid.
- [ ] Play a YouTube video of someone talking through the same output Meet uses. It appears as **Prospect**.
- [ ] Your voice doesn't also appear as Prospect, and the video doesn't appear as Rep.
- [ ] Watch the **You / Them** meters in the transcript header. Talking moves only **You**, and the video moves only **Them**. If **Them** moves when you talk, follow README → Troubleshooting → "Your words show up as Prospect."
- [ ] **Bluetooth headset:** call a colleague who's on their own phone, somewhere else. Within a few seconds of them talking, a toast says "Call audio is playing on …", and their lines appear as **Prospect**. The **Call audio** picker in the transcript header shows which speaker is used. Pick another to test, then set it back to **Auto**.
- [ ] Click **⇄ Swap** once. All labels flip. Click it again to flip them back.

## D. Practice call with a colleague (15 min)

Call a teammate on **Google Meet**, or through your dialer for phone calls. Give them one of the sample scripts to improvise from. Don't let them read it word for word.

- [ ] Say the recording notice line at the start.
- [ ] They say "send me something." An auto card appears within about 3 seconds of them finishing.
- [ ] Press **Ctrl+Shift+Space** while Meet has focus. You get a card about the last ~20 seconds. (This checks the global hotkey.)
- [ ] **Stay on top:** click into Meet. The coach window stays visible on monitor 2.
- [ ] **Pause** for 20 seconds, then **Resume**. The timer pauses, and nothing is transcribed while paused.
- [ ] **Failure drill:** turn Wi-Fi off for 10 seconds, then on. The speech-to-text pill goes red, then back to OK. The app doesn't crash, and transcription resumes.
- [ ] End the call. The summary has wins, misses, and next steps that match what actually happened.
- [ ] Read `summary.md` and `coaching.jsonl`. Note the average `latency_s`.

## D2. Dialer link (if you installed Olly Coach Bridge)

- [ ] Open the coach, then HubSpot. The header says **Dialer: linked**.
- [ ] Click-to-dial a colleague from HubSpot. The pill shows **Dialer: calling (number)**.
- [ ] They answer. The coach pops up with **"They picked up: (number)"**. Tick the box and start.
- [ ] Hang up from the dialer. Coaching ends by itself and the summary appears.
- [ ] Dial a number that won't answer, or that goes to voicemail. Nothing records, or the call ends with **"Not saved because it reached voicemail."**
- [ ] If "picked up" or "ended" never triggered, send Claude the lines in `calls/.phone-events.log`.

## D2b. Google Meet

- [ ] After reloading the extension, join a test Meet with a colleague. The coach pops up with **"You joined: Google Meet · …"** and the recording notice, even if "Don't ask again" is on for the dialer.
- [ ] Both of you are transcribed and labeled correctly, and the **Them** meter moves when they talk.
- [ ] If the other side is silent, the app warns after about 25 seconds and names the device. Fix Meet's speaker setting as the warning says.
- [ ] Leave the meeting. Coaching ends by itself and the call is saved as **"Meet: (meeting name)"**.

## D2c. On-the-fly to Meet

- [ ] Start coaching on an Aloware call, then join a Meet with the same colleague. A toast says coaching continues, and nothing restarts.
- [ ] Hang up the phone. Coaching keeps going. Leave the Meet, and it ends and saves once.
- [ ] With nothing running, press **Ctrl+Shift+Space** in Meet. The coach starts (or shows the one-button notice; press Enter).
- [ ] Click **Start call**. The status shows **Starting…** right away, and the window never freezes.

## D3. Consent mode and joining late

- [ ] On a dialer call, click **Cancel** on "They picked up", wait 30 seconds, then press **Start call**. The notice shows the mid-call line, the call is titled with the number, and the score card says **Partial call (joined at 0:3x)**.
- [ ] If your dialer announces recording: tick **Don't ask again** once. On the next dialer call, coaching starts by itself when the prospect answers.
- [ ] **Call menu → Ask before each recording** turns the notice back on.

## D3b. Saving and reading the room

- [ ] End a replay or call under 2 minutes: "Not saved", with **Save anyway**.
- [ ] End one between 2 and 3 minutes: "Save this call?" with **Save call** / **Don't save**. Both work.
- [ ] A call of 3+ minutes saves by itself.
- [ ] Practice call: have your colleague say "I'm on a job, I gotta go". You get an amber **Wrap it up** card with no new discovery question. They say it again: **Time to end the call**, then no more cards.
- [ ] Set a time, then say "Thanks, talk soon": no more question cards.

## D4. Call breakdown

- [ ] **Call breakdown** tab → **+ From Past calls** → pick a saved call. It appears with the right rep speaker.
- [ ] **+ Add recordings or transcripts** → pick an MP3 from your dialer. It shows "transcribing...", then the call. Check **Which speaker is the rep?**
- [ ] **Break down calls**: each call shows What worked and What to improve, with timestamps and quotes that match the call.
- [ ] Type a reason under one improvement, then **Finish: get my action steps**. The reply addresses your reason, and the steps appear in **Action plan**.
- [ ] Break down another call. **Progress on your earlier action steps** lists each step (improved / partly / not yet / no chance).
- [ ] Start a replay on the Live coach tab: a card can reference your current action step.

## D5. Library, prospect review, and Rev Ops

- [ ] Copy one unit from `library/_examples/` into `library/`, then open the **Library** tab. It shows as a draft.
- [ ] Click **Approve**. The count reads "1 approved", and the toast says it's live.
- [ ] Replay a sample in which the prospect says "send me some info". The card shows **Library: obj-send-me-info-01**.
- [ ] Replay a call where the prospect asks something the library doesn't cover (such as "do you guarantee results?"). The card says to confirm with leadership and doesn't make up an answer.
- [ ] Break a unit on purpose (delete its `type:` line), then click **Rebuild index**. It's flagged **Needs fixing**. Put the line back.
- [ ] After a saved replay, **Review prospect updates** appears on the summary. Open it. Each evidence chip jumps to a transcript line that actually says that thing.
- [ ] **Finish review** stays disabled until every field is decided. Accept some, edit one, reject one, and lock one, then finish.
- [ ] Replay the same sample again with one fact changed: it shows as a **Conflict**, with the old value kept until you choose. The locked field shows as **Locked**, and it's not written.
- [ ] Click the prospect: the brief lists open questions, unresolved objections, and follow-ups.
- [ ] Open `prospects/<slug>/revops_research.json` and `prospects/rev-ops-summary.json`. There are no phone numbers or emails, and the HubSpot record ID is there if the dialer was linked.

## E. Go / no-go

Go live with a real prospect only if:
- [ ] Most cards appeared in 3 seconds or less on the practice call.
- [ ] No card invented a price, term, guarantee, discount, or deadline.
- [ ] Both speakers were labeled correctly on Meet (and on your dialer, if you use one).
- [ ] You're comfortable saying the recording notice, and you know what to do if a prospect says no: end the recording, keep the call.

If latency is over target, try these in order: set `coach.thinking: between_tools`, lower `stt.endpointing_ms` to 200, and check your network.

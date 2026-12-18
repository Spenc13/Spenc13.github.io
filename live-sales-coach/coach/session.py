"""CallSession: one call, live or replayed, from consent to saved summary.

Pipeline (the same for live audio, WAV replay, and text replay):

  audio/replay -> STT events -> transcript + metrics -> local trigger check
               -> (debounced) coach request -> streamed coaching card
  end call     -> post-call summary -> calls/YYYY-MM-DD_HH-MM/
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from .config import Prompts, get, keys_status
from .engine import (LIVE_INSTRUCTION, CoachEngine, CoachRequest, CoachUnavailable, one_question,
                     parse_coach, said_it)
from .metrics import Metrics
from .callfilter import judge
from .notes import load_style, new_proposal
from .stage import KEEP_GOING, LABELS as STAGE_LABELS, STAGE_HINT, STALLED, StageState
from .turns import is_backchannel, is_checkin, is_complete
from .closing import CLOSE_HINT, WRAP_UP, CloseState
from .exit import ExitState
from .livenotes import EXTRACT_SCHEMA as NOTES_SCHEMA, LiveNotes, extraction_prompt as notes_prompt
from . import quickhelp
from .storage import CallStore
from .stt import make_stream
from .stt.base import SttEvent
from .transcript import LABELS, PROSPECT, REP, Transcript, Utterance, fmt_clock
from .triggers import BUYING, OBJECTION, Debouncer, detect

log = logging.getLogger(__name__)

Emit = Callable[[str, dict], None]

SUGGESTIONS = {
    "deeper": "Give Spencer one deeper discovery question for this exact moment.",
    "listen": "Spencer has been talking a lot. Give him one short question that hands the floor back to the prospect.",
    "pain": "Help Spencer restate the prospect's main problem in the prospect's own words and check for agreement.",
}


class CallSession:
    def __init__(self, cfg: dict, prompts: Prompts, emit: Emit, mode: str = "live",
                 replay_path: str | None = None, call_info: dict | None = None) -> None:
        self.call_info = call_info or {}
        self.consent_basis = "rep confirmed"   # or "dialer disclosure"
        self.joined_after = 0.0                # seconds of the call missed before coaching started
        # Detected calls this session covers ("dialer", "meet"). An on-the-fly move
        # from the phone to a Meet adds "meet"; the session ends when none remain.
        self.active_sources: set[str] = {self.call_info["source"]} if self.call_info.get("source") else set()
        self.cfg = cfg
        self.prompts = prompts
        self.emit = emit
        self.mode = mode                      # "live" | "replay_text" | "replay_wav"
        self.replay_path = Path(replay_path) if replay_path else None
        self.keys = keys_status()
        self.engine = CoachEngine(cfg, prompts, self.keys["anthropic"])
        self.transcript = Transcript()
        self.metrics = Metrics()
        self.debouncer = Debouncer(
            float(get(cfg, "triggers.min_gap_seconds", 8)),
            float(get(cfg, "triggers.same_kind_cooldown_seconds", 45)),
        )
        self.auto = bool(get(cfg, "triggers.auto", False))
        # Live coach: a fresh "say this next" after every prospect turn.
        self.live_mode = bool(get(cfg, "coach.live_mode", False))
        # Quiet on-call mode (default): no automatic coaching cards. The rep asks with the
        # Quick Help buttons; stage alerts (one card per stage change) only if turned on.
        self.quiet = bool(get(cfg, "coach.quiet_mode", True))
        self.stage_alerts = bool(get(cfg, "coach.stage_alerts", False))
        self.live_notes = LiveNotes()
        self.notes_every = float(get(cfg, "live_notes.every_seconds", 20))
        self.notes_model = get(cfg, "live_notes.model", None) or None
        self.notes_enabled = bool(get(cfg, "live_notes.enabled", True))
        self._notes_task: asyncio.Task | None = None
        self._notes_upto = 0                      # utterance id of the last line sent for notes
        self._last_notes_mono = 0.0
        self._side_ids: set[int] = set()
        self.qh_model = get(cfg, "quick_help.model", None) or None
        self.qh_window = float(get(cfg, "quick_help.window_seconds", 120))
        self._qh_task: asyncio.Task | None = None
        self._qh_log: list[dict] = []
        self.live_min_words = int(get(cfg, "live_coach.min_prospect_words", 3))
        self.live_min_gap = float(get(cfg, "live_coach.min_gap_seconds", 2))
        self.live_turn_wait = float(get(cfg, "live_coach.turn_end_wait_ms", 900)) / 1000
        self._turn_timer: asyncio.Task | None = None
        self._turn_det = None
        self._last_live_fire = -1e9
        self._last_say = ""
        # Speaker hygiene: echo filter, live levels, manual swap.
        self.echo_filter = bool(get(cfg, "audio.echo_filter", True))
        self.echo_hold = float(get(cfg, "audio.echo_hold_ms", 700)) / 1000
        self._rep_recent: deque = deque(maxlen=12)       # (monotonic, text) of Rep finals
        self._rep_active_mono = 0.0
        self._rep_last_end = 0.0                          # when Spencer's last finished line ended (monotonic)
        self.echo_dropped = 0
        self._swap = False
        self._levels = {REP: 0.0, PROSPECT: 0.0}
        self._peak = {REP: 0.0, PROSPECT: 0.0}   # loudest level seen this call
        self._silence_warned = False
        self._loopback_name = ""
        self._follower = None                    # CallAudioFollower when following all speakers
        # Landing the plane
        self.closing = CloseState()
        self.land_after = float(get(cfg, "landing.nudge_after_minutes", 10))
        self.land_renudge = float(get(cfg, "landing.renudge_minutes", 5))
        self.tracker_delay = float(get(cfg, "landing.tracker_delay_seconds", 4))
        # v2: call stage, typed ground truth, coach notes, glossary
        self.stage_state = StageState()
        self.check_every = float(get(cfg, "stage.check_every_seconds", 20))
        self.land_derail = float(get(cfg, "landing.derail_minutes", 3)) * 60
        self._land_suggested_for: float | None = None
        self.coaching_on = True
        self.land_open = False                     # Spencer opened the Land the plane panel
        self.typed_notes: list[dict] = []          # ground truth typed during the call
        self.coach_notes: list[dict] = []          # standing-rule notes typed during the call (saved after)
        self.glossary: dict = dict(self.call_info.get("glossary") or {})
        self._last_card_text = ""
        self._timeline: list[dict] = []           # cards shown, for the post-call breakdown
        self._last_timeline: dict | None = None
        self._turns: list[dict] = []
        self.prospect_brief = ""
        self.discovery_questions = list(get(cfg, "coach.discovery_questions", []) or []) or None
        wt = get(cfg, "metrics.wpm_target", None)
        if isinstance(wt, (list, tuple)) and len(wt) == 2:
            self.metrics.wpm_target = (int(wt[0]), int(wt[1]))
        self._last_land_nudge = -1e9            # call seconds
        self._last_wrap_guard = -1e9
        self.exit = ExitState()
        self.library = None                     # approved library units (loaded at start)
        self.vertical: str | None = None
        self._vertical_pinned = False
        self._tracker_task: asyncio.Task | None = None
        self._tracker_token = 0
        self._tracker_rerun = False
        self._last_tracker_mono = 0.0
        self.window_s = float(get(cfg, "coach.transcript_window_minutes", 4)) * 60
        self.summary_every = float(get(cfg, "coach.summary_refresh_seconds", 90))
        self.lookback = float(get(cfg, "hotkey.lookback_seconds", 20))

        self.store: CallStore | None = None
        self.started_at: datetime | None = None
        self.title = "Live call"
        self.running = False
        self.paused = False
        self._accum = 0.0
        self._resume_mono = 0.0
        self._tasks: list[asyncio.Task] = []
        self._coach_task: asyncio.Task | None = None
        self._summary_task: asyncio.Task | None = None
        self._streams = []
        self._captures = []
        self._replay = None
        self._open_turn: dict[str, Utterance | None] = {REP: None, PROSPECT: None}
        self._partial: dict[str, str] = {REP: "", PROSPECT: ""}
        self._running_summary = ""
        self._summarized_upto = 0.0
        self._last_summary_mono = 0.0
        self._coaching_count = 0
        self._coaching_log: list[dict] = []
        self._final_meta: dict | None = None
        self._final_snap: dict | None = None
        self.discarded_reason: str | None = None
        self._ended = asyncio.Event()
        self.health = {
            "stt": {"state": "idle", "message": ""},
            "coach": {"state": "ok" if self.keys["anthropic"] else "down",
                      "message": "" if self.keys["anthropic"] else "ANTHROPIC_API_KEY not set: transcript only"},
        }

    # ------------------------------------------------------------ clock
    def elapsed(self) -> float:
        if self.mode == "replay_text" and self._replay is not None:
            return self._replay._clock          # script time, so sped-up replays read true
        if not self.running or self.paused:
            return self._accum
        return self._accum + (time.monotonic() - self._resume_mono)

    # ------------------------------------------------------------ health
    def _set_health(self, part: str, state: str, message: str = "") -> None:
        self.health[part] = {"state": state, "message": message}
        self.emit("health", self.health)

    async def _stt_status(self, speaker: str, state: str, message: str) -> None:
        if state == "ok":
            others_down = any(getattr(s, "_last_state", "ok") == "down" for s in self._streams if s.speaker != speaker)
            for s in self._streams:
                if s.speaker == speaker:
                    s._last_state = "ok"
            if not others_down:
                self._set_health("stt", "ok", "")
        else:
            for s in self._streams:
                if s.speaker == speaker:
                    s._last_state = "down"
            who = LABELS.get(speaker, speaker)
            self._set_health("stt", "down", f"{who} audio: {message}")

    # ------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self.started_at = datetime.now()
        self.engine.style_notes = load_style(self.cfg)       # approved notes, loaded fresh each call
        self.proposed_notes: list[dict] = []
        self._load_library()
        self._load_brief()
        self.store = CallStore(get(self.cfg, "storage.calls_dir", "calls"), self.started_at)
        self.running = True
        self.paused = False
        self._resume_mono = time.monotonic()
        loop = asyncio.get_running_loop()

        if self.mode == "replay_text":
            from .replay import TextReplay

            self._replay = TextReplay(
                self.replay_path, self.on_stt,
                wpm=float(get(self.cfg, "replay.words_per_minute", 165)),
                speed=float(get(self.cfg, "replay.speed", 1.0)),
            )
            self.title = f"Replay: {self._replay.title}"
            self._set_health("stt", "ok", "Text replay (no speech-to-text needed)")
            self._tasks.append(asyncio.create_task(self._run_replay()))
        elif self.mode == "replay_wav":
            from .replay import WavReplay

            stt_cfg = dict(self.cfg.get("stt") or {})
            provider = stt_cfg.pop("provider", "deepgram")

            def mk(channels, rate, channel_speakers, diarize_map):
                s = make_stream(
                    provider,
                    speaker=REP, sample_rate=rate, channels=channels,
                    on_event=self.on_stt,
                    on_status=lambda st, m: self._stt_status(REP, st, m),
                    channel_speakers=channel_speakers, diarize_map=diarize_map,
                    **stt_cfg,
                )
                self._streams.append(s)
                return s

            self._replay = WavReplay(self.replay_path, mk, int(get(self.cfg, "audio.chunk_ms", 100)),
                                     float(get(self.cfg, "replay.speed", 1.0)))
            self.title = f"Replay: {self._replay.title}"
            self._set_health("stt", "connecting", "Connecting to Deepgram")
            self._tasks.append(asyncio.create_task(self._run_replay()))
        else:
            who = (self.call_info.get("contact") or (self.call_info.get("glossary") or {}).get("Prospect")
                   or self.call_info.get("phone"))
            if self.call_info.get("source") == "meet":
                self.title = f"Meet: {who or self.call_info.get('callId') or 'Google Meet'}"
            else:
                self.title = f"Call with {who}" if who else "Live call"
            await self._start_live(loop)

        self._tasks.append(asyncio.create_task(self._tick()))
        self.emit("call", {"state": "live", "title": self.title, "mode": self.mode})
        self.emit("health", self.health)

    async def _start_live(self, loop: asyncio.AbstractEventLoop) -> None:
        from .audio import CallAudioFollower, _backend, open_loopback, open_mic

        audio_cfg = self.cfg.get("audio") or {}
        stt_cfg = dict(self.cfg.get("stt") or {})
        provider = stt_cfg.pop("provider", "deepgram")
        extra_terms = [v for k, v in self.glossary.items() if v and k in ("Prospect", "Company")]
        if extra_terms:      # help speech-to-text spell the confirmed names
            stt_cfg["keyterms"] = list(stt_cfg.get("keyterms") or []) + extra_terms
        self._set_health("stt", "connecting", "Connecting to speech-to-text")

        follow = (_backend(audio_cfg.get("backend", "auto")) == "wasapi"
                  and bool(audio_cfg.get("follow_call_audio", True))
                  and not audio_cfg.get("loopback_device"))

        def open_call_audio(cfg_audio, cb):
            if follow:
                try:
                    f = CallAudioFollower(cb, int(cfg_audio.get("chunk_ms", 100)))
                    self._follower = f
                    return f
                except Exception as e:
                    log.warning("following all speakers unavailable (%s); using the default speaker", e)
            return open_loopback(cfg_audio, cb)

        for speaker, opener in ((REP, open_mic), (PROSPECT, open_call_audio)):
            holder: dict = {}

            def on_chunk(pcm: bytes, holder=holder, sp=speaker) -> None:   # audio thread
                try:
                    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
                    if a.size:
                        rms = float(np.sqrt(np.mean(a * a))) / 32768.0
                        self._levels[sp] = max(rms, self._levels[sp] * 0.7)
                        if sp == REP and self._follower is not None:
                            self._follower.note_mic(rms)
                except Exception:
                    pass
                s = holder.get("stream")
                if s is not None:
                    loop.call_soon_threadsafe(s.feed, pcm)

            t_open = time.monotonic()
            try:
                # Off the event loop: a slow audio driver can't hold up the rest of Start.
                cap = await asyncio.to_thread(opener, audio_cfg, on_chunk)
            except Exception as e:
                log.warning("%s audio open failed after %.1fs: %s", LABELS[speaker], time.monotonic() - t_open, e)
                self._set_health("stt", "down", f"{LABELS[speaker]} audio device: {e}")
                self.emit("toast", {"level": "error", "text": f"{LABELS[speaker]} audio: {e}"})
                continue
            stream = make_stream(
                provider, speaker=speaker, sample_rate=cap.rate, channels=1,
                on_event=self.on_stt,
                on_status=lambda st, m, sp=speaker: self._stt_status(sp, st, m),
                **stt_cfg,
            )
            holder["stream"] = stream
            self._streams.append(stream)
            self._tasks.append(asyncio.create_task(stream.run()))
            stream.set_paused(False)
            try:
                await asyncio.to_thread(cap.start)
            except Exception as e:
                log.warning("%s audio start failed: %s", LABELS[speaker], e)
                self._set_health("stt", "down", f"{LABELS[speaker]} audio device: {e}")
                continue
            log.info("%s audio ready in %.1fs (%s @ %s Hz)", LABELS[speaker], time.monotonic() - t_open,
                     cap.device_name, cap.rate)
            self._captures.append(cap)
            if speaker == PROSPECT:
                self._loopback_name = cap.device_name
            self.emit("toast", {"level": "info", "text": f"{LABELS[speaker]}: {cap.device_name} @ {cap.rate} Hz"})
        if not self.keys["deepgram"]:
            self._set_health("stt", "down", "DEEPGRAM_API_KEY not set: no live transcript")
        if self._captures:
            self._tasks.append(asyncio.create_task(self._level_loop()))

    async def _run_replay(self) -> None:
        try:
            await self._replay.run()
        except Exception as e:
            self._set_health("stt", "down", f"Replay error: {e}")
            self.emit("toast", {"level": "error", "text": f"Replay stopped: {e}"})
            return
        if self.running:
            await asyncio.sleep(1.5)
            await self.end()

    # ------------------------------------------------------------ landing the plane
    def _appointment_set(self) -> bool:
        """A demo date/time was agreed, or they went on-the-fly (presented right then)."""
        c = self.closing
        path = c.active_path()
        return (path == "set_demo" and c.done("demo_time")) or (path == "otf" and c.done("otf"))
    def _meeting_set(self) -> bool:
        c = self.closing
        return self._appointment_set() or self.stage_state.meeting_agreed or \
            (c.active_path() == "later" and c.done("followup"))

    def _summary_note(self) -> str:
        parts = [self.partial_note()]
        c = self.closing
        out = f"Call outcome (landing the plane): {c.outcome_label()}."
        missing = c.missing() if c.active_path() != "none" else []
        if missing:
            out += " Not done before the call ended: " + "; ".join(missing) + "."
        if self.exit.level() >= 1:
            parts.append(out + " The prospect asked to get off the phone or said they weren't interested; "
                         "ending the call politely at that point was correct. Don't count steps after that point "
                         "as missed opportunities, and don't suggest Spencer should have kept them on the line.")
        else:
            parts.append(out + " Treat a missing outcome or missing steps as a key missed opportunity, and "
                         "make the first next step about closing that loop.")
        return "\n".join(p for p in parts if p)

    def _closing_changed(self, before_label: str, before_complete: bool) -> None:
        c = self.closing
        self.metrics.close_score = c.score()
        self.metrics.outcome = c.to_dict()
        recs = []
        if c.active_path() != "none" and not c.complete():
            recs = [f"Before you hang up: {m}." for m in c.missing()[:2]]
        self.metrics.close_recs = recs
        self.emit("closing", c.to_dict())
        self.emit("metrics", self.metrics.snapshot())
        if c.complete() and not before_complete:
            self.emit("toast", {"level": "info", "text": f"\u2713 Plane landed: {c.outcome_label()}"})

    def mark_close(self, key: str, value) -> None:
        before = (self.closing.outcome_label(), self.closing.complete())
        self.closing.mark(key, None if value is None else bool(value))
        self._closing_changed(*before)

    def _schedule_tracker(self, delay: float | None = None) -> None:
        """Re-check the outcome a few seconds after closing talk (debounced)."""
        if self.engine.client is None or not self.running:
            return
        if self._tracker_task and not self._tracker_task.done():
            self._tracker_rerun = True
            return
        self._tracker_token += 1
        token = self._tracker_token
        delay = self.tracker_delay if delay is None else delay

        async def go():
            if delay:
                await asyncio.sleep(delay)
            if token != self._tracker_token or not self.running:
                return
            await self._run_tracker()
            if self._tracker_rerun and self.running:
                self._tracker_rerun = False
                await asyncio.sleep(max(0.2, self.tracker_delay * 1.5))
                await self._run_tracker()
        self._tracker_task = asyncio.create_task(go())

    async def _run_tracker(self) -> None:
        self._last_tracker_mono = time.monotonic()
        try:
            res = await self.engine.track_close(self._running_summary, self._recent_transcript())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("landing tracker skipped: %s", type(e).__name__)
            return
        if not res:
            return
        before = (self.closing.outcome_label(), self.closing.complete())
        self.closing.apply_tracker(res)
        self.exit.apply_tracker(res)
        self._closing_changed(*before)
        old, new = self.stage_state.apply(res, self.elapsed())
        self._emit_stage()
        self._stage_changed(old, new)

    async def land_now(self, auto: bool = False) -> None:
        """Ask the coach for the line that lands the plane from here."""
        c = self.closing
        path = c.active_path()
        if path == "none":
            ask = ("Time to land the plane. Give Spencer the exact line to transition to setting the demo "
                   "(date and time by phone or Google Meet), or to going on-the-fly now with a Google Meet link "
                   "if they seem to have time. Unless Spencer already recapped for this ask, open with a one-sentence "
                   "recap of their pain in their own words from this call, then ask for the time.")
        else:
            missing = c.missing(path)
            ask = ("Help Spencer land the plane. Still needed: " + "; ".join(missing) + ". Give him the exact "
                   "line for the most important one.") if missing else \
                  "The outcome is complete. Give Spencer a short, warm line to wrap up the call."
        self.debouncer.note_manual(self.elapsed())
        await self.request_coach(CoachRequest(
            reason="land", question="Land the plane" + (" (time check)" if auto else ""), prompt=ask, fast=True))

    async def _wrap_up_guard(self) -> None:
        """Spencer is saying goodbye: if the outcome isn't nailed down, say what's missing first."""
        el = self.elapsed()
        c = self.closing
        if c.complete() or self._last_wrap_guard > 0 or el < 30 or self.exit.level() >= 1:
            return                                   # once per call; never when they want to go
        if self.stage() != "confirming" and not self.land_open:
            return                                   # scheduling prompts only while confirming
        self._last_wrap_guard = el
        missing = c.missing()
        await self.request_coach(CoachRequest(
            reason="wrap_guard", question="Before you hang up",
            prompt=("Spencer is starting to wrap up the call, but the outcome isn't nailed down. Missing: "
                    + "; ".join(missing) + ". Give him the exact line to close that loop before he hangs up."),
            fast=True))

    def mark_joined_mid_call(self, seconds_missed: float) -> None:
        """Coaching started partway through the call: tell the coach, summary, and scores."""
        self.joined_after = max(0.0, float(seconds_missed))
        self.metrics.partial_after = self.joined_after

    def partial_note(self) -> str:
        if not self.joined_after:
            return ""
        return (f"Note: coaching started about {fmt_clock(self.joined_after)} into the call, so the beginning "
                "(intro, rapport, and any early discovery) was not transcribed. Don't treat anything missing "
                "from that part as a mistake, and don't assume it didn't happen.")

    # ------------------------------------------------------------ v2 controls
    def stage(self) -> str:
        return self.stage_state.effective_for(self.elapsed())

    def _emit_stage(self) -> None:
        st = self.stage()
        self.emit("stage", {"stage": st, "label": STAGE_LABELS[st], "pinned": self.stage_state.pinned,
                            "auto": self.stage_state.auto, "mode": self.stage_state.mode})

    def set_stage(self, stage: str | None) -> None:
        """Header override: pin a stage, or None for automatic."""
        before = self.stage()
        self.stage_state.pin(stage)
        self._emit_stage()
        self._stage_changed(before, self.stage())

    def _stage_changed(self, old: str, new: str) -> None:
        if old == new:
            return
        if self.stage_alerts and self.running and new != "side":
            # At most one card per stage change.
            try:
                asyncio.get_running_loop().create_task(self.quick_help("tip", stage_alert=STAGE_LABELS.get(new, new)))
            except RuntimeError:
                pass
        if new == "side":
            self.emit("coach", {"state": "paused", "reason": "Side conversation: coaching paused"})
            if self._turn_timer and not self._turn_timer.done():
                self._turn_timer.cancel()
        elif old == "side":
            self.emit("coach", {"state": "resumed"})

    def set_coaching(self, on: bool) -> None:
        self.coaching_on = bool(on)
        self.emit("coach", {"state": "resumed"} if on else {"state": "paused", "reason": "Coaching off"})

    def set_land_open(self, on: bool) -> None:
        self.land_open = bool(on)

    def set_glossary(self, g: dict) -> None:
        self.glossary.update({k: v for k, v in (g or {}).items() if v})
        self.emit("glossary", self.glossary)

    async def add_typed(self, text: str) -> None:
        """Spencer typed something during the call: ground truth. Logged to the
        transcript with its own label and used by the coach immediately."""
        text = text.strip()
        if not text:
            return
        t = self.elapsed()
        u = Utterance(REP, text, t, 0.0, True, time.monotonic(), typed=True)
        self.transcript.add(u)
        self.typed_notes.append({"t": fmt_clock(t), "text": text})
        if self.store:
            try:
                self.store.log_typed({"timestamp": datetime.now().isoformat(timespec="seconds"),
                                      "call_time": fmt_clock(t), "stage": self.stage(), "text": text})
            except OSError as e:
                log.warning("couldn't log typed note: %s", type(e).__name__)
        self._emit_line(u)
        self.debouncer.note_manual(t)
        self._schedule_tracker(delay=0)
        if self.quiet:
            return                    # ground truth only; Ask Coach is the way to ask
        await self.request_coach(CoachRequest(
            reason="ask", question=text if len(text) <= 70 else text[:68] + "\u2026",
            prompt=(f'Spencer typed this (ground truth; it overrides the transcript): "{text}"\n'
                    "If it's a question, answer it. If it's what he or the prospect said, a fact, or something the "
                    "transcript missed, use it now and give him the best next line.")))

    def add_coach_note(self, text: str) -> None:
        """A standing-rule note ("I never give pricing before budget"). Not saved during
        the call; it's proposed for approval after the call."""
        text = text.strip()
        if text:
            self.coach_notes.append({"t": fmt_clock(self.elapsed()), "text": text})
            self.emit("coach_notes", {"pending": self.coach_notes})

    # ------------------------------------------------------------ library (RAG)
    def _load_library(self) -> None:
        self.library = None
        self.vertical = get(self.cfg, "retrieval.vertical", "auto")
        self.vertical = None if self.vertical in (None, "", "auto") else str(self.vertical).lower()
        self._vertical_pinned = self.vertical is not None
        if not get(self.cfg, "retrieval.enabled", True):
            return
        try:
            from .library import Library, build_index, index_is_stale, lib_dir
            if lib_dir(self.cfg).exists() and index_is_stale(self.cfg):
                build_index(self.cfg)                 # a unit changed since the last build
            self.library = Library(self.cfg)
        except Exception as e:
            log.warning("library unavailable: %s", e)
            self.library = None
        has = bool(self.library and len(self.library))
        self.engine.library_only = has and bool(get(self.cfg, "retrieval.facts_only_from_library", True))
        self.emit("library", {"units": len(self.library) if self.library else 0,
                              "built_at": getattr(self.library, "built_at", "")})

    def _load_brief(self) -> None:
        """Follow-up call to a known prospect: load the pre-call brief into the coach's context."""
        self.prospect_brief = ""
        try:
            from .prospects import brief, brief_text, find_for_call
            s = find_for_call(self.cfg, {**self.call_info, "glossary": self.glossary})
            if s:
                b = brief(self.cfg, s)
                self.prospect_brief = brief_text(b)
                self.emit("brief", b)
                if b.get("vertical") and not self._vertical_pinned:
                    v = str(b["vertical"]).lower()
                    self.vertical = v if v in ("roofing", "remodeling", "pool") else self.vertical
        except Exception as e:
            log.info("no pre-call brief: %s", type(e).__name__)

    def _update_vertical(self) -> None:
        if self._vertical_pinned:
            return
        from .library import detect_vertical
        text = " ".join(u.text for u in self.transcript.finals) + " " + \
            " ".join(str(v) for v in self.glossary.values() if v)
        v = detect_vertical(text)
        if v and v != self.vertical:
            self.vertical = v
            self.emit("vertical", {"vertical": v})

    def set_vertical(self, v: str | None) -> None:
        self.vertical = (v or None)
        self._vertical_pinned = bool(v)
        self.emit("vertical", {"vertical": self.vertical, "pinned": self._vertical_pinned})

    def _retrieve(self, req: CoachRequest) -> tuple[list, bool]:
        """Query = the last finished prospect turn + the two rep turns before it (+ typed text)."""
        if not self.library or not len(self.library):
            return [], False
        finals = [u for u in self.transcript.finals if not u.typed]
        last_p = next((i for i in range(len(finals) - 1, -1, -1) if finals[i].speaker == PROSPECT), None)
        parts = []
        if last_p is not None:
            reps = [u.text for u in finals[:last_p] if u.speaker == REP][-2:]
            parts = reps + [finals[last_p].text]
        if req.reason in ("ask", "hotkey", "suggestion", "land"):
            parts.append(req.question)
        query = " ".join(parts)
        det = req.detection or {}
        last_text = finals[last_p].text if last_p is not None else ""
        needs_fact = (det.get("kind") in (OBJECTION, BUYING) or "?" in last_text
                      or req.reason in ("ask", "hotkey"))
        try:
            hits = self.library.search(query, self.stage(), self.vertical)
        except Exception as e:
            log.info("retrieval failed: %s", type(e).__name__)
            hits = []
        return hits, needs_fact

    def _context_block(self, reason: str) -> str:
        """Stage focus, confirmed names, typed ground truth, what's covered, last card."""
        el = self.elapsed()
        st = self.stage()
        parts = [self.stage_state.guidance(el, self.metrics.checkins, 25, self.discovery_questions,
                                           script=bool(getattr(self.prompts, "discovery", "").strip()))]
        hint = self.exit.guidance(self._meeting_set()) if st != "side" else ""
        if hint:
            # Reading the room beats "keep the conversation going".
            parts[0] = parts[0].replace("\n" + KEEP_GOING, "").replace("\n" + STALLED, "")
            parts.append(hint)
        if st == "confirming" or self.land_open or reason in ("land", "wrap_guard"):
            parts.append(self.closing.status_text(el / 60, 1e9))
        names = {k: v for k, v in self.glossary.items() if v}
        if names:
            parts.append("Confirmed names and terms (from HubSpot or typed by Spencer): " +
                         "; ".join(f"{k}: {v}" for k, v in names.items()) +
                         ". Use ONLY these names. Names heard in the transcript may be misheard; don't use a name "
                         "that isn't confirmed here.")
        else:
            parts.append("No confirmed prospect name yet: don't address the prospect by a name heard in the "
                         "transcript (it may be misheard).")
        if self.prospect_brief and st != "side":
            parts.append(self.prospect_brief)
        if self.typed_notes:
            parts.append("Spencer typed during the call (ground truth, overrides the transcript):\n" +
                         "\n".join(f"[{n['t']}] {n['text']}" for n in self.typed_notes[-8:]))
        rep_turns = [u for u in self.transcript.finals if u.speaker == REP and not u.typed][-5:]
        if rep_turns:
            parts.append("Already covered by Spencer (his last turns). Don't repeat these points or ask for "
                         "something he already asked or did:\n" + "\n".join(u.line() for u in rep_turns))
        if self._last_card_text:
            parts.append(f'Your last card to Spencer was: "{self._last_card_text}". Don\'t repeat it; build on it.')
        return "\n\n".join(parts)

    def set_echo_filter(self, on: bool) -> None:
        self.echo_filter = bool(on)

    def set_live_mode(self, on: bool) -> None:
        self.live_mode = bool(on)
        if not on and self._turn_timer and not self._turn_timer.done():
            self._turn_timer.cancel()

    def pause(self) -> None:
        if not self.running or self.paused:
            return
        self._accum = self.elapsed()
        self.paused = True
        for s in self._streams:
            s.set_paused(True)
        if self._replay is not None:
            self._replay.paused.clear()
        self.emit("call", {"state": "paused", "title": self.title, "mode": self.mode})

    def resume(self) -> None:
        if not self.running or not self.paused:
            return
        self.paused = False
        self._resume_mono = time.monotonic()
        for s in self._streams:
            s.set_paused(False)
        if self._replay is not None:
            self._replay.paused.set()
        self.emit("call", {"state": "live", "title": self.title, "mode": self.mode})

    async def end(self) -> None:
        if not self.running:
            return
        self._accum = self.elapsed()
        self.running = False
        self.paused = False
        self.emit("call", {"state": "ending", "title": self.title, "mode": self.mode})
        for cap in self._captures:
            try:
                cap.stop()
            except Exception:
                pass
        for s in self._streams:
            try:
                await asyncio.wait_for(s.close(), timeout=2)
            except Exception:
                pass
        await asyncio.sleep(0.8 if self._streams else 0)   # last finals
        current = asyncio.current_task()
        for t in self._tasks:
            if t is not current:
                t.cancel()
        if self._coach_task and not self._coach_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._coach_task), timeout=8)
            except Exception:
                pass
        for sp in (REP, PROSPECT):
            self._close_turn(sp)
        # Last live-notes pass over lines not noted yet (and question counts for every line).
        for u in self.transcript.finals:
            self.live_notes.count_rep_line(u)
        rest = [u for u in self.transcript.finals if u.id > self._notes_upto]
        if self.notes_enabled and rest and self.engine.client is not None:
            if self._notes_task and not self._notes_task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(self._notes_task), timeout=8)
                except Exception:
                    pass
            rest = [u for u in self.transcript.finals if u.id > self._notes_upto]
            if rest:
                try:
                    await asyncio.wait_for(self._refresh_notes(rest[-40:]), timeout=15)
                except Exception:
                    pass
        self.emit("live_notes", self.live_notes.snapshot())
        self.metrics.tick(self._accum)
        self.metrics.finalize()
        snap = self.metrics.snapshot()
        self.emit("metrics", snap)

        meta = {
            "title": self.title,
            "mode": self.mode,
            "started": self.started_at.isoformat(timespec="seconds") if self.started_at else "",
            "length": fmt_clock(self._accum),
            "rep": get(self.cfg, "rep_name", ""),
            "replay_file": str(self.replay_path) if self.replay_path else None,
            "coach_model": self.engine.model,
            "coaching_cards": self._coaching_count,
            "consent_confirmed": True,
            "consent_basis": self.consent_basis,
            "joined_mid_call_after": fmt_clock(self.joined_after) if self.joined_after else None,
            "echo_lines_dropped": self.echo_dropped,
            "speakers_swapped": self._swap,
            "outcome": self.closing.to_dict(),
            "prospect_wanted_out": self.exit.to_dict(),
            "phone": self.call_info.get("phone"),
            "direction": self.call_info.get("direction"),
            "source": self.call_info.get("source"),
        }
        self._final_meta, self._final_snap = meta, snap
        filt = self.cfg.get("call_filter") or {}
        short = self._accum < max(float(filt.get("min_minutes", 2)), float(filt.get("auto_save_minutes", 3))) * 60
        if short and not self._appointment_set() and self.engine.client is not None and self.transcript.finals:
            # One last check so a set made in the final seconds still counts.
            try:
                await asyncio.wait_for(self._run_tracker(), timeout=10)
            except Exception:
                pass
            meta["outcome"] = self.closing.to_dict()
        verdict = judge(self.transcript, self._accum, filt, is_set=self._appointment_set())
        meta["prospect_words"] = verdict.prospect_words
        if not verdict.keep:
            # A call that went nowhere: no files, no summary request. Kept in memory
            # until the next call so "Save anyway" still works.
            self.store.finalize(keep=False)
            self.discarded_reason = verdict.reason
            self.emit("summary", {"state": "ask" if verdict.ask else "discarded", "reason": verdict.reason, "meta": meta})
            self.emit("call", {"state": "ended", "title": self.title, "mode": self.mode})
            if self.coach_notes:
                await self._propose_notes(None)
            self._ended.set()
            return
        await self._save()
        self.emit("call", {"state": "ended", "title": self.title, "mode": self.mode})
        self._ended.set()

    async def save_anyway(self) -> None:
        """Keep a call the filter discarded."""
        if self.running or self.discarded_reason is None or self._final_meta is None:
            return
        self.discarded_reason = None
        self.store = CallStore(get(self.cfg, "storage.calls_dir", "calls"), self.started_at)
        for rec in self._coaching_log:
            self.store.log_coaching(rec, stamp=False)
        for n in self.typed_notes:
            self.store.log_typed({"call_time": n["t"], "text": n["text"]})
        for rec in self._qh_log:
            self.store.log_coach(rec)
        await self._save()

    async def _save(self) -> None:
        meta, snap = self._final_meta, self._final_snap
        full = self.transcript.text()
        self.store.write_transcript(full)
        from .prospects import turns_from
        self._turns = turns_from(self.transcript)
        self.store.write_turns(self._turns)
        self.store.write_metrics({"meta": meta, **snap})
        self.store.write_json("live_notes.json", self.live_notes.to_record())
        final_dir = self.store.finalize(keep=True)
        self.emit("summary", {"state": "saved", "meta": meta, "dir": str(final_dir), "name": final_dir.name})
        await self._run_breakdown(final_dir)
        await self._run_notetaker(final_dir)
        await self._propose_notes(final_dir)

    async def _run_breakdown(self, call_dir) -> None:
        """The after-call breakdown runs automatically; the rep reviews it before it's saved or shared."""
        if not get(self.cfg, "aftercall.auto", True) or not self._turns:
            return
        if self.engine.client is None:
            self.emit("aftercall", {"state": "error", "call": call_dir.name,
                                    "error": "ANTHROPIC_API_KEY not set: no breakdown"})
            return
        from .aftercall_ui import generate_for
        self.emit("aftercall", {"state": "pending", "call": call_dir.name})
        try:
            vid = await generate_for(self.engine, call_dir, get(self.cfg, "rep_name", "Rep"), self._summary_note())
            self.emit("aftercall", {"state": "ready", "call": call_dir.name, "version": vid})
        except Exception as e:
            log.warning("breakdown failed: %s", type(e).__name__)
            self.emit("aftercall", {"state": "error", "call": call_dir.name,
                                    "error": f"Breakdown failed ({type(e).__name__}). Try Regenerate."})

    async def _run_notetaker(self, call_dir) -> None:
        """Once, after the call is saved (never during it): extract fields with evidence, match the
        prospect, and queue the changes for Spencer's review. Nothing is written to a prospect yet."""
        if not get(self.cfg, "prospects.notetaker", True) or self.engine.client is None or not self._turns:
            return
        from . import prospects as pr
        self.emit("prospect_review", {"state": "pending"})
        try:
            fields = pr.load_fields(self.cfg)
            raw = await self.engine.extract_fields(pr.extraction_prompt(fields, self._turns),
                                                   pr.extraction_schema(fields))
            extraction = pr.validate_extraction(raw, self._turns, fields)
            info = {**self.call_info, "glossary": self.glossary}
            rec = pr.build_pending(self.cfg, call_dir.name, str(call_dir), self._turns, extraction, info)
            pr.save_pending(self.cfg, rec)
            (call_dir / "extraction.json").write_text(
                json.dumps({"call": call_dir.name, "fields": extraction, "match": rec["match"]}, indent=2,
                           ensure_ascii=False), encoding="utf-8")
            self.emit("prospect_review", {"state": "ready", "call": call_dir.name, "match": rec["match"],
                                          "changes": sum(1 for c in rec["changes"] if c["kind"] != "same")})
        except Exception as e:
            log.warning("notetaker failed: %s", type(e).__name__)
            self.emit("prospect_review", {"state": "error", "error": f"Notetaker: {type(e).__name__}"})

    async def _propose_notes(self, call_dir) -> None:
        """After the call only: propose selling-note updates for Spencer to approve."""
        name = call_dir.name if call_dir else None
        notes: list[dict] = []
        if call_dir is not None and self.engine.client is not None and self.transcript.finals:
            self.emit("notes_proposed", {"state": "pending"})
            try:
                raw = await self.engine.propose_notes(self.transcript.text(), self.coach_notes,
                                                      self.engine.style_notes)
                notes = [new_proposal(n, name) for n in raw if str(n.get("text", "")).strip()]
            except Exception as e:
                log.info("note proposals skipped: %s", type(e).__name__)
        if not notes and self.coach_notes:
            # No transcript check possible: offer Spencer's typed rules as they are.
            notes = [new_proposal({"text": n["text"], "source": "typed", "timestamp": n["t"]}, name)
                     for n in self.coach_notes]
        if call_dir is not None and notes:
            try:
                (call_dir / "notes-proposed.json").write_text(json.dumps(notes, indent=2), encoding="utf-8")
            except OSError:
                pass
        self.proposed_notes = notes
        self.emit("notes_proposed", {"state": "done", "notes": notes, "call": name})

    async def wait_ended(self) -> None:
        await self._ended.wait()

    # ------------------------------------------------------------ transcript
    def _emit_line(self, u: Utterance, replaces: str | None = None, final: bool = True) -> None:
        d = {"id": u.id, "speaker": u.speaker, "text": u.text, "t": fmt_clock(u.t), "ts": u.t,
             "final": final, "asides": [{"speaker": s, "text": t} for s, t in u.asides], "typed": u.typed}
        if replaces:
            d["replaces"] = replaces
        self.emit("line", d)

    def _close_turn(self, speaker: str) -> None:
        turn = self._open_turn.get(speaker)
        if turn is not None:
            self._emit_line(turn)
        self._open_turn[speaker] = None
        self._partial[speaker] = ""

    _ECHO_WORD = re.compile(r"[a-z0-9']+")

    def _is_echo(self, text: str, p_start: float | None = None) -> bool:
        """Does this "Prospect" text repeat what Spencer just said? (sidetone or line echo)

        An echo overlaps Spencer's own speech (or trails it by a fraction of a second).
        A real reply starts after he finishes, so a prospect who mirrors his words is kept."""
        now = time.monotonic()
        if p_start is not None:
            rep_end = now if self._partial.get(REP) else self._rep_last_end
            if p_start > rep_end + 0.3:
                return False
        recent = " ".join(t for (m, t) in self._rep_recent if now - m <= 6) + " " + self._partial.get(REP, "")
        rep_words = set(self._ECHO_WORD.findall(recent.lower()))
        words = [w for w in self._ECHO_WORD.findall(text.lower()) if len(w) > 2]
        # Short replies ("yeah, that works", "I can hear you") often reuse the rep's
        # words, so they're never treated as echo.
        if len(words) < 4 or not rep_words:
            return False
        hits = sum(1 for w in words if w in rep_words)
        return hits >= 3 and hits / len(words) >= 0.7

    def swap_speakers(self) -> None:
        """Flip Rep/Prospect for this call: past lines, scores, and everything after."""
        if not self.running:
            return
        for sp in (REP, PROSPECT):
            self._close_turn(sp)
        self._swap = not self._swap
        flip = {REP: PROSPECT, PROSPECT: REP}
        for u in self.transcript.finals:
            u.speaker = flip[u.speaker]
        m = Metrics(partial_after=self.metrics.partial_after, wpm_target=self.metrics.wpm_target,
                    close_score=self.metrics.close_score,
                    close_recs=list(self.metrics.close_recs), outcome=self.metrics.outcome)
        for u in self.transcript.finals:
            m.add_utterance(u)
            if u.speaker == PROSPECT:
                det = detect(u.text)
                if det and det.kind == OBJECTION:
                    m.add_objection(det.key, det.label, u.t)
        m.tick(self.elapsed())
        self.metrics = m
        self._rep_recent.clear()
        self.emit("transcript_reset", {"lines": [
            {"id": u.id, "speaker": u.speaker, "text": u.text, "t": fmt_clock(u.t), "final": True}
            for u in self.transcript.finals]})
        self.emit("metrics", self.metrics.snapshot())
        self.emit("toast", {"level": "info", "text": "Speakers swapped for this call. If it happens every call, "
                            "check the audio devices in config.yaml (README, Troubleshooting)."})

    async def on_stt(self, ev: SttEvent) -> None:
        if not self.running:
            return
        if self._swap:
            ev.speaker = PROSPECT if ev.speaker == REP else REP
        if ev.speaker == REP:
            self._rep_active_mono = time.monotonic()
            if ev.final:
                self._rep_recent.append((time.monotonic(), ev.text))
                self._rep_last_end = max(self._rep_last_end, ev.spoke_end_mono)
        elif (self.echo_filter and self.mode != "replay_text"
              and time.monotonic() - self._rep_active_mono < 2.0):
            # Spencer spoke just now: this "prospect" audio may be his own voice coming
            # back (headset sidetone, Windows "Listen to this device", or line echo).
            p_start = (ev.spoke_end_mono - ev.duration) if ev.final else None
            echo = self._is_echo(ev.text, p_start)
            if ev.final and not echo and self._partial.get(REP):
                # He's mid-sentence, so his own words aren't final yet. Wait briefly
                # for them (only happens while both sides talk at once).
                await asyncio.sleep(self.echo_hold)
                echo = self._is_echo(ev.text, p_start)
            if echo:
                if ev.final:
                    self.echo_dropped += 1
                    self.emit("echo", {"hidden": self.echo_dropped})
                    if self.echo_dropped == 3:
                        self.emit("toast", {"level": "error", "text": (
                            "Hiding lines heard in both your mic and the call audio. If the other person is in "
                            "the same room as you, your mic hears them too: use separate rooms, or click "
                            "\u201cShow all\u201d in the transcript header to turn the echo filter off.")})
                    if self._open_turn.get(PROSPECT) is None:
                        self.emit("line_remove", {"id": f"p-{PROSPECT}"})
                    self._partial[PROSPECT] = ""
                return
        sp = ev.speaker
        other = PROSPECT if sp == REP else REP
        bc = is_backchannel(ev.text)
        if (ev.final or ev.text) and not bc:
            # The other speaker started talking: their open turn is done.
            # ("mhmm" / "yeah" doesn't end anyone's turn.)
            if self._open_turn.get(other) is not None and not self._partial.get(other):
                self._close_turn(other)

        turn = self._open_turn.get(sp)
        if not ev.final:
            if bc and turn is None:
                return                             # don't flash a line for "mhmm"
            if sp == PROSPECT and self._turn_timer and not self._turn_timer.done():
                self._turn_timer.cancel()          # still talking: wait for the end of the turn
            if sp == PROSPECT and not bc:
                self.emit("coach", {"state": "listening"})
            self._partial[sp] = ev.text
            base = turn.text + " " if turn else ""
            line_id = turn.id if turn else f"p-{sp}"
            ts = turn.t if turn else ev.start
            self.emit("line", {"id": line_id, "speaker": sp, "text": base + ev.text,
                               "t": fmt_clock(ts), "ts": ts, "final": False})
            return

        received = time.monotonic()
        self._partial[sp] = ""
        if bc:
            # Backchannel: not a turn. Keep it as a small aside on the other speaker's line,
            # so a "Yes." to a direct question isn't lost.
            host = self._open_turn.get(other) or self.transcript.merge_target(other, ev.start + ev.duration, 30)
            if turn is None:
                self.emit("line_remove", {"id": f"p-{sp}"})
            if host is not None:
                host.asides.append((sp, ev.text.strip()))
                self._emit_line(host)
            self.metrics.backchannels += 1
            return

        seg = Utterance(sp, ev.text, ev.start, ev.duration, True, ev.spoke_end_mono)
        self.metrics.add_utterance(seg, stage=self.stage())
        if turn is None:
            turn = self.transcript.merge_target(sp, ev.start)   # continue the same speaker's turn
            if turn is not None:
                self._open_turn[sp] = turn
                self.emit("line_remove", {"id": f"p-{sp}"})
        if turn is None:
            turn = Utterance(sp, ev.text, ev.start, ev.duration, True, ev.spoke_end_mono)
            self.transcript.add(turn)
            self._open_turn[sp] = turn
            self._emit_line(turn, replaces=f"p-{sp}")
        else:
            turn.text = f"{turn.text} {ev.text}".strip()
            turn.duration = max(turn.duration, ev.start + ev.duration - turn.t)
            turn.spoke_end_mono = ev.spoke_end_mono
            self._emit_line(turn)
        live_turn = turn
        if ev.speech_final:
            self._close_turn(sp)

        if CLOSE_HINT.search(ev.text) or STAGE_HINT.search(ev.text):
            self._schedule_tracker(delay=min(self.tracker_delay, 2.0))
        if sp == REP and WRAP_UP.search(ev.text):
            if self._meeting_set() or self.exit.level() >= 1 or self.closing.done("not_interested"):
                self.exit.wrapping = True                # done: no more questions
                if self._turn_timer and not self._turn_timer.done():
                    self._turn_timer.cancel()
            else:
                await self._wrap_up_guard()

        if sp == REP:
            if self._last_say and said_it(self._last_say, live_turn.text):
                self._last_say = ""
                if self._last_timeline is not None:
                    self._last_timeline["used"] = True       # the review won't count it against him
                self.emit("coach", {"state": "used"})
            if len(ev.text.split()) >= 3 and self._turn_timer and not self._turn_timer.done():
                self._turn_timer.cancel()          # Spencer already answered that turn

        if sp == PROSPECT:
            self._update_vertical()
            lvl = self.exit.hear_prospect(ev.text, ev.start)
            if lvl and self.coaching_on:
                await self._exit_card(lvl, ev.text, ev.spoke_end_mono)
                self.emit("metrics", self.metrics.snapshot())
                return
            if self.exit.quiet():
                self.emit("metrics", self.metrics.snapshot())
                return
            det = detect(ev.text)
            if det:
                if det.kind == OBJECTION:
                    self.metrics.add_objection(det.key, det.label, ev.start)
                self.emit("signal", {"kind": det.kind, "label": det.label, "quote": ev.text})
            if self.live_mode:
                if det and (self._turn_det is None or det.kind == OBJECTION):
                    self._turn_det = det
                # Only on a finished prospect turn: a complete sentence at a pause, or
                # ~1.5 s of silence. Never on fragments.
                done_now = ev.speech_final and is_complete(live_turn.text)
                self._schedule_live(live_turn, 0 if done_now else self.live_turn_wait, received)
                if not done_now:
                    self.emit("coach", {"state": "listening"})
            elif det:
                if self.auto and self.debouncer.should_fire(det, ev.start + ev.duration):
                    kind_word = "buying signal" if det.kind == BUYING else det.kind.replace("_", " ")
                    await self.request_coach(CoachRequest(
                        reason="auto",
                        question=f"{det.label} ({kind_word})",
                        prompt=(f'The prospect just said: "{ev.text}"\n'
                                f"A local keyword check flagged this as a {kind_word}: {det.label}. "
                                "Coach Spencer on what to say next."),
                        spoke_end_mono=ev.spoke_end_mono,
                        detection={"key": det.key, "kind": det.kind, "label": det.label,
                                   "stt_latency_s": round(received - ev.spoke_end_mono, 2)},
                    ))
        self.emit("metrics", self.metrics.snapshot())

    # ------------------------------------------------------------ reading the room
    async def _exit_card(self, level: int, text: str, spoke_end_mono: float) -> None:
        """The prospect wants off the phone: say how to end it, right away."""
        if self._turn_timer and not self._turn_timer.done():
            self._turn_timer.cancel()
        self._turn_det = None
        if level >= 2:
            self.exit.firm_sent = True
        self._last_live_fire = self.elapsed()
        self.debouncer.note_manual(self.elapsed())
        short = text if len(text) <= 70 else "\u2026" + text[-68:]
        await self.request_coach(CoachRequest(
            reason="exit",
            question=("Time to end the call" if level >= 2 else "They need to go") + f": \u201c{short}\u201d",
            prompt=f'The prospect just said: "{text}"\n\n{LIVE_INSTRUCTION}',
            spoke_end_mono=spoke_end_mono, fast=True))

    # ------------------------------------------------------------ live coach
    def _schedule_live(self, turn: Utterance, wait: float, received: float) -> None:
        if self._turn_timer and not self._turn_timer.done():
            self._turn_timer.cancel()
        self._turn_timer = asyncio.create_task(self._live_after(turn, wait, received))

    async def _live_after(self, turn: Utterance, wait: float, received: float) -> None:
        if wait > 0:
            await asyncio.sleep(wait)
        if not self.running or not self.live_mode or not self.coaching_on or self.exit.quiet():
            return
        if self.stage() == "side":
            self.emit("coach", {"state": "paused", "reason": "Side conversation: coaching paused"})
            return
        text = turn.text.strip()
        det, self._turn_det = self._turn_det, None
        if len(text.split()) < self.live_min_words and det is None and not text.endswith("?"):
            return                                   # "yeah", "mm-hmm", "okay"
        now = self.elapsed()
        if det is None and now - self._last_live_fire < self.live_min_gap:
            return
        self._last_live_fire = now
        flag = ""
        if det is not None:
            kind_word = "buying signal" if det.kind == BUYING else det.kind.replace("_", " ")
            flag = f"\nA local keyword check flagged this as a {kind_word}: {det.label}."
        short = text if len(text) <= 70 else "\u2026" + text[-68:]
        await self.request_coach(CoachRequest(
            reason="live",
            question=f"Prospect: \u201c{short}\u201d",
            prompt=f'The prospect just finished saying: "{text}"{flag}\n\n{LIVE_INSTRUCTION}',
            spoke_end_mono=turn.spoke_end_mono,
            detection=({"key": det.key, "kind": det.kind, "label": det.label} if det else {})
            | {"stt_latency_s": round(received - turn.spoke_end_mono, 2)},
            fast=True,
        ))

    # ------------------------------------------------------------ coaching
    async def ask(self, question: str) -> None:
        await self.add_typed(question)

    async def hotkey(self) -> None:
        self.debouncer.note_manual(self.elapsed())
        now = self.elapsed()
        recent = [u for u in self.transcript.finals if u.end >= now - self.lookback]
        partial = " / ".join(f"{LABELS[s]} (still talking): {t}" for s, t in self._partial.items() if t)
        last = self.transcript.text(recent) + (("\n" + partial) if partial else "")
        await self.request_coach(CoachRequest(
            reason="hotkey",
            question=f"Hotkey: last {int(self.lookback)} seconds",
            prompt=(f"Spencer pressed the coach hotkey. Focus on the last {int(self.lookback)} seconds of the call:\n"
                    f"{last or '(nothing in the last few seconds)'}\n\nWhat should he say next?"),
        ))

    async def suggestion(self, key: str) -> None:
        prompt = SUGGESTIONS.get(key)
        if prompt:
            self.debouncer.note_manual(self.elapsed())
            await self.request_coach(CoachRequest(reason="suggestion", question=prompt.split(".")[0], prompt=prompt))

    # ------------------------------------------------------------ Quick Help
    async def quick_help(self, kind: str, question: str = "", stage_alert: str = "") -> None:
        """One "Say this" line plus a short note, on demand. Newest request wins."""
        if kind not in quickhelp.KINDS:
            return
        if kind == "ask" and not question.strip():
            return
        if self._qh_task and not self._qh_task.done():
            self._qh_task.cancel()
        self._qh_task = asyncio.create_task(self._run_quick_help(kind, question.strip(), stage_alert))

    def _qh_recent(self) -> str:
        el = self.elapsed()
        utts = self.transcript.since(el - self.qh_window)
        text = self.transcript.text(utts)
        partial = "\n".join(f"{LABELS[s]} (still talking): {t}" for s, t in self._partial.items() if t)
        return text + (("\n" + partial) if partial else "")

    async def _run_quick_help(self, kind: str, question: str, stage_alert: str) -> None:
        rid = f"q{int(time.monotonic() * 1000)}"
        label = (f"Stage: {stage_alert}" if stage_alert else
                 quickhelp.KINDS[kind] + (f": \u201c{question[:60]}\u201d" if question else ""))
        at = self.elapsed()
        self.emit("quick_help", {"id": rid, "kind": "stage" if stage_alert else kind, "label": label,
                                 "state": "pending"})
        req = CoachRequest(reason="ask" if question else "quick", prompt="", question=question or label)
        hits, needs_fact = self._retrieve(req)
        context = self._context_block("quick")
        if hits:
            from .library import context_text
            try:
                context += "\n\n" + context_text(hits, needs_fact)
            except Exception:
                pass
        notes = self.live_notes.text_for_prompt()
        if notes:
            context += "\n\nLive notes so far:\n" + notes
        if stage_alert:
            context += f"\n\nThe call just moved to a new stage: {stage_alert}."
        prompt = quickhelp.build_prompt(kind, self._qh_recent(), self._running_summary,
                                        STAGE_LABELS.get(self.stage(), self.stage()), context, question)
        t0 = time.monotonic()
        first: dict = {}

        def on_text(text: str) -> None:
            p = quickhelp.parse(text)
            if not p["say"]:
                return                     # no empty or fragment cards
            if "first" not in first:
                first["first"] = time.monotonic() - t0
            self.emit("quick_help", {"id": rid, "kind": "stage" if stage_alert else kind, "label": label,
                                     "state": "streaming", **p})

        rec = {"timestamp": datetime.now().isoformat(timespec="seconds"), "call_time": fmt_clock(at),
               "kind": "stage_alert" if stage_alert else kind, "label": label, "question": question or None,
               "stage": self.stage()}
        try:
            result = await self.engine.quick_help(prompt, on_text, model=self.qh_model)
        except asyncio.CancelledError:
            rec.update(state="cancelled", latency_ms=round((time.monotonic() - t0) * 1000))
            self._log_quick(rec)
            raise
        except Exception as e:
            msg = str(e) if isinstance(e, CoachUnavailable) else f"Claude API unavailable ({type(e).__name__})"
            self.emit("quick_help", {"id": rid, "kind": kind, "label": label, "state": "error", "error": msg})
            rec.update(state="error", error=msg, latency_ms=round((time.monotonic() - t0) * 1000))
            self._log_quick(rec)
            return
        p = quickhelp.parse(result.get("text", ""))
        if kind != "close" and quickhelp.looks_like_close(p["say"]):
            rec["close_filtered"] = True        # never a close unless the rep asked for one
            p = {"say": "", "note": ""}
        total = round((time.monotonic() - t0) * 1000)
        state = "done" if p["say"] else "empty"
        self.emit("quick_help", {"id": rid, "kind": "stage" if stage_alert else kind, "label": label,
                                 "state": state, **p, "latency_ms": total,
                                 "first_ms": round(first.get("first", 0) * 1000) or None})
        rec.update(state=state, say=p["say"], note=p["note"], latency_ms=total,
                   first_text_ms=round(first.get("first", 0) * 1000) or None,
                   model=result.get("model"), input_tokens=result.get("input_tokens"),
                   output_tokens=result.get("output_tokens"), cache_read_tokens=result.get("cache_read_tokens"))
        self._log_quick(rec)

    def _log_quick(self, rec: dict) -> None:
        self._qh_log.append(rec)
        if self.store:
            try:
                self.store.log_coach(rec)
            except OSError:
                pass

    # ------------------------------------------------------------ live notes
    def _notes_due(self, el: float) -> list:
        """Finished lines not yet sent for notes (the open turn may still grow)."""
        for u in self.transcript.finals:
            if u.end < el - 2:
                self.live_notes.count_rep_line(u)
        done = [u for u in self.transcript.finals if u.id > self._notes_upto and u.end < el - 2]
        if self.stage() == "side":
            self._side_ids.update(u.id for u in done)
        return done

    async def _refresh_notes(self, lines: list) -> None:
        upto = max(u.id for u in lines)
        context = [u for u in self.transcript.finals if u.id <= self._notes_upto][-6:]
        try:
            raw = await self.engine.live_notes(notes_prompt(lines, self.live_notes.text_for_prompt(), context),
                                               NOTES_SCHEMA, model=self.notes_model)
            added = self.live_notes.add_extracted(raw.get("notes") or [], {u.id: u for u in lines}, self._side_ids)
            self._notes_upto = max(self._notes_upto, upto)
            if added:
                self.emit("live_notes", self.live_notes.snapshot())
        except Exception as e:
            log.info("live notes skipped: %s", type(e).__name__)

    def note_add(self, section: str, text: str, line: int | None = None, tag: str = "") -> None:
        t = self.elapsed()
        if line is not None:
            u = next((x for x in self.transcript.finals if x.id == line), None)
            t = u.t if u else t
        self.live_notes.add_manual(section, text, t, line, tag)
        self.emit("live_notes", self.live_notes.snapshot())

    def note_edit(self, note_id: str, text: str | None = None, remove: bool = False) -> None:
        self.live_notes.edit(note_id, text, remove, who="rep")
        self.emit("live_notes", self.live_notes.snapshot())

    async def request_coach(self, req: CoachRequest) -> None:
        # Newest moment wins: an in-flight card about an older line is cancelled.
        if self._coach_task and not self._coach_task.done():
            self._coach_task.cancel()
        self._coach_task = asyncio.create_task(self._run_coach(req))

    def _recent_transcript(self) -> str:
        cutoff = self.elapsed() - self.window_s
        utts = self.transcript.since(cutoff)
        text = self.transcript.text(utts)
        partial = "\n".join(f"{LABELS[s]} (still talking): {t}" for s, t in self._partial.items() if t)
        return text + (("\n" + partial) if partial else "")

    async def _run_coach(self, req: CoachRequest) -> None:
        manual = req.reason in ("ask", "hotkey", "suggestion", "land")
        if not self.coaching_on and not manual:
            return
        if self.quiet and req.reason not in ("hotkey", "land", "stage"):
            return                    # quiet on-call mode: no automatic cards
        if manual:
            # Live cards keep the previous card up until new text streams in.
            self.emit("coach", {"state": "thinking", "question": req.question, "reason": req.reason})
        if self.engine.client is None:
            self.emit("coach", {"state": "error", "question": req.question,
                                "error": "Coach offline: ANTHROPIC_API_KEY is not set. Transcript and scoring still run."})
            return
        summary = self._running_summary
        if self.joined_after:
            summary = (self.partial_note() + "\n" + summary).strip()
        hits, needs_fact = self._retrieve(req)
        lib_ctx = ""
        if self.library is not None and len(self.library):
            from .library import context_text
            lib_ctx = context_text(hits, needs_fact)
        unit_ids = [h.id for h in hits]
        ctx = self._context_block(req.reason)
        user = self.engine.build_user_message(summary, self._recent_transcript(), req.prompt,
                                              (ctx + "\n\n" + lib_ctx).strip() if lib_ctx else ctx)
        t0 = time.monotonic()
        anchor = req.spoke_end_mono or req.created_mono
        first_card: dict = {}

        def on_text(text: str) -> None:
            # Wait until the "Say this next:" label and the first real characters are in,
            # so a "(Listening)" / "(Side conversation)" status never flashes as a card.
            low = text.lower()
            if "say this next" not in low and len(text) < 80:
                return
            parsed = parse_coach(text)
            say = parsed["say"].lstrip()
            if not say or say.startswith("("):
                return
            parsed["say"] = one_question(say)      # never two questions in one line
            if parsed["say"] and "latency" not in first_card:
                first_card["latency"] = time.monotonic() - anchor
            self.emit("coach", {"state": "streaming", "question": req.question,
                                "mode": "wrap" if req.reason == "exit" else
                                        "keep_going" if (self.stage_state.momentum == "productive"
                                                         and req.reason == "live" and not self.exit.level()) else "coach",
                                **parsed, "units": unit_ids,
                                "latency_s": round(first_card.get("latency", 0), 2) or None})

        try:
            result = await self.engine.stream_coaching(user, on_text, fast=req.fast)
        except asyncio.CancelledError:
            raise
        except CoachUnavailable as e:
            self._set_health("coach", "down", str(e))
            self.emit("coach", {"state": "error", "question": req.question, "error": str(e)})
            return
        except Exception as e:
            name = type(e).__name__
            status = getattr(e, "status_code", None)
            msg = f"Claude API unavailable ({name}{' ' + str(status) if status else ''}). Transcript continues."
            self._set_health("coach", "down", msg)
            self.emit("coach", {"state": "error", "question": req.question, "error": msg})
            log.warning("coach request failed: %s %s", name, status or "")
            return

        if self.health["coach"]["state"] != "ok":
            self._set_health("coach", "ok", "")
        done = time.monotonic()
        parsed = parse_coach(result["text"])
        if result.get("stop_reason") == "refusal":
            parsed = {"say": "(The coach declined this one. Ask again in different words.)", "tactic": "", "watch": ""}
        parsed["say"] = one_question(parsed.get("say", ""))
        say = parsed["say"]
        if say.startswith("(") and result.get("stop_reason") != "refusal":
            # Not a card: show a small status instead of "stay quiet".
            if "side" in say.lower():
                self.stage_state.quick_side(self.elapsed())
                self._emit_stage()
                self.emit("coach", {"state": "paused", "reason": "Side conversation: coaching paused"})
            else:
                self.emit("coach", {"state": "listening"})
            return
        det = req.detection or {}
        if det.get("kind") == OBJECTION and det.get("key"):
            self.metrics.mark_card_for_objection(det["key"], self.elapsed())
        self._last_card_text = say
        latency_first = first_card.get("latency", done - anchor)
        record = {
            "stage": self.stage(),
            "reason": req.reason,
            "question": req.question,
            "detection": req.detection,
            "call_time": fmt_clock(self.elapsed()),
            **parsed,
            "units": unit_ids,
            "vertical": self.vertical,
            "leadership_fallback": bool(self.library is not None and len(self.library) and not hits and needs_fact),
            "raw": result["text"],
            "latency_s": round(latency_first, 2),
            "latency_complete_s": round(done - anchor, 2),
            "api_seconds": round(done - t0, 2),
            "model": result.get("model"),
            "stop_reason": result.get("stop_reason"),
            "cache_read_tokens": result.get("cache_read_tokens"),
            "cache_write_tokens": result.get("cache_write_tokens"),
        }
        mode = "keep_going" if (self.stage_state.momentum == "productive" and req.reason == "live") else (
            "redirect" if self.stage_state.momentum == "stalled" else "coach")
        record["mode"] = mode
        self._last_timeline = {"t": record["call_time"], "mode": "wrap" if req.reason == "exit" else mode,
                               "stage": record.get("stage"), "reason": req.reason, "say": say, "used": False}
        self._timeline.append(self._last_timeline)
        self._coaching_count += 1
        say = parsed.get("say", "")
        self._last_say = "" if say.startswith("(") else say
        record = {"timestamp": datetime.now().isoformat(timespec="seconds"), **record}
        self._coaching_log.append(record)
        if self.store:
            self.store.log_coaching(record, stamp=False)
        self.emit("coach", {"state": "done", "question": req.question, "live": req.fast, "mode": mode, **parsed,
                            "units": unit_ids,
                            "latency_s": record["latency_s"], "latency_complete_s": record["latency_complete_s"],
                            "measured_from": "prospect stopped talking" if req.spoke_end_mono else "your request",
                            "stt_latency_s": (req.detection or {}).get("stt_latency_s"),
                            "cached": bool(result.get("cache_read_tokens"))})

    # ------------------------------------------------------------ background
    def set_call_audio(self, value) -> None:
        """Picker: "auto" or a speaker index to lock to."""
        if self._follower is None:
            return
        self._follower.set_active(None if value in (None, "auto") else int(value))
        self._loopback_name = self._follower.device_name
        self._emit_devices()

    def _emit_devices(self) -> None:
        if self._follower is not None:
            self.emit("audio_devices", {"devices": self._follower.device_list(), "locked": self._follower.locked})

    async def _level_loop(self) -> None:
        """Send You / Them sound levels to the UI a few times a second."""
        n = 0
        while self.running:
            await asyncio.sleep(0.25)
            n += 1
            if self._follower is not None and n % 4 == 0:
                if self._follower.pick():
                    self._loopback_name = self._follower.device_name
                    name = self._loopback_name.replace(" [Loopback]", "")
                    self.emit("toast", {"level": "info", "text": f"Call audio is playing on \u201c{name}\u201d. Listening there now."})
                    if self._silence_warned and self.health["stt"]["state"] == "down":
                        self._set_health("stt", "ok", "")
                self._emit_devices()
            for sp in (REP, PROSPECT):
                self._peak[sp] = max(self._peak[sp], self._levels[sp])
            if (not self._silence_warned and not self.paused and self.elapsed() > 25
                    and self._peak[REP] > 0.02 and self._peak[PROSPECT] < 0.003):
                # Spencer has been heard, the other side never has: the call is
                # probably playing through a different speaker than we record.
                self._silence_warned = True
                dev = self._loopback_name or "your default speakers"
                if self._follower is not None:
                    msg = ("Not hearing the other side on any speaker. Check that the call is playing on this "
                           "PC (dialer or Meet speaker setting). If you connected a headset after opening the "
                           "app, end the call and use View \u2192 Rescan audio devices.")
                else:
                    msg = (f"Not hearing the other side. The app records call audio from \u201c{dev}\u201d. "
                           "In Google Meet: \u22ee \u2192 Settings \u2192 Audio \u2192 Speakers, pick that device "
                           "(or set audio.loopback_device to the one Meet uses).")
                self.emit("toast", {"level": "error", "text": msg})
                self._set_health("stt", "down", "No audio from the other side: check the call's speaker device")
            lv = {sp: min(1.0, (self._levels[sp] * 6) ** 0.6) for sp in (REP, PROSPECT)}
            if self._swap:
                lv = {REP: lv[PROSPECT], PROSPECT: lv[REP]}
            self.emit("levels", {"rep": round(lv[REP], 2), "prospect": round(lv[PROSPECT], 2)})
            for sp in (REP, PROSPECT):
                self._levels[sp] *= 0.5

    async def _tick(self) -> None:
        while self.running:
            await asyncio.sleep(1.0)
            el = self.elapsed()
            self.metrics.tick(el)
            self.emit("timer", {"elapsed": fmt_clock(el)})
            if int(el) % 5 == 0:
                self.emit("metrics", self.metrics.snapshot())
                due = self._notes_due(el)
                q = self.live_notes.snapshot()["questions"]
                if q != getattr(self, "_last_q", None):
                    self._last_q = q
                    self.emit("live_notes", self.live_notes.snapshot())
                if (self.notes_enabled and due and self.engine.client is not None and not self.paused
                        and time.monotonic() - self._last_notes_mono >= self.notes_every
                        and (self._notes_task is None or self._notes_task.done())):
                    self._last_notes_mono = time.monotonic()
                    self._notes_task = asyncio.create_task(self._refresh_notes(due[-40:]))
            if el >= 15 and time.monotonic() - self._last_tracker_mono >= self.check_every:
                self._schedule_tracker(delay=0)
            # Suggest landing the plane only after a sustained off-sale stretch
            # (rapport doesn't count), once per stretch.
            since = self.stage_state.side_since
            if (since is not None and self._land_suggested_for != since
                    and self.stage_state.off_sale_seconds(el) >= self.land_derail):
                self._land_suggested_for = since
                self.emit("land_suggest", {"minutes": round(self.stage_state.off_sale_seconds(el) / 60)})
            if (self.engine.client is not None and not self.paused
                    and time.monotonic() - self._last_summary_mono >= self.summary_every
                    and (self._summary_task is None or self._summary_task.done())):
                cutoff = el - self.window_s
                older = [u for u in self.transcript.before(cutoff) if u.end > self._summarized_upto]
                if older:
                    self._last_summary_mono = time.monotonic()
                    self._summary_task = asyncio.create_task(self._refresh_summary(older))

    async def _refresh_summary(self, older: list[Utterance]) -> None:
        try:
            self._running_summary = await self.engine.update_summary(
                self._running_summary, self.transcript.text(older))
            self._summarized_upto = older[-1].end
        except Exception as e:
            log.info("running summary skipped: %s", type(e).__name__)

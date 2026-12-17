"""PySide6 desktop shell: QWebEngineView showing web/live-call-coach.html."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, QObject, QSettings, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

from .config import (APP_DIR, WEB_DIR, MissingPrompts, get, hotkey_for_platform, keys_status,
                     load_prompts)
from .hotkey import GlobalHotkey, pretty
from .replay import script_title
from . import review_ui
from .runner import AsyncRunner
from .session import CallSession
from .aftercall_ui import AfterCall
from .engine import CoachEngine
from .notes import load_style, new_proposal, save_note, style_path
from .phone_bridge import PhoneBridge
from .storage import call_path, calls_root, list_calls, load_call
from .watchdog import LOG_DIR, FreezeWatch, setup_file_log

log = logging.getLogger(__name__)


def list_samples() -> list[dict]:
    out = []
    for p in sorted((APP_DIR / "samples").glob("*.txt")) + sorted((APP_DIR / "samples").glob("*.wav")):
        title = script_title(p.read_text(encoding="utf-8"), p.stem) if p.suffix == ".txt" else p.stem
        out.append({"path": str(p), "title": title})
    return out


class Page(QWebEnginePage):
    """Forward page console errors to the log (useful when editing the HTML)."""

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        if level != QWebEnginePage.JavaScriptConsoleMessageLevel.InfoMessageLevel:
            log.warning("page: %s (line %s)", message, line)


def _webchannel_script() -> QWebEngineScript:
    """qwebchannel.js ships inside Qt; inject it so the file:// page can use it."""
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if not f.open(QIODevice.ReadOnly):
        raise RuntimeError("qwebchannel.js not found in Qt resources")
    src = bytes(f.readAll()).decode("utf-8")
    f.close()
    script = QWebEngineScript()
    script.setName("qwebchannel")
    script.setSourceCode(src)
    script.setInjectionPoint(QWebEngineScript.DocumentCreation)
    script.setWorldId(QWebEngineScript.MainWorld)
    script.setRunsOnSubFrames(False)
    return script


class Bridge(QObject):
    """JS <-> Python. JS calls command(json); Python emits event(json)."""

    event = Signal(str)
    _relay = Signal(str)

    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self._relay.connect(self.event.emit, Qt.QueuedConnection)

    def post(self, kind: str, data: dict) -> None:
        """Safe to call from any thread."""
        self._relay.emit(json.dumps({"type": kind, "data": data}, default=str))

    @Slot(str)
    def command(self, payload: str) -> None:
        try:
            msg = json.loads(payload)
        except json.JSONDecodeError:
            return
        self.window.handle_command(msg)


def call_label(info: dict) -> str:
    if info.get("source") == "meet":
        name = info.get("contact")
        return f"Google Meet \u00b7 {name}" if name else f"Google Meet ({info.get('callId') or 'meeting'})"
    phone = info.get("phone") or ""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    pretty_phone = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}" if len(digits) == 10 else phone
    name = info.get("contact")
    return f"{name} · {pretty_phone}" if name and pretty_phone else (name or pretty_phone or "HubSpot call")


class MainWindow(QMainWindow):
    phone_event = Signal(object)

    def __init__(self, cfg: dict, start_replay: str | None = None) -> None:
        super().__init__()
        self.cfg = cfg
        self.start_replay = start_replay
        self.runner = AsyncRunner()
        # Freeze recorder: if this window stops responding, logs/freeze-log.txt says why.
        self.freeze = FreezeWatch()
        self._beat = QTimer(self)
        self._beat.timeout.connect(self.freeze.beat)
        self._beat.start(500)
        self.freeze.beat()
        self.session: CallSession | None = None
        self._starting = False
        # Do the slow one-time setup now, in the background, so Start is instant:
        # load the Claude/websocket libraries and start the audio system.
        self.runner.submit(self._warm_up())
        self.calls_dir = get(cfg, "storage.calls_dir", "calls")
        self.pending_call: dict | None = None
        self.glossary_candidate: dict | None = None      # names from the open HubSpot record
        self.notes: dict[int, dict] = {}                 # proposed selling notes awaiting review
        self.phone_linked = False
        self.phone_bridge: PhoneBridge | None = None
        self.phone_event.connect(self.handle_phone, Qt.QueuedConnection)
        if get(cfg, "phone_bridge.enabled", True):
            self.phone_bridge = PhoneBridge(
                int(get(cfg, "phone_bridge.port", 8765)),
                self.phone_event.emit,                      # called on the server thread
                calls_root(self.calls_dir) / ".phone-events.log",
            )
            self.phone_bridge.start()
        self.settings = QSettings("OllyOlly", "LiveSalesCoach")
        # Recording consent: "ask" = confirm before every recording;
        # "dialer" = the dialer already announces recording, so start right away.
        saved_consent = self.settings.value("consent_mode")
        self.consent_mode = saved_consent if saved_consent in ("ask", "dialer") else \
            ("dialer" if get(cfg, "recording.consent_mode", "ask") == "dialer" else "ask")
        # Google Meet doesn't announce recording the way the dialer does, so Meet
        # calls ask by default even in "dialer" mode. "announced" = your Meets are
        # recorded by Meet itself (which notifies everyone), so start right away.
        self.meet_consent_mode = "announced" if get(cfg, "recording.meet_consent_mode", "ask") == "announced" else "ask"
        saved_alerts = self.settings.value("stage_alerts")
        if saved_alerts is not None:
            cfg.setdefault("coach", {})["stage_alerts"] = saved_alerts in (True, "true")

        self.setWindowTitle("Live Sales Coach")
        self.resize(int(get(cfg, "window.width", 1440)), int(get(cfg, "window.height", 960)))
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)       # comes back on the same (second) monitor

        self.view = QWebEngineView(self)
        self.view.setPage(Page(self.view))
        self.view.page().scripts().insert(_webchannel_script())
        s = self.view.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)   # Google Fonts
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)     # spencer.png
        self.setCentralWidget(self.view)

        self.bridge = Bridge(self)
        self.channel = QWebChannel(self.view.page())
        self.channel.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(self.channel)
        self.view.load(QUrl.fromLocalFile(str(WEB_DIR / "live-call-coach.html")))

        # Menu: View > Stay on top
        on_top_saved = self.settings.value("on_top")
        on_top = bool(get(cfg, "window.stay_on_top", True)) if on_top_saved is None else on_top_saved in (True, "true")
        self.on_top_action = QAction("Stay on top", self, checkable=True)
        self.on_top_action.toggled.connect(self.set_on_top)
        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.on_top_action)
        rescan = QAction("Rescan audio devices", self)
        rescan.triggered.connect(self.rescan_audio)
        view_menu.addAction(rescan)
        logs = QAction("Open logs folder (for troubleshooting)", self)
        logs.triggered.connect(lambda: (LOG_DIR.mkdir(exist_ok=True),
                                        QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_DIR)))))
        view_menu.addAction(logs)
        call_menu = self.menuBar().addMenu("&Call")
        self.combo = hotkey_for_platform(cfg)
        ask_action = QAction(f"Start coaching / ask about the last few seconds ({pretty(self.combo)})", self)
        ask_action.triggered.connect(self.trigger_hotkey)
        call_menu.addAction(ask_action)
        focus_ask = QAction("Type a question", self)
        focus_ask.setShortcut(QKeySequence("Ctrl+K"))
        focus_ask.triggered.connect(lambda: self.bridge.post("focus_ask", {}))
        call_menu.addAction(focus_ask)
        call_menu.addSeparator()
        self.ask_consent_action = QAction("Ask before each recording", self, checkable=True)
        self.ask_consent_action.setChecked(self.consent_mode == "ask")
        self.ask_consent_action.toggled.connect(lambda on: self.set_consent_mode("ask" if on else "dialer"))
        call_menu.addAction(self.ask_consent_action)
        self.on_top_action.setChecked(on_top)
        self.set_on_top(on_top)

        # Hotkey: global if possible, else only while this window has focus.
        self.global_hotkey = None
        if get(cfg, "hotkey.global", True):
            gh = GlobalHotkey(self.combo, self.trigger_hotkey_from_thread)
            if gh.start():
                self.global_hotkey = gh
        if self.global_hotkey is None:
            seq = "Meta+Shift+Space" if sys.platform == "darwin" else "Ctrl+Shift+Space"
            QShortcut(QKeySequence(seq), self, activated=self.trigger_hotkey)

        try:
            self.prompts = load_prompts()
            self.prompts_error = None
        except MissingPrompts as e:
            self.prompts = None
            self.prompts_error = str(e)

    # ------------------------------------------------------------ window
    def set_on_top(self, on: bool) -> None:
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        self.show()
        self.settings.setValue("on_top", bool(on))
        if self.on_top_action.isChecked() != bool(on):
            self.on_top_action.setChecked(bool(on))
        self.bridge.post("on_top", {"on_top": bool(on)})

    async def _warm_up(self, refresh: bool = False) -> None:
        def work():
            try:
                import anthropic  # noqa: F401
                import websockets  # noqa: F401
            except Exception:
                pass
            try:
                from .audio import warm_up
                warm_up(get(self.cfg, "audio.backend", "auto"), refresh=refresh)
            except Exception as e:      # no audio hardware / driver issue: Start will report it
                log.info("audio warm-up skipped: %s", type(e).__name__)
        await asyncio.to_thread(work)

    def rescan_audio(self) -> None:
        if self.session and self.session.running:
            self.bridge.post("toast", {"level": "info", "text": "End the call first, then rescan audio devices."})
            return
        fut = self.runner.submit(self._warm_up(refresh=True))
        fut.add_done_callback(lambda f: self.bridge.post("toast", {"level": "info", "text": "Audio devices rescanned."}))

    def set_consent_mode(self, mode: str) -> None:
        mode = "dialer" if mode == "dialer" else "ask"
        if mode == self.consent_mode:
            return
        self.consent_mode = mode
        self.settings.setValue("consent_mode", mode)
        if self.ask_consent_action.isChecked() != (mode == "ask"):
            self.ask_consent_action.setChecked(mode == "ask")
        self.bridge.post("consent_mode", {"mode": mode})
        self.bridge.post("toast", {"level": "info", "text": (
            "Recording starts right away now (your dialer announces it). Turn the prompt back on in Call menu → Ask before each recording."
            if mode == "dialer" else "You'll confirm the recording notice before each call again.")})

    def closeEvent(self, event) -> None:
        self._beat.stop()
        self.freeze.stop()
        self.settings.setValue("geometry", self.saveGeometry())
        if self.session and self.session.running:
            fut = self.runner.submit(self.session.end())
            try:
                fut.result(timeout=60)
            except Exception:
                pass
        if self.global_hotkey:
            self.global_hotkey.stop()
        if self.phone_bridge:
            self.phone_bridge.stop()
        try:
            from .audio import shutdown
            shutdown()
        except Exception:
            pass
        self.runner.stop()
        super().closeEvent(event)

    # ------------------------------------------------------------ hotkey
    def trigger_hotkey_from_thread(self) -> None:
        # pynput calls this on its own thread; the session lives on the asyncio thread.
        if self.session and self.session.running:
            self.runner.submit(self.session.hotkey())
        else:
            # Nothing running: the hotkey starts coaching (same as clicking Start call).
            self.bridge.post("hotkey_start", {})

    def trigger_hotkey(self) -> None:
        self.trigger_hotkey_from_thread()

    # ------------------------------------------------------------ dialer events
    def handle_phone(self, ev: dict) -> None:
        kind = ev.get("event")
        busy = bool(self.session and self.session.running)
        if kind == "hello":
            if not self.phone_linked:
                self.phone_linked = True
                self.bridge.post("phone_link", {"connected": True})
            return
        if not self.phone_linked:
            self.phone_linked = True
            self.bridge.post("phone_link", {"connected": True})
        if kind == "context":
            # Pre-call glossary from the HubSpot record that's open: confirmed names.
            g = {"Prospect": ev.get("contact"), "Company": ev.get("company")}
            g = {k: v for k, v in g.items() if v}
            if ev.get("record"):
                self.hubspot_record = {"id": str(ev["record"])[:40], "at": time.monotonic()}
            if g:
                self.glossary_candidate = {"names": g, "at": time.monotonic()}
                self.bridge.post("glossary", g)
                if busy:
                    self.runner.call(self.session.set_glossary, g)
            return
        info = {k: ev.get(k) for k in ("phone", "contact", "direction", "callId") if ev.get(k)}
        src = "meet" if ev.get("source") == "meet" else "dialer"
        info["source"] = src
        if kind == "ringing":
            if busy:
                return
            self.pending_call = {**(self.pending_call or {}), **info, "state": "ringing", "at": time.monotonic()}
            self.bridge.post("phone", {"state": "ringing", "label": call_label(self.pending_call)})
        elif kind == "answered":
            if busy:
                # Already coaching (e.g. an on-the-fly move from the phone to a Meet):
                # keep the same session going instead of starting over.
                if src not in self.session.active_sources:
                    self.session.active_sources.add(src)
                    if src == "meet":
                        self.bridge.post("toast", {"level": "info", "text": "You joined the Meet. Coaching continues in the same call."})
                    self.bridge.post("phone", {"state": "answered", "label": call_label({**info}), "source": src, "handoff": True})
                return
            self.pending_call = {**(self.pending_call or {}), **info, "state": "answered", "at": time.monotonic()}
            self.showNormal()
            self.raise_()
            self.activateWindow()
            if src == "meet":
                auto, basis = self.meet_consent_mode == "announced", "meet"
            else:
                auto, basis = self.consent_mode == "dialer", "dialer"
            auto = auto and self.prompts is not None
            self.bridge.post("phone", {"state": "answered", "label": call_label(self.pending_call),
                                       "auto": auto, "source": src})
            if auto:
                self.start_call({"mode": "live", "consent": True, "basis": basis})
        elif kind == "ended":
            # A Meet ending shouldn't stop a dialer call (or the reverse).
            if self.pending_call and self.pending_call.get("source", "dialer") == src:
                self.pending_call = None
            self.bridge.post("phone", {"state": "ended", "source": src})
            if busy and self.session.mode == "live":
                active = self.session.active_sources
                if src in active:
                    active.discard(src)
                    if not active:
                        self.runner.submit(self.session.end())
                    elif src == "dialer":
                        self.bridge.post("toast", {"level": "info", "text": "Phone call ended. Still coaching the Meet."})
                elif not active:
                    self.runner.submit(self.session.end())     # session started by hand

    # ------------------------------------------------------------ breakdowns + trends
    @property
    def aftercall(self) -> AfterCall:
        if getattr(self, "_aftercall", None) is None:
            def submit(coro, done):
                fut = self.runner.submit(coro)
                fut.add_done_callback(lambda f: done(f.exception() or f.result()))
            self._aftercall = AfterCall(
                self.cfg, self.bridge.post, submit,
                lambda: CoachEngine(self.cfg, self.prompts, keys_status()["anthropic"]) if self.prompts else None)
        return self._aftercall

    def handle_aftercall(self, cmd: str, msg: dict) -> None:
        ac = self.aftercall
        if cmd == "ac_upload":
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Break down a recording or transcript", str(Path.home()),
                "Calls (*.mp3 *.m4a *.wav *.aac *.ogg *.webm *.flac *.mp4 *.txt *.md);;All files (*)")
            for p in paths:
                self._ingest(p)
            return
        ac.handle(cmd, msg, lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))

    def _ingest(self, path: str) -> None:
        from .breakdown import load_upload
        ac = self.aftercall
        self.bridge.post("toast", {"level": "info", "text": f"Reading {Path(path).name}…"})

        def done(res):
            if isinstance(res, Exception):
                self.bridge.post("toast", {"level": "error", "text": f"{Path(path).name}: {res}"})
                return
            try:
                name = ac.ingest_rows(res["rows"], res["rep"], res["title"])
                ac.regenerate(name)
                self.bridge.post("ac_list", {"calls": ac.list_calls()})
            except Exception as e:
                self.bridge.post("toast", {"level": "error", "text": f"{Path(path).name}: {e}"})

        fut = self.runner.submit(load_upload(Path(path), get(self.cfg, "rep_name", ""), self.cfg))
        fut.add_done_callback(lambda f: done(f.exception() or f.result()))

    # ------------------------------------------------------------ selling notes
    def _all_notes(self) -> dict[int, dict]:
        notes = dict(self.notes)
        for n in (getattr(self.session, "proposed_notes", None) or []):
            notes.setdefault(n["id"], n)
        return notes

    def _post_notes(self) -> None:
        pending = [n for n in self._all_notes().values() if n["status"] in ("proposed", "flagged", "checking")]
        saved = len([l for l in load_style(self.cfg).splitlines() if l.startswith("- ")])
        self.bridge.post("notes_review", {"notes": pending, "saved_count": saved})

    def add_coach_note(self, text: str) -> None:
        """Spencer typed a standing rule. During a call it waits until the call ends;
        otherwise it goes straight to review. Nothing is saved without approval."""
        text = text.strip()
        if not text:
            return
        if self.session and self.session.running:
            self.runner.call(self.session.add_coach_note, text)
            self.bridge.post("toast", {"level": "info", "text": "Noted. You'll approve it after the call."})
            return
        n = new_proposal({"text": text, "source": "typed", "timestamp": time.strftime("%H:%M")},
                         getattr(getattr(self.session, "store", None), "name", None) if self.session else None)
        self.notes[n["id"]] = n
        self._post_notes()

    def _transcript_for(self, note: dict) -> str:
        if self.session and getattr(self.session, "store", None) and note.get("call") == self.session.store.dir.name:
            return self.session.transcript.text()
        d = call_path(self.calls_dir, note.get("call") or "")
        try:
            return (d / "transcript.txt").read_text(encoding="utf-8") if d else ""
        except OSError:
            return ""

    def decide_note(self, note_id: int, action: str, text) -> None:
        notes = self._all_notes()
        n = notes.get(note_id)
        if n is None:
            return
        self.notes[note_id] = n
        if action == "reject":
            n["status"] = "rejected"
        elif action == "approve":
            if n["status"] == "flagged":
                self.bridge.post("toast", {"level": "error", "text": "This note conflicts with the transcript "
                                            "(the transcript wins). Edit it to match, then approve."})
                return
            save_note(self.cfg, n["text"], n.get("call"), n.get("timestamp"))
            n["status"] = "saved"
            self.bridge.post("toast", {"level": "info", "text": "Saved to your selling notes. It loads into every call."})
        elif action == "edit" and isinstance(text, str) and text.strip():
            n["text"] = text.strip()
            engine = getattr(self.session, "engine", None)
            transcript = self._transcript_for(n)
            if engine is None or engine.client is None or not transcript:
                n["status"], n["flagged"], n["reason"] = "proposed", False, ""
            else:
                n["status"] = "checking"
                fut = self.runner.submit(engine.verify_note(n["text"], transcript))

                def checked(f, n=n):
                    try:
                        r = f.result()
                    except Exception:
                        r = {}
                    if r.get("conflicts_with_transcript"):
                        n.update(status="flagged", flagged=True, reason=r.get("conflict_reason", ""),
                                 timestamp=r.get("timestamp") or n.get("timestamp"), quote=r.get("quote") or n.get("quote"))
                    else:
                        n.update(status="proposed", flagged=False, reason="",
                                 timestamp=r.get("timestamp") or n.get("timestamp"), quote=r.get("quote") or n.get("quote"))
                    self._post_notes()
                fut.add_done_callback(checked)
        self._post_notes()

    # ------------------------------------------------------------ commands from JS
    def handle_command(self, msg: dict) -> None:
        cmd = msg.get("cmd")
        if cmd == "ready":
            default_mode = "live"
            if self.start_replay:
                default_mode = "replay:" + str(Path(self.start_replay).resolve())
            samples = list_samples()
            if self.start_replay and not any(s["path"] == str(Path(self.start_replay).resolve()) for s in samples):
                p = Path(self.start_replay).resolve()
                samples.append({"path": str(p), "title": p.stem})
            self.bridge.post("init", {
                "rep_name": get(self.cfg, "rep_name", "Spencer Faircloth"),
                "rep_title": get(self.cfg, "rep_title", "Sales Rep"),
                "hotkey_label": pretty(self.combo) + ("" if self.global_hotkey else " (window only)"),
                "on_top": self.on_top_action.isChecked(),
                "samples": samples,
                "default_mode": default_mode,
                "keys": keys_status(),
                "prompts_ok": self.prompts is not None,
                "saved_notes": len([l for l in load_style(self.cfg).splitlines() if l.startswith("- ")]),
                "consent_mode": self.consent_mode,
                "meet_consent_mode": self.meet_consent_mode,
                "live_mode": bool(get(self.cfg, "coach.live_mode", False)),
                "stage_alerts": bool(get(self.cfg, "coach.stage_alerts", False)),
                "phone_bridge": {"enabled": self.phone_bridge is not None,
                                 "error": self.phone_bridge.error if self.phone_bridge else None,
                                 "linked": self.phone_linked},
                "prompts_error": self.prompts_error,
                "health": {"stt": {"state": "idle", "message": ""},
                           "coach": {"state": "ok" if keys_status()["anthropic"] else "down",
                                     "message": "" if keys_status()["anthropic"] else "ANTHROPIC_API_KEY not set"}},
            })
            self._post_notes()
        elif cmd == "pick_replay":
            path, _ = QFileDialog.getOpenFileName(self, "Choose a replay file", str(APP_DIR / "samples"),
                                                  "Call recordings or scripts (*.wav *.txt)")
            self.bridge.post("picked", {"path": path, "name": Path(path).name if path else ""})
        elif cmd == "start":
            self.start_call(msg)
        elif cmd == "pause" and self.session:
            self.runner.call(self.session.pause)
        elif cmd == "resume" and self.session:
            self.runner.call(self.session.resume)
        elif cmd == "end" and self.session:
            self.runner.submit(self.session.end())
        elif cmd == "ask":
            if self.session and self.session.running:
                self.runner.submit(self.session.ask(msg.get("text", "")))
            else:
                self.bridge.post("toast", {"level": "info", "text": "Start a call (or a replay) first, then ask the coach."})
        elif cmd == "suggestion" and self.session and self.session.running:
            self.runner.submit(self.session.suggestion(msg.get("key", "")))
        elif cmd == "keep_call" and self.session and not self.session.running:
            self.runner.submit(self.session.save_anyway())
        elif cmd == "dismiss_phone":
            pass        # keep the caller's number in case coaching is started later in the call
        elif cmd == "consent_mode":
            self.set_consent_mode(str(msg.get("mode", "ask")))
        elif cmd == "list_calls":
            self.bridge.post("calls", {"calls": list_calls(self.calls_dir)})
        elif cmd == "get_call":
            detail = load_call(self.calls_dir, str(msg.get("name", "")))
            self.bridge.post("call_detail", detail or {"error": "That call folder wasn't found."})
        elif cmd == "open_folder":
            name = str(msg.get("name") or "")
            target = call_path(self.calls_dir, name) if name else calls_root(self.calls_dir)
            if target is None or not target.exists():
                self.bridge.post("toast", {"level": "error", "text": "That call folder wasn't found."})
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        elif cmd == "copy_summary":
            detail = load_call(self.calls_dir, str(msg.get("name", "")))
            if detail and detail["summary_md"]:
                QApplication.clipboard().setText(detail["summary_md"])
                self.bridge.post("toast", {"level": "info", "text": "Summary copied. Paste it into HubSpot notes."})
            else:
                self.bridge.post("toast", {"level": "error", "text": "No summary saved for that call."})
        elif cmd == "swap_speakers" and self.session and self.session.running:
            self.runner.call(self.session.swap_speakers)
        elif cmd.startswith(("ac_", "tr_")):
            self.handle_aftercall(cmd, msg)
        elif cmd == "quick_help" and self.session and self.session.running:
            self.runner.submit(self.session.quick_help(str(msg.get("kind", "")), str(msg.get("question") or "")))
        elif cmd == "note_add" and self.session and self.session.running:
            ln = msg.get("line")
            self.runner.call(lambda: self._safe_note(self.session.note_add, str(msg.get("section", "")),
                                                     str(msg.get("text", "")), int(ln) if ln else None,
                                                     str(msg.get("tag") or "")))
        elif cmd == "note_edit" and self.session:
            self.runner.call(lambda: self._safe_note(self.session.note_edit, str(msg.get("id", "")),
                                                     msg.get("text"), bool(msg.get("remove"))))
        elif cmd == "stage_alerts":
            on = bool(msg.get("on"))
            self.cfg.setdefault("coach", {})["stage_alerts"] = on
            self.settings.setValue("stage_alerts", on)
            if self.session and self.session.running:
                self.session.stage_alerts = on
        elif cmd.startswith(("pr_", "lib_")):
            review_ui.handle(self.cfg, cmd, msg, self.bridge.post,
                             lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
        elif cmd == "set_vertical":
            v = msg.get("vertical") or None
            self.cfg.setdefault("retrieval", {})["vertical"] = v or "auto"     # for the next call too
            if self.session and self.session.running:
                self.runner.call(self.session.set_vertical, v)
        elif cmd == "set_stage" and self.session and self.session.running:
            v = msg.get("stage")
            self.runner.call(self.session.set_stage, None if v in (None, "auto") else str(v))
        elif cmd == "coaching" and self.session and self.session.running:
            self.runner.call(self.session.set_coaching, bool(msg.get("on")))
        elif cmd == "land_open" and self.session and self.session.running:
            self.runner.call(self.session.set_land_open, bool(msg.get("on")))
            if msg.get("on"):
                self.runner.submit(self.session.land_now())
        elif cmd == "coach_note":
            self.add_coach_note(str(msg.get("text", "")))
        elif cmd == "note_decision":
            self.decide_note(int(msg.get("id", 0)), str(msg.get("action", "")), msg.get("text"))
        elif cmd == "open_style_file":
            p = style_path(self.cfg)
            if not p.exists():
                p.write_text("# Spencer's selling notes\n\n", encoding="utf-8")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
        elif cmd == "close_mark" and self.session and self.session.running:
            v = msg.get("value")
            self.runner.call(self.session.mark_close, str(msg.get("key", "")), None if v is None else bool(v))
        elif cmd == "land_now" and self.session and self.session.running:
            self.runner.submit(self.session.land_now())
        elif cmd == "call_audio" and self.session and self.session.running:
            self.runner.call(self.session.set_call_audio, msg.get("value", "auto"))
        elif cmd == "echo_filter" and self.session and self.session.running:
            self.runner.call(self.session.set_echo_filter, bool(msg.get("on")))
            if not msg.get("on"):
                self.bridge.post("toast", {"level": "info", "text": "Echo filter off for this call. Every line from the call audio is shown."})
        elif cmd == "live_mode":
            on = bool(msg.get("on"))
            self.cfg.setdefault("coach", {})["live_mode"] = on      # next calls too
            self.settings.setValue("live_mode", on)
            if self.session and self.session.running:
                self.runner.call(self.session.set_live_mode, on)
        elif cmd == "on_top":
            self.set_on_top(bool(msg.get("on")))

    def _safe_note(self, fn, *args) -> None:
        try:
            fn(*args)
        except (KeyError, ValueError) as e:
            self.bridge.post("toast", {"level": "error", "text": str(e).strip("'")})

    def start_call(self, msg: dict) -> None:
        meet_now = bool(self.pending_call and self.pending_call.get("source") == "meet"
                        and time.monotonic() - self.pending_call.get("at", 0) < 2 * 3600)
        skip_ok = (self.meet_consent_mode == "announced") if meet_now else (self.consent_mode == "dialer")
        if not msg.get("consent") and not skip_ok:
            self.bridge.post("toast", {"level": "error", "text": "Confirm the recording notice first."})
            return
        if msg.get("basis") == "meet" or (meet_now and skip_ok and not msg.get("basis")):
            basis = "meet recording notice"
        elif msg.get("basis") == "dialer" or (not meet_now and self.consent_mode == "dialer"):
            basis = "dialer disclosure"
        else:
            basis = "rep confirmed"
        if self.prompts is None:
            self.bridge.post("toast", {"level": "error", "text": self.prompts_error})
            self.bridge.post("call", {"state": "idle"})
            return
        if self._starting or (self.session and self.session.running):
            return
        mode_value = msg.get("mode", "live")
        if mode_value.startswith("replay:"):
            path = mode_value[len("replay:"):]
            mode = "replay_wav" if path.lower().endswith(".wav") else "replay_text"
        else:
            path, mode = None, "live"
        info = None
        fresh = self.pending_call and time.monotonic() - self.pending_call.get("at", 0) < 2 * 3600
        if mode == "live" and fresh:
            info = {k: v for k, v in self.pending_call.items() if k not in ("state", "at")}
        gc = self.glossary_candidate
        if mode == "live" and gc and time.monotonic() - gc["at"] < 15 * 60:
            info = {**(info or {}), "glossary": dict(gc["names"])}
        hr = getattr(self, "hubspot_record", None)
        if mode == "live" and hr and time.monotonic() - hr["at"] < 15 * 60:
            info = {**(info or {}), "hubspot_record": hr["id"]}
        missed = 0.0
        if info and self.pending_call.get("state") == "answered":
            missed = time.monotonic() - self.pending_call.get("at", time.monotonic())

        for n in (getattr(self.session, "proposed_notes", None) or []):
            if n["status"] in ("proposed", "flagged", "checking"):
                self.notes.setdefault(n["id"], n)

        async def create_and_start():
            # Built on the background thread so the window never freezes.
            s = CallSession(self.cfg, self.prompts, self.bridge.post, mode, path, info)
            s.consent_basis = basis
            if missed > 15:
                s.mark_joined_mid_call(missed)
            self.session = s
            await s.start()

        self._starting = True
        self.freeze.mark(f"Start call ({mode})")
        fut = self.runner.submit(create_and_start())

        def done(f):
            self._starting = False
            exc = f.exception()
            if exc:
                self.bridge.post("toast", {"level": "error", "text": f"Couldn't start: {exc}"})
                self.bridge.post("call", {"state": "idle"})
        fut.add_done_callback(done)


def run_desktop(cfg: dict, start_replay: str | None = None) -> int:
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Live Sales Coach")
    setup_file_log()
    win = MainWindow(cfg, start_replay)
    win.show()
    return app.exec()

"""Main Skydive Replica desktop application orchestrator (PySide6 + background asyncio)."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from skydive.audio.stream import AudioIO
from skydive.codex.runner import CodexRunner, TaskRecord
from skydive.config import SkydiveConfig
from skydive.control.computer import ComputerController
from skydive.control.safety import (
    ConfirmationGate,
    EmergencyStop,
    SafetyPolicy,
    UserInputMonitor,
)
from skydive.events import AnnotationItem, AssistantState, ConfirmationRequest, TranscriptEntry
from skydive.live.client import GeminiLiveEngine
from skydive.live.tools import ToolDispatcher
from skydive.screen.capture import ScreenCapture
from skydive.ui.annotations import AnnotationOverlay
from skydive.ui.confirm_dialog import ConfirmationCard
from skydive.ui.hud import SkydiveHUD
from skydive.ui.settings_dialog import SettingsDialog

logger = logging.getLogger(__name__)


class _EngineBridge(QObject):
    """Thread-safe Qt signal bridge from asyncio/background threads to the Qt UI thread."""

    state_changed = Signal(object)  # AssistantState
    transcript_received = Signal(object)  # TranscriptEntry
    annotation_added = Signal(object)  # AnnotationItem
    annotations_cleared = Signal(object)  # str | None
    cursor_ripple = Signal(int, int, str)
    confirmation_requested = Signal(object)  # ConfirmationRequest
    audio_level = Signal(float, bool)  # (level, is_output)
    active_tasks_changed = Signal(int)
    error_occurred = Signal(str)
    hotkey_triggered = Signal()
    emergency_stopped = Signal(str)


class AsyncLoopThread:
    """Runs a dedicated asyncio event loop in a daemon thread for Gemini Live & Codex."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name="skydive-asyncio", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro) -> asyncio.Future | None:
        if self.loop.is_closed():
            return None
        return asyncio.run_coroutine_threadsafe(coro, self.loop)  # type: ignore[return-value]

    def stop(self) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=2.0)


class SkydiveApp:
    """Top-level desktop application wiring UI, safety guardrails, Codex, and Gemini Live."""

    def __init__(self, config: SkydiveConfig, enable_tray: bool = True) -> None:
        self.config = config
        self._enable_tray = enable_tray
        self._qt_app = QApplication.instance() or QApplication(sys.argv)
        self._qt_app.setQuitOnLastWindowClosed(False)

        self._async = AsyncLoopThread()
        self._bridge = _EngineBridge()
        self._hotkey_listener = None

        # --- Core subsystems ---
        self.screen = ScreenCapture(
            monitor_index=config.monitor_index,
            max_dim=config.screen_max_dim,
            jpeg_quality=config.screen_jpeg_quality,
        )
        self.emergency_stop = EmergencyStop(
            on_trigger=lambda reason: self._bridge.emergency_stopped.emit(reason)
        )
        self.safety_policy = SafetyPolicy(policy=config.approval_policy)
        self.confirmation_gate = ConfirmationGate(
            on_request=lambda req: self._bridge.confirmation_requested.emit(req)
        )
        self.input_monitor = UserInputMonitor(
            emergency_stop=self.emergency_stop,
            on_user_takeover=self._on_user_takeover,
        )
        self.audio = AudioIO(
            on_input_level=lambda lv: self._bridge.audio_level.emit(lv, False),
            on_output_level=lambda lv: self._bridge.audio_level.emit(lv, True),
        )
        self.computer = ComputerController(
            config=config,
            screen=self.screen,
            emergency_stop=self.emergency_stop,
            input_monitor=self.input_monitor,
            on_visual_action=lambda act, x, y, lbl: self._bridge.cursor_ripple.emit(
                x, y, lbl or act
            ),
        )
        self.codex = CodexRunner(
            default_cwd=config.workspace_dir,
            codex_binary=config.codex_binary,
            on_task_update=self._on_task_update,
        )
        self.dispatcher = ToolDispatcher(
            computer=self.computer,
            codex=self.codex,
            safety_policy=self.safety_policy,
            confirmation_gate=self.confirmation_gate,
            emergency_stop=self.emergency_stop,
            input_monitor=self.input_monitor,
            on_add_annotation=lambda item: self._bridge.annotation_added.emit(item),
            on_clear_annotations=lambda aid: self._bridge.annotations_cleared.emit(aid),
            on_state_change=lambda st: self._bridge.state_changed.emit(st),
            on_log=lambda msg: self._bridge.transcript_received.emit(
                TranscriptEntry(role="tool", text=msg)
            ),
        )
        self.engine = GeminiLiveEngine(
            config=config,
            screen=self.screen,
            audio=self.audio,
            dispatcher=self.dispatcher,
            emergency_stop=self.emergency_stop,
            on_state_change=lambda st: self._bridge.state_changed.emit(st),
            on_transcript=lambda entry: self._bridge.transcript_received.emit(entry),
            on_error=lambda err: self._bridge.error_occurred.emit(err),
        )

        # --- UI widgets ---
        self.overlay = AnnotationOverlay()
        self.hud = SkydiveHUD()
        self.confirm_card = ConfirmationCard()
        self._tray: QSystemTrayIcon | None = None

        self._wire_signals()
        if self._enable_tray:
            self._setup_tray()

    def _wire_signals(self) -> None:
        # Engine -> UI
        self._bridge.state_changed.connect(self.hud.set_state)
        self._bridge.transcript_received.connect(self.hud.append_transcript)
        self._bridge.annotation_added.connect(self.overlay.add_annotation)
        self._bridge.annotations_cleared.connect(self.overlay.clear_annotations)
        self._bridge.cursor_ripple.connect(self.overlay.add_cursor_ripple)
        self._bridge.confirmation_requested.connect(self._show_confirmation)
        self._bridge.audio_level.connect(self.hud.set_audio_level)
        self._bridge.active_tasks_changed.connect(self.hud.set_active_tasks_count)
        self._bridge.error_occurred.connect(self._handle_error)
        self._bridge.hotkey_triggered.connect(self._toggle_hud_visibility)
        self._bridge.emergency_stopped.connect(self._on_emergency_stop_ui)

        # UI -> Engine
        self.hud.start_stop_session_requested.connect(self._toggle_session)
        self.hud.mute_toggled.connect(self._on_mute_toggled)
        self.hud.screen_share_toggled.connect(self.engine.set_screen_sharing)
        self.hud.text_submitted.connect(self._on_text_submitted)
        self.hud.stop_task_requested.connect(
            lambda: self.emergency_stop.trigger("Stopped via HUD button")
        )
        self.hud.clear_annotations_requested.connect(
            lambda: self.overlay.clear_annotations(None)
        )
        self.hud.settings_requested.connect(self._open_settings)
        self.hud.hide_requested.connect(self.hud.hide)
        self.confirm_card.decision_made.connect(self._on_confirmation_decision)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = self._make_tray_icon()
        tray = QSystemTrayIcon(icon, self._qt_app)
        tray.setToolTip("Skydive Replica")

        menu = QMenu()
        show_act = QAction("Show / Focus HUD", menu)
        show_act.triggered.connect(self.hud.focus_prompt)
        menu.addAction(show_act)

        toggle_live = QAction("Start / Stop Live Session", menu)
        toggle_live.triggered.connect(self._toggle_session)
        menu.addAction(toggle_live)

        clear_act = QAction("Clear Screen Annotations", menu)
        clear_act.triggered.connect(lambda: self.overlay.clear_annotations(None))
        menu.addAction(clear_act)

        settings_act = QAction("Settings...", menu)
        settings_act.triggered.connect(self._open_settings)
        menu.addAction(settings_act)

        menu.addSeparator()
        quit_act = QAction("Quit Skydive", menu)
        quit_act.triggered.connect(self.quit)
        menu.addAction(quit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.hud.focus_prompt()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()
        self._tray = tray

    @staticmethod
    def _make_tray_icon() -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#0F172A"))
        painter.setPen(QColor("#38BDF8"))
        painter.drawEllipse(4, 4, 56, 56)
        painter.setBrush(QColor("#38BDF8"))
        painter.drawEllipse(20, 20, 24, 24)
        painter.end()
        return QIcon(pm)

    def _start_global_hotkey(self) -> None:
        try:
            from pynput import keyboard

            hotkey = self.config.hotkey_toggle or "<ctrl>+<space>"
            self._hotkey_listener = keyboard.GlobalHotKeys(
                {hotkey: lambda: self._bridge.hotkey_triggered.emit()}
            )
            self._hotkey_listener.daemon = True
            self._hotkey_listener.start()
        except Exception as exc:
            logger.info("Global hotkey registration unavailable: %s", exc)

    def _toggle_hud_visibility(self) -> None:
        if self.hud.isVisible():
            self.hud.hide()
        else:
            self.hud.focus_prompt()

    def _toggle_session(self) -> None:
        if self.engine.is_running:
            self._async.submit(self.engine.stop())
            self.hud.set_session_active(False)
        else:
            self._async.submit(self.engine.start())
            self.hud.set_session_active(True)

    def _on_mute_toggled(self, muted: bool) -> None:
        self._async.loop.call_soon_threadsafe(self.engine.set_muted, muted)

    def _on_text_submitted(self, text: str) -> None:
        if not self.engine.is_running:
            self.hud.set_session_active(True)
        self._async.submit(self.engine.send_text(text))

    def _show_confirmation(self, req: ConfirmationRequest) -> None:
        cx, bottom_y = self.hud.anchor_below_center()
        self.confirm_card.present(req, cx, bottom_y)

    def _on_confirmation_decision(self, request_id: str, approved: bool) -> None:
        self.confirmation_gate.resolve(request_id, approved)

    def _on_emergency_stop_ui(self, reason: str) -> None:
        self.confirm_card.dismiss()
        self.confirmation_gate.reject_all()
        self.engine.interrupt_current_task()
        self._async.submit(self.codex.cancel_all())
        self.hud.append_transcript(TranscriptEntry(role="system", text=f"STOPPED: {reason}"))
        self.hud.set_state(AssistantState.PAUSED)

    def _on_user_takeover(self) -> None:
        self.emergency_stop.trigger("User moved mouse — yielded control")

    def _on_task_update(self, record: TaskRecord) -> None:
        self._bridge.active_tasks_changed.emit(self.codex.active_count())
        if record.status != "running":
            self._bridge.transcript_received.emit(
                TranscriptEntry(
                    role="tool",
                    text=f"[{record.kind}:{record.task_id}] {record.status} (exit={record.exit_code})",
                )
            )

    def _handle_error(self, message: str) -> None:
        self.hud.append_transcript(TranscriptEntry(role="system", text=f"Error: {message}"))
        if not self.engine.is_running:
            self.hud.set_session_active(False)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self.hud)
        if dlg.exec():
            dlg.apply_to_config()
            self.config.save()
            self.safety_policy.policy = self.config.approval_policy
            self.codex.default_cwd = self.config.workspace_dir
            self.codex.codex_binary = self.config.codex_binary
            self.hud.append_transcript(
                TranscriptEntry(
                    role="system",
                    text=f"Saved settings (model={self.config.model}, policy={self.config.approval_policy}, dry_run={self.config.dry_run})",
                )
            )

    def run(self) -> int:
        self.input_monitor.start()
        self._start_global_hotkey()
        self.hud.show()
        self.hud.position_top_center()

        if self.config.demo_mode:
            self._toggle_session()

        code = self._qt_app.exec()
        self.shutdown()
        return code

    def quit(self) -> None:
        self.shutdown()
        self._qt_app.quit()

    def shutdown(self) -> None:
        self.input_monitor.stop()
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
        fut = self._async.submit(self.engine.stop())
        if fut is not None:
            try:
                fut.result(timeout=2.0)
            except Exception:
                pass
        self._async.stop()
        self.overlay.close()
        self.confirm_card.close()
        self.hud.close()
        if self._tray is not None:
            self._tray.hide()

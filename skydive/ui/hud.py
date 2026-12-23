"""Skydive-style floating top-center pill HUD with live transcript and Codex status drawer."""

from __future__ import annotations

import html

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from skydive.events import AssistantState, TranscriptEntry
from skydive.ui.theme import HUD_STYLESHEET, STATE_COLORS, STATE_LABELS
from skydive.ui.waveform import WaveformWidget


class SkydiveHUD(QWidget):
    """Draggable, always-on-top floating pill HUD for real-time voice & text control."""

    start_stop_session_requested = Signal()
    mute_toggled = Signal(bool)
    screen_share_toggled = Signal(bool)
    text_submitted = Signal(str)
    stop_task_requested = Signal()
    clear_annotations_requested = Signal()
    settings_requested = Signal()
    hide_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drag_offset: QPoint | None = None
        self._session_active = False
        self._muted = False
        self._screen_on = True
        self._state = AssistantState.IDLE

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setStyleSheet(HUD_STYLESHEET)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        # --- Top floating pill ---
        self._pill = QWidget(self)
        self._pill.setObjectName("HudContainer")
        pill_layout = QHBoxLayout(self._pill)
        pill_layout.setContentsMargins(12, 7, 10, 7)
        pill_layout.setSpacing(7)

        self._dot = QLabel("●", self._pill)
        self._dot.setFixedWidth(14)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill_layout.addWidget(self._dot)

        self._status_lbl = QLabel("Ready", self._pill)
        self._status_lbl.setObjectName("StatusText")
        self._status_lbl.setMinimumWidth(64)
        pill_layout.addWidget(self._status_lbl)

        self._waveform = WaveformWidget(self._pill)
        pill_layout.addWidget(self._waveform)

        self._prompt = QLineEdit(self._pill)
        self._prompt.setObjectName("PromptInput")
        self._prompt.setPlaceholderText("Speak or type a command... (Ctrl+D voice/text)")
        self._prompt.setMinimumWidth(260)
        self._prompt.returnPressed.connect(self._submit_prompt)
        pill_layout.addWidget(self._prompt, 1)

        self._task_badge = QLabel("", self._pill)
        self._task_badge.setObjectName("TaskBadge")
        self._task_badge.hide()
        pill_layout.addWidget(self._task_badge)

        self._live_btn = self._make_btn("Live", "Start/stop Gemini Live session")
        self._live_btn.clicked.connect(self.start_stop_session_requested.emit)
        pill_layout.addWidget(self._live_btn)

        self._mute_btn = self._make_btn("Mic", "Mute / unmute microphone (Ctrl+D)")
        self._mute_btn.clicked.connect(self._toggle_mute)
        pill_layout.addWidget(self._mute_btn)

        self._screen_btn = self._make_btn("Screen", "Toggle live screen streaming")
        self._screen_btn.setProperty("active", True)
        self._screen_btn.clicked.connect(self._toggle_screen)
        pill_layout.addWidget(self._screen_btn)

        self._clear_btn = self._make_btn("Clear", "Clear on-screen annotations")
        self._clear_btn.clicked.connect(self.clear_annotations_requested.emit)
        pill_layout.addWidget(self._clear_btn)

        self._stop_btn = QPushButton("Stop", self._pill)
        self._stop_btn.setObjectName("StopBtn")
        self._stop_btn.setToolTip("Emergency stop current task (Esc × 2)")
        self._stop_btn.clicked.connect(self.stop_task_requested.emit)
        pill_layout.addWidget(self._stop_btn)

        self._drawer_btn = self._make_btn("Log", "Toggle live transcript drawer")
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        pill_layout.addWidget(self._drawer_btn)

        self._settings_btn = self._make_btn("⚙", "Settings")
        self._settings_btn.clicked.connect(self.settings_requested.emit)
        pill_layout.addWidget(self._settings_btn)

        self._close_btn = self._make_btn("×", "Minimize to tray")
        self._close_btn.clicked.connect(self.hide_requested.emit)
        pill_layout.addWidget(self._close_btn)

        outer.addWidget(self._pill)

        # --- Expandable live transcript / task drawer ---
        self._drawer = QWidget(self)
        self._drawer.setObjectName("DrawerContainer")
        drawer_layout = QVBoxLayout(self._drawer)
        drawer_layout.setContentsMargins(12, 10, 12, 10)
        self._transcript = QTextEdit(self._drawer)
        self._transcript.setObjectName("TranscriptView")
        self._transcript.setReadOnly(True)
        self._transcript.setFixedHeight(170)
        drawer_layout.addWidget(self._transcript)
        self._drawer.hide()
        outer.addWidget(self._drawer)

        # Ctrl+D / Cmd+D switches between Voice and Typing just like Skydive
        self._voice_typing_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        self._voice_typing_shortcut.activated.connect(self._switch_voice_typing)

        self.set_state(AssistantState.IDLE)
        self.position_top_center()

    def _make_btn(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text, self._pill)
        btn.setProperty("class", "HudBtn")
        btn.setProperty("active", False)
        btn.setToolTip(tooltip)
        return btn

    @staticmethod
    def _set_btn_active(btn: QPushButton, active: bool) -> None:
        btn.setProperty("active", active)
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def position_top_center(self) -> None:
        self.adjustSize()
        screen = QApplication.primaryScreen()
        if screen is None:
            self.move(100, 16)
            return
        geo = screen.availableGeometry()
        x = geo.left() + (geo.width() - self.width()) // 2
        y = geo.top() + 14
        self.move(max(geo.left() + 8, x), y)

    def anchor_below_center(self) -> tuple[int, int]:
        """Return (center_x, bottom_y) in global screen coordinates for confirmation cards."""
        geo = self.frameGeometry()
        return geo.left() + geo.width() // 2, geo.bottom() + 8

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        color = STATE_COLORS.get(state, "#94A3B8")
        label = STATE_LABELS.get(state, state.value)
        self._dot.setStyleSheet(f"color: {color}; font-size: 14px;")
        self._status_lbl.setText(label)
        if state in {AssistantState.IDLE, AssistantState.PAUSED, AssistantState.ERROR}:
            self._waveform.set_idle(color)

    def set_session_active(self, active: bool) -> None:
        self._session_active = active
        self._live_btn.setText("End" if active else "Live")
        self._set_btn_active(self._live_btn, active)
        self._set_btn_active(self._mute_btn, active and not self._muted)

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        self._mute_btn.setText("Muted" if muted else "Mic")
        self._set_btn_active(self._mute_btn, self._session_active and not muted)

    def set_audio_level(self, level: float, is_output: bool = False) -> None:
        color = "#34D399" if is_output else "#38BDF8"
        self._waveform.set_level(level, color)

    def set_active_tasks_count(self, count: int) -> None:
        if count > 0:
            self._task_badge.setText(f"Codex: {count}")
            self._task_badge.show()
        else:
            self._task_badge.hide()

    def append_transcript(self, entry: TranscriptEntry) -> None:
        colors = {
            "user": "#7DD3FC",
            "assistant": "#6EE7B7",
            "tool": "#FCD34D",
            "system": "#94A3B8",
        }
        prefixes = {
            "user": "You",
            "assistant": "Skydive",
            "tool": "Action",
            "system": "System",
        }
        c = colors.get(entry.role, "#E2E8F0")
        p = prefixes.get(entry.role, entry.role)
        safe = html.escape(entry.text)
        self._transcript.append(
            f'<span style="color:{c}; font-weight:600;">{p}:</span> '
            f'<span style="color:#F1F5F9;">{safe}</span>'
        )
        sb = self._transcript.verticalScrollBar()
        sb.setValue(sb.maximum())

    def focus_prompt(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self._prompt.setFocus()

    def _submit_prompt(self) -> None:
        text = self._prompt.text().strip()
        if not text:
            return
        self._prompt.clear()
        self.text_submitted.emit(text)

    def _toggle_mute(self) -> None:
        self.set_muted(not self._muted)
        self.mute_toggled.emit(self._muted)

    def _toggle_screen(self) -> None:
        self._screen_on = not self._screen_on
        self._set_btn_active(self._screen_btn, self._screen_on)
        self.screen_share_toggled.emit(self._screen_on)

    def _toggle_drawer(self) -> None:
        show = not self._drawer.isVisible()
        self._drawer.setVisible(show)
        self._set_btn_active(self._drawer_btn, show)
        self.adjustSize()

    def _switch_voice_typing(self) -> None:
        """Toggle between typing (muted) and voice listening (unmuted)."""
        if self._prompt.hasFocus() and self._muted:
            self.set_muted(False)
            self.mute_toggled.emit(False)
            self._prompt.clearFocus()
        else:
            self.set_muted(True)
            self.mute_toggled.emit(True)
            self._prompt.setFocus()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        event.accept()

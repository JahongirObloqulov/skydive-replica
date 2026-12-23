"""Real-time audio waveform visualizer widget for the floating HUD."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


class WaveformWidget(QWidget):
    """Compact 9-bar reactive waveform driven by mic/speaker RMS levels."""

    def __init__(self, parent: QWidget | None = None, bars: int = 9) -> None:
        super().__init__(parent)
        self._bars = bars
        self._target_level = 0.0
        self._smooth_level = 0.0
        self._color = QColor("#38BDF8")
        self._active = False
        self.setFixedSize(46, 22)

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_level(self, level: float, color_hex: str | None = None) -> None:
        self._target_level = max(0.0, min(1.0, float(level)))
        if color_hex:
            self._color = QColor(color_hex)
        self._active = self._target_level > 0.02

    def set_idle(self, color_hex: str = "#64748B") -> None:
        self._target_level = 0.0
        self._color = QColor(color_hex)
        self._active = False

    def _tick(self) -> None:
        self._smooth_level = self._smooth_level * 0.65 + self._target_level * 0.35
        if self._smooth_level > 0.005 or self._active:
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)

        w = self.width()
        h = self.height()
        gap = 2.0
        bar_w = max(2.0, (w - gap * (self._bars - 1)) / self._bars)
        now = time.monotonic() * 8.0
        center = (self._bars - 1) / 2.0

        painter.setBrush(self._color)
        for i in range(self._bars):
            dist = abs(i - center) / max(1.0, center)
            envelope = max(0.25, 1.0 - 0.65 * dist)
            wave = 0.5 + 0.5 * math.sin(now + i * 0.85)
            amp = max(0.14, min(1.0, self._smooth_level * envelope * (0.55 + 0.75 * wave)))
            bar_h = max(3.0, amp * (h - 4.0))
            x = i * (bar_w + gap)
            y = (h - bar_h) / 2.0
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), bar_w / 2.0, bar_w / 2.0)

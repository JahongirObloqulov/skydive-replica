"""Full-screen transparent click-through overlay for Skydive annotations and AI cursor ripples."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

from skydive.events import AnnotationItem


@dataclass
class _TimedAnnotation:
    item: AnnotationItem
    created_at: float


class AnnotationOverlay(QWidget):
    """Click-through transparent canvas drawn directly over the active desktop screen."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )

        self._items: dict[str, _TimedAnnotation] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS only while active annotations exist
        self._timer.timeout.connect(self._tick)

        self.sync_to_primary_screen()

    def sync_to_primary_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        else:
            self.setGeometry(0, 0, 1920, 1080)

    def add_annotation(self, item: AnnotationItem) -> None:
        self._items[item.id] = _TimedAnnotation(item=item, created_at=time.monotonic())
        if not self._timer.isActive():
            self._timer.start()
        if not self.isVisible():
            self.show()
        self.update()

    def add_cursor_ripple(self, x_norm: int, y_norm: int, label: str = "") -> None:
        item = AnnotationItem(
            id=f"ripple-{int(time.monotonic() * 1000)}",
            kind="ripple",
            x=x_norm,
            y=y_norm,
            label=label,
            color="#F59E0B",
            duration_sec=1.1,
        )
        self.add_annotation(item)

    def clear_annotations(self, annotation_id: str | None = None) -> None:
        if annotation_id:
            self._items.pop(annotation_id, None)
        else:
            self._items.clear()
        if not self._items:
            self._timer.stop()
        self.update()

    @property
    def active_count(self) -> int:
        return len(self._items)

    def _tick(self) -> None:
        now = time.monotonic()
        expired = [
            key
            for key, timed in self._items.items()
            if timed.item.duration_sec > 0 and (now - timed.created_at) >= timed.item.duration_sec
        ]
        for key in expired:
            self._items.pop(key, None)
        if not self._items:
            self._timer.stop()
        self.update()

    def _norm_to_local(self, x_norm: int, y_norm: int) -> QPointF:
        nx = max(0, min(1000, int(x_norm))) / 1000.0
        ny = max(0, min(1000, int(y_norm))) / 1000.0
        return QPointF(nx * self.width(), ny * self.height())

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._items:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()

        for timed in list(self._items.values()):
            item = timed.item
            age = max(0.0, now - timed.created_at)
            alpha_scale = 1.0
            if item.duration_sec > 0:
                remaining = item.duration_sec - age
                if remaining < 0.35:
                    alpha_scale = max(0.0, remaining / 0.35)

            base_color = QColor(item.color or "#38BDF8")
            if not base_color.isValid():
                base_color = QColor("#38BDF8")

            if item.kind == "box":
                self._draw_box(painter, item, base_color, alpha_scale)
            elif item.kind == "arrow":
                self._draw_arrow(painter, item, base_color, alpha_scale)
            elif item.kind == "callout":
                self._draw_callout(painter, item, base_color, alpha_scale)
            elif item.kind == "ripple":
                self._draw_ripple(painter, item, base_color, age, alpha_scale)

    def _draw_box(
        self, painter: QPainter, item: AnnotationItem, color: QColor, alpha: float
    ) -> None:
        p1 = self._norm_to_local(item.x, item.y)
        p2 = self._norm_to_local(
            item.x2 if item.x2 != item.x else min(1000, item.x + 120),
            item.y2 if item.y2 != item.y else min(1000, item.y + 80),
        )
        rect = QRectF(p1, p2).normalized()

        fill = QColor(color)
        fill.setAlpha(int(42 * alpha))
        stroke = QColor(color)
        stroke.setAlpha(int(235 * alpha))

        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(stroke, 3.0))
        painter.drawRoundedRect(rect, 10.0, 10.0)

        if item.label:
            label_y = rect.top() - 32.0 if rect.top() > 40.0 else rect.bottom() + 8.0
            self._draw_label_pill(painter, QPointF(rect.left(), label_y), item.label, color, alpha)

    def _draw_arrow(
        self, painter: QPainter, item: AnnotationItem, color: QColor, alpha: float
    ) -> None:
        p1 = self._norm_to_local(item.x, item.y)
        p2 = self._norm_to_local(
            item.x2 if (item.x2 or item.y2) else min(1000, item.x + 80),
            item.y2 if (item.x2 or item.y2) else min(1000, item.y + 80),
        )
        stroke = QColor(color)
        stroke.setAlpha(int(240 * alpha))
        painter.setPen(QPen(stroke, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(p1, p2)

        # Arrowhead
        angle = math.atan2(p2.y() - p1.y(), p2.x() - p1.x())
        head_len = 16.0
        a1 = angle + math.radians(150)
        a2 = angle - math.radians(150)
        poly = QPolygonF(
            [
                p2,
                QPointF(p2.x() + head_len * math.cos(a1), p2.y() + head_len * math.sin(a1)),
                QPointF(p2.x() + head_len * math.cos(a2), p2.y() + head_len * math.sin(a2)),
            ]
        )
        painter.setBrush(QBrush(stroke))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(poly)

        if item.label:
            self._draw_label_pill(painter, QPointF(p1.x() - 10, p1.y() - 34), item.label, color, alpha)

    def _draw_callout(
        self, painter: QPainter, item: AnnotationItem, color: QColor, alpha: float
    ) -> None:
        pt = self._norm_to_local(item.x, item.y)
        text = item.label or "Note"
        self._draw_label_pill(painter, pt, text, color, alpha)

    def _draw_ripple(
        self,
        painter: QPainter,
        item: AnnotationItem,
        color: QColor,
        age: float,
        alpha: float,
    ) -> None:
        pt = self._norm_to_local(item.x, item.y)
        progress = min(1.0, age / max(0.2, item.duration_sec or 1.0))
        radius = 10.0 + progress * 38.0

        ring = QColor(color)
        ring.setAlpha(int(230 * (1.0 - progress) * alpha))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ring, 3.0))
        painter.drawEllipse(pt, radius, radius)

        dot = QColor(color)
        dot.setAlpha(int(230 * alpha))
        painter.setBrush(QBrush(dot))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(pt, 5.5, 5.5)

        if item.label:
            self._draw_label_pill(painter, QPointF(pt.x() + 14, pt.y() - 16), item.label, color, alpha)

    def _draw_label_pill(
        self,
        painter: QPainter,
        origin: QPointF,
        text: str,
        accent: QColor,
        alpha: float,
    ) -> None:
        font = QFont("Sans Serif", 10, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(text)
        th = fm.height()

        pad_x, pad_y = 11.0, 5.0
        w = tw + pad_x * 2 + 6.0
        h = th + pad_y * 2
        x = max(8.0, min(self.width() - w - 8.0, origin.x()))
        y = max(8.0, min(self.height() - h - 8.0, origin.y()))
        rect = QRectF(x, y, w, h)

        bg = QColor(15, 23, 42, int(232 * alpha))
        border = QColor(accent)
        border.setAlpha(int(210 * alpha))
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(border, 1.5))
        painter.drawRoundedRect(rect, 9.0, 9.0)

        bar = QRectF(x + 4.0, y + 4.0, 3.5, h - 8.0)
        painter.setBrush(QBrush(border))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(bar, 2.0, 2.0)

        txt_color = QColor(248, 250, 252, int(250 * alpha))
        painter.setPen(txt_color)
        painter.drawText(
            QRectF(x + pad_x + 4.0, y, tw + 4.0, h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )

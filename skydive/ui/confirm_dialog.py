"""Floating safety confirmation card shown before sensitive desktop/terminal actions."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from skydive.events import ConfirmationRequest
from skydive.ui.theme import CONFIRM_CARD_STYLESHEET


class ConfirmationCard(QWidget):
    """Non-blocking always-on-top approval card positioned below the HUD."""

    decision_made = Signal(str, bool)  # (request_id, approved)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._current_id: str | None = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setFixedWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        card = QWidget(self)
        card.setObjectName("ConfirmCard")
        card.setStyleSheet(CONFIRM_CARD_STYLESHEET)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self._title_lbl = QLabel("Approve action?", card)
        self._title_lbl.setObjectName("ConfirmTitle")
        layout.addWidget(self._title_lbl)

        self._summary_lbl = QLabel("", card)
        self._summary_lbl.setObjectName("ConfirmSummary")
        self._summary_lbl.setWordWrap(True)
        layout.addWidget(self._summary_lbl)

        self._reason_lbl = QLabel("", card)
        self._reason_lbl.setObjectName("ConfirmReason")
        self._reason_lbl.setWordWrap(True)
        layout.addWidget(self._reason_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self._reject_btn = QPushButton("Reject (Esc)", card)
        self._reject_btn.setObjectName("RejectBtn")
        self._reject_btn.clicked.connect(self._on_reject)
        btn_row.addWidget(self._reject_btn)

        self._approve_btn = QPushButton("Approve", card)
        self._approve_btn.setObjectName("ApproveBtn")
        self._approve_btn.clicked.connect(self._on_approve)
        btn_row.addWidget(self._approve_btn)

        layout.addLayout(btn_row)
        root.addWidget(card)

    def present(self, req: ConfirmationRequest, anchor_x: int, anchor_y: int) -> None:
        self._current_id = req.request_id
        self._title_lbl.setText(f"⚠  {req.title}")
        self._summary_lbl.setText(req.summary)
        self._reason_lbl.setText(req.risk_reason)
        self.adjustSize()
        self.move(max(12, anchor_x - self.width() // 2), max(12, anchor_y))
        self.show()
        self.raise_()

    def dismiss(self) -> None:
        self._current_id = None
        self.hide()

    def _on_approve(self) -> None:
        if self._current_id:
            rid = self._current_id
            self.dismiss()
            self.decision_made.emit(rid, True)

    def _on_reject(self) -> None:
        if self._current_id:
            rid = self._current_id
            self.dismiss()
            self.decision_made.emit(rid, False)

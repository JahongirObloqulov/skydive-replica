"""Visual design tokens and QSS stylesheets for the Skydive Replica HUD."""

from __future__ import annotations

from skydive.events import AssistantState

STATE_COLORS: dict[AssistantState, str] = {
    AssistantState.IDLE: "#94A3B8",
    AssistantState.CONNECTING: "#A78BFA",
    AssistantState.LISTENING: "#38BDF8",
    AssistantState.THINKING: "#818CF8",
    AssistantState.SPEAKING: "#34D399",
    AssistantState.ACTING: "#F59E0B",
    AssistantState.WAITING_APPROVAL: "#FB7185",
    AssistantState.PAUSED: "#FBBF24",
    AssistantState.ERROR: "#F43F5E",
}

STATE_LABELS: dict[AssistantState, str] = {
    AssistantState.IDLE: "Ready",
    AssistantState.CONNECTING: "Connecting...",
    AssistantState.LISTENING: "Listening",
    AssistantState.THINKING: "Thinking",
    AssistantState.SPEAKING: "Speaking",
    AssistantState.ACTING: "Acting",
    AssistantState.WAITING_APPROVAL: "Approve?",
    AssistantState.PAUSED: "Paused",
    AssistantState.ERROR: "Error",
}

HUD_STYLESHEET = """
QWidget#HudContainer {
    background-color: rgba(15, 23, 42, 232);
    border: 1px solid rgba(148, 163, 184, 70);
    border-radius: 22px;
}

QWidget#DrawerContainer {
    background-color: rgba(15, 23, 42, 238);
    border: 1px solid rgba(148, 163, 184, 65);
    border-radius: 16px;
}

QLabel#StatusText {
    color: #E2E8F0;
    font-size: 12px;
    font-weight: 600;
    padding-right: 4px;
}

QLabel#TaskBadge {
    background-color: rgba(56, 189, 248, 40);
    color: #7DD3FC;
    border: 1px solid rgba(56, 189, 248, 90);
    border-radius: 9px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}

QLineEdit#PromptInput {
    background-color: rgba(30, 41, 59, 210);
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 60);
    border-radius: 13px;
    padding: 5px 12px;
    font-size: 13px;
    selection-background-color: #0284C7;
}

QLineEdit#PromptInput:focus {
    border: 1px solid #38BDF8;
}

QPushButton.HudBtn {
    background-color: rgba(30, 41, 59, 200);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 55);
    border-radius: 13px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton.HudBtn:hover {
    background-color: rgba(51, 65, 85, 230);
    border-color: rgba(148, 163, 184, 120);
}

QPushButton.HudBtn[active="true"] {
    background-color: rgba(14, 165, 233, 210);
    color: #FFFFFF;
    border-color: #38BDF8;
}

QPushButton#StopBtn {
    background-color: rgba(225, 29, 72, 210);
    color: #FFFFFF;
    border: 1px solid rgba(251, 113, 133, 140);
    border-radius: 13px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#StopBtn:hover {
    background-color: rgba(244, 63, 94, 240);
}

QTextEdit#TranscriptView {
    background-color: transparent;
    color: #E2E8F0;
    border: none;
    font-size: 12px;
}
"""

CONFIRM_CARD_STYLESHEET = """
QWidget#ConfirmCard {
    background-color: rgba(15, 23, 42, 244);
    border: 1.5px solid rgba(251, 113, 133, 180);
    border-radius: 16px;
}

QLabel#ConfirmTitle {
    color: #FFE4E6;
    font-size: 14px;
    font-weight: 700;
}

QLabel#ConfirmSummary {
    color: #F8FAFC;
    background-color: rgba(30, 41, 59, 220);
    border: 1px solid rgba(148, 163, 184, 55);
    border-radius: 8px;
    padding: 8px 10px;
    font-family: monospace;
    font-size: 12px;
}

QLabel#ConfirmReason {
    color: #FDA4AF;
    font-size: 12px;
}

QPushButton#ApproveBtn {
    background-color: #10B981;
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 7px 16px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#ApproveBtn:hover {
    background-color: #059669;
}

QPushButton#RejectBtn {
    background-color: rgba(51, 65, 85, 220);
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 80);
    border-radius: 10px;
    padding: 7px 16px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#RejectBtn:hover {
    background-color: rgba(225, 29, 72, 210);
}
"""

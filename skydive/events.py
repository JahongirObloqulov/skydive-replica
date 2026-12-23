"""Typed event payloads and thread-safe bridge between asyncio engine and Qt UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class AssistantState(str, Enum):
    """High-level lifecycle states shown in the floating HUD."""

    IDLE = "idle"
    CONNECTING = "connecting"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ACTING = "acting"
    WAITING_APPROVAL = "waiting_approval"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class AnnotationItem:
    """Visual overlay element drawn on top of the desktop screen."""

    id: str
    kind: str  # "box" | "arrow" | "callout" | "ripple"
    x: int  # normalized 0..1000
    y: int  # normalized 0..1000
    x2: int = 0  # normalized 0..1000 (box bottom-right or arrow head)
    y2: int = 0  # normalized 0..1000
    label: str = ""
    color: str = "#38BDF8"
    duration_sec: float = 0.0  # 0 = persistent until cleared


@dataclass
class ConfirmationRequest:
    """Safety approval request shown before a sensitive action executes."""

    request_id: str
    tool_name: str
    title: str
    summary: str
    risk_reason: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class TranscriptEntry:
    """Single user, assistant, or system/tool line in the live HUD drawer."""

    role: str  # "user" | "assistant" | "tool" | "system"
    text: str
    is_final: bool = True

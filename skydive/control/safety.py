"""Safety guardrails: policy classification, Esc×2 kill switch, user takeover, confirmations."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import uuid
from typing import Any, Callable

from skydive.config import ApprovalPolicy
from skydive.events import ConfirmationRequest

logger = logging.getLogger(__name__)

READ_ONLY_TOOLS = frozenset(
    {
        "get_screen_info",
        "draw_annotation",
        "clear_annotations",
        "wait",
        "list_background_tasks",
        "get_task_output",
    }
)

RISKY_HOTKEYS = frozenset(
    {
        ("command", "q"),
        ("cmd", "q"),
        ("alt", "f4"),
        ("command", "w"),
        ("cmd", "w"),
        ("ctrl", "w"),
        ("command", "backspace"),
        ("shift", "delete"),
        ("ctrl", "alt", "delete"),
        ("command", "shift", "delete"),
    }
)

CATASTROPHIC_CMD_PATTERNS = [
    re.compile(r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r|-rf|-fr)\b", re.I),
    re.compile(r"\b(mkfs|dd\s+if=|format\s+[a-z]:|diskpart)\b", re.I),
    re.compile(r"\b(shutdown|reboot|poweroff|halt)\b", re.I),
    re.compile(r"\bsudo\b", re.I),
    re.compile(r"curl\s+.*\|\s*(sh|bash|zsh)", re.I),
    re.compile(r"wget\s+.*\|\s*(sh|bash|zsh)", re.I),
]

RISKY_CMD_PATTERNS = [
    re.compile(r"\b(rm|rmdir|del|erase|unlink|mv|chmod|chown|kill|pkill|killall)\b", re.I),
    re.compile(r"\bgit\s+(push|reset\s+--hard|clean|checkout\s+--|branch\s+-D)\b", re.I),
    re.compile(r"\b(pip|npm|brew|apt|apt-get|winget)\s+(install|uninstall|remove)\b", re.I),
    re.compile(r"\b(docker\s+(rm|rmi|system\s+prune))\b", re.I),
    re.compile(r">\s*/", re.I),
]

SAFE_READ_ONLY_CMDS = re.compile(
    r"^\s*(ls|dir|pwd|cat|head|tail|grep|rg|find|git\s+(status|log|diff|branch|show)|"
    r"echo|which|where|whoami|uname|python3?\s+--version|node\s+--version|"
    r"pytest|npm\s+test|cargo\s+test|go\s+test)\b",
    re.I,
)


class SafetyPolicy:
    """Evaluates whether a tool call requires explicit user approval."""

    def __init__(self, policy: ApprovalPolicy = "ask_risky") -> None:
        self.policy: ApprovalPolicy = policy

    def evaluate(self, tool_name: str, args: dict[str, Any]) -> tuple[bool, str]:
        """Return (requires_confirmation, human_readable_reason)."""
        if tool_name in READ_ONLY_TOOLS:
            return False, ""

        # Explicit confirmation flag from the model always triggers a prompt
        if bool(args.get("requires_confirmation", False)):
            return True, "Model marked this action as sensitive (sending/deleting/submitting)."

        # Check catastrophic commands even under 'auto'
        if tool_name == "run_terminal_command":
            cmd = str(args.get("command", "")).strip()
            for pat in CATASTROPHIC_CMD_PATTERNS:
                if pat.search(cmd):
                    return True, f"Potentially destructive shell command detected: {cmd}"

        if self.policy == "auto":
            return False, ""

        if self.policy == "ask_all":
            return True, f"Approval policy is 'ask_all' for tool '{tool_name}'."

        # Default policy: 'ask_risky'
        if tool_name == "hotkey":
            keys = tuple(str(k).strip().lower() for k in args.get("keys", []))
            if keys in RISKY_HOTKEYS:
                return True, f"Potentially disruptive keyboard shortcut: {'+'.join(keys)}"
            return False, ""

        if tool_name == "run_terminal_command":
            cmd = str(args.get("command", "")).strip()
            if SAFE_READ_ONLY_CMDS.match(cmd) and not any(p.search(cmd) for p in RISKY_CMD_PATTERNS):
                return False, ""
            return True, f"Shell command modifies state or is not in read-only allowlist: {cmd}"

        if tool_name == "run_codex_task":
            return True, "Codex task can edit workspace files and execute commands."

        return False, ""


class EmergencyStop:
    """Thread-safe emergency stop flag triggered by Esc×2 or the HUD Stop button."""

    def __init__(self, on_trigger: Callable[[str], None] | None = None) -> None:
        self._event = threading.Event()
        self._reason: str = ""
        self._lock = threading.Lock()
        self._on_trigger = on_trigger

    @property
    def is_triggered(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def trigger(self, reason: str = "User stopped task") -> None:
        with self._lock:
            self._reason = reason
            already = self._event.is_set()
            self._event.set()
        if not already and self._on_trigger:
            try:
                self._on_trigger(reason)
            except Exception:
                logger.exception("Error in emergency stop callback")

    def reset(self) -> None:
        with self._lock:
            self._reason = ""
            self._event.clear()


class ConfirmationGate:
    """Async approval gate bridging the Live engine and the Qt Confirmation Card."""

    def __init__(
        self,
        on_request: Callable[[ConfirmationRequest], None] | None = None,
        timeout_sec: float = 60.0,
    ) -> None:
        self._on_request = on_request
        self.timeout_sec = timeout_sec
        self._pending: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future[bool]]] = {}
        self._lock = threading.Lock()

    async def request_approval(
        self,
        tool_name: str,
        title: str,
        summary: str,
        risk_reason: str,
        arguments: dict[str, Any],
    ) -> bool:
        """Emit a ConfirmationRequest to the UI and await Approve / Reject."""
        loop = asyncio.get_running_loop()
        req_id = uuid.uuid4().hex[:10]
        fut: asyncio.Future[bool] = loop.create_future()

        with self._lock:
            self._pending[req_id] = (loop, fut)

        req = ConfirmationRequest(
            request_id=req_id,
            tool_name=tool_name,
            title=title,
            summary=summary,
            risk_reason=risk_reason,
            arguments=arguments,
        )

        if self._on_request:
            self._on_request(req)
        else:
            # No UI attached -> default deny for safety
            self.resolve(req_id, False)

        try:
            return await asyncio.wait_for(fut, timeout=self.timeout_sec)
        except asyncio.TimeoutError:
            return False
        finally:
            with self._lock:
                self._pending.pop(req_id, None)

    def resolve(self, request_id: str, approved: bool) -> bool:
        """Resolve a pending approval request from any thread (e.g. Qt UI thread)."""
        with self._lock:
            entry = self._pending.pop(request_id, None)
        if not entry:
            return False
        loop, fut = entry

        def _set() -> None:
            if not fut.done():
                fut.set_result(approved)

        try:
            loop.call_soon_threadsafe(_set)
            return True
        except RuntimeError:
            return False

    def reject_all(self) -> None:
        """Immediately reject all pending approval requests (called on EmergencyStop)."""
        with self._lock:
            items = list(self._pending.values())
            self._pending.clear()
        for loop, fut in items:
            def _cancel(f=fut) -> None:
                if not f.done():
                    f.set_result(False)

            try:
                loop.call_soon_threadsafe(_cancel)
            except RuntimeError:
                pass


class UserInputMonitor:
    """Listens globally for Esc×2 emergency stop and manual user mouse takeover."""

    def __init__(
        self,
        emergency_stop: EmergencyStop,
        on_user_takeover: Callable[[], None] | None = None,
        double_esc_window_sec: float = 1.0,
        takeover_px_threshold: int = 45,
    ) -> None:
        self.emergency_stop = emergency_stop
        self._on_user_takeover = on_user_takeover
        self.double_esc_window_sec = double_esc_window_sec
        self.takeover_px_threshold = takeover_px_threshold

        self._last_esc_at: float = 0.0
        self._agent_acting: bool = False
        self._ignore_mouse_until: float = 0.0
        self._last_mouse_pos: tuple[int, int] | None = None
        self._kb_listener = None
        self._mouse_listener = None

    def set_agent_acting(self, acting: bool) -> None:
        self._agent_acting = acting
        if not acting:
            self._last_mouse_pos = None

    def mark_synthetic_input(self, duration_sec: float = 0.6) -> None:
        """Suppress takeover detection briefly while Skydive itself moves the pointer."""
        self._ignore_mouse_until = max(
            self._ignore_mouse_until, time.monotonic() + duration_sec
        )

    def handle_esc_press(self, now: float | None = None) -> bool:
        """Pure logic for double-Esc detection (easily unit-testable). Returns True if triggered."""
        t = time.monotonic() if now is None else now
        if self._last_esc_at > 0.0 and (t - self._last_esc_at) <= self.double_esc_window_sec:
            self._last_esc_at = 0.0
            self.emergency_stop.trigger("Double-Esc kill switch activated")
            return True
        self._last_esc_at = t
        return False

    def start(self) -> bool:
        """Start global keyboard/mouse listeners (fails softly on headless systems)."""
        try:
            from pynput import keyboard, mouse
        except Exception as exc:
            logger.info("Global input monitor unavailable: %s", exc)
            return False

        def _on_key_press(key) -> None:
            if key == keyboard.Key.esc:
                self.handle_esc_press()

        def _on_mouse_move(x: int, y: int) -> None:
            if not self._agent_acting:
                return
            if time.monotonic() < self._ignore_mouse_until:
                self._last_mouse_pos = (x, y)
                return
            if self._last_mouse_pos is not None:
                dx = x - self._last_mouse_pos[0]
                dy = y - self._last_mouse_pos[1]
                if (dx * dx + dy * dy) ** 0.5 >= self.takeover_px_threshold:
                    self._agent_acting = False
                    if self._on_user_takeover:
                        self._on_user_takeover()
            self._last_mouse_pos = (x, y)

        try:
            self._kb_listener = keyboard.Listener(on_press=_on_key_press)
            self._kb_listener.daemon = True
            self._kb_listener.start()

            self._mouse_listener = mouse.Listener(on_move=_on_mouse_move)
            self._mouse_listener.daemon = True
            self._mouse_listener.start()
            return True
        except Exception as exc:
            logger.info("Could not attach OS input hooks: %s", exc)
            self.stop()
            return False

    def stop(self) -> None:
        for listener in (self._kb_listener, self._mouse_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._kb_listener = None
        self._mouse_listener = None

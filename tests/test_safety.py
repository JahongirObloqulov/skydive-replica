"""Tests for SafetyPolicy, Esc×2 EmergencyStop, and ConfirmationGate."""

import asyncio

import pytest

from skydive.control.safety import (
    ConfirmationGate,
    EmergencyStop,
    SafetyPolicy,
    UserInputMonitor,
)


def test_safety_policy_ask_risky() -> None:
    policy = SafetyPolicy("ask_risky")

    # Read-only tools never prompt
    assert policy.evaluate("draw_annotation", {"kind": "box", "x": 10, "y": 10})[0] is False
    assert policy.evaluate("get_screen_info", {})[0] is False

    # Normal click does not prompt unless model flags requires_confirmation
    assert policy.evaluate("click", {"x": 500, "y": 500})[0] is False
    assert (
        policy.evaluate("click", {"x": 500, "y": 500, "requires_confirmation": True})[0]
        is True
    )

    # Risky hotkeys prompt; safe copy hotkey does not
    assert policy.evaluate("hotkey", {"keys": ["ctrl", "c"]})[0] is False
    assert policy.evaluate("hotkey", {"keys": ["cmd", "q"]})[0] is True
    assert policy.evaluate("hotkey", {"keys": ["alt", "f4"]})[0] is True

    # Read-only terminal commands allowed; destructive ones prompt
    assert policy.evaluate("run_terminal_command", {"command": "git status"})[0] is False
    assert policy.evaluate("run_terminal_command", {"command": "rm -rf /tmp/foo"})[0] is True
    assert policy.evaluate("run_codex_task", {"prompt": "fix bug"})[0] is True


def test_safety_policy_auto_still_blocks_catastrophic() -> None:
    policy = SafetyPolicy("auto")
    assert policy.evaluate("run_terminal_command", {"command": "touch a.txt"})[0] is False
    assert policy.evaluate("run_terminal_command", {"command": "sudo rm -rf /"})[0] is True


def test_double_esc_kill_switch() -> None:
    reasons: list[str] = []
    estop = EmergencyStop(on_trigger=reasons.append)
    monitor = UserInputMonitor(emergency_stop=estop, double_esc_window_sec=1.0)

    # Single Esc does not trigger
    assert monitor.handle_esc_press(now=10.0) is False
    assert estop.is_triggered is False

    # Second Esc > 1s later does not trigger
    assert monitor.handle_esc_press(now=11.5) is False
    assert estop.is_triggered is False

    # Second Esc within 1s triggers emergency stop
    assert monitor.handle_esc_press(now=12.1) is True
    assert estop.is_triggered is True
    assert len(reasons) == 1


@pytest.mark.asyncio
async def test_confirmation_gate_approve_and_reject() -> None:
    seen = []

    def _on_req(req) -> None:
        seen.append(req)

    gate = ConfirmationGate(on_request=_on_req, timeout_sec=5.0)

    async def _approve_soon() -> None:
        await asyncio.sleep(0.02)
        gate.resolve(seen[-1].request_id, True)

    t = asyncio.create_task(_approve_soon())
    ok = await gate.request_approval("run_codex_task", "Approve?", "codex", "risk", {})
    await t
    assert ok is True

    async def _reject_all_soon() -> None:
        await asyncio.sleep(0.02)
        gate.reject_all()

    t2 = asyncio.create_task(_reject_all_soon())
    ok2 = await gate.request_approval("run_codex_task", "Approve?", "codex", "risk", {})
    await t2
    assert ok2 is False

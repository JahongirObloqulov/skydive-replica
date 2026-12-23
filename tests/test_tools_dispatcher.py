"""Tests for Gemini Live tool declarations, LiveConnectConfig, and ToolDispatcher."""

import asyncio
from pathlib import Path

import pytest

from skydive.audio.stream import AudioIO
from skydive.codex.runner import CodexRunner
from skydive.config import SkydiveConfig
from skydive.control.computer import ComputerController
from skydive.control.safety import ConfirmationGate, EmergencyStop, SafetyPolicy
from skydive.events import AnnotationItem
from skydive.live.client import GeminiLiveEngine
from skydive.live.tools import ToolDispatcher, build_tool_declarations
from skydive.screen.capture import ScreenCapture


def test_tool_declarations_and_live_config_validate() -> None:
    tools = build_tool_declarations()
    assert len(tools) == 1
    names = {fd.name for fd in tools[0].function_declarations}
    assert {
        "click",
        "type_text",
        "hotkey",
        "draw_annotation",
        "clear_annotations",
        "run_terminal_command",
        "run_codex_task",
        "list_background_tasks",
    }.issubset(names)

    cfg = SkydiveConfig(model="gemini-live-1", voice="Kore", dry_run=True)
    screen = ScreenCapture()
    estop = EmergencyStop()
    dispatcher = ToolDispatcher(
        computer=ComputerController(cfg, screen, estop),
        codex=CodexRunner(),
        safety_policy=SafetyPolicy("ask_risky"),
        confirmation_gate=ConfirmationGate(),
        emergency_stop=estop,
    )
    engine = GeminiLiveEngine(cfg, screen, AudioIO(), dispatcher, estop)
    live_cfg = engine._build_live_config()
    assert live_cfg.response_modalities == ["AUDIO"]
    assert live_cfg.output_audio_transcription is not None
    assert live_cfg.input_audio_transcription is not None


@pytest.mark.asyncio
async def test_dispatcher_dry_run_click_annotations_and_safety(tmp_path: Path) -> None:
    cfg = SkydiveConfig(dry_run=True, approval_policy="ask_risky")
    screen = ScreenCapture()
    estop = EmergencyStop()
    annotations: list[AnnotationItem] = []
    cleared: list[str | None] = []
    pending_reqs = []

    gate = ConfirmationGate(on_request=pending_reqs.append, timeout_sec=5.0)
    dispatcher = ToolDispatcher(
        computer=ComputerController(cfg, screen, estop),
        codex=CodexRunner(default_cwd=str(tmp_path)),
        safety_policy=SafetyPolicy("ask_risky"),
        confirmation_gate=gate,
        emergency_stop=estop,
        on_add_annotation=annotations.append,
        on_clear_annotations=cleared.append,
    )

    # Dry-run click
    click_res = await dispatcher.execute("click", {"x": 500, "y": 500, "label": "Save"})
    assert click_res["ok"] is True
    assert click_res["dry_run"] is True

    # Draw + clear annotation
    ann_res = await dispatcher.execute(
        "draw_annotation",
        {"kind": "arrow", "x": 100, "y": 100, "x2": 300, "y2": 300, "label": "Click here"},
    )
    assert ann_res["ok"] is True
    assert len(annotations) == 1
    assert annotations[0].label == "Click here"

    await dispatcher.execute("clear_annotations", {})
    assert cleared == [None]

    # Risky action rejected by user
    async def _reject_soon() -> None:
        await asyncio.sleep(0.02)
        gate.resolve(pending_reqs[-1].request_id, False)

    t = asyncio.create_task(_reject_soon())
    rej = await dispatcher.execute("hotkey", {"keys": ["cmd", "q"]})
    await t
    assert rej["ok"] is False
    assert rej["rejected_by_user"] is True

    # Emergency stop blocks subsequent actions
    estop.trigger("Esc×2")
    blocked = await dispatcher.execute("click", {"x": 200, "y": 200})
    assert blocked["ok"] is False
    assert blocked["stopped"] is True

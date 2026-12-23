"""Gemini Live tool declarations and safety-gated async ToolDispatcher."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Callable

from google.genai import types

from skydive.codex.runner import CodexRunner
from skydive.control.computer import ComputerController
from skydive.control.safety import (
    ConfirmationGate,
    EmergencyStop,
    SafetyPolicy,
    UserInputMonitor,
)
from skydive.events import AnnotationItem, AssistantState

logger = logging.getLogger(__name__)


def build_tool_declarations() -> list[types.Tool]:
    """Build Gemini Live FunctionDeclarations for computer use, overlay, and Codex."""
    declarations = [
        types.FunctionDeclaration(
            name="get_screen_info",
            description=(
                "Get active monitor dimensions, operating system, and current cursor "
                "position in normalized 0..1000 coordinates."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {},
            },
        ),
        types.FunctionDeclaration(
            name="click",
            description=(
                "Click at normalized screen coordinates (x, y) where x and y are integers "
                "from 0 to 1000 (0,0 is top-left; 1000,1000 is bottom-right)."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                        "default": "left",
                    },
                    "clicks": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 3,
                        "default": 1,
                    },
                    "label": {
                        "type": "string",
                        "description": "Short label describing the UI element being clicked.",
                    },
                    "requires_confirmation": {
                        "type": "boolean",
                        "description": (
                            "Set true before clicking destructive, financial, or send/publish buttons."
                        ),
                        "default": False,
                    },
                },
                "required": ["x", "y"],
            },
        ),
        types.FunctionDeclaration(
            name="move_mouse",
            description="Move the mouse pointer to normalized coordinates (x, y) in 0..1000.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                },
                "required": ["x", "y"],
            },
        ),
        types.FunctionDeclaration(
            name="drag",
            description="Drag the mouse from (start_x, start_y) to (end_x, end_y) in 0..1000 coordinates.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "start_y": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "end_x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "end_y": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
                },
                "required": ["start_x", "start_y", "end_x", "end_y"],
            },
        ),
        types.FunctionDeclaration(
            name="type_text",
            description="Type text into the currently focused input field.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean", "default": False},
                    "requires_confirmation": {"type": "boolean", "default": False},
                },
                "required": ["text"],
            },
        ),
        types.FunctionDeclaration(
            name="press_key",
            description="Press a single keyboard key such as enter, tab, escape, backspace, up, down, space.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "presses": {"type": "integer", "minimum": 1, "maximum": 20, "default": 1},
                },
                "required": ["key"],
            },
        ),
        types.FunctionDeclaration(
            name="hotkey",
            description=(
                "Press a keyboard shortcut combination simultaneously, e.g. ['ctrl', 'c'] or ['cmd', 'space']."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                    },
                    "requires_confirmation": {"type": "boolean", "default": False},
                },
                "required": ["keys"],
            },
        ),
        types.FunctionDeclaration(
            name="scroll",
            description="Scroll vertically. Positive amount scrolls up; negative scrolls down.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "amount": {"type": "integer"},
                    "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                },
                "required": ["amount"],
            },
        ),
        types.FunctionDeclaration(
            name="wait",
            description="Pause briefly (0.1 to 5.0 seconds) while an app or page finishes loading.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "minimum": 0.1, "maximum": 5.0, "default": 1.0},
                },
            },
        ),
        types.FunctionDeclaration(
            name="draw_annotation",
            description=(
                "Draw a visual guide directly on top of the user's screen without clicking. "
                "Use 'box' to highlight a region (x,y to x2,y2), 'arrow' to point from (x,y) to (x2,y2), "
                "'callout' for a floating note at (x,y), or 'ripple' for a target pulse at (x,y)."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["box", "arrow", "callout", "ripple"]},
                    "x": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "y": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "x2": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "y2": {"type": "integer", "minimum": 0, "maximum": 1000},
                    "label": {"type": "string"},
                    "color": {"type": "string", "default": "#38BDF8"},
                    "duration_sec": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 60,
                        "default": 8.0,
                        "description": "Auto-hide duration in seconds (0 = stay until cleared).",
                    },
                },
                "required": ["kind", "x", "y"],
            },
        ),
        types.FunctionDeclaration(
            name="clear_annotations",
            description="Clear all on-screen annotations, or remove one annotation by ID.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "annotation_id": {"type": "string"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="run_terminal_command",
            description=(
                "Execute a shell command in the workspace directory. Use for git status, running tests, "
                "inspecting files, or starting builds."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "cwd": {"type": "string"},
                    "background": {"type": "boolean", "default": False},
                    "timeout_sec": {"type": "number", "minimum": 1, "maximum": 300, "default": 30},
                    "requires_confirmation": {"type": "boolean", "default": False},
                },
                "required": ["command"],
            },
        ),
        types.FunctionDeclaration(
            name="run_codex_task",
            description=(
                "Delegate a software engineering task (writing code, fixing bugs, refactoring, running tests) "
                "to the local OpenAI Codex CLI agent (`codex exec`). Runs in background by default."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "prompt": {"type": "string"},
                    "cwd": {"type": "string"},
                    "background": {"type": "boolean", "default": True},
                },
                "required": ["prompt"],
            },
        ),
        types.FunctionDeclaration(
            name="list_background_tasks",
            description="List recent and currently running Codex and terminal tasks with their status.",
            parameters_json_schema={
                "type": "object",
                "properties": {},
            },
        ),
        types.FunctionDeclaration(
            name="get_task_output",
            description="Read stdout/stderr output and exit status of a specific task_id.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                },
                "required": ["task_id"],
            },
        ),
        types.FunctionDeclaration(
            name="cancel_task",
            description="Cancel a running background Codex or terminal task by task_id.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                },
                "required": ["task_id"],
            },
        ),
    ]
    return [types.Tool(function_declarations=declarations)]


class ToolDispatcher:
    """Routes Gemini Live tool calls through safety gates to executors."""

    def __init__(
        self,
        computer: ComputerController,
        codex: CodexRunner,
        safety_policy: SafetyPolicy,
        confirmation_gate: ConfirmationGate,
        emergency_stop: EmergencyStop,
        input_monitor: UserInputMonitor | None = None,
        on_add_annotation: Callable[[AnnotationItem], None] | None = None,
        on_clear_annotations: Callable[[str | None], None] | None = None,
        on_state_change: Callable[[AssistantState], None] | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        self.computer = computer
        self.codex = codex
        self.safety_policy = safety_policy
        self.confirmation_gate = confirmation_gate
        self.emergency_stop = emergency_stop
        self.input_monitor = input_monitor
        self._on_add_annotation = on_add_annotation
        self._on_clear_annotations = on_clear_annotations
        self._on_state_change = on_state_change
        self._on_log = on_log

    def _emit_state(self, state: AssistantState) -> None:
        if self._on_state_change:
            self._on_state_change(state)

    def _emit_log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    async def execute(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a single tool call with emergency-stop and confirmation guardrails."""
        args = dict(args or {})

        if self.emergency_stop.is_triggered:
            return {
                "ok": False,
                "stopped": True,
                "error": f"Action cancelled: {self.emergency_stop.reason or 'stopped by user'}",
            }

        needs_confirm, reason = self.safety_policy.evaluate(name, args)
        if needs_confirm:
            self._emit_state(AssistantState.WAITING_APPROVAL)
            summary = self._summarize_call(name, args)
            self._emit_log(f"Awaiting approval: {summary}")
            approved = await self.confirmation_gate.request_approval(
                tool_name=name,
                title=f"Approve {name}?",
                summary=summary,
                risk_reason=reason,
                arguments=args,
            )
            if not approved or self.emergency_stop.is_triggered:
                self._emit_log(f"Rejected: {summary}")
                self._emit_state(AssistantState.LISTENING)
                return {
                    "ok": False,
                    "rejected_by_user": True,
                    "error": "User declined or cancelled this action.",
                }

        self._emit_state(AssistantState.ACTING)
        self._emit_log(f"Running {self._summarize_call(name, args)}")

        is_gui_action = name in {
            "click",
            "move_mouse",
            "drag",
            "type_text",
            "press_key",
            "hotkey",
            "scroll",
        }
        if is_gui_action and self.input_monitor is not None:
            self.input_monitor.set_agent_acting(True)

        try:
            result = await self._dispatch_inner(name, args)
            return result
        except InterruptedError as exc:
            return {"ok": False, "stopped": True, "error": str(exc)}
        except Exception as exc:
            logger.exception("Tool '%s' failed", name)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            if is_gui_action and self.input_monitor is not None:
                self.input_monitor.set_agent_acting(False)
            if not self.emergency_stop.is_triggered:
                self._emit_state(AssistantState.LISTENING)

    async def _dispatch_inner(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_screen_info":
            return await asyncio.to_thread(self.computer.get_screen_info)

        if name == "click":
            return await asyncio.to_thread(
                self.computer.click,
                int(args["x"]),
                int(args["y"]),
                str(args.get("button", "left")),
                int(args.get("clicks", 1)),
                str(args.get("label", "")),
            )

        if name == "move_mouse":
            return await asyncio.to_thread(
                self.computer.move_mouse, int(args["x"]), int(args["y"])
            )

        if name == "drag":
            return await asyncio.to_thread(
                self.computer.drag,
                int(args["start_x"]),
                int(args["start_y"]),
                int(args["end_x"]),
                int(args["end_y"]),
                str(args.get("button", "left")),
            )

        if name == "type_text":
            return await asyncio.to_thread(
                self.computer.type_text,
                str(args["text"]),
                bool(args.get("press_enter", False)),
            )

        if name == "press_key":
            return await asyncio.to_thread(
                self.computer.press_key,
                str(args["key"]),
                int(args.get("presses", 1)),
            )

        if name == "hotkey":
            return await asyncio.to_thread(
                self.computer.hotkey, list(args.get("keys", []))
            )

        if name == "scroll":
            x = int(args["x"]) if args.get("x") is not None else None
            y = int(args["y"]) if args.get("y") is not None else None
            return await asyncio.to_thread(
                self.computer.scroll, int(args["amount"]), x, y
            )

        if name == "wait":
            secs = max(0.1, min(5.0, float(args.get("seconds", 1.0))))
            await asyncio.sleep(secs)
            return {"ok": True, "waited_sec": secs}

        if name == "draw_annotation":
            item = AnnotationItem(
                id=f"ann-{uuid.uuid4().hex[:6]}",
                kind=str(args.get("kind", "box")),
                x=int(args["x"]),
                y=int(args["y"]),
                x2=int(args.get("x2", args["x"])),
                y2=int(args.get("y2", args["y"])),
                label=str(args.get("label", "")),
                color=str(args.get("color", "#38BDF8")),
                duration_sec=float(args.get("duration_sec", 8.0)),
            )
            if self._on_add_annotation:
                self._on_add_annotation(item)
            return {"ok": True, "annotation_id": item.id, "kind": item.kind}

        if name == "clear_annotations":
            ann_id = args.get("annotation_id")
            if self._on_clear_annotations:
                self._on_clear_annotations(str(ann_id) if ann_id else None)
            return {"ok": True, "cleared": ann_id or "all"}

        if name == "run_terminal_command":
            return await self.codex.run_terminal_command(
                command=str(args["command"]),
                cwd=args.get("cwd"),
                timeout_sec=float(args.get("timeout_sec", 30.0)),
                background=bool(args.get("background", False)),
            )

        if name == "run_codex_task":
            return await self.codex.run_codex_task(
                prompt=str(args["prompt"]),
                cwd=args.get("cwd"),
                background=bool(args.get("background", True)),
            )

        if name == "list_background_tasks":
            return {"ok": True, "tasks": self.codex.list_tasks()}

        if name == "get_task_output":
            return self.codex.get_task_output(str(args["task_id"]))

        if name == "cancel_task":
            return await self.codex.cancel_task(str(args["task_id"]))

        return {"ok": False, "error": f"Unknown tool: {name}"}

    @staticmethod
    def _summarize_call(name: str, args: dict[str, Any]) -> str:
        if name == "click":
            lbl = f" '{args['label']}'" if args.get("label") else ""
            return f"click{lbl} @ ({args.get('x')}, {args.get('y')})"
        if name == "type_text":
            txt = str(args.get("text", ""))
            short = txt if len(txt) <= 40 else txt[:37] + "..."
            return f"type_text({short!r})"
        if name == "hotkey":
            return f"hotkey({'+'.join(str(k) for k in args.get('keys', []))})"
        if name == "run_terminal_command":
            return f"terminal: {args.get('command', '')}"
        if name == "run_codex_task":
            p = str(args.get("prompt", ""))
            short = p if len(p) <= 60 else p[:57] + "..."
            return f"codex: {short}"
        if name == "draw_annotation":
            return f"draw {args.get('kind')} @ ({args.get('x')}, {args.get('y')})"
        return f"{name}({args})"

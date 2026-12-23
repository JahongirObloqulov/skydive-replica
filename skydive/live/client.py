"""Gemini Live API real-time bidirectional voice + vision + tool-calling engine."""

from __future__ import annotations

import asyncio
import logging
import platform
from typing import Any, Callable

from google import genai
from google.genai import types

from skydive.audio.stream import AudioIO
from skydive.config import SkydiveConfig
from skydive.control.safety import EmergencyStop
from skydive.events import AssistantState, TranscriptEntry
from skydive.live.tools import ToolDispatcher, build_tool_declarations
from skydive.screen.capture import ScreenCapture

logger = logging.getLogger(__name__)


def build_system_instruction(config: SkydiveConfig) -> str:
    """Build the Skydive-style system instruction for Gemini Live."""
    base = f"""You are Skydive, a real-time voice and screen desktop co-pilot running on {platform.system()}.
You continuously see the user's live desktop screen and hear their voice.

Core behavior:
1. Language: Always reply naturally in the same language the user speaks or types (Uzbek, English, Russian, etc.). Keep spoken replies concise, calm, and action-oriented.
2. Coordinate system: Every screen coordinate (x, y) is normalized from 0 to 1000 where (0, 0) is the top-left corner and (1000, 1000) is the bottom-right corner of the active monitor.
3. Guidance vs. Action:
   - If the user asks "where is..." or "show me how...", use `draw_annotation` (arrow, box, or callout) to point directly on the screen without clicking.
   - If the user asks you to perform a task, act step-by-step using `click`, `type_text`, `hotkey`, `scroll`, and visually verify the result on the next screen frame.
4. Safety first:
   - Always set `requires_confirmation=true` before clicking Send/Submit/Delete/Purchase buttons, closing apps with unsaved work, or running destructive actions.
   - If a tool returns `rejected_by_user=true` or `stopped=true`, immediately acknowledge and wait for the user's next instruction.
5. Coding & Codex integration:
   - For software development, debugging, refactoring, or running tests in the workspace (`{config.workspace_dir}`), prefer `run_codex_task` or `run_terminal_command` over slow GUI clicking.
   - Run long coding tasks in the background and check them with `list_background_tasks` or `get_task_output` when asked.
"""
    if config.custom_instructions.strip():
        base += f"\nUser custom instructions:\n{config.custom_instructions.strip()}\n"
    return base


class GeminiLiveEngine:
    """Orchestrates live WebSocket streaming with Gemini Live API and local tools."""

    def __init__(
        self,
        config: SkydiveConfig,
        screen: ScreenCapture,
        audio: AudioIO,
        dispatcher: ToolDispatcher,
        emergency_stop: EmergencyStop,
        on_state_change: Callable[[AssistantState], None] | None = None,
        on_transcript: Callable[[TranscriptEntry], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.screen = screen
        self.audio = audio
        self.dispatcher = dispatcher
        self.emergency_stop = emergency_stop
        self._on_state_change = on_state_change
        self._on_transcript = on_transcript
        self._on_error = on_error

        self._session = None
        self._running = False
        self._muted = False
        self._screen_sharing = True
        self._resumption_handle: str | None = None
        self._session_task: asyncio.Task | None = None
        self._mic_queue: asyncio.Queue[bytes] | None = None
        self._text_queue: asyncio.Queue[str] | None = None
        self._active_tool_tasks: dict[str, asyncio.Task] = {}

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_muted(self) -> bool:
        return self._muted

    @property
    def is_screen_sharing(self) -> bool:
        return self._screen_sharing

    def _emit_state(self, state: AssistantState) -> None:
        if self._on_state_change:
            self._on_state_change(state)

    def _emit_transcript(self, role: str, text: str, is_final: bool = True) -> None:
        if text and self._on_transcript:
            self._on_transcript(TranscriptEntry(role=role, text=text, is_final=is_final))

    def _emit_error(self, message: str) -> None:
        logger.error("Skydive engine error: %s", message)
        if self._on_error:
            self._on_error(message)

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        self.audio.set_muted(self._muted)
        if self._muted and self._session is not None:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(self._send_audio_stream_end())

    def set_screen_sharing(self, enabled: bool) -> None:
        self._screen_sharing = bool(enabled)
        if enabled:
            self.screen.reset_dedup()

    async def _send_audio_stream_end(self) -> None:
        if self._session is None:
            return
        try:
            await self._session.send_realtime_input(audio_stream_end=True)
        except Exception:
            pass

    async def start(self) -> None:
        """Start the live session (or local demo simulator if demo_mode is enabled)."""
        if self._running:
            return
        self.emergency_stop.reset()
        self._running = True
        self._mic_queue = asyncio.Queue(maxsize=32)
        self._text_queue = asyncio.Queue(maxsize=32)

        if self.config.demo_mode:
            self._emit_state(AssistantState.LISTENING)
            self._emit_transcript(
                "system",
                "Demo mode active (no API calls). Try typing: 'draw box', 'click 500 500', 'run pwd', or 'codex ...'",
            )
            self._session_task = asyncio.create_task(self._demo_loop())
            return

        api_key = self.config.effective_api_key()
        if not api_key:
            self._running = False
            self._emit_state(AssistantState.ERROR)
            self._emit_error(
                "GEMINI_API_KEY is not set. Open Settings to add your Google AI Studio API key, or enable Demo Mode."
            )
            return

        self._session_task = asyncio.create_task(self._live_supervisor_loop(api_key))

    async def stop(self) -> None:
        """Stop the live session, audio streams, and pending tool tasks."""
        self._running = False
        self.audio.stop()
        self.cancel_active_tools()
        if self._session_task and not self._session_task.done():
            self._session_task.cancel()
            try:
                await self._session_task
            except asyncio.CancelledError:
                pass
        self._session_task = None
        self._session = None
        self._emit_state(AssistantState.IDLE)

    def interrupt_current_task(self) -> None:
        """Called on EmergencyStop / Stop button to flush audio and cancel active tools."""
        self.audio.flush_output()
        self.cancel_active_tools()
        if self._running:
            self._emit_state(AssistantState.PAUSED)

    def cancel_active_tools(self) -> None:
        for task in list(self._active_tool_tasks.values()):
            if not task.done():
                task.cancel()
        self._active_tool_tasks.clear()

    async def send_text(self, text: str) -> None:
        """Send a typed prompt into the active live session (or demo loop)."""
        clean = text.strip()
        if not clean:
            return
        self.emergency_stop.reset()
        self._emit_transcript("user", clean, is_final=True)

        if not self._running:
            await self.start()

        if self._text_queue is not None:
            await self._text_queue.put(clean)

    def _build_live_config(self) -> types.LiveConnectConfig:
        speech_cfg: dict[str, Any] = {
            "voice_config": {
                "prebuilt_voice_config": {"voice_name": self.config.voice or "Kore"}
            }
        }
        if self.config.language_code.strip():
            speech_cfg["language_code"] = self.config.language_code.strip()

        kwargs: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": build_system_instruction(self.config),
            "tools": build_tool_declarations(),
            "speech_config": speech_cfg,
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "context_window_compression": types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            "session_resumption": types.SessionResumptionConfig(
                handle=self._resumption_handle
            ),
        }

        if self.config.proactive_video:
            kwargs["proactivity"] = types.ProactivityConfig(
                proactive_audio=True,
                proactive_video=True,
            )

        return types.LiveConnectConfig(**kwargs)

    async def _live_supervisor_loop(self, api_key: str) -> None:
        """Maintains a resilient Gemini Live connection with automatic resumption."""
        loop = asyncio.get_running_loop()
        assert self._mic_queue is not None
        audio_ok, audio_msg = self.audio.start(loop, self._mic_queue)
        if not audio_ok:
            self._emit_transcript(
                "system", f"Audio hardware unavailable ({audio_msg}). Text + screen mode active."
            )
        self.audio.set_muted(self._muted)

        client = genai.Client(
            api_key=api_key,
            http_options={"api_version": "v1beta"},
        )

        backoff = 1.0
        try:
            while self._running:
                self._emit_state(AssistantState.CONNECTING)
                live_config = self._build_live_config()
                try:
                    async with client.aio.live.connect(
                        model=self.config.model, config=live_config
                    ) as session:
                        self._session = session
                        backoff = 1.0
                        self.screen.reset_dedup()
                        self._emit_state(AssistantState.LISTENING)
                        self._emit_transcript(
                            "system", f"Connected to {self.config.model} ({self.config.voice})"
                        )

                        tasks = [
                            asyncio.create_task(self._mic_sender_loop(session)),
                            asyncio.create_task(self._screen_sender_loop(session)),
                            asyncio.create_task(self._text_sender_loop(session)),
                            asyncio.create_task(self._receive_loop(session)),
                        ]
                        done, pending = await asyncio.wait(
                            tasks, return_when=asyncio.FIRST_COMPLETED
                        )
                        for p in pending:
                            p.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)

                        for d in done:
                            exc = d.exception()
                            if exc is not None and not isinstance(exc, asyncio.CancelledError):
                                raise exc
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._session = None
                    if not self._running:
                        break
                    self._emit_error(f"Live session disconnected: {exc}. Reconnecting in {backoff:.0f}s...")
                    self._emit_state(AssistantState.CONNECTING)
                    await asyncio.sleep(backoff)
                    backoff = min(15.0, backoff * 2.0)
                finally:
                    self._session = None
        finally:
            self.audio.stop()
            if not self._running:
                self._emit_state(AssistantState.IDLE)

    async def _mic_sender_loop(self, session) -> None:
        assert self._mic_queue is not None
        while self._running:
            chunk = await self._mic_queue.get()
            if self._muted:
                continue
            await session.send_realtime_input(
                audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
            )

    async def _screen_sender_loop(self, session) -> None:
        interval = 1.0 / max(0.2, min(2.0, float(self.config.screen_fps)))
        first = True
        while self._running:
            if self._screen_sharing:
                try:
                    jpeg_bytes, _ = await asyncio.to_thread(
                        self.screen.capture_jpeg, first
                    )
                    first = False
                    if jpeg_bytes:
                        await session.send_realtime_input(
                            video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
                        )
                except Exception as exc:
                    logger.debug("Screen frame capture skipped: %s", exc)
            await asyncio.sleep(interval)

    async def _text_sender_loop(self, session) -> None:
        assert self._text_queue is not None
        while self._running:
            text = await self._text_queue.get()
            # Ensure latest screen frame accompanies typed prompt
            if self._screen_sharing:
                try:
                    jpeg_bytes, _ = await asyncio.to_thread(
                        self.screen.capture_jpeg, True
                    )
                    if jpeg_bytes:
                        await session.send_realtime_input(
                            video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
                        )
                except Exception:
                    pass
            self._emit_state(AssistantState.THINKING)
            await session.send_realtime_input(text=text)

    async def _receive_loop(self, session) -> None:
        async for response in session.receive():
            if not self._running:
                break

            # Session resumption token
            resumption = getattr(response, "session_resumption_update", None)
            if resumption and getattr(resumption, "resumable", False) and getattr(
                resumption, "new_handle", None
            ):
                self._resumption_handle = resumption.new_handle

            # Graceful server reconnect notice
            if getattr(response, "go_away", None) is not None:
                self._emit_transcript("system", "Refreshing Live session seamlessly...")
                return

            # Tool call cancellation from barge-in
            cancellation = getattr(response, "tool_call_cancellation", None)
            if cancellation and getattr(cancellation, "ids", None):
                for cid in cancellation.ids:
                    t = self._active_tool_tasks.pop(cid, None)
                    if t and not t.done():
                        t.cancel()

            # Function / tool calls
            tool_call = getattr(response, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                for fc in tool_call.function_calls:
                    task = asyncio.create_task(self._handle_function_call(session, fc))
                    self._active_tool_tasks[fc.id] = task

            # Audio, text, transcriptions, and barge-in interruption
            sc = getattr(response, "server_content", None)
            if sc is None:
                continue

            if getattr(sc, "interrupted", False):
                self.audio.flush_output()
                self._emit_state(AssistantState.LISTENING)

            in_tx = getattr(sc, "input_transcription", None)
            if in_tx and getattr(in_tx, "text", None):
                self._emit_transcript("user", in_tx.text, is_final=False)

            out_tx = getattr(sc, "output_transcription", None)
            if out_tx and getattr(out_tx, "text", None):
                self._emit_transcript("assistant", out_tx.text, is_final=False)

            model_turn = getattr(sc, "model_turn", None)
            if model_turn and getattr(model_turn, "parts", None):
                for part in model_turn.parts:
                    inline = getattr(part, "inline_data", None)
                    if inline and getattr(inline, "data", None):
                        self._emit_state(AssistantState.SPEAKING)
                        self.audio.enqueue_output(inline.data)
                    elif getattr(part, "text", None):
                        self._emit_transcript("assistant", part.text, is_final=True)

            if getattr(sc, "turn_complete", False):
                if not self._active_tool_tasks and not self.emergency_stop.is_triggered:
                    self._emit_state(AssistantState.LISTENING)

    async def _handle_function_call(self, session, fc) -> None:
        try:
            args = dict(fc.args) if fc.args else {}
            result = await self.dispatcher.execute(fc.name, args)
            await session.send_tool_response(
                function_responses=[
                    types.FunctionResponse(
                        id=fc.id,
                        name=fc.name,
                        response=result,
                    )
                ]
            )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.exception("Failed sending tool response for %s", fc.name)
            self._emit_error(f"Tool response error ({fc.name}): {exc}")
        finally:
            self._active_tool_tasks.pop(fc.id, None)

    async def _demo_loop(self) -> None:
        """Offline interactive simulator to test overlay, safety cards, and Codex locally."""
        assert self._text_queue is not None
        while self._running:
            text = await self._text_queue.get()
            low = text.lower().strip()
            if low.startswith("draw "):
                res = await self.dispatcher.execute(
                    "draw_annotation",
                    {
                        "kind": "box" if "box" in low else "arrow",
                        "x": 350,
                        "y": 300,
                        "x2": 650,
                        "y2": 520,
                        "label": text[5:].strip() or "Skydive Highlight",
                        "duration_sec": 10.0,
                    },
                )
                self._emit_transcript("assistant", f"[Demo] Drew annotation: {res}")
            elif low.startswith("clear"):
                await self.dispatcher.execute("clear_annotations", {})
                self._emit_transcript("assistant", "[Demo] Cleared screen annotations.")
            elif low.startswith("click"):
                parts = low.split()
                x = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 500
                y = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 500
                res = await self.dispatcher.execute(
                    "click", {"x": x, "y": y, "label": "Demo target"}
                )
                self._emit_transcript("assistant", f"[Demo] Click result: {res}")
            elif low.startswith("run "):
                cmd = text[4:].strip()
                res = await self.dispatcher.execute("run_terminal_command", {"command": cmd})
                self._emit_transcript("assistant", f"[Demo] Terminal result: {res}")
            elif low.startswith("codex "):
                prompt = text[6:].strip()
                res = await self.dispatcher.execute("run_codex_task", {"prompt": prompt})
                self._emit_transcript("assistant", f"[Demo] Codex result: {res}")
            else:
                self._emit_transcript(
                    "assistant",
                    "[Demo] Commands: `draw box <label>`, `draw arrow <label>`, `clear`, `click 500 500`, `run <cmd>`, `codex <prompt>`.",
                )

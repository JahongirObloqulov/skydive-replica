"""Terminal command executor and OpenAI Codex CLI task runner."""

from __future__ import annotations

import asyncio
import shlex
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class TaskRecord:
    """Tracks foreground or background terminal / Codex tasks."""

    task_id: str
    kind: str  # "terminal" | "codex"
    command: str
    cwd: str
    status: str = "running"  # "running" | "completed" | "failed" | "cancelled" | "timeout"
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""

    def summary_dict(self, max_chars: int = 1200) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "kind": self.kind,
            "command": self.command,
            "cwd": self.cwd,
            "status": self.status,
            "exit_code": self.exit_code,
            "elapsed_sec": round((self.finished_at or time.time()) - self.started_at, 2),
            "stdout_tail": self.stdout[-max_chars:],
            "stderr_tail": self.stderr[-max_chars:],
        }


class CodexRunner:
    """Runs shell commands and delegates coding tasks to the Codex CLI."""

    def __init__(
        self,
        default_cwd: str | None = None,
        codex_binary: str = "codex",
        on_task_update: Callable[[TaskRecord], None] | None = None,
    ) -> None:
        self.default_cwd = default_cwd or str(Path.cwd())
        self.codex_binary = codex_binary
        self._on_task_update = on_task_update
        self._tasks: dict[str, TaskRecord] = {}
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._bg_handles: dict[str, asyncio.Task] = {}

    def _resolve_cwd(self, cwd: str | None) -> str:
        target = Path(cwd).expanduser() if cwd else Path(self.default_cwd).expanduser()
        if not target.exists() or not target.is_dir():
            return str(Path.cwd())
        return str(target.resolve())

    def _notify(self, record: TaskRecord) -> None:
        if self._on_task_update:
            try:
                self._on_task_update(record)
            except Exception:
                pass

    def is_codex_available(self) -> bool:
        return shutil.which(self.codex_binary) is not None

    async def run_terminal_command(
        self,
        command: str,
        cwd: str | None = None,
        timeout_sec: float = 30.0,
        background: bool = False,
    ) -> dict[str, Any]:
        """Run a shell command synchronously or as a tracked background task."""
        resolved_cwd = self._resolve_cwd(cwd)
        task_id = f"term-{uuid.uuid4().hex[:6]}"
        record = TaskRecord(
            task_id=task_id,
            kind="terminal",
            command=command,
            cwd=resolved_cwd,
        )
        self._tasks[task_id] = record
        self._notify(record)

        if background:
            handle = asyncio.create_task(
                self._execute_shell(record, timeout_sec=max(timeout_sec, 300.0))
            )
            self._bg_handles[task_id] = handle
            return {
                "ok": True,
                "started_in_background": True,
                "task_id": task_id,
                "cwd": resolved_cwd,
                "command": command,
            }

        await self._execute_shell(record, timeout_sec=timeout_sec)
        return {
            "ok": record.status == "completed",
            **record.summary_dict(max_chars=2500),
        }

    async def run_codex_task(
        self,
        prompt: str,
        cwd: str | None = None,
        background: bool = True,
        timeout_sec: float = 300.0,
    ) -> dict[str, Any]:
        """Delegate a coding task to OpenAI Codex CLI (`codex exec`)."""
        resolved_cwd = self._resolve_cwd(cwd)
        if not self.is_codex_available():
            return {
                "ok": False,
                "error": (
                    f"Codex CLI binary '{self.codex_binary}' was not found on PATH. "
                    "Install it with `npm install -g @openai/codex` or configure `codex_binary` in Settings."
                ),
            }

        argv = [self.codex_binary, "exec", prompt]
        cmd_display = " ".join(shlex.quote(a) for a in argv)
        task_id = f"codex-{uuid.uuid4().hex[:6]}"
        record = TaskRecord(
            task_id=task_id,
            kind="codex",
            command=cmd_display,
            cwd=resolved_cwd,
        )
        self._tasks[task_id] = record
        self._notify(record)

        if background:
            handle = asyncio.create_task(
                self._execute_argv(record, argv, timeout_sec=timeout_sec)
            )
            self._bg_handles[task_id] = handle
            return {
                "ok": True,
                "started_in_background": True,
                "task_id": task_id,
                "cwd": resolved_cwd,
                "prompt": prompt,
                "message": f"Codex task {task_id} started in background.",
            }

        await self._execute_argv(record, argv, timeout_sec=timeout_sec)
        return {
            "ok": record.status == "completed",
            **record.summary_dict(max_chars=3000),
        }

    async def _execute_shell(self, record: TaskRecord, timeout_sec: float) -> None:
        proc = await asyncio.create_subprocess_shell(
            record.command,
            cwd=record.cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await self._wait_process(record, proc, timeout_sec)

    async def _execute_argv(
        self, record: TaskRecord, argv: list[str], timeout_sec: float
    ) -> None:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=record.cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await self._wait_process(record, proc, timeout_sec)

    async def _wait_process(
        self,
        record: TaskRecord,
        proc: asyncio.subprocess.Process,
        timeout_sec: float,
    ) -> None:
        self._processes[record.task_id] = proc
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=timeout_sec
            )
            record.stdout = stdout_b.decode("utf-8", errors="replace")
            record.stderr = stderr_b.decode("utf-8", errors="replace")
            record.exit_code = proc.returncode
            record.status = "completed" if proc.returncode == 0 else "failed"
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.communicate()
            except Exception:
                pass
            record.status = "timeout"
            record.stderr += f"\n[Timed out after {timeout_sec:.1f}s]"
        except asyncio.CancelledError:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            record.status = "cancelled"
            raise
        finally:
            record.finished_at = time.time()
            self._processes.pop(record.task_id, None)
            self._bg_handles.pop(record.task_id, None)
            self._notify(record)

    def list_tasks(self) -> list[dict[str, Any]]:
        """List recent terminal and Codex tasks with their status."""
        ordered = sorted(
            self._tasks.values(), key=lambda t: t.started_at, reverse=True
        )
        return [t.summary_dict(max_chars=400) for t in ordered[:20]]

    def get_task_output(self, task_id: str) -> dict[str, Any]:
        rec = self._tasks.get(task_id)
        if not rec:
            return {"ok": False, "error": f"Unknown task_id: {task_id}"}
        return {"ok": True, **rec.summary_dict(max_chars=4000)}

    def active_count(self) -> int:
        return sum(1 for t in self._tasks.values() if t.status == "running")

    async def cancel_task(self, task_id: str) -> dict[str, Any]:
        proc = self._processes.get(task_id)
        handle = self._bg_handles.get(task_id)
        if handle and not handle.done():
            handle.cancel()
        if proc and proc.returncode is None:
            try:
                proc.terminate()
            except Exception:
                pass
        rec = self._tasks.get(task_id)
        if rec:
            rec.status = "cancelled"
            rec.finished_at = time.time()
            self._notify(rec)
            return {"ok": True, "task_id": task_id, "status": "cancelled"}
        return {"ok": False, "error": f"Unknown task_id: {task_id}"}

    async def cancel_all(self) -> None:
        for tid in list(self._processes.keys()):
            await self.cancel_task(tid)

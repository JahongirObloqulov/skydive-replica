"""Tests for CodexRunner terminal execution, background tasks, and mock Codex CLI."""

import asyncio
import os
import stat
from pathlib import Path

import pytest

from skydive.codex.runner import CodexRunner


@pytest.mark.asyncio
async def test_run_terminal_command_sync(tmp_path: Path) -> None:
    runner = CodexRunner(default_cwd=str(tmp_path))
    res = await runner.run_terminal_command("echo hello-skydive")
    assert res["ok"] is True
    assert res["exit_code"] == 0
    assert "hello-skydive" in res["stdout_tail"]


@pytest.mark.asyncio
async def test_run_terminal_command_background_and_cancel(tmp_path: Path) -> None:
    runner = CodexRunner(default_cwd=str(tmp_path))
    res = await runner.run_terminal_command("sleep 10", background=True)
    assert res["ok"] is True
    tid = res["task_id"]
    assert runner.active_count() == 1

    cancelled = await runner.cancel_task(tid)
    assert cancelled["ok"] is True
    await asyncio.sleep(0.05)
    assert runner.active_count() == 0


@pytest.mark.asyncio
async def test_run_codex_task_missing_binary(tmp_path: Path) -> None:
    runner = CodexRunner(
        default_cwd=str(tmp_path), codex_binary="nonexistent-codex-binary-xyz"
    )
    res = await runner.run_codex_task("write tests", background=False)
    assert res["ok"] is False
    assert "not found" in res["error"].lower()


@pytest.mark.asyncio
async def test_run_codex_task_with_mock_cli(tmp_path: Path) -> None:
    fake_codex = tmp_path / "fake_codex.sh"
    fake_codex.write_text("#!/bin/sh\necho \"MOCK_CODEX_OK: $*\"\n", encoding="utf-8")
    os.chmod(fake_codex, os.stat(fake_codex).st_mode | stat.S_IEXEC)

    runner = CodexRunner(default_cwd=str(tmp_path), codex_binary=str(fake_codex))
    res = await runner.run_codex_task("fix unit tests", background=False)
    assert res["ok"] is True
    assert "MOCK_CODEX_OK: exec fix unit tests" in res["stdout_tail"]
    assert len(runner.list_tasks()) == 1

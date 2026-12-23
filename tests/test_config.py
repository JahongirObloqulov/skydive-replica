"""Tests for persistent configuration and speed profiles."""

from pathlib import Path

from skydive.config import SkydiveConfig


def test_config_save_and_load(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SKYDIVE_MODEL", raising=False)
    monkeypatch.delenv("SKYDIVE_DRY_RUN", raising=False)

    cfg_path = tmp_path / "config.json"
    cfg = SkydiveConfig(
        api_key="test-key-123",
        model="gemini-4-live",
        voice="Puck",
        action_speed="fast",
        approval_policy="ask_all",
        custom_instructions="Reply in Uzbek.",
    )
    cfg.save(cfg_path)

    loaded = SkydiveConfig.load(cfg_path)
    assert loaded.effective_api_key() == "test-key-123"
    assert loaded.model == "gemini-4-live"
    assert loaded.voice == "Puck"
    assert loaded.action_speed == "fast"
    assert loaded.approval_policy == "ask_all"
    assert loaded.custom_instructions == "Reply in Uzbek."
    assert loaded.speed_profile()["move_duration"] < 0.15


def test_config_env_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret-key")
    monkeypatch.setenv("SKYDIVE_DRY_RUN", "1")

    loaded = SkydiveConfig.load(tmp_path / "missing.json")
    assert loaded.effective_api_key() == "env-secret-key"
    assert loaded.dry_run is True

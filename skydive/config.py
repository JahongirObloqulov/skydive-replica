"""Persistent application configuration for Skydive Replica."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

ActionSpeed = Literal["deliberate", "balanced", "fast"]
ApprovalPolicy = Literal["ask_risky", "ask_all", "auto"]

DEFAULT_CONFIG_DIR = Path.home() / ".skydive-replica"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"

AVAILABLE_MODELS = [
    "gemini-live-1",
    "gemini-4-live",
    "gemini-3.8-live",
]

AVAILABLE_VOICES = [
    "Kore",
    "Puck",
    "Charon",
    "Fenrir",
    "Aoede",
    "Zephyr",
]

ACTION_SPEED_PROFILES: dict[str, dict[str, float]] = {
    "deliberate": {"move_duration": 0.45, "type_interval": 0.04, "post_delay": 0.35},
    "balanced": {"move_duration": 0.22, "type_interval": 0.015, "post_delay": 0.15},
    "fast": {"move_duration": 0.08, "type_interval": 0.005, "post_delay": 0.05},
}


@dataclass
class SkydiveConfig:
    """User-configurable settings for Skydive Replica."""

    api_key: str = ""
    model: str = "gemini-live-1"
    voice: str = "Kore"
    language_code: str = ""
    hotkey_toggle: str = "<ctrl>+<space>"
    action_speed: ActionSpeed = "balanced"
    approval_policy: ApprovalPolicy = "ask_risky"
    screen_fps: float = 1.0
    screen_max_dim: int = 1280
    screen_jpeg_quality: int = 75
    monitor_index: int = 1
    proactive_video: bool = False
    dry_run: bool = False
    demo_mode: bool = False
    workspace_dir: str = field(default_factory=lambda: str(Path.cwd()))
    codex_binary: str = "codex"
    custom_instructions: str = ""

    def effective_api_key(self) -> str:
        """Return configured API key or fall back to environment variables."""
        if self.api_key.strip():
            return self.api_key.strip()
        return (
            os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )

    def speed_profile(self) -> dict[str, float]:
        """Return timing parameters for the current action speed setting."""
        return ACTION_SPEED_PROFILES.get(
            self.action_speed, ACTION_SPEED_PROFILES["balanced"]
        )

    def save(self, path: Path | None = None) -> Path:
        """Persist settings to JSON with restricted permissions."""
        target = path or DEFAULT_CONFIG_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> "SkydiveConfig":
        """Load settings from .env, environment, and saved JSON config."""
        load_dotenv()
        target = path or DEFAULT_CONFIG_PATH
        data: dict = {}
        if target.exists():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except (OSError, json.JSONDecodeError):
                data = {}

        valid_fields = set(cls.__dataclass_fields__.keys())
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        cfg = cls(**filtered)

        # Environment overrides when fields are unset or explicitly provided
        env_model = os.environ.get("SKYDIVE_MODEL", "").strip()
        if env_model and "model" not in filtered:
            cfg.model = env_model

        env_voice = os.environ.get("SKYDIVE_VOICE", "").strip()
        if env_voice and "voice" not in filtered:
            cfg.voice = env_voice

        env_ws = os.environ.get("SKYDIVE_WORKSPACE_DIR", "").strip()
        if env_ws and "workspace_dir" not in filtered:
            cfg.workspace_dir = env_ws

        if os.environ.get("SKYDIVE_DRY_RUN", "").strip() in {"1", "true", "yes"}:
            cfg.dry_run = True

        return cfg

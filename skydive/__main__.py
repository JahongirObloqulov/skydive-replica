"""CLI entry point for Skydive Replica (`python -m skydive` or `skydive`)."""

from __future__ import annotations

import argparse
import logging
import sys

from skydive.config import SkydiveConfig


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="skydive",
        description="Skydive Replica — real-time voice & computer-use desktop assistant powered by Gemini Live API.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in offline Demo Mode (test HUD, annotations, safety cards, and Codex without an API key).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Visualize actions with screen ripples without moving the real mouse or typing.",
    )
    parser.add_argument("--model", type=str, help="Override Gemini Live model ID (default: gemini-live-1).")
    parser.add_argument("--voice", type=str, help="Override preset voice name (e.g. Kore, Puck, Zephyr).")
    parser.add_argument("--workspace", type=str, help="Default workspace directory for Codex/terminal tasks.")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon.")
    parser.add_argument("--debug", action="store_true", help="Enable verbose debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    config = SkydiveConfig.load()
    if args.demo:
        config.demo_mode = True
    if args.dry_run:
        config.dry_run = True
    if args.model:
        config.model = args.model
    if args.voice:
        config.voice = args.voice
    if args.workspace:
        config.workspace_dir = args.workspace

    from skydive.ui.app import SkydiveApp

    app = SkydiveApp(config=config, enable_tray=not args.no_tray)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())

"""Cross-platform desktop automation executor using pyautogui."""

from __future__ import annotations

import logging
import platform
import time
from typing import Any, Callable

from skydive.config import SkydiveConfig
from skydive.control.safety import EmergencyStop, UserInputMonitor
from skydive.screen.capture import ScreenCapture

logger = logging.getLogger(__name__)

KEY_ALIASES: dict[str, str] = {
    "cmd": "command" if platform.system() == "Darwin" else "win",
    "meta": "command" if platform.system() == "Darwin" else "win",
    "super": "command" if platform.system() == "Darwin" else "win",
    "return": "enter",
    "esc": "escape",
    "del": "delete",
    "control": "ctrl",
    "opt": "option" if platform.system() == "Darwin" else "alt",
}


def normalize_key(key: str) -> str:
    """Normalize key names across macOS, Windows, and Linux."""
    k = str(key).strip().lower()
    return KEY_ALIASES.get(k, k)


class ComputerController:
    """Executes normalized [0..1000] mouse and keyboard actions safely."""

    def __init__(
        self,
        config: SkydiveConfig,
        screen: ScreenCapture,
        emergency_stop: EmergencyStop,
        input_monitor: UserInputMonitor | None = None,
        on_visual_action: Callable[[str, int, int, str], None] | None = None,
    ) -> None:
        self.config = config
        self.screen = screen
        self.emergency_stop = emergency_stop
        self.input_monitor = input_monitor
        self._on_visual_action = on_visual_action
        self._pyautogui = None

    def _get_pyautogui(self):
        if self._pyautogui is None:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.02
            self._pyautogui = pyautogui
        return self._pyautogui

    def _check_abort(self) -> None:
        if self.emergency_stop.is_triggered:
            raise InterruptedError(self.emergency_stop.reason or "Stopped by user")

    def _mark_acting(self, duration: float = 0.5) -> None:
        if self.input_monitor is not None:
            self.input_monitor.mark_synthetic_input(duration)

    def _emit_ripple(self, action: str, x_norm: int, y_norm: int, label: str = "") -> None:
        if self._on_visual_action:
            try:
                self._on_visual_action(action, x_norm, y_norm, label)
            except Exception:
                pass

    def get_screen_info(self) -> dict[str, Any]:
        geom = self.screen.get_geometry()
        cursor_norm = None
        if not self.config.dry_run:
            try:
                pag = self._get_pyautogui()
                cx, cy = pag.position()
                cursor_norm = list(geom.px_to_norm(cx, cy))
            except Exception:
                cursor_norm = None
        return {
            "os": platform.system(),
            "monitor": geom.to_dict(),
            "coordinate_space": "0..1000 normalized on active monitor",
            "cursor_norm": cursor_norm,
            "dry_run": self.config.dry_run,
        }

    def click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
        label: str = "",
    ) -> dict[str, Any]:
        self._check_abort()
        geom = self.screen.get_geometry()
        px, py = geom.norm_to_px(x, y)
        profile = self.config.speed_profile()

        self._emit_ripple("click", int(x), int(y), label or f"{button} click")
        if self.config.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "action": "click",
                "norm": [x, y],
                "px": [px, py],
                "button": button,
                "clicks": clicks,
            }

        pag = self._get_pyautogui()
        self._mark_acting(profile["move_duration"] + 0.4)
        pag.moveTo(px, py, duration=profile["move_duration"])
        self._check_abort()
        pag.click(x=px, y=py, clicks=max(1, int(clicks)), button=button)
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "click", "norm": [x, y], "px": [px, py]}

    def move_mouse(self, x: int, y: int) -> dict[str, Any]:
        self._check_abort()
        geom = self.screen.get_geometry()
        px, py = geom.norm_to_px(x, y)
        profile = self.config.speed_profile()
        self._emit_ripple("move", int(x), int(y), "move")
        if self.config.dry_run:
            return {"ok": True, "dry_run": True, "action": "move_mouse", "px": [px, py]}

        pag = self._get_pyautogui()
        self._mark_acting(profile["move_duration"] + 0.3)
        pag.moveTo(px, py, duration=profile["move_duration"])
        return {"ok": True, "action": "move_mouse", "px": [px, py]}

    def drag(
        self, start_x: int, start_y: int, end_x: int, end_y: int, button: str = "left"
    ) -> dict[str, Any]:
        self._check_abort()
        geom = self.screen.get_geometry()
        sx, sy = geom.norm_to_px(start_x, start_y)
        ex, ey = geom.norm_to_px(end_x, end_y)
        profile = self.config.speed_profile()
        self._emit_ripple("drag", int(end_x), int(end_y), "drag")

        if self.config.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "action": "drag",
                "from_px": [sx, sy],
                "to_px": [ex, ey],
            }

        pag = self._get_pyautogui()
        dur = max(0.25, profile["move_duration"] * 1.5)
        self._mark_acting(dur + 0.5)
        pag.moveTo(sx, sy, duration=profile["move_duration"])
        self._check_abort()
        pag.dragTo(ex, ey, duration=dur, button=button)
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "drag", "from_px": [sx, sy], "to_px": [ex, ey]}

    def type_text(self, text: str, press_enter: bool = False) -> dict[str, Any]:
        self._check_abort()
        profile = self.config.speed_profile()
        if self.config.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "action": "type_text",
                "length": len(text),
                "press_enter": press_enter,
            }

        pag = self._get_pyautogui()
        self._mark_acting(len(text) * profile["type_interval"] + 0.4)
        # write() handles ASCII cleanly; for unicode text, fall back to clipboard paste if needed
        if text.isascii():
            pag.write(text, interval=profile["type_interval"])
        else:
            self._paste_unicode(pag, text)
        if press_enter:
            self._check_abort()
            pag.press("enter")
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "type_text", "length": len(text)}

    @staticmethod
    def _paste_unicode(pag, text: str) -> None:
        """Type non-ASCII/Uzbek/Cyrillic characters reliably via clipboard."""
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is not None:
                cb = app.clipboard()
                prev = cb.text()
                cb.setText(text)
                mod = "command" if platform.system() == "Darwin" else "ctrl"
                pag.hotkey(mod, "v")
                time.sleep(0.08)
                cb.setText(prev)
                return
        except Exception:
            pass
        pag.write(text)

    def press_key(self, key: str, presses: int = 1) -> dict[str, Any]:
        self._check_abort()
        nk = normalize_key(key)
        profile = self.config.speed_profile()
        if self.config.dry_run:
            return {"ok": True, "dry_run": True, "action": "press_key", "key": nk}

        pag = self._get_pyautogui()
        self._mark_acting(0.4)
        pag.press(nk, presses=max(1, int(presses)))
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "press_key", "key": nk}

    def hotkey(self, keys: list[str]) -> dict[str, Any]:
        self._check_abort()
        normalized = [normalize_key(k) for k in keys if str(k).strip()]
        if not normalized:
            return {"ok": False, "error": "No keys provided"}
        profile = self.config.speed_profile()
        if self.config.dry_run:
            return {"ok": True, "dry_run": True, "action": "hotkey", "keys": normalized}

        pag = self._get_pyautogui()
        self._mark_acting(0.4)
        pag.hotkey(*normalized)
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "hotkey", "keys": normalized}

    def scroll(self, amount: int, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        self._check_abort()
        profile = self.config.speed_profile()
        px, py = None, None
        if x is not None and y is not None:
            geom = self.screen.get_geometry()
            px, py = geom.norm_to_px(x, y)
            self._emit_ripple("scroll", int(x), int(y), f"scroll {amount}")

        if self.config.dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "action": "scroll",
                "amount": amount,
                "px": [px, py] if px is not None else None,
            }

        pag = self._get_pyautogui()
        self._mark_acting(0.4)
        if px is not None and py is not None:
            pag.scroll(int(amount), x=px, y=py)
        else:
            pag.scroll(int(amount))
        time.sleep(profile["post_delay"])
        return {"ok": True, "action": "scroll", "amount": int(amount)}

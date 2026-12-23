"""Cross-platform live screen capture and 0..1000 coordinate mapping."""

from __future__ import annotations

import hashlib
import io
import time
from dataclasses import dataclass
from typing import Tuple

from PIL import Image


@dataclass(frozen=True)
class ScreenGeometry:
    """Physical screen region of the active monitor."""

    left: int
    top: int
    width: int
    height: int

    def norm_to_px(self, x_norm: float, y_norm: float) -> Tuple[int, int]:
        """Convert normalized [0..1000] coordinates to absolute desktop pixels."""
        nx = max(0.0, min(1000.0, float(x_norm)))
        ny = max(0.0, min(1000.0, float(y_norm)))
        px = int(round(self.left + (nx / 1000.0) * max(1, self.width - 1)))
        py = int(round(self.top + (ny / 1000.0) * max(1, self.height - 1)))
        return px, py

    def px_to_norm(self, x_px: float, y_px: float) -> Tuple[int, int]:
        """Convert absolute desktop pixels to normalized [0..1000] coordinates."""
        rel_x = float(x_px) - self.left
        rel_y = float(y_px) - self.top
        nx = int(round((rel_x / max(1, self.width - 1)) * 1000.0))
        ny = int(round((rel_y / max(1, self.height - 1)) * 1000.0))
        return max(0, min(1000, nx)), max(0, min(1000, ny))

    def to_dict(self) -> dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


class ScreenCapture:
    """Captures JPEG screen frames at up to 1 FPS for Gemini Live API streaming."""

    def __init__(
        self,
        monitor_index: int = 1,
        max_dim: int = 1280,
        jpeg_quality: int = 75,
        heartbeat_interval_sec: float = 5.0,
    ) -> None:
        self.monitor_index = max(1, monitor_index)
        self.max_dim = max(320, max_dim)
        self.jpeg_quality = max(30, min(95, jpeg_quality))
        self.heartbeat_interval_sec = heartbeat_interval_sec
        self._last_hash: str | None = None
        self._last_sent_at: float = 0.0
        self._fallback_geometry = ScreenGeometry(0, 0, 1920, 1080)

    def get_geometry(self) -> ScreenGeometry:
        """Return active monitor geometry (falls back safely in headless envs)."""
        try:
            import mss

            mss_cls = getattr(mss, "MSS", mss.mss)
            with mss_cls() as sct:
                monitors = sct.monitors
                idx = self.monitor_index if self.monitor_index < len(monitors) else 1
                mon = monitors[idx]
                return ScreenGeometry(
                    left=int(mon["left"]),
                    top=int(mon["top"]),
                    width=int(mon["width"]),
                    height=int(mon["height"]),
                )
        except Exception:
            return self._fallback_geometry

    def capture_image(self) -> Tuple[Image.Image, ScreenGeometry]:
        """Grab the active monitor as an RGB PIL Image."""
        import mss

        mss_cls = getattr(mss, "MSS", mss.mss)
        with mss_cls() as sct:
            monitors = sct.monitors
            idx = self.monitor_index if self.monitor_index < len(monitors) else 1
            mon = monitors[idx]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            geom = ScreenGeometry(
                left=int(mon["left"]),
                top=int(mon["top"]),
                width=int(mon["width"]),
                height=int(mon["height"]),
            )
            return img, geom

    def encode_frame(self, img: Image.Image) -> bytes:
        """Resize image proportionally within max_dim and encode as JPEG."""
        w, h = img.size
        if max(w, h) > self.max_dim:
            scale = self.max_dim / float(max(w, h))
            new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.jpeg_quality, optimize=True)
        return buf.getvalue()

    def capture_jpeg(self, force: bool = False) -> Tuple[bytes | None, ScreenGeometry]:
        """Capture a JPEG frame, skipping identical frames until heartbeat elapses."""
        img, geom = self.capture_image()

        # Fast perceptual fingerprint on a tiny thumbnail to avoid sending unchanged frames
        thumb = img.resize((64, 36), Image.Resampling.BILINEAR)
        frame_hash = hashlib.blake2b(thumb.tobytes(), digest_size=8).hexdigest()
        now = time.monotonic()

        if (
            not force
            and self._last_hash == frame_hash
            and (now - self._last_sent_at) < self.heartbeat_interval_sec
        ):
            return None, geom

        self._last_hash = frame_hash
        self._last_sent_at = now
        return self.encode_frame(img), geom

    def reset_dedup(self) -> None:
        """Force the next capture_jpeg() call to emit a fresh frame."""
        self._last_hash = None
        self._last_sent_at = 0.0

"""Full-duplex 16kHz input / 24kHz output PCM audio engine with barge-in flush."""

from __future__ import annotations

import asyncio
import collections
import logging
import threading
from typing import Callable

import numpy as np

logger = logging.getLogger(__name__)

INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
CHANNELS = 1
INPUT_CHUNK_SAMPLES = 1600  # 100 ms chunks at 16 kHz
OUTPUT_CHUNK_SAMPLES = 1200  # 50 ms chunks at 24 kHz


class AudioIO:
    """Manages microphone capture (16kHz PCM) and speaker playback (24kHz PCM).

    Degrades cleanly in environments without an audio device so text-only and
    headless test workflows continue uninterrupted.
    """

    def __init__(
        self,
        on_input_level: Callable[[float], None] | None = None,
        on_output_level: Callable[[float], None] | None = None,
    ) -> None:
        self._on_input_level = on_input_level
        self._on_output_level = on_output_level

        self._loop: asyncio.AbstractEventLoop | None = None
        self._mic_queue: asyncio.Queue[bytes] | None = None
        self._in_stream = None
        self._out_stream = None

        self._muted: bool = False
        self._running: bool = False
        self._out_lock = threading.Lock()
        self._out_buffer: collections.deque[bytes] = collections.deque()
        self._out_remainder = bytearray()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_muted(self) -> bool:
        return self._muted

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if muted and self._on_input_level:
            self._on_input_level(0.0)

    def start(
        self,
        loop: asyncio.AbstractEventLoop,
        mic_queue: asyncio.Queue[bytes],
    ) -> tuple[bool, str]:
        """Start microphone and speaker streams. Returns (ok, status_message)."""
        if self._running:
            return True, "Audio already running"

        self._loop = loop
        self._mic_queue = mic_queue

        try:
            import sounddevice as sd
        except Exception as exc:
            return False, f"sounddevice unavailable: {exc}"

        in_ok = False
        out_ok = False
        errors: list[str] = []

        try:
            self._in_stream = sd.RawInputStream(
                samplerate=INPUT_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=INPUT_CHUNK_SAMPLES,
                callback=self._mic_callback,
            )
            self._in_stream.start()
            in_ok = True
        except Exception as exc:
            logger.warning("Microphone unavailable: %s", exc)
            errors.append(f"mic: {exc}")
            self._in_stream = None

        try:
            self._out_stream = sd.RawOutputStream(
                samplerate=OUTPUT_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=OUTPUT_CHUNK_SAMPLES,
                callback=self._speaker_callback,
            )
            self._out_stream.start()
            out_ok = True
        except Exception as exc:
            logger.warning("Speaker unavailable: %s", exc)
            errors.append(f"speaker: {exc}")
            self._out_stream = None

        self._running = in_ok or out_ok
        if self._running:
            msg = "Audio streams active" if (in_ok and out_ok) else "; ".join(errors)
            return True, msg
        return False, "; ".join(errors) or "No audio devices available"

    def stop(self) -> None:
        """Stop microphone and speaker streams and clear buffers."""
        self._running = False
        self.flush_output()
        for stream in (self._in_stream, self._out_stream):
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
        self._in_stream = None
        self._out_stream = None
        if self._on_input_level:
            self._on_input_level(0.0)
        if self._on_output_level:
            self._on_output_level(0.0)

    def enqueue_output(self, pcm_bytes: bytes) -> None:
        """Queue 24kHz 16-bit mono PCM audio returned by Gemini Live."""
        if not pcm_bytes:
            return
        with self._out_lock:
            self._out_buffer.append(pcm_bytes)

    def flush_output(self) -> None:
        """Immediately discard buffered audio (called on user barge-in / Stop)."""
        with self._out_lock:
            self._out_buffer.clear()
            self._out_remainder.clear()
        if self._on_output_level:
            self._on_output_level(0.0)

    @staticmethod
    def compute_rms_level(pcm_bytes: bytes) -> float:
        """Return normalized 0.0..1.0 audio amplitude for UI waveform rendering."""
        if not pcm_bytes or len(pcm_bytes) < 2:
            return 0.0
        samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(samples * samples))) / 32768.0
        # Boost quiet voice slightly for responsive visual feedback
        return min(1.0, rms * 4.5)

    def _mic_callback(self, indata, frames, time_info, status) -> None:
        if not self._running or self._muted:
            if self._on_input_level:
                self._on_input_level(0.0)
            return

        data = bytes(indata)
        if self._on_input_level:
            self._on_input_level(self.compute_rms_level(data))

        if self._loop is not None and self._mic_queue is not None:
            def _put() -> None:
                if self._mic_queue is None:
                    return
                if self._mic_queue.qsize() >= 25:
                    try:
                        self._mic_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    self._mic_queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass

            try:
                self._loop.call_soon_threadsafe(_put)
            except RuntimeError:
                pass

    def _speaker_callback(self, outdata, frames, time_info, status) -> None:
        needed = frames * 2  # 16-bit mono = 2 bytes per sample
        chunk = bytearray()

        with self._out_lock:
            if self._out_remainder:
                take = min(needed, len(self._out_remainder))
                chunk.extend(self._out_remainder[:take])
                del self._out_remainder[:take]

            while len(chunk) < needed and self._out_buffer:
                nxt = self._out_buffer.popleft()
                remaining = needed - len(chunk)
                if len(nxt) <= remaining:
                    chunk.extend(nxt)
                else:
                    chunk.extend(nxt[:remaining])
                    self._out_remainder.extend(nxt[remaining:])

        if len(chunk) < needed:
            chunk.extend(b"\x00" * (needed - len(chunk)))

        outdata[:] = bytes(chunk)
        if self._on_output_level:
            self._on_output_level(self.compute_rms_level(bytes(chunk)))

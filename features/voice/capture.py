"""Shared PulseAudio microphone capture for the jarvis-voice service.

``AudioCaptureManager`` is the single microphone owner inside the service
process. It holds one long-lived ``parec`` stream and fans raw PCM chunks out to
subscribers. Consumers re-frame independently because a ``parec`` read does not
line up with openWakeWord or WebRTC VAD frame sizes.
"""

from __future__ import annotations

import queue
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Optional

from features.voice import recording

SAMPLE_RATE = recording.SAMPLE_RATE
CHANNELS = recording.CHANNELS
SAMPLE_WIDTH = recording.SAMPLE_WIDTH


class CaptureError(RuntimeError):
    """Shared microphone capture failed."""


class FrameAssembler:
    """Accumulate arbitrary byte chunks and yield exact-size frames."""

    def __init__(self, frame_bytes: int):
        if frame_bytes <= 0:
            raise ValueError("frame_bytes must be positive")
        self.frame_bytes = frame_bytes
        self._buffer = bytearray()

    def push(self, chunk: bytes) -> list[bytes]:
        if chunk:
            self._buffer.extend(chunk)
        frames: list[bytes] = []
        while len(self._buffer) >= self.frame_bytes:
            frames.append(bytes(self._buffer[: self.frame_bytes]))
            del self._buffer[: self.frame_bytes]
        return frames

    def reset(self) -> None:
        self._buffer.clear()


@dataclass(frozen=True)
class PcmCaptureResult:
    pcm: bytes
    sample_rate: int
    num_frames: int
    duration_s: float
    source: str


class AudioSubscriber:
    def __init__(self, manager: "AudioCaptureManager", *, max_chunks: int):
        self._manager = manager
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=max_chunks)
        self._closed = False

    def _push(self, chunk: bytes) -> None:
        if self._closed:
            return
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(chunk)

    def read(self, timeout: float = 1.0) -> bytes:
        if self._closed:
            raise CaptureError("subscriber is closed")
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError("timed out waiting for microphone audio") from exc

    def flush(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._manager.unsubscribe(self)


class AudioCaptureManager:
    """One long-lived ``parec`` stream with bounded subscriber fan-out."""

    def __init__(
        self,
        *,
        chunk_bytes: int = 4096,
        subscriber_chunks: int = 128,
        max_restarts: int = 3,
        restart_backoff_s: float = 0.2,
    ):
        self.chunk_bytes = chunk_bytes
        self.subscriber_chunks = subscriber_chunks
        self.max_restarts = max_restarts
        self.restart_backoff_s = restart_backoff_s

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._subscribers: set[AudioSubscriber] = set()
        self._state = "stopped"
        self._source: Optional[str] = None
        self._restarts = 0
        self._last_error: Optional[str] = None

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def status(self) -> dict:
        with self._lock:
            return {
                "state": self._state,
                "source": self._source,
                "restarts": self._restarts,
                "last_error": self._last_error,
            }

    def start(self) -> None:
        with self._lock:
            if self._state == "running":
                return
            self._stop.clear()
            self._state = "running"
            self._last_error = None
            self._thread = threading.Thread(
                target=self._reader_loop, name="jarvis-audio-capture", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if self._state == "stopped":
                return
            self._stop.set()
            proc = self._proc
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=3)
        with self._lock:
            self._state = "stopped"
            self._proc = None
            self._thread = None

    def subscribe(self) -> AudioSubscriber:
        sub = AudioSubscriber(self, max_chunks=self.subscriber_chunks)
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: AudioSubscriber) -> None:
        with self._lock:
            self._subscribers.discard(sub)

    @contextmanager
    def borrow(self) -> Iterator[AudioSubscriber]:
        """Start capture for a transient consumer and restore prior state."""
        was_running = self.state == "running"
        if not was_running:
            self.start()
        sub = self.subscribe()
        try:
            yield sub
        finally:
            sub.close()
            if not was_running:
                self.stop()

    def capture_exact(self, seconds: float, *, timeout_pad: float = 5.0) -> PcmCaptureResult:
        if seconds <= 0:
            raise recording.RecordingError("seconds must be positive")
        total_bytes = int(seconds * SAMPLE_RATE * SAMPLE_WIDTH)
        deadline = time.monotonic() + seconds + timeout_pad
        pcm = bytearray()
        source = self.status().get("source")
        with self.borrow() as sub:
            while len(pcm) < total_bytes and time.monotonic() < deadline:
                timeout = max(0.05, min(1.0, deadline - time.monotonic()))
                try:
                    chunk = sub.read(timeout=timeout)
                except TimeoutError:
                    if self.state == "failed":
                        error = self.status().get("last_error") or "capture manager failed"
                        if "no capture source" in error:
                            raise recording.CaptureSourceUnavailable(error)
                        raise recording.RecordingError(error)
                    continue
                need = total_bytes - len(pcm)
                pcm.extend(chunk[:need])
                source = self.status().get("source") or source
        if len(pcm) < total_bytes:
            raise recording.RecordingError(
                f"shared capture produced a short clip: got {len(pcm)} bytes, "
                f"expected {total_bytes} ({seconds}s @ {SAMPLE_RATE} Hz)"
            )
        frames = len(pcm) // SAMPLE_WIDTH
        return PcmCaptureResult(
            bytes(pcm), SAMPLE_RATE, frames, round(frames / SAMPLE_RATE, 3), source or ""
        )

    def _reader_loop(self) -> None:
        restarts = 0
        while not self._stop.is_set():
            source = recording.default_source()
            if not source:
                self._fail("no capture source available")
                return
            with self._lock:
                self._source = source
            try:
                proc = self._spawn_parec(source)
            except Exception as exc:
                self._fail(str(exc))
                return
            with self._lock:
                self._proc = proc
            try:
                while not self._stop.is_set():
                    chunk = proc.stdout.read(self.chunk_bytes)
                    if not chunk:
                        stderr = proc.stderr.read().decode(errors="replace").strip()
                        raise CaptureError(stderr or "parec exited")
                    self._broadcast(chunk)
            except Exception as exc:
                if self._stop.is_set():
                    break
                restarts += 1
                with self._lock:
                    self._restarts = restarts
                    self._last_error = str(exc)
                if restarts > self.max_restarts:
                    self._fail(str(exc))
                    return
                self._terminate_proc(proc)
                self._broadcast(b"")
                time.sleep(self.restart_backoff_s * restarts)
            finally:
                self._terminate_proc(proc)
        with self._lock:
            if self._state != "failed":
                self._state = "stopped"

    def _spawn_parec(self, source: str) -> subprocess.Popen:
        cmd = [
            "parec",
            "--format=s16le",
            f"--rate={SAMPLE_RATE}",
            f"--channels={CHANNELS}",
            f"--device={source}",
        ]
        try:
            return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except FileNotFoundError as exc:
            raise CaptureError("parec not found (pulseaudio-utils missing)") from exc

    def _broadcast(self, chunk: bytes) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for sub in subscribers:
            sub._push(chunk)

    def _fail(self, error: str) -> None:
        with self._lock:
            self._state = "failed"
            self._last_error = error
        self._broadcast(b"")

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass

"""Porcupine wake loop: keyword -> chime -> endpointed command -> STT."""

from __future__ import annotations

import math
import os
import struct
import threading
import time
import uuid
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Callable, Optional

import pvporcupine

from features.voice import capture, endpointing, playback, stt
from features.voice.config import VoiceSettings, get_voice_settings
from features.voice.recording import SAMPLE_RATE, SAMPLE_WIDTH

PORCUPINE_FRAME_LENGTH = 512  # Porcupine's fixed samples-per-process value
PORCUPINE_FRAME_BYTES = PORCUPINE_FRAME_LENGTH * SAMPLE_WIDTH
# Built once: unpacking a 1024-byte frame into 512 int16 every 32 ms is hot.
_PORCUPINE_UNPACK = struct.Struct("<" + "h" * PORCUPINE_FRAME_LENGTH)


class WakeConfigError(RuntimeError):
    """Wake-word configuration or engine initialization failed."""


_porcupine = None
_porcupine_lock = threading.Lock()


def read_access_key(settings: Optional[VoiceSettings] = None) -> str:
    settings = settings or get_voice_settings()
    try:
        with open(settings.picovoice_access_key_file, "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def access_key_state(settings: Optional[VoiceSettings] = None) -> str:
    return "configured" if read_access_key(settings) else "missing"


def validate_wake_files(settings: Optional[VoiceSettings] = None) -> None:
    settings = settings or get_voice_settings()
    if not read_access_key(settings):
        raise WakeConfigError("Picovoice access key is missing or empty")
    if not os.path.isfile(settings.wake_keyword_path):
        raise WakeConfigError(f"wake keyword file is missing: {settings.wake_keyword_path}")


def get_porcupine(settings: Optional[VoiceSettings] = None):
    """Load Porcupine once. Creation can validate the AccessKey over the network."""
    global _porcupine
    settings = settings or get_voice_settings()
    if _porcupine is not None:
        return _porcupine
    with _porcupine_lock:
        if _porcupine is not None:
            return _porcupine
        validate_wake_files(settings)
        try:
            engine = pvporcupine.create(
                access_key=read_access_key(settings),
                keyword_paths=[settings.wake_keyword_path],
                sensitivities=[settings.wake_sensitivity],
                device=settings.wake_device,
            )
        except Exception as exc:
            raise WakeConfigError(str(exc)) from exc
        # The capture/unpack pipeline assumes Porcupine's 16 kHz / 512-sample
        # frame contract; reject any engine that disagrees instead of silently
        # feeding it wrong-sized frames at runtime.
        mismatch = None
        if engine.sample_rate != SAMPLE_RATE:
            mismatch = f"sample_rate {engine.sample_rate} != required {SAMPLE_RATE}"
        elif getattr(engine, "frame_length", PORCUPINE_FRAME_LENGTH) != PORCUPINE_FRAME_LENGTH:
            mismatch = f"frame_length {engine.frame_length} != required {PORCUPINE_FRAME_LENGTH}"
        if mismatch:
            try:
                engine.delete()
            finally:
                pass
            raise WakeConfigError(f"Porcupine {mismatch}")
        _porcupine = engine
        return _porcupine


def reset_porcupine() -> None:
    global _porcupine
    with _porcupine_lock:
        if _porcupine is not None:
            _porcupine.delete()
            _porcupine = None


def engine_version() -> str:
    try:
        return version("pvporcupine")
    except PackageNotFoundError:
        return "unknown"


def activation_chime(
    *, sample_rate: int = SAMPLE_RATE, duration_s: float = 0.24, frequency_hz: float = 880.0
) -> bytes:
    """Generate a short in-memory s16le activation tone."""
    frames = int(sample_rate * duration_s)
    out = bytearray()
    for i in range(frames):
        # Light envelope avoids a hard click at the start/end.
        pos = i / max(frames - 1, 1)
        envelope = min(1.0, pos * 12, (1.0 - pos) * 12)
        sample = int(0.25 * envelope * 32767 * math.sin(2 * math.pi * frequency_hz * i / sample_rate))
        out.extend(struct.pack("<h", sample))
    return bytes(out)


EventSink = Callable[[str, dict, Optional[str], Optional[str]], uuid.UUID]


@dataclass
class WakeLoopStatus:
    state: str = "stopped"
    started_at: Optional[float] = None
    detections: int = 0
    last_detection_at: Optional[float] = None
    last_error: Optional[str] = None


class WakeWordLoop:
    """Background wake-word loop. One detection is processed at a time."""

    def __init__(
        self,
        manager: capture.AudioCaptureManager,
        *,
        event_sink: EventSink,
        settings_factory: Callable[[], VoiceSettings] = get_voice_settings,
        transcriber: Callable[[bytes, Optional[str]], dict] = stt.transcribe_pcm,
        play_chime: Callable[[bytes], None] = playback.play_pcm,
    ):
        self.manager = manager
        self.event_sink = event_sink
        self.settings_factory = settings_factory
        self.transcriber = transcriber
        self.play_chime = play_chime
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = WakeLoopStatus()

    def start(self, *, trigger: str = "api") -> None:
        settings = self.settings_factory()
        if not settings.wake_enabled:
            raise WakeConfigError("wake word is disabled (VOICE_WAKE_ENABLED=false)")
        get_porcupine(settings)
        with self._lock:
            if self._status.state == "running":
                return
            self._stop.clear()
            self.manager.start()
            self._status.state = "running"
            self._status.started_at = time.time()
            self._status.last_error = None
            self._thread = threading.Thread(target=self._run, name="jarvis-wake-loop", daemon=True)
            self._thread.start()
        self.event_sink(
            "voice.wake_started",
            {
                "trigger": trigger,
                "keyword": os.path.basename(settings.wake_keyword_path),
                "sensitivity": settings.wake_sensitivity,
            },
            None,
            None,
        )

    def stop(self, *, trigger: str = "api") -> None:
        settings = self.settings_factory()
        with self._lock:
            if self._status.state == "stopped":
                return
            self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5)
        with self._lock:
            self._status.state = "stopped"
            self._thread = None
        self.event_sink(
            "voice.wake_stopped",
            {
                "trigger": trigger,
                "keyword": os.path.basename(settings.wake_keyword_path),
                "sensitivity": settings.wake_sensitivity,
            },
            None,
            None,
        )

    def status(self) -> dict:
        settings = self.settings_factory()
        with self._lock:
            state = self._status.state
            started_at = self._status.started_at
            uptime = round(time.time() - started_at, 3) if started_at and state == "running" else None
            detections = self._status.detections
            last_detection = self._status.last_detection_at
            last_error = self._status.last_error
        return {
            "enabled": settings.wake_enabled,
            "state": state,
            "autostart": settings.wake_autostart,
            "started_at": started_at,
            "uptime_s": uptime,
            "detections": detections,
            "last_detection_at": last_detection,
            "last_error": last_error,
            "keyword": os.path.basename(settings.wake_keyword_path),
            "sensitivity": settings.wake_sensitivity,
            "engine_version": engine_version(),
            "store_transcript": settings.wake_store_transcript,
            "capture": self.manager.status(),
            "access_key": access_key_state(settings),
        }

    def readiness(self) -> tuple[bool, Optional[str]]:
        settings = self.settings_factory()
        if not settings.wake_enabled:
            return True, None
        if self.manager.state == "failed":
            return False, self.manager.status().get("last_error") or "capture manager failed"
        with self._lock:
            if self._status.state == "failed":
                return False, self._status.last_error or "wake loop failed"
        try:
            validate_wake_files(settings)
            get_porcupine(settings)
        except Exception as exc:
            return False, str(exc)
        return True, None

    def _run(self) -> None:
        sub = self.manager.subscribe()
        # start() already created + validated the engine; fetch the cached
        # instance once rather than rebuilding settings on every frame.
        try:
            porcupine = get_porcupine(self.settings_factory())
        except Exception as exc:
            self._fail(str(exc))
            sub.close()
            return
        assembler = capture.FrameAssembler(PORCUPINE_FRAME_BYTES)
        try:
            while not self._stop.is_set():
                try:
                    chunk = sub.read(timeout=0.25)
                except TimeoutError:
                    if self.manager.state == "failed":
                        self._fail(self.manager.status().get("last_error") or "capture failed")
                        return
                    continue
                if not chunk:
                    assembler.reset()
                    continue
                for frame in assembler.push(chunk):
                    if self._stop.is_set():
                        return
                    try:
                        detected = porcupine.process(_PORCUPINE_UNPACK.unpack(frame)) >= 0
                    except Exception as exc:
                        self._fail(str(exc))
                        return
                    if detected:
                        assembler.reset()
                        self._handle_detection(sub)
        finally:
            sub.close()

    def _handle_detection(self, sub: capture.AudioSubscriber) -> None:
        settings = self.settings_factory()
        correlation_id = str(uuid.uuid4())
        chime_ok = True
        try:
            self.play_chime(activation_chime())
        except Exception:
            chime_ok = False
        sub.flush()

        with self._lock:
            self._status.detections += 1
            self._status.last_detection_at = time.time()

        wake_event_id = self.event_sink(
            "voice.wake_detected",
            {
                "keyword": os.path.basename(settings.wake_keyword_path),
                "sensitivity": settings.wake_sensitivity,
                "capture_source": self.manager.status().get("source"),
                "engine_version": engine_version(),
                "chime": chime_ok,
            },
            correlation_id,
            None,
        )

        endpoint = endpointing.SpeechEndpoint(
            endpointing.EndpointConfig(
                aggressiveness=settings.wake_vad_aggressiveness,
                endpoint_silence_ms=settings.wake_endpoint_silence_ms,
                no_speech_timeout_s=settings.wake_no_speech_timeout_seconds,
                max_command_s=settings.wake_max_command_seconds,
            )
        )
        vad_assembler = capture.FrameAssembler(endpointing.FRAME_BYTES)
        command = bytearray()

        while not self._stop.is_set():
            try:
                chunk = sub.read(timeout=0.25)
            except TimeoutError:
                if self.manager.state == "failed":
                    self._wake_failed("capture", self.manager.status().get("last_error"), correlation_id, wake_event_id)
                    return
                continue
            if not chunk:
                vad_assembler.reset()
                continue
            for frame in vad_assembler.push(chunk):
                command.extend(frame)
                try:
                    reason = endpoint.process(frame)
                except Exception as exc:
                    self._wake_failed("endpointing", str(exc), correlation_id, wake_event_id)
                    return
                if reason is None:
                    continue
                if reason == "no_speech":
                    self._wake_failed("no_speech", "wake detected but no speech followed", correlation_id, wake_event_id)
                    sub.flush()
                    return
                self._transcribe_command(bytes(command), reason, correlation_id, wake_event_id)
                sub.flush()
                return

    def _transcribe_command(
        self, pcm: bytes, endpoint_reason: str, correlation_id: str, wake_event_id: uuid.UUID
    ) -> None:
        settings = self.settings_factory()
        try:
            result = self.transcriber(pcm, None)
        except Exception as exc:
            self.event_sink(
                "voice.transcription_failed",
                {
                    "source": "wake",
                    "model": settings.stt_model,
                    "device": settings.stt_device,
                    "compute_type": settings.stt_compute_type,
                    "endpoint_reason": endpoint_reason,
                    "error": str(exc),
                },
                correlation_id,
                str(wake_event_id),
            )
            return
        payload = _wake_transcribed_payload(result, endpoint_reason, settings.wake_store_transcript)
        self.event_sink("voice.transcribed", payload, correlation_id, str(wake_event_id))

    def _wake_failed(
        self, reason: str, error: Optional[str], correlation_id: str, wake_event_id: Optional[uuid.UUID]
    ) -> None:
        self.event_sink(
            "voice.wake_failed",
            {"reason": reason, "error": error or reason},
            correlation_id,
            str(wake_event_id) if wake_event_id else None,
        )

    def _fail(self, error: str) -> None:
        with self._lock:
            self._status.state = "failed"
            self._status.last_error = error


def _wake_transcribed_payload(result: dict, endpoint_reason: str, store_text: bool) -> dict:
    payload = {
        "source": "wake",
        "text_stored": store_text,
        "endpoint_reason": endpoint_reason,
        "language": result["language"],
        "language_probability": result["language_probability"],
        "duration_s": result["duration_s"],
        "latency_s": result.get("latency_s"),
        "model": result["model"],
        "device": result["device"],
        "compute_type": result["compute_type"],
    }
    if store_text:
        payload["text"] = result["text"]
        payload["segments"] = result["segments"]
    else:
        sanitized_segments = []
        for seg in result.get("segments", []):
            sanitized_segments.append({k: v for k, v in seg.items() if k != "text"})
        payload["segments"] = sanitized_segments
    return payload

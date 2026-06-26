"""openWakeWord wake loop: detection -> chime -> endpointed command -> STT."""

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

import numpy as np
import openwakeword.model as oww_model

from features.voice import capture, endpointing, playback, stt
from features.voice.config import VoiceSettings, get_voice_settings
from features.voice.recording import SAMPLE_RATE, SAMPLE_WIDTH

# openWakeWord consumes 16 kHz mono s16le audio in 80 ms (1280-sample) chunks —
# its canonical step. The capture stream is re-framed to exactly this size.
WAKE_FRAME_SAMPLES = 1280
WAKE_FRAME_BYTES = WAKE_FRAME_SAMPLES * SAMPLE_WIDTH
# Feature models shared by every openWakeWord model, baked alongside the wake model.
MELSPEC_MODEL = "melspectrogram.onnx"
EMBEDDING_MODEL = "embedding_model.onnx"


class WakeConfigError(RuntimeError):
    """Wake-word configuration or model load failed."""


_model = None
_model_lock = threading.Lock()


def _feature_model_paths(settings: VoiceSettings) -> tuple[str, str]:
    return (
        os.path.join(settings.wake_model_dir, MELSPEC_MODEL),
        os.path.join(settings.wake_model_dir, EMBEDDING_MODEL),
    )


def validate_wake_files(settings: Optional[VoiceSettings] = None) -> None:
    """Confirm every local model the wake loop needs is present (no download)."""
    settings = settings or get_voice_settings()
    if not os.path.isfile(settings.wake_model_path):
        raise WakeConfigError(f"wake model file is missing: {settings.wake_model_path}")
    mel, emb = _feature_model_paths(settings)
    if not os.path.isfile(mel):
        raise WakeConfigError(f"openWakeWord melspectrogram model is missing: {mel}")
    if not os.path.isfile(emb):
        raise WakeConfigError(f"openWakeWord embedding model is missing: {emb}")


def get_model(settings: Optional[VoiceSettings] = None):
    """Load the openWakeWord model once and cache it.

    Loads from explicit local paths on the configured backend (ONNX by default,
    on CPU via onnxruntime so it never contends with faster-whisper for the GPU).
    Fully offline — no first-request download.
    """
    global _model
    settings = settings or get_voice_settings()
    if _model is not None:
        return _model
    with _model_lock:
        if _model is not None:
            return _model
        validate_wake_files(settings)
        mel, emb = _feature_model_paths(settings)
        try:
            engine = oww_model.Model(
                wakeword_models=[settings.wake_model_path],
                melspec_model_path=mel,
                embedding_model_path=emb,
                inference_framework=settings.wake_inference_framework,
            )
        except Exception as exc:
            raise WakeConfigError(str(exc)) from exc
        # The loop reads the score under the configured key every frame; if the
        # loaded model doesn't expose it, fail fast instead of never triggering.
        if settings.wake_model_key not in engine.models:
            loaded = ", ".join(engine.models) or "none"
            raise WakeConfigError(
                f"wake model key {settings.wake_model_key!r} not found "
                f"(loaded models: {loaded})"
            )
        _model = engine
        return _model


def reset_model() -> None:
    global _model
    with _model_lock:
        _model = None


def engine_version() -> str:
    try:
        return version("openwakeword")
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
# Hands a finished wake transcript to the core turn handler:
# (text, source, correlation_id, causation_id).
TurnTrigger = Callable[[str, str, Optional[str], Optional[str]], None]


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
        turn_trigger: Optional[TurnTrigger] = None,
    ):
        self.manager = manager
        self.event_sink = event_sink
        self.settings_factory = settings_factory
        self.transcriber = transcriber
        self.play_chime = play_chime
        # Injected so wake.py stays DB-free and HTTP-free; the service wires this
        # to a POST to jarvis-core /voice/turn. Default no-op = transcribe only.
        self.turn_trigger = turn_trigger or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = WakeLoopStatus()

    def _lifecycle_payload(self, settings: VoiceSettings, trigger: str) -> dict:
        return {
            "trigger": trigger,
            "model": os.path.basename(settings.wake_model_path),
            "threshold": settings.wake_threshold,
        }

    def start(self, *, trigger: str = "api") -> None:
        settings = self.settings_factory()
        if not settings.wake_enabled:
            raise WakeConfigError("wake word is disabled (VOICE_WAKE_ENABLED=false)")
        get_model(settings)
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
            "voice.wake_started", self._lifecycle_payload(settings, trigger), None, None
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
            "voice.wake_stopped", self._lifecycle_payload(settings, trigger), None, None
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
            "model": os.path.basename(settings.wake_model_path),
            "threshold": settings.wake_threshold,
            "engine": "openwakeword",
            "engine_version": engine_version(),
            "inference_framework": settings.wake_inference_framework,
            "store_transcript": settings.wake_store_transcript,
            "capture": self.manager.status(),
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
            get_model(settings)
        except Exception as exc:
            return False, str(exc)
        return True, None

    def _run(self) -> None:
        sub = self.manager.subscribe()
        settings = self.settings_factory()
        # start() already created + validated the model; fetch the cached instance
        # once rather than rebuilding settings on every frame.
        try:
            model = get_model(settings)
        except Exception as exc:
            self._fail(str(exc))
            sub.close()
            return
        key = settings.wake_model_key
        threshold = settings.wake_threshold
        model.reset()  # discard any features buffered by a previous run
        assembler = capture.FrameAssembler(WAKE_FRAME_BYTES)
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
                    model.reset()  # capture gap -> drop the now-discontinuous buffer
                    continue
                for frame in assembler.push(chunk):
                    if self._stop.is_set():
                        return
                    samples = np.frombuffer(frame, dtype=np.int16)
                    try:
                        score = model.predict(samples).get(key, 0.0)
                    except Exception as exc:
                        self._fail(str(exc))
                        return
                    if score >= threshold:
                        assembler.reset()
                        model.reset()  # avoid re-triggering on the same activation
                        self._handle_detection(sub)
                        model.reset()  # resume scanning without the command in the buffer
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
                "model": os.path.basename(settings.wake_model_path),
                "threshold": settings.wake_threshold,
                "capture_source": self.manager.status().get("source"),
                "engine": "openwakeword",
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
        transcribed_id = self.event_sink(
            "voice.transcribed", payload, correlation_id, str(wake_event_id)
        )
        # The live turn uses the real text even when the event is redacted
        # (store_transcript=false) — privacy constrains the log, not the response.
        self._maybe_trigger_turn(result.get("text", ""), correlation_id, transcribed_id)

    def _maybe_trigger_turn(
        self, text: str, correlation_id: str, causation_id: uuid.UUID
    ) -> None:
        if not text or not text.strip():
            return  # silence -> empty transcript -> nothing to answer
        try:
            self.turn_trigger(text, "wake", correlation_id, str(causation_id))
        except Exception:
            # Best-effort hand-off: a core/turn failure must never kill the loop.
            pass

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

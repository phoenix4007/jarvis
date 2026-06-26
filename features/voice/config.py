"""Voice feature configuration (``VOICE_*`` keys), read from the environment.

Per PRD §3 a feature owns its config; only cross-cutting infra keys live in
``core/config.py``. ``PULSE_SERVER`` / ``PULSE_COOKIE`` keep their standard
external names — paplay/parec/pactl read them directly, so (like
``DATABASE_URL``) they are not renamed into the ``VOICE_*`` namespace.

Two capabilities live here: Piper **TTS** (``VOICE_MODEL*``, CPU) and
faster-whisper **STT** (``VOICE_STT_*``, CUDA-first). Defaults are read per call
(``default_factory``) so the runtime always reflects the container environment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _wake_threshold() -> float:
    # openWakeWord scores each frame in [0, 1]; detection fires at/above this
    # threshold. An out-of-range env falls back to the default rather than making
    # the loop un-triggerable (1.0) or trigger-happy (0.0).
    value = _env_float("VOICE_WAKE_THRESHOLD", 0.5)
    return value if 0.0 <= value <= 1.0 else 0.5


def _wake_vad_aggressiveness() -> int:
    # webrtcvad accepts modes 0–3 only.
    value = _env_int("VOICE_WAKE_VAD_AGGRESSIVENESS", 2)
    return value if 0 <= value <= 3 else 2


@dataclass(frozen=True)
class VoiceSettings:
    # --- Piper TTS (CPU) ---------------------------------------------------
    # Voice model baked into the image at <model_dir>/<model>.onnx.
    model: str = field(default_factory=lambda: _env("VOICE_MODEL", "en_US-lessac-medium"))
    model_dir: str = field(default_factory=lambda: _env("VOICE_MODEL_DIR", "/models"))
    # Core-side VoiceFeature talks to the jarvis-voice service here.
    service_url: str = field(
        default_factory=lambda: _env("VOICE_SERVICE_URL", "http://jarvis-voice:8200")
    )
    request_timeout: float = field(
        default_factory=lambda: float(_env("VOICE_REQUEST_TIMEOUT", "30"))
    )
    # Upper bound on a single /speak request (API validation).
    max_text_chars: int = field(default_factory=lambda: _env_int("VOICE_MAX_TEXT_CHARS", 2000))

    # --- faster-whisper STT (CUDA-first; CPU by config only) ---------------
    # Model baked at <stt_model_dir>/<stt_model> (a directory, loaded locally).
    stt_model: str = field(default_factory=lambda: _env("VOICE_STT_MODEL", "base.en"))
    stt_model_dir: str = field(
        default_factory=lambda: _env("VOICE_STT_MODEL_DIR", "/models/faster-whisper")
    )
    # Default runtime: cuda + float16. CPU fallback is config-only (cpu + int8 +
    # threads); there is NO silent fallback — if cuda is set and fails, /ready fails.
    stt_device: str = field(default_factory=lambda: _env("VOICE_STT_DEVICE", "cuda"))
    stt_compute_type: str = field(
        default_factory=lambda: _env("VOICE_STT_COMPUTE_TYPE", "float16")
    )
    stt_cpu_threads: int = field(default_factory=lambda: _env_int("VOICE_STT_CPU_THREADS", 0))
    stt_language: str = field(default_factory=lambda: _env("VOICE_STT_LANGUAGE", "en"))
    stt_vad_enabled: bool = field(default_factory=lambda: _env_bool("VOICE_STT_VAD_ENABLED", True))
    stt_vad_min_silence_ms: int = field(
        default_factory=lambda: _env_int("VOICE_STT_VAD_MIN_SILENCE_MS", 500)
    )

    # --- Capture / upload limits -------------------------------------------
    max_upload_mb: int = field(default_factory=lambda: _env_int("VOICE_MAX_UPLOAD_MB", 25))
    max_record_seconds: int = field(
        default_factory=lambda: _env_int("VOICE_MAX_RECORD_SECONDS", 30)
    )

    # --- Conversation turn hand-off (task 1.5) -----------------------------
    # After a wake transcript, jarvis-voice calls jarvis-core to run the spoken
    # turn (text -> LLM -> /speak). The wake path is the default spoken loop;
    # /listen only triggers a turn when explicitly enabled; /transcribe never does.
    core_service_url: str = field(
        default_factory=lambda: _env("CORE_SERVICE_URL", "http://jarvis-core:8100")
    )
    turn_enabled: bool = field(default_factory=lambda: _env_bool("VOICE_TURN_ENABLED", True))
    listen_turn_enabled: bool = field(
        default_factory=lambda: _env_bool("VOICE_LISTEN_TURN_ENABLED", False)
    )
    # Generous: a turn spans LLM completion + Piper synthesis/playback in core.
    turn_timeout: float = field(default_factory=lambda: _env_float("VOICE_TURN_TIMEOUT", 120.0))

    # --- Wake word (openWakeWord) + endpointing ----------------------------
    # Continuous listening is opt-in; a fresh clone must never monitor a mic.
    # openWakeWord runs locally on its ONNX backend (no key, no cloud). The
    # pretrained "hey jarvis" model + the shared melspectrogram/embedding feature
    # models are baked into the image under wake_model_dir at build time, so the
    # runtime is fully offline — no first-request download.
    wake_enabled: bool = field(default_factory=lambda: _env_bool("VOICE_WAKE_ENABLED", False))
    wake_autostart: bool = field(default_factory=lambda: _env_bool("VOICE_WAKE_AUTOSTART", True))
    wake_store_transcript: bool = field(
        default_factory=lambda: _env_bool("VOICE_WAKE_STORE_TRANSCRIPT", False)
    )
    # Directory holding the baked openWakeWord models (wake + melspectrogram +
    # embedding). Feature models are loaded from here alongside the wake model.
    wake_model_dir: str = field(
        default_factory=lambda: _env("VOICE_WAKE_MODEL_DIR", "/models/openwakeword")
    )
    # The wake-word classifier model itself (ONNX). Swap to a custom-trained
    # model by pointing this at a different .onnx in wake_model_dir.
    wake_model_path: str = field(
        default_factory=lambda: _env(
            "VOICE_WAKE_MODEL_PATH", "/models/openwakeword/hey_jarvis_v0.1.onnx"
        )
    )
    wake_threshold: float = field(default_factory=_wake_threshold)
    wake_inference_framework: str = field(
        default_factory=lambda: _env("VOICE_WAKE_INFERENCE_FRAMEWORK", "onnx")
    )
    wake_vad_aggressiveness: int = field(default_factory=_wake_vad_aggressiveness)
    wake_endpoint_silence_ms: int = field(
        default_factory=lambda: _env_int("VOICE_WAKE_ENDPOINT_SILENCE_MS", 800)
    )
    wake_no_speech_timeout_seconds: float = field(
        default_factory=lambda: _env_float("VOICE_WAKE_NO_SPEECH_TIMEOUT_SECONDS", 5.0)
    )
    wake_max_command_seconds: float = field(
        default_factory=lambda: _env_float("VOICE_WAKE_MAX_COMMAND_SECONDS", 15.0)
    )

    @property
    def model_path(self) -> str:
        return os.path.join(self.model_dir, f"{self.model}.onnx")

    @property
    def stt_model_path(self) -> str:
        """Local directory the baked faster-whisper model lives in."""
        return os.path.join(self.stt_model_dir, self.stt_model)

    @property
    def wake_model_key(self) -> str:
        """The score key openWakeWord exposes for the wake model.

        openWakeWord names a loaded model by its filename without the extension
        (e.g. ``hey_jarvis_v0.1.onnx`` -> ``hey_jarvis_v0.1``), so the prediction
        dict is keyed by this. Derived from the path so a custom model works too.
        """
        return os.path.splitext(os.path.basename(self.wake_model_path))[0]

    @property
    def cuda_selected(self) -> bool:
        return self.stt_device.strip().lower() == "cuda"


def get_voice_settings() -> VoiceSettings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return VoiceSettings()

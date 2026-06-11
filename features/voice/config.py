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


def _wake_sensitivity() -> float:
    # Porcupine rejects values outside [0, 1]; an invalid env falls back to the
    # default rather than taking the engine down at init.
    value = _env_float("VOICE_WAKE_SENSITIVITY", 0.65)
    return value if 0.0 <= value <= 1.0 else 0.65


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

    # --- Wake word (Porcupine) + endpointing -------------------------------
    # Continuous listening is opt-in; a fresh clone must never monitor a mic.
    wake_enabled: bool = field(default_factory=lambda: _env_bool("VOICE_WAKE_ENABLED", False))
    wake_autostart: bool = field(default_factory=lambda: _env_bool("VOICE_WAKE_AUTOSTART", True))
    wake_store_transcript: bool = field(
        default_factory=lambda: _env_bool("VOICE_WAKE_STORE_TRANSCRIPT", False)
    )
    picovoice_access_key_file: str = field(
        default_factory=lambda: _env(
            "VOICE_PICOVOICE_ACCESS_KEY_FILE", "/run/secrets/picovoice_access_key"
        )
    )
    wake_keyword_path: str = field(
        default_factory=lambda: _env(
            "VOICE_WAKE_KEYWORD_PATH", "/run/porcupine/hey_jarvis_linux.ppn"
        )
    )
    wake_sensitivity: float = field(default_factory=_wake_sensitivity)
    wake_device: str = field(default_factory=lambda: _env("VOICE_WAKE_DEVICE", "cpu"))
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
    def cuda_selected(self) -> bool:
        return self.stt_device.strip().lower() == "cuda"


def get_voice_settings() -> VoiceSettings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return VoiceSettings()

"""Voice feature configuration (``VOICE_*`` keys), read from the environment.

Per PRD §3 a feature owns its config; only cross-cutting infra keys live in
``core/config.py``. ``PULSE_SERVER`` / ``PULSE_COOKIE`` keep their standard
external names — paplay/pactl read them directly, so (like ``DATABASE_URL``)
they are not renamed into the ``VOICE_*`` namespace.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class VoiceSettings:
    # Piper voice model (baked into the jarvis-voice image at <model_dir>/<model>.onnx).
    model: str = _env("VOICE_MODEL", "en_US-lessac-medium")
    model_dir: str = _env("VOICE_MODEL_DIR", "/models")
    # Core-side VoiceFeature talks to the jarvis-voice service here.
    service_url: str = _env("VOICE_SERVICE_URL", "http://jarvis-voice:8200")
    request_timeout: float = float(_env("VOICE_REQUEST_TIMEOUT", "30"))
    # Upper bound on a single /speak request (API validation).
    max_text_chars: int = int(_env("VOICE_MAX_TEXT_CHARS", "2000"))

    @property
    def model_path(self) -> str:
        return os.path.join(self.model_dir, f"{self.model}.onnx")


def get_voice_settings() -> VoiceSettings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return VoiceSettings()

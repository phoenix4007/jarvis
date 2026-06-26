"""Voice feature (core side) — speaks via the jarvis-voice service.

Implements the Feature contract. The actual Piper synthesis + PulseAudio
playback live in the jarvis-voice container; this calls it over HTTP at
``VOICE_SERVICE_URL``. Discovered by the orchestrator inside jarvis-core, so it
depends only on httpx + config — never on piper.

Tool: ``voice.speak_text`` (``feature.verb_noun``). Events are emitted by the
service, not here.
"""

from __future__ import annotations

from typing import Callable, Optional

import httpx

from features.base import Feature
from features.voice.config import get_voice_settings


class VoiceFeature(Feature):
    @property
    def name(self) -> str:
        return "voice"

    def tools(self) -> dict[str, Callable]:
        return {"voice.speak_text": self.speak_text}

    def speak_text(
        self,
        text: str,
        *,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
    ) -> dict:
        """Speak ``text`` aloud via the jarvis-voice service. Returns its reply.

        ``causation_id`` links the spoken event back to ``conversation.responded``
        so the turn's causation chain stays intact through to ``voice.spoken``.
        """
        settings = get_voice_settings()
        resp = httpx.post(
            f"{settings.service_url}/speak",
            json={
                "text": text,
                "correlation_id": correlation_id,
                "causation_id": causation_id,
            },
            timeout=settings.request_timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def start(self) -> None:  # the service runs as its own container
        pass

    def stop(self) -> None:
        pass

    def health(self) -> dict:
        settings = get_voice_settings()
        try:
            resp = httpx.get(f"{settings.service_url}/health", timeout=5.0)
        except Exception as exc:
            return {"status": "unavailable", "service": settings.service_url, "error": str(exc)}
        if resp.status_code == 200:
            return {"status": "ok", "service": settings.service_url}
        return {"status": "degraded", "service": settings.service_url, "code": resp.status_code}

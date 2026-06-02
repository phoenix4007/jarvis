"""jarvis-voice service — Piper TTS spoken over the PulseAudio socket.

Endpoints (production health-check standard):
- ``GET /health`` — liveness: the process is up.
- ``GET /ready``  — true voice readiness: the Piper model loads, the Pulse
  server is reachable, AND Postgres is reachable (``voice.spoken`` is an
  event-log action, so a voice that can't log isn't ready). Returns 503 until
  all three hold (the Docker healthcheck targets ``/ready`` so "healthy" means
  "can actually speak and record it").
- ``POST /speak`` — synthesize text and play it; logs ``voice.spoken`` on
  success and ``voice.speech_failed`` on failure to the Postgres event log.

Runs only in the jarvis-voice container (it needs piper + paplay).
"""

from __future__ import annotations

import os
import tempfile
from typing import Optional

from fastapi import FastAPI, Response
from pydantic import BaseModel, Field, field_validator

from core import db
from core.event_log import append_event
from features.voice import playback, tts
from features.voice.config import get_voice_settings

ACTOR = "jarvis-voice"

app = FastAPI(title="JARVIS Voice")
_settings = get_voice_settings()


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=_settings.max_text_chars)
    correlation_id: Optional[str] = None

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
def ready(response: Response) -> dict:
    model_ok = True
    model_error: Optional[str] = None
    try:
        tts.get_voice()  # cached after the first successful load
    except Exception as exc:  # model missing / unreadable
        model_ok = False
        model_error = str(exc)

    pulse_ok = playback.pulse_ready()
    postgres_ok = db.ping()  # voice.spoken must be loggable for "ready" to hold
    is_ready = model_ok and pulse_ok and postgres_ok

    if not is_ready:
        response.status_code = 503
    body = {
        "status": "ready" if is_ready else "not ready",
        "model": model_ok,
        "pulse": pulse_ok,
        "postgres": postgres_ok,
    }
    if model_error:
        body["error"] = model_error
    return body


@app.post("/speak")
def speak(req: SpeakRequest, response: Response) -> dict:
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-voice-")
    os.close(fd)
    try:
        result = tts.synthesize_to_wav(req.text, path)
        playback.play_wav(path)
    except Exception as exc:
        append_event(
            "voice.speech_failed",
            actor=ACTOR,
            payload={
                "text_chars": len(req.text),
                "model": _settings.model,
                "error": str(exc),
            },
            correlation_id=req.correlation_id,
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

    append_event(
        "voice.spoken",
        actor=ACTOR,
        payload={
            "text_chars": len(req.text),
            "model": _settings.model,
            "sample_rate": result.sample_rate,
            "duration_s": result.duration_s,
        },
        correlation_id=req.correlation_id,
    )
    return {
        "status": "spoken",
        "model": _settings.model,
        "sample_rate": result.sample_rate,
        "duration_s": result.duration_s,
    }

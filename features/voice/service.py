"""jarvis-voice service — Piper TTS (speak) + faster-whisper STT (transcribe/listen).

Endpoints (production health-check standard):
- ``GET /health`` — liveness: the process is up.
- ``GET /ready``  — true readiness, 200 only when every hard gate holds:
  Piper TTS model loads, faster-whisper STT model loads (on the configured
  device — when ``VOICE_STT_DEVICE=cuda`` this is a real CUDA load, no silent
  fallback), Pulse server reachable, AND Postgres reachable. Reports
  ``capture_source`` for visibility but a *missing mic does not* fail readiness
  (the service can still transcribe uploads).
- ``POST /speak``      — synthesize text and play it (logs ``voice.spoken`` /
  ``voice.speech_failed``).
- ``POST /transcribe`` — multipart audio upload → transcript (logs
  ``voice.transcribed`` / ``voice.transcription_failed``).
- ``POST /listen``     — record the mic for N seconds → transcript (same events).

Raw audio bytes are never written to Postgres — only transcript text + metadata.
Runs only in the jarvis-voice container (piper + faster-whisper + paplay/parec).
"""

from __future__ import annotations

import os
import tempfile
from typing import Any, Optional

from fastapi import FastAPI, File, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from core import db
from core.event_log import append_event
from features.voice import playback, recording, stt, tts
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


class ListenRequest(BaseModel):
    seconds: float = Field(default=5.0, gt=0)
    language: Optional[str] = None
    correlation_id: Optional[str] = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


def _tts_ready() -> tuple[bool, Optional[str]]:
    try:
        tts.get_voice()  # cached after the first successful load
        return True, None
    except Exception as exc:  # model missing / unreadable
        return False, str(exc)


def _stt_ready() -> tuple[bool, Optional[str]]:
    try:
        stt.get_model()  # loads on the configured device; cached after success
        return True, None
    except Exception as exc:  # model missing OR CUDA load failed (no fallback)
        return False, str(exc)


@app.get("/ready")
def ready(response: Response) -> dict:
    settings = get_voice_settings()

    tts_ok, tts_err = _tts_ready()
    stt_ok, stt_err = _stt_ready()
    pulse_ok = playback.pulse_ready()
    postgres_ok = db.ping()  # voice.transcribed/spoken must be loggable
    capture_source = recording.default_source()  # informational — does NOT gate

    is_ready = tts_ok and stt_ok and pulse_ok and postgres_ok

    body: dict[str, Any] = {
        "status": "ready" if is_ready else "not ready",
        "tts_model": tts_ok,
        "stt_model": stt_ok,
        "pulse": pulse_ok,
        "postgres": postgres_ok,
        "capture_source": capture_source,
    }
    if settings.cuda_selected:
        # GPU is "up" only if the model actually loaded on CUDA — never faked.
        body["gpu"] = stt_ok
    errors = {}
    if tts_err:
        errors["tts_model"] = tts_err
    if stt_err:
        errors["stt_model"] = stt_err
    if errors:
        body["errors"] = errors

    if not is_ready:
        response.status_code = 503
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
        _safe_remove(path)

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


def _transcribed_payload(source: str, result: dict[str, Any]) -> dict[str, Any]:
    """Event payload for a successful transcription (text + metadata, no audio)."""
    return {
        "source": source,
        "text": result["text"],
        "language": result["language"],
        "language_probability": result["language_probability"],
        "duration_s": result["duration_s"],
        "latency_s": result.get("latency_s"),
        "model": result["model"],
        "device": result["device"],
        "compute_type": result["compute_type"],
        "segments": result["segments"],
    }


def _log_transcription_failed(
    source: str, error: str, *, duration_s: Optional[float], correlation_id: Optional[str]
) -> None:
    settings = get_voice_settings()
    payload: dict[str, Any] = {
        "source": source,
        "model": settings.stt_model,
        "device": settings.stt_device,
        "compute_type": settings.stt_compute_type,
        "error": error,
    }
    if duration_s is not None:
        payload["duration_s"] = duration_s
    append_event(
        "voice.transcription_failed",
        actor=ACTOR,
        payload=payload,
        correlation_id=correlation_id,
    )


@app.post("/transcribe")
async def transcribe(
    response: Response,
    file: UploadFile = File(...),
    correlation_id: Optional[str] = None,
) -> dict:
    settings = get_voice_settings()

    content_type = (file.content_type or "").lower()
    if not content_type.startswith("audio/"):
        response.status_code = 415
        return {"status": "rejected", "error": f"non-audio content type: {file.content_type!r}"}

    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)  # one over the cap is enough to detect oversize
    if not data:
        response.status_code = 400
        return {"status": "rejected", "error": "empty upload"}
    if len(data) > max_bytes:
        response.status_code = 413
        return {
            "status": "rejected",
            "error": f"upload exceeds VOICE_MAX_UPLOAD_MB={settings.max_upload_mb}",
        }

    fd, path = tempfile.mkstemp(suffix=".audio", prefix="jarvis-stt-")
    os.write(fd, data)
    os.close(fd)
    try:
        # STT is blocking (ctranslate2/CUDA). The upload is already written, so
        # hand the file to the threadpool and keep the event loop free for other
        # requests instead of stalling it for the whole transcription.
        result = await run_in_threadpool(stt.transcribe_file, path)
    except stt.AudioDecodeError as exc:
        # Undecodable bytes are the caller's fault → 400 (still audit-logged),
        # not a 500. Real STT/model/internal failures fall through to 500 below.
        _log_transcription_failed(
            "upload", str(exc), duration_s=None, correlation_id=correlation_id
        )
        response.status_code = 400
        return {"status": "rejected", "error": f"invalid audio: {exc}"}
    except Exception as exc:
        _log_transcription_failed(
            "upload", str(exc), duration_s=None, correlation_id=correlation_id
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}
    finally:
        _safe_remove(path)

    append_event(
        "voice.transcribed",
        actor=ACTOR,
        payload=_transcribed_payload("upload", result),
        correlation_id=correlation_id,
    )
    return {"status": "transcribed", "source": "upload", **result}


@app.post("/listen")
def listen(req: ListenRequest, response: Response) -> dict:
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-listen-")
    os.close(fd)
    try:
        rec = recording.record_to_wav(req.seconds, path)
    except recording.CaptureSourceUnavailable as exc:
        _safe_remove(path)
        _log_transcription_failed(
            "listen", str(exc), duration_s=None, correlation_id=req.correlation_id
        )
        response.status_code = 503  # precondition: no mic routed in
        return {"status": "failed", "error": str(exc)}
    except Exception as exc:
        _safe_remove(path)
        _log_transcription_failed(
            "listen", str(exc), duration_s=None, correlation_id=req.correlation_id
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}

    try:
        result = stt.transcribe_file(path, language=req.language)
    except Exception as exc:
        _log_transcription_failed(
            "listen", str(exc), duration_s=rec.duration_s, correlation_id=req.correlation_id
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}
    finally:
        _safe_remove(path)

    append_event(
        "voice.transcribed",
        actor=ACTOR,
        payload={**_transcribed_payload("listen", result), "capture_source": rec.source},
        correlation_id=req.correlation_id,
    )
    return {"status": "transcribed", "source": "listen", "capture_source": rec.source, **result}


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass

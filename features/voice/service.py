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

from contextlib import asynccontextmanager
import os
import tempfile
from typing import Any, Optional

import httpx
from fastapi import FastAPI, File, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from core import db
from core.event_log import append_event
from features.voice import capture, playback, recording, stt, tts, wake
from features.voice.config import get_voice_settings

ACTOR = "jarvis-voice"


def _event_sink(
    event_type: str,
    payload: dict,
    correlation_id: Optional[str],
    causation_id: Optional[str],
):
    return append_event(
        event_type,
        actor=ACTOR,
        payload=payload,
        correlation_id=correlation_id,
        causation_id=causation_id,
    )


def _log_response_failed(
    error: str,
    correlation_id: Optional[str],
    causation_id: Optional[str],
    *,
    status_code: Optional[int] = None,
    extra: Optional[dict[str, Any]] = None,
) -> None:
    """Persist a ``voice.response_failed`` event for a dropped core hand-off.

    Never raises: the always-on wake loop must survive even if logging the
    failure itself fails (a concise diagnostic is printed instead). Only
    non-secret metadata is recorded — never the transcript text or the response
    body — so a dropped turn stays auditable without leaking content.
    """
    payload: dict[str, Any] = {"stage": "core_turn", "error": error}
    if status_code is not None:
        payload["status_code"] = status_code
    if extra:
        payload.update(extra)
    try:
        append_event(
            "voice.response_failed",
            actor=ACTOR,
            payload=payload,
            correlation_id=correlation_id,
            causation_id=causation_id,
        )
    except Exception as exc:  # logging must not crash the loop
        print(f"jarvis-voice: failed to log voice.response_failed: {exc}", flush=True)


def _post_core_turn(
    text: str, source: str, correlation_id: Optional[str], causation_id: Optional[str]
) -> None:
    """Hand a transcript to jarvis-core for the spoken turn. Best-effort.

    A core outage must never break the always-on wake loop, so this never raises.
    The hand-off succeeds only when core returns a successful HTTP status *and* a
    JSON body whose ``status == "responded"``; on any other outcome (transport
    error, non-2xx, unparseable/non-object body, or a body status that isn't
    ``responded``) an immutable ``voice.response_failed`` event is appended so the
    dropped turn is durably recorded. The original correlation/causation ids
    (causation = the voice.transcribed event) are preserved on that event.
    """
    settings = get_voice_settings()
    try:
        resp = httpx.post(
            f"{settings.core_service_url}/voice/turn",
            json={
                "text": text,
                "source": source,
                "correlation_id": correlation_id,
                "causation_id": causation_id,
            },
            timeout=settings.turn_timeout,
        )
    except Exception as exc:
        # Transport/request failure — core was never reached; no status code.
        _log_response_failed(
            f"core turn request failed: {exc}", correlation_id, causation_id
        )
        return

    status_code = resp.status_code
    if not resp.is_success:
        _log_response_failed(
            f"core turn returned HTTP {status_code}",
            correlation_id,
            causation_id,
            status_code=status_code,
        )
        return

    try:
        body = resp.json()
    except Exception as exc:
        _log_response_failed(
            f"core turn response was not valid JSON: {exc}",
            correlation_id,
            causation_id,
            status_code=status_code,
        )
        return
    if not isinstance(body, dict):
        _log_response_failed(
            "core turn response JSON was not an object",
            correlation_id,
            causation_id,
            status_code=status_code,
        )
        return

    body_status = body.get("status")
    if body_status != "responded":
        # Surface only core's non-secret status/stage/reason — never the body.
        extra: dict[str, Any] = {}
        if isinstance(body_status, str):
            extra["response_status"] = body_status
        for key in ("stage", "reason"):
            value = body.get(key)
            if isinstance(value, str):
                extra[f"response_{key}"] = value
        _log_response_failed(
            f"core turn did not respond (status={body_status!r})",
            correlation_id,
            causation_id,
            status_code=status_code,
            extra=extra,
        )
        return
    # Success: core owns conversation.received/responded + voice.spoken.


def _wake_turn_trigger(
    text: str, source: str, correlation_id: Optional[str], causation_id: Optional[str]
) -> None:
    if not get_voice_settings().turn_enabled:
        return
    _post_core_turn(text, source, correlation_id, causation_id)


_capture_manager = capture.AudioCaptureManager()
_wake_loop = wake.WakeWordLoop(
    _capture_manager,
    event_sink=_event_sink,
    settings_factory=lambda: get_voice_settings(),
    turn_trigger=_wake_turn_trigger,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_voice_settings()
    if settings.wake_enabled and settings.wake_autostart:
        try:
            _wake_loop.start(trigger="autostart")
        except Exception as exc:
            _wake_loop._fail(str(exc))
    try:
        yield
    finally:
        try:
            _wake_loop.stop(trigger="shutdown")
        except Exception:
            pass
        _capture_manager.stop()
        wake.reset_model()


app = FastAPI(title="JARVIS Voice", lifespan=lifespan)
_settings = get_voice_settings()


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=_settings.max_text_chars)
    correlation_id: Optional[str] = None
    causation_id: Optional[str] = None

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


def _wake_ready(settings) -> tuple[bool, Optional[str]]:
    if not settings.wake_enabled:
        return True, None
    return _wake_loop.readiness()


@app.get("/ready")
def ready(response: Response) -> dict:
    settings = get_voice_settings()

    tts_ok, tts_err = _tts_ready()
    stt_ok, stt_err = _stt_ready()
    pulse_ok = playback.pulse_ready()
    postgres_ok = db.ping()  # voice.transcribed/spoken must be loggable
    capture_source = recording.default_source()  # informational — does NOT gate
    wake_ok, wake_err = _wake_ready(settings)

    is_ready = tts_ok and stt_ok and pulse_ok and postgres_ok and wake_ok

    body: dict[str, Any] = {
        "status": "ready" if is_ready else "not ready",
        "tts_model": tts_ok,
        "stt_model": stt_ok,
        "pulse": pulse_ok,
        "postgres": postgres_ok,
        "capture_source": capture_source,
        "wake_word": wake_ok if settings.wake_enabled else "disabled",
    }
    if settings.cuda_selected:
        # GPU is "up" only if the model actually loaded on CUDA — never faked.
        body["gpu"] = stt_ok
    errors = {}
    if tts_err:
        errors["tts_model"] = tts_err
    if stt_err:
        errors["stt_model"] = stt_err
    if wake_err:
        errors["wake_word"] = wake_err
    if errors:
        body["errors"] = errors

    if not is_ready:
        response.status_code = 503
    return body


@app.get("/wake/status")
def wake_status() -> dict:
    return _wake_loop.status()


@app.post("/wake/start")
def wake_start(response: Response) -> dict:
    try:
        _wake_loop.start(trigger="api")
    except Exception as exc:
        response.status_code = 503
        return {"status": "failed", "error": str(exc), "wake": _wake_loop.status()}
    return _wake_loop.status()


@app.post("/wake/stop")
def wake_stop(response: Response) -> dict:
    if not get_voice_settings().wake_enabled:
        response.status_code = 503
        return {"status": "failed", "error": "wake word is disabled", "wake": _wake_loop.status()}
    try:
        _wake_loop.stop(trigger="api")
    except Exception as exc:
        response.status_code = 503
        return {"status": "failed", "error": str(exc), "wake": _wake_loop.status()}
    return _wake_loop.status()


@app.post("/speak")
def speak(req: SpeakRequest, response: Response) -> dict:
    settings = get_voice_settings()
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
                "model": settings.model,
                "error": str(exc),
            },
            correlation_id=req.correlation_id,
            causation_id=req.causation_id,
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
            "model": settings.model,
            "sample_rate": result.sample_rate,
            "duration_s": result.duration_s,
        },
        correlation_id=req.correlation_id,
        causation_id=req.causation_id,
    )
    return {
        "status": "spoken",
        "model": settings.model,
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
    try:
        settings = get_voice_settings()
        if req.seconds > settings.max_record_seconds:
            raise recording.RecordingError(
                f"requested {req.seconds}s exceeds VOICE_MAX_RECORD_SECONDS={settings.max_record_seconds}"
            )
        rec = _capture_manager.capture_exact(req.seconds)
    except recording.CaptureSourceUnavailable as exc:
        _log_transcription_failed(
            "listen", str(exc), duration_s=None, correlation_id=req.correlation_id
        )
        response.status_code = 503  # precondition: no mic routed in
        return {"status": "failed", "error": str(exc)}
    except Exception as exc:
        _log_transcription_failed(
            "listen", str(exc), duration_s=None, correlation_id=req.correlation_id
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}

    try:
        result = stt.transcribe_pcm(rec.pcm, language=req.language)
    except Exception as exc:
        _log_transcription_failed(
            "listen", str(exc), duration_s=rec.duration_s, correlation_id=req.correlation_id
        )
        response.status_code = 500
        return {"status": "failed", "error": str(exc)}

    transcribed_id = append_event(
        "voice.transcribed",
        actor=ACTOR,
        payload={**_transcribed_payload("listen", result), "capture_source": rec.source},
        correlation_id=req.correlation_id,
    )
    # /listen only drives a spoken turn when explicitly enabled (default off);
    # the wake path is the default spoken loop. /transcribe never triggers a turn.
    if settings.listen_turn_enabled and result["text"].strip():
        _post_core_turn(result["text"], "listen", req.correlation_id, str(transcribed_id))
    return {"status": "transcribed", "source": "listen", "capture_source": rec.source, **result}


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass

"""POST /transcribe + /listen — upload validation and event logging.

STT and recording are mocked so these assert the API contract (rejections,
status codes) and the events persisted to Postgres — not the model itself
(real transcription is covered in test_voice_stt.py). Event tests need a DB
(db_available).
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from core.event_log import query_events
from features.voice import recording, service, stt

client = TestClient(service.app)

_FAKE_RESULT = {
    "text": "system online",
    "language": "en",
    "language_probability": 0.99,
    "duration_s": 1.5,
    "latency_s": 0.2,
    "model": "base.en",
    "device": "cuda",
    "compute_type": "float16",
    "segments": [
        {"start": 0.0, "end": 1.5, "text": " system online", "avg_logprob": -0.2,
         "no_speech_prob": 0.01, "compression_ratio": 1.1}
    ],
}


# --- /transcribe rejection paths (no DB, no STT) ---------------------------

def test_transcribe_missing_upload_is_422():
    assert client.post("/transcribe").status_code == 422


def test_transcribe_non_audio_content_type_rejected():
    resp = client.post("/transcribe", files={"file": ("note.txt", b"hello", "text/plain")})
    assert resp.status_code == 415
    assert resp.json()["status"] == "rejected"


def test_transcribe_empty_upload_rejected():
    resp = client.post("/transcribe", files={"file": ("a.wav", b"", "audio/wav")})
    assert resp.status_code == 400
    assert "empty" in resp.json()["error"]


def test_transcribe_oversized_upload_rejected(monkeypatch):
    # Shrink the cap so the test payload is "oversized" without a huge buffer.
    from features.voice.config import VoiceSettings

    monkeypatch.setattr(service, "get_voice_settings", lambda: VoiceSettings(max_upload_mb=0))
    resp = client.post("/transcribe", files={"file": ("a.wav", b"abc", "audio/wav")})
    assert resp.status_code == 413
    assert "VOICE_MAX_UPLOAD_MB" in resp.json()["error"]


# --- /transcribe + /listen success / failure logging (DB) ------------------

def test_transcribe_success_logs_voice_transcribed(db_available, monkeypatch):
    cid = str(uuid.uuid4())
    monkeypatch.setattr(stt, "transcribe_file", lambda path, language=None: dict(_FAKE_RESULT))

    resp = client.post(
        "/transcribe",
        files={"file": ("a.wav", b"RIFFfake-wav-bytes", "audio/wav")},
        params={"correlation_id": cid},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "transcribed"
    assert body["source"] == "upload"
    assert body["text"] == "system online"

    rows = query_events(event_type="voice.transcribed", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["source"] == "upload"
    assert payload["text"] == "system online"
    assert payload["language"] == "en"
    assert payload["device"] == "cuda"
    assert payload["segments"][0]["no_speech_prob"] == 0.01


def test_transcribe_failure_logs_voice_transcription_failed(db_available, monkeypatch):
    cid = str(uuid.uuid4())

    def boom(path, language=None):
        raise RuntimeError("ctranslate2 blew up")

    monkeypatch.setattr(stt, "transcribe_file", boom)

    resp = client.post(
        "/transcribe",
        files={"file": ("a.wav", b"RIFFfake", "audio/wav")},
        params={"correlation_id": cid},
    )
    assert resp.status_code == 500
    assert resp.json()["status"] == "failed"

    rows = query_events(event_type="voice.transcription_failed", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["source"] == "upload"
    assert "ctranslate2 blew up" in payload["error"]
    assert payload["device"] == "cuda"


def test_transcribe_invalid_audio_returns_400_and_logs(db_available):
    """audio/* content type but undecodable bytes → 400 (not 500), still audited.

    No STT mock: the real decode path runs and raises AudioDecodeError, which
    the endpoint maps to 400 while logging voice.transcription_failed. Decoding
    happens before the model loads, so this needs no GPU/model.
    """
    cid = str(uuid.uuid4())

    resp = client.post(
        "/transcribe",
        files={"file": ("a.wav", b"RIFFfake-wav-bytes-not-real-audio", "audio/wav")},
        params={"correlation_id": cid},
    )
    assert resp.status_code == 400  # rejected, not a 500
    body = resp.json()
    assert body["status"] == "rejected"
    assert "invalid audio" in body["error"]

    rows = query_events(event_type="voice.transcription_failed", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["source"] == "upload"
    assert "decode" in payload["error"].lower()


def test_listen_success_logs_voice_transcribed(db_available, monkeypatch):
    cid = str(uuid.uuid4())
    from features.voice import capture

    rec = capture.PcmCaptureResult(b"\x00\x00" * 80000, 16000, 80000, 5.0, source="mic.source")
    monkeypatch.setattr(service._capture_manager, "capture_exact", lambda seconds: rec)
    monkeypatch.setattr(recording, "record_to_wav", lambda *a, **k: (_ for _ in ()).throw(AssertionError("service /listen must not spawn its own parec")))
    monkeypatch.setattr(stt, "transcribe_pcm", lambda pcm, language=None: dict(_FAKE_RESULT))

    resp = client.post("/listen", json={"seconds": 5, "correlation_id": cid})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "transcribed"
    assert body["source"] == "listen"
    assert body["capture_source"] == "mic.source"

    rows = query_events(event_type="voice.transcribed", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["source"] == "listen"
    assert payload["capture_source"] == "mic.source"


def test_listen_fails_cleanly_without_capture_source(db_available, monkeypatch):
    cid = str(uuid.uuid4())

    def no_source(seconds):
        raise recording.CaptureSourceUnavailable("no capture source available")

    monkeypatch.setattr(service._capture_manager, "capture_exact", no_source)

    resp = client.post("/listen", json={"seconds": 5, "correlation_id": cid})
    assert resp.status_code == 503  # clean failure, not a hang/500
    assert resp.json()["status"] == "failed"

    rows = query_events(event_type="voice.transcription_failed", correlation_id=cid)
    assert len(rows) == 1
    assert rows[0]["payload"]["source"] == "listen"

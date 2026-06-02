"""voice.spoken / voice.speech_failed are written to the Postgres event log.

Synthesis and playback are mocked (fast, no audio); the assertion is on the
events persisted to Postgres. Needs a reachable DB (db_available).
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from core.event_log import query_events
from features.voice import playback, service, tts
from features.voice.playback import PlaybackError
from features.voice.tts import SynthesisResult

client = TestClient(service.app)


def test_speak_logs_voice_spoken(db_available, monkeypatch):
    cid = str(uuid.uuid4())
    monkeypatch.setattr(
        tts, "synthesize_to_wav",
        lambda text, path: SynthesisResult(path, 22050, 1000, 0.045),
    )
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: None)

    resp = client.post("/speak", json={"text": "Status nominal.", "correlation_id": cid})
    assert resp.status_code == 200
    assert resp.json()["status"] == "spoken"

    rows = query_events(event_type="voice.spoken", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["text_chars"] == len("Status nominal.")
    assert payload["sample_rate"] == 22050
    assert payload["duration_s"] == 0.045
    assert payload["model"]  # the voice model name is recorded


def test_speak_failure_logs_voice_speech_failed(db_available, monkeypatch):
    cid = str(uuid.uuid4())
    monkeypatch.setattr(
        tts, "synthesize_to_wav",
        lambda text, path: SynthesisResult(path, 22050, 1000, 0.045),
    )

    def boom(*a, **k):
        raise PlaybackError("no sink")

    monkeypatch.setattr(playback, "play_wav", boom)

    resp = client.post("/speak", json={"text": "This fails.", "correlation_id": cid})
    assert resp.status_code == 500
    assert resp.json()["status"] == "failed"

    rows = query_events(event_type="voice.speech_failed", correlation_id=cid)
    assert len(rows) == 1
    payload = rows[0]["payload"]
    assert payload["text_chars"] == len("This fails.")
    assert "no sink" in payload["error"]

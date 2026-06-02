"""POST /speak input validation (no synthesis/playback/DB needed)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from features.voice import service

client = TestClient(service.app)


def test_missing_text_is_422():
    assert client.post("/speak", json={}).status_code == 422


def test_empty_text_is_422():
    assert client.post("/speak", json={"text": ""}).status_code == 422


def test_blank_text_is_422():
    assert client.post("/speak", json={"text": "   "}).status_code == 422


def test_too_long_text_is_422():
    long_text = "a" * (service._settings.max_text_chars + 1)
    assert client.post("/speak", json={"text": long_text}).status_code == 422

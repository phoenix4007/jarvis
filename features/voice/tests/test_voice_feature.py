"""Voice feature (core side): Feature contract, discovery, HTTP client behavior.

No piper here — this is the jarvis-core side. The service call is mocked.
"""

from __future__ import annotations

import httpx

from core.orchestrator import Orchestrator, discover_features
from features.base import Feature
from features.voice.feature import VoiceFeature


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data: dict | None = None):
        self.status_code = status_code
        self._json = json_data or {}

    def json(self) -> dict:
        return self._json

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_voice_feature_implements_contract():
    feature = VoiceFeature()
    assert isinstance(feature, Feature)
    assert feature.name == "voice"
    assert "voice.speak_text" in feature.tools()
    feature.start()
    feature.stop()  # idempotent no-ops
    assert isinstance(feature.health(), dict)


def test_orchestrator_discovers_voice_feature():
    assert any(isinstance(f, VoiceFeature) for f in discover_features())
    orch = Orchestrator()
    orch.discover()
    assert "voice" in orch.features
    assert "voice.speak_text" in orch.tools


def test_speak_text_posts_to_service(monkeypatch):
    captured: dict = {}

    def fake_post(url, json, timeout):
        captured.update(url=url, json=json, timeout=timeout)
        return _FakeResponse(200, {"status": "spoken", "duration_s": 1.2})

    monkeypatch.setattr(httpx, "post", fake_post)
    result = VoiceFeature().speak_text("hello", correlation_id="cid-1", causation_id="caus-1")

    assert result["status"] == "spoken"
    assert captured["url"].endswith("/speak")
    # causation_id is part of the /speak contract now (task 1.5 turn chain).
    assert captured["json"] == {
        "text": "hello",
        "correlation_id": "cid-1",
        "causation_id": "caus-1",
    }


def test_health_ok_when_service_reachable(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda url, timeout: _FakeResponse(200, {"status": "ok"}))
    assert VoiceFeature().health()["status"] == "ok"


def test_health_unavailable_when_service_down(monkeypatch):
    def boom(url, timeout):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "get", boom)
    health = VoiceFeature().health()
    assert health["status"] == "unavailable"
    assert "error" in health

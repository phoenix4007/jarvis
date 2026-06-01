"""Feature discovery + tool registration through the Feature contract."""

from __future__ import annotations

from core.orchestrator import Orchestrator, discover_features
from features.base import Feature
from features.system.feature import SystemFeature


def test_discovers_system_feature():
    features = discover_features()
    assert any(isinstance(f, SystemFeature) for f in features)
    assert all(isinstance(f, Feature) for f in features)


def test_orchestrator_registers_tools():
    orch = Orchestrator()
    orch.discover()
    assert "system" in orch.features
    assert "system.ping" in orch.tools


def test_system_ping_tool_callable():
    orch = Orchestrator()
    orch.discover()
    result = orch.tools["system.ping"]()
    assert result == {"status": "ok", "pong": True}


def test_feature_health_and_lifecycle():
    feature = SystemFeature()
    feature.start()
    feature.stop()  # idempotent, no-op
    assert feature.health() == {"status": "ok"}

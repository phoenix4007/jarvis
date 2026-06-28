"""PERSONALITY_* env mapping + defaults (pure, no DB)."""

from __future__ import annotations

from features.personality.config import get_personality_settings


def test_defaults(monkeypatch):
    for key in (
        "PERSONALITY_ENABLED",
        "PERSONALITY_ADDRESS",
        "PERSONALITY_STARTUP_GREETING_ENABLED",
        "PERSONALITY_STARTUP_GREETING_WAIT_SECONDS",
        "PERSONALITY_STARTUP_GREETING_POLL_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)
    s = get_personality_settings()
    assert s.enabled is True
    assert s.address == "Sir"
    assert s.greeting_enabled is False
    assert s.greeting_wait_seconds == 180
    assert s.greeting_poll_seconds == 5


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    monkeypatch.setenv("PERSONALITY_ADDRESS", "Boss")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_ENABLED", "true")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", "42")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_POLL_SECONDS", "7")
    s = get_personality_settings()
    assert s.enabled is False
    assert s.address == "Boss"
    assert s.greeting_enabled is True
    assert s.greeting_wait_seconds == 42
    assert s.greeting_poll_seconds == 7


def test_address_term_falls_back_when_blank(monkeypatch):
    monkeypatch.setenv("PERSONALITY_ADDRESS", "   ")
    assert get_personality_settings().address_term == "Sir"


def test_bad_int_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", "not-a-number")
    assert get_personality_settings().greeting_wait_seconds == 180

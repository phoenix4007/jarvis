"""PersonalityFeature lifecycle + the opt-in async startup greeting.

These are deterministic and DB-free: the event sink, the voice readiness poll, the
/speak call, and the identity load are all faked. The greeting still runs on its
real background thread (so idempotency/shutdown/no-deadlock are genuinely tested),
but every external effect is captured in-process.
"""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace

import pytest

from features.personality import feature as pf
from features.personality.feature import PersonalityFeature
from features.personality.profile import IdentityProfile
from features.personality.prompt import PERSONA_VERSION


class _Events:
    """Fake append_event: records calls, returns a fresh UUID per call."""

    def __init__(self):
        self.calls = []

    def __call__(self, event_type, actor=None, payload=None, *,
                 correlation_id=None, causation_id=None, **_kw):
        eid = uuid.uuid4()
        self.calls.append({
            "event_type": event_type,
            "payload": payload or {},
            "correlation_id": correlation_id,
            "causation_id": causation_id,
            "id": eid,
        })
        return eid

    def of_type(self, event_type):
        return [c for c in self.calls if c["event_type"] == event_type]


@pytest.fixture
def events(monkeypatch):
    rec = _Events()
    monkeypatch.setattr(pf, "append_event", rec)
    return rec


def _identity(present, address="Sir"):
    if present:
        return IdentityProfile(name="Sir", address=address, name_record_id="name-rec",
                               address_record_id="addr-rec")
    return IdentityProfile(name=None, address=address, name_record_id=None,
                           address_record_id=None)


@pytest.fixture
def fake_identity(monkeypatch):
    def _set(present, address="Sir"):
        monkeypatch.setattr(pf, "load_identity",
                            lambda *a, **k: _identity(present, address))
    return _set


# --- default behaviour: persona loads, no greeting -------------------------

def test_start_emits_loaded_metadata_only_and_no_greeting(events, fake_identity, monkeypatch):
    monkeypatch.delenv("PERSONALITY_STARTUP_GREETING_ENABLED", raising=False)  # default off
    fake_identity(present=True)

    feat = PersonalityFeature()
    feat.start()

    loaded = events.of_type("personality.loaded")
    assert len(loaded) == 1
    payload = loaded[0]["payload"]
    # Metadata only: version + flags + identity booleans/ids — never bodies.
    assert payload["persona_version"] == PERSONA_VERSION
    assert payload["enabled"] is True
    assert payload["greeting_enabled"] is False
    assert payload["identity_present"] is True
    assert payload["identity_record_id"] == "name-rec"
    # No bodies: not the name, not the prompt, not the greeting text.
    assert "name" not in payload
    assert "prompt" not in payload
    assert "Sir" not in str(payload)

    # Default: no greeting worker, no greeting events.
    assert feat._worker is None
    assert events.of_type("personality.greeting_requested") == []
    assert events.of_type("personality.greeting_failed") == []
    feat.stop()


def test_disabled_personality_still_starts_cleanly(events, monkeypatch):
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    feat = PersonalityFeature()
    feat.start()
    loaded = events.of_type("personality.loaded")
    assert len(loaded) == 1
    assert loaded[0]["payload"]["enabled"] is False
    assert feat.health() == {"status": "disabled", "persona_version": PERSONA_VERSION}
    feat.stop()


# --- opt-in greeting: async one-shot, identity present/absent --------------

@pytest.mark.parametrize(
    "present,expected",
    [(True, "Online, Sir. I remember you."),
     (False, "Online, Sir. Ready when you are.")],
)
def test_greeting_speaks_once_when_voice_ready(
    events, fake_identity, monkeypatch, present, expected
):
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_ENABLED", "true")
    fake_identity(present=present)
    monkeypatch.setattr(pf, "poll_voice_ready", lambda url: True)
    spoken = []
    monkeypatch.setattr(
        pf, "request_speak",
        lambda url, text, cid, caus: spoken.append((text, cid, caus))
        or SimpleNamespace(status_code=200),
    )

    feat = PersonalityFeature()
    feat.start()
    assert feat._worker is not None
    feat._worker.join(2.0)
    assert not feat._worker.alive

    # Exactly one fixed local greeting, no LLM call.
    assert spoken and spoken[0][0] == expected
    loaded = events.of_type("personality.loaded")[0]
    requested = events.of_type("personality.greeting_requested")
    assert len(requested) == 1
    # Chain: loaded -> greeting_requested (same correlation, caused by loaded).
    assert requested[0]["correlation_id"] == loaded["correlation_id"]
    assert requested[0]["causation_id"] == str(loaded["id"])
    # /speak carries the greeting_requested id as causation (so voice.spoken chains).
    assert spoken[0][2] == str(requested[0]["id"])
    # Metadata only on greeting_requested — no greeting text body.
    assert requested[0]["payload"] == {"identity_present": present, "text_chars": len(expected)}
    assert events.of_type("personality.greeting_failed") == []
    feat.stop()


def test_greeting_times_out_when_voice_never_ready(events, fake_identity, monkeypatch):
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_ENABLED", "true")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", "0")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_POLL_SECONDS", "1")
    fake_identity(present=True)
    monkeypatch.setattr(pf, "poll_voice_ready", lambda url: False)
    monkeypatch.setattr(pf, "request_speak",
                        lambda *a, **k: pytest.fail("must not speak on timeout"))

    feat = PersonalityFeature()
    feat.start()
    feat._worker.join(2.0)

    failed = events.of_type("personality.greeting_failed")
    assert len(failed) == 1
    loaded = events.of_type("personality.loaded")[0]
    assert failed[0]["payload"]["reason"] == "readiness_timeout"
    assert failed[0]["causation_id"] == str(loaded["id"])  # caused by personality.loaded
    assert events.of_type("personality.greeting_requested") == []
    feat.stop()


# --- idempotency, clean shutdown, no deadlock ------------------------------

def test_start_is_idempotent(events, fake_identity, monkeypatch):
    monkeypatch.delenv("PERSONALITY_STARTUP_GREETING_ENABLED", raising=False)
    fake_identity(present=False)
    feat = PersonalityFeature()
    feat.start()
    feat.start()  # second call is a no-op
    assert len(events.of_type("personality.loaded")) == 1
    feat.stop()


def test_stop_is_idempotent_and_clean(events, fake_identity, monkeypatch):
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_ENABLED", "true")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", "60")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_POLL_SECONDS", "30")
    fake_identity(present=True)
    monkeypatch.setattr(pf, "poll_voice_ready", lambda url: False)  # never ready
    monkeypatch.setattr(pf, "request_speak",
                        lambda *a, **k: pytest.fail("must not speak"))

    feat = PersonalityFeature()
    feat.start()
    assert feat._worker.wait_until_running(2.0)
    worker = feat._worker
    feat.stop()
    feat.stop()  # idempotent
    assert not worker.alive
    # Clean shutdown: nothing spoken, no failure event recorded.
    assert events.of_type("personality.greeting_requested") == []
    assert events.of_type("personality.greeting_failed") == []


def test_start_returns_promptly_even_if_voice_down(events, fake_identity, monkeypatch):
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_ENABLED", "true")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", "60")
    monkeypatch.setenv("PERSONALITY_STARTUP_GREETING_POLL_SECONDS", "30")
    fake_identity(present=True)
    monkeypatch.setattr(pf, "poll_voice_ready", lambda url: False)

    feat = PersonalityFeature()
    t0 = time.monotonic()
    feat.start()
    elapsed = time.monotonic() - t0
    # start() must not block on the bounded voice poll (no Compose deadlock).
    assert elapsed < 1.0
    assert feat._worker.alive  # work continues in the background
    feat.stop()


# --- readiness + system-prompt helpers (DB-free) ---------------------------

def test_personality_readiness_enabled(monkeypatch):
    monkeypatch.delenv("PERSONALITY_ENABLED", raising=False)
    enabled, loaded, version = pf.personality_readiness()
    assert enabled is True and loaded is True and version == PERSONA_VERSION


def test_personality_readiness_disabled(monkeypatch):
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    enabled, loaded, version = pf.personality_readiness()
    assert enabled is False and loaded is False and version == PERSONA_VERSION


def test_system_prompt_present_when_enabled_and_none_when_disabled(monkeypatch):
    monkeypatch.delenv("PERSONALITY_ENABLED", raising=False)
    assert "JARVIS" in pf.system_prompt()
    monkeypatch.setenv("PERSONALITY_ENABLED", "false")
    assert pf.system_prompt() is None

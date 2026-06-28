"""Personality feature (core side) — persona system prompt + opt-in greeting.

Implements the Feature contract. It owns three things:

1. The versioned static persona (``prompt.py``) — the first-class system-prompt
   boundary passed on every enabled turn (wired in core.conversation).
2. The startup identity profile (``profile.py``) — active ``user.name`` +
   ``preference.address``, loaded at boot. Missing identity is valid.
3. An *opt-in*, asynchronous, one-shot startup greeting. ``start()`` returns
   promptly; only when the greeting is enabled does it launch one stoppable
   background worker that polls jarvis-voice ``/ready`` (bounded) and then asks
   for exactly one fixed local line — no LLM call. This avoids a Compose
   deadlock: core cannot synchronously wait on voice because jarvis-voice
   ``depends_on`` jarvis-core being healthy.

Event chain (metadata/char-counts only — never the prompt, name, or greeting
text): ``personality.loaded`` -> ``personality.greeting_requested`` ->
``voice.spoken`` | ``voice.speech_failed`` (the last two emitted by jarvis-voice
on ``/speak``). On a readiness timeout: ``personality.greeting_failed`` caused by
``personality.loaded``. Greeting pending/failure never gates core readiness.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

from core.event_log import append_event
from features.base import Feature
from features.voice.config import get_voice_settings

from .config import PersonalitySettings, get_personality_settings
from .profile import IdentityProfile, load_identity
from .prompt import PERSONA_VERSION, build_persona_prompt

ACTOR = "jarvis-core"


# --- voice transport (module-level so tests can fake it deterministically) ---

def poll_voice_ready(voice_url: str) -> bool:
    """True iff jarvis-voice reports ready. Never raises (a failure is 'not yet')."""
    try:
        resp = httpx.get(f"{voice_url}/ready", timeout=5.0)
        return resp.status_code == 200
    except Exception:
        return False


def request_speak(
    voice_url: str, text: str, correlation_id: Optional[str], causation_id: Optional[str]
) -> httpx.Response:
    """POST the fixed greeting to jarvis-voice /speak (which logs voice.spoken)."""
    return httpx.post(
        f"{voice_url}/speak",
        json={"text": text, "correlation_id": correlation_id, "causation_id": causation_id},
        timeout=get_voice_settings().request_timeout,
    )


def greeting_text(has_identity: bool, address: str) -> str:
    """The fixed local greeting line (no LLM call)."""
    if has_identity:
        return f"Online, {address}. I remember you."
    return f"Online, {address}. Ready when you are."


# --- initialization + readiness -------------------------------------------

@dataclass(frozen=True)
class Initialization:
    ok: bool
    system_prompt: str
    profile: IdentityProfile
    address: str
    error: Optional[str] = None


def initialize(settings: Optional[PersonalitySettings] = None) -> Initialization:
    """Build the persona prompt and load the identity profile.

    The persona prompt (pure, from config) must build. The identity profile is a
    best-effort store read: a real failure is reported via ``ok=False`` + ``error``
    but a simple *absence* of a name is ``ok=True`` with ``profile.name is None``.
    """
    settings = settings or get_personality_settings()
    system_prompt = build_persona_prompt(settings.address_term)
    try:
        profile = load_identity(default_address=settings.address_term)
    except Exception as exc:  # real store failure (not 'no identity')
        empty = IdentityProfile(
            name=None, address=settings.address_term, name_record_id=None, address_record_id=None
        )
        return Initialization(
            ok=False, system_prompt=system_prompt, profile=empty,
            address=settings.address_term, error=str(exc),
        )
    return Initialization(
        ok=bool(system_prompt), system_prompt=system_prompt, profile=profile,
        address=profile.address or settings.address_term,
    )


def personality_readiness() -> tuple[bool, bool, str]:
    """(enabled, loaded, persona_version) for core /ready. DB-free; never raises.

    ``loaded`` reflects whether the persona system prompt can be built — that is
    the prompt initialization core gates on. Identity is allowed to be missing and
    is not probed here (a transient store issue is already covered by core's
    Postgres/memory readiness, not personality's).
    """
    settings = get_personality_settings()
    if not settings.enabled:
        return False, False, PERSONA_VERSION
    try:
        prompt = build_persona_prompt(settings.address_term)
        return True, bool(prompt), PERSONA_VERSION
    except Exception:
        return True, False, PERSONA_VERSION


def system_prompt(settings: Optional[PersonalitySettings] = None) -> Optional[str]:
    """The trusted persona system prompt for a turn, or None when disabled."""
    settings = settings or get_personality_settings()
    if not settings.enabled:
        return None
    return build_persona_prompt(settings.address_term)


# --- opt-in async startup greeting -----------------------------------------

class GreetingWorker:
    """One-shot background worker: poll voice /ready (bounded), then speak once.

    Fully stoppable: ``stop()`` interrupts the bounded poll and joins the thread.
    A clean stop speaks nothing and logs no failure. It never touches core
    readiness — it runs entirely off the request path.
    """

    def __init__(
        self,
        *,
        settings: PersonalitySettings,
        voice_url: str,
        has_identity: bool,
        address: str,
        correlation_id: str,
        loaded_event_id: Optional[str],
    ) -> None:
        self._settings = settings
        self._voice_url = voice_url
        self._has_identity = has_identity
        self._address = address
        self._correlation_id = correlation_id
        self._loaded_event_id = loaded_event_id
        self._stop = threading.Event()
        self._entered = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="personality-greeting", daemon=True
        )

    # lifecycle -------------------------------------------------------------
    def start(self) -> None:
        self._thread.start()

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def wait_until_running(self, timeout: float = 2.0) -> bool:
        return self._entered.wait(timeout)

    def join(self, timeout: Optional[float] = None) -> None:
        self._thread.join(timeout)

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout)

    # work ------------------------------------------------------------------
    def _run(self) -> None:
        self._entered.set()
        try:
            ready = self._await_voice_ready()
            if self._stop.is_set():
                return  # clean shutdown: no greeting, no failure event
            if not ready:
                self._emit_failed("readiness_timeout", self._loaded_event_id)
                return
            self._speak_greeting()
        except Exception as exc:  # never let the worker die silently
            if not self._stop.is_set():
                self._emit_failed("worker_error", self._loaded_event_id, error=str(exc))

    def _await_voice_ready(self) -> bool:
        deadline = time.monotonic() + max(0, self._settings.greeting_wait_seconds)
        poll = max(1, self._settings.greeting_poll_seconds)
        while not self._stop.is_set():
            if poll_voice_ready(self._voice_url):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            # Interruptible wait — stop() wakes it immediately for a clean exit.
            self._stop.wait(timeout=min(poll, remaining))
        return False

    def _speak_greeting(self) -> None:
        text = greeting_text(self._has_identity, self._address)
        requested_id = append_event(
            "personality.greeting_requested",
            actor=ACTOR,
            payload={"identity_present": self._has_identity, "text_chars": len(text)},
            correlation_id=self._correlation_id,
            causation_id=self._loaded_event_id,
        )
        try:
            resp = request_speak(
                self._voice_url, text, self._correlation_id, str(requested_id)
            )
        except Exception as exc:
            # Voice never received the request — record the dropped greeting.
            self._emit_failed("speak_request_failed", str(requested_id), error=str(exc))
            return
        # 2xx -> jarvis-voice logged voice.spoken; 5xx -> it logged
        # voice.speech_failed. Either way the terminal event is the voice side's,
        # so we do not double-log here.
        _ = resp

    def _emit_failed(
        self, reason: str, causation_id: Optional[str], *, error: Optional[str] = None
    ) -> None:
        payload = {
            "reason": reason,
            "identity_present": self._has_identity,
            "waited_seconds": self._settings.greeting_wait_seconds,
        }
        if error:
            payload["error"] = error
        try:
            append_event(
                "personality.greeting_failed",
                actor=ACTOR,
                payload=payload,
                correlation_id=self._correlation_id,
                causation_id=causation_id,
            )
        except Exception as exc:  # logging must not crash the worker
            print(f"jarvis-core: personality.greeting_failed emit failed: {exc}", flush=True)


# Allow tests to inject a fake worker class without monkeypatching threads.
_WorkerFactory = Callable[..., GreetingWorker]


class PersonalityFeature(Feature):
    """Persona + opt-in startup greeting. Discovered/started by the orchestrator."""

    def __init__(self, *, worker_factory: Optional[_WorkerFactory] = None) -> None:
        self._lock = threading.Lock()
        self._worker: Optional[GreetingWorker] = None
        self._started = False
        self._loaded = False
        self._worker_factory: _WorkerFactory = worker_factory or GreetingWorker

    @property
    def name(self) -> str:
        return "personality"

    def tools(self) -> dict[str, Callable]:
        return {}  # persona is framing, not an LLM-callable action

    def start(self) -> None:
        """Idempotent: emit personality.loaded once and (if enabled) greet async."""
        with self._lock:
            if self._started:
                return
            settings = get_personality_settings()
            init = initialize(settings) if settings.enabled else None
            self._loaded = bool(init and init.ok)
            correlation_id, loaded_id = self._emit_loaded(settings, init)
            self._started = True
            if settings.enabled and settings.greeting_enabled and init and init.ok:
                self._spawn_greeting(settings, init, correlation_id, loaded_id)

    def stop(self) -> None:
        """Idempotent: stop the greeting worker (if any) and reset lifecycle."""
        with self._lock:
            if self._worker is not None:
                self._worker.stop()
                self._worker = None
            self._started = False

    def health(self) -> dict:
        settings = get_personality_settings()
        if not settings.enabled:
            return {"status": "disabled", "persona_version": PERSONA_VERSION}
        return {
            "status": "ok" if self._loaded else "degraded",
            "persona_version": PERSONA_VERSION,
            "greeting_enabled": settings.greeting_enabled,
            "greeting_active": bool(self._worker and self._worker.alive),
        }

    # internals -------------------------------------------------------------
    def _emit_loaded(
        self, settings: PersonalitySettings, init: Optional[Initialization]
    ) -> tuple[str, Optional[str]]:
        """Append personality.loaded (metadata only) and return (corr_id, loaded_id)."""
        correlation_id = str(uuid.uuid4())
        payload: dict = {
            "persona_version": PERSONA_VERSION,
            "enabled": settings.enabled,
            "greeting_enabled": settings.greeting_enabled,
        }
        if init is not None:
            payload["loaded"] = init.ok
            payload["identity_present"] = init.profile.has_identity
            payload["identity_record_present"] = init.profile.name_record_id is not None
            payload["address_record_present"] = init.profile.address_record_id is not None
            if init.profile.name_record_id:
                payload["identity_record_id"] = init.profile.name_record_id
            if init.profile.address_record_id:
                payload["address_record_id"] = init.profile.address_record_id
        try:
            loaded_id = append_event(
                "personality.loaded",
                actor=ACTOR,
                payload=payload,
                correlation_id=correlation_id,
            )
            return correlation_id, str(loaded_id)
        except Exception as exc:  # non-fatal: load state is independent of the log
            print(f"jarvis-core: personality.loaded emit failed: {exc}", flush=True)
            return correlation_id, None

    def _spawn_greeting(
        self,
        settings: PersonalitySettings,
        init: Initialization,
        correlation_id: str,
        loaded_id: Optional[str],
    ) -> None:
        if self._worker is not None and self._worker.alive:
            return  # one worker only
        self._worker = self._worker_factory(
            settings=settings,
            voice_url=get_voice_settings().service_url,
            has_identity=init.profile.has_identity,
            address=init.address,
            correlation_id=correlation_id,
            loaded_event_id=loaded_id,
        )
        self._worker.start()

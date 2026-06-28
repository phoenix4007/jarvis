"""Personality feature configuration (``PERSONALITY_*`` keys), read from env.

Per PRD §3 a feature owns its config. Defaults are read per call
(``default_factory``) so the runtime always reflects the container environment and
tests can patch env. Personality is enabled by default; the startup greeting is
opt-in (a fresh boot must never speak on its own).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_ADDRESS = "Sir"


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class PersonalitySettings:
    # Persona is first-class and on by default; the system prompt is built from it.
    enabled: bool = field(default_factory=lambda: _env_bool("PERSONALITY_ENABLED", True))
    # How JARVIS addresses the user directly (config, not memory — safe in the
    # trusted system prompt). The stored name is never used as a form of address.
    address: str = field(default_factory=lambda: _env("PERSONALITY_ADDRESS", DEFAULT_ADDRESS))

    # --- Opt-in startup greeting (default off; never gates readiness) -------
    greeting_enabled: bool = field(
        default_factory=lambda: _env_bool("PERSONALITY_STARTUP_GREETING_ENABLED", False)
    )
    # Bounded wait for jarvis-voice /ready before the one-shot greeting is given up
    # on (core cannot synchronously wait on voice — voice depends on core healthy).
    greeting_wait_seconds: int = field(
        default_factory=lambda: _env_int("PERSONALITY_STARTUP_GREETING_WAIT_SECONDS", 180)
    )
    greeting_poll_seconds: int = field(
        default_factory=lambda: _env_int("PERSONALITY_STARTUP_GREETING_POLL_SECONDS", 5)
    )

    @property
    def address_term(self) -> str:
        """The address, normalised; falls back to the default if blank."""
        return (self.address or "").strip() or DEFAULT_ADDRESS


def get_personality_settings() -> PersonalitySettings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return PersonalitySettings()

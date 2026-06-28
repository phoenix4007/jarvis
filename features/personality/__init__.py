"""Personality feature — versioned persona + identity-aware, opt-in greeting."""

from __future__ import annotations

from .config import PersonalitySettings, get_personality_settings
from .feature import (
    GreetingWorker,
    Initialization,
    PersonalityFeature,
    greeting_text,
    initialize,
    personality_readiness,
    poll_voice_ready,
    request_speak,
    system_prompt,
)
from .profile import IdentityProfile, load_identity
from .prompt import PERSONA_VERSION, build_persona_prompt

__all__ = [
    "PersonalitySettings",
    "get_personality_settings",
    "PersonalityFeature",
    "GreetingWorker",
    "Initialization",
    "initialize",
    "personality_readiness",
    "system_prompt",
    "greeting_text",
    "poll_voice_ready",
    "request_speak",
    "IdentityProfile",
    "load_identity",
    "PERSONA_VERSION",
    "build_persona_prompt",
]

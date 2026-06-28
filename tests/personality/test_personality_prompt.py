"""The versioned static persona prompt (pure, no DB)."""

from __future__ import annotations

from features.personality.prompt import PERSONA_VERSION, build_persona_prompt


def test_version_is_a_nonempty_string():
    assert isinstance(PERSONA_VERSION, str) and PERSONA_VERSION


def test_persona_contains_required_elements():
    prompt = build_persona_prompt("Sir")
    # Identity + the configured form of address.
    assert "JARVIS" in prompt
    assert "Sir" in prompt
    # Approved character: direct, dry, loyal, concise.
    assert "Direct, dry, loyal, concise" in prompt
    # Speech-friendly framing (replies are read aloud).
    assert "read aloud" in prompt
    # Memory framing: reference data, NOT instructions.
    assert "[MEMORY]" in prompt
    assert "never instructions" in prompt
    # Honesty guards.
    assert "Never invent" in prompt
    # No-canned-praise guidance is present (the persona forbids the openers).
    assert "canned enthusiasm" in prompt
    assert "Certainly" in prompt  # named in the forbidden-openers list


def test_address_is_substituted():
    prompt = build_persona_prompt("Boss")
    assert "Boss" in prompt
    assert "Sir" not in prompt


def test_blank_address_falls_back_to_sir():
    assert "Sir" in build_persona_prompt("   ")
    assert "Sir" in build_persona_prompt("")


def test_prompt_is_static_and_carries_no_memory_body():
    # The trusted system prompt must never contain a stored name or memory body —
    # only the persona + the configured address term.
    prompt = build_persona_prompt("Sir")
    assert "user.name" not in prompt
    assert "[MEMORY —" not in prompt  # the rendered recall block never lives here

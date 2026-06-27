"""Sensitive detection + conservative extraction — pure, no DB or model needed.

These modules have no heavy deps, so this runs in every image. They prove the
two guarantees that protect the store: clear sensitive categories are caught (and
the match never carries the value), and ordinary identity/preference turns are
extracted while uncertain ones are ignored.
"""

from __future__ import annotations

import pytest

from core.memory import sensitive
from core.memory.extraction import extract


# --- sensitive detection: every listed category is caught -------------------

@pytest.mark.parametrize(
    "text,category",
    [
        ("my password is hunter2_secret", sensitive.CREDENTIAL),
        ("here is my api key sk-ABCD1234abcd5678efgh", sensitive.CREDENTIAL),
        ("the github token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345", sensitive.CREDENTIAL),
        ("-----BEGIN RSA PRIVATE KEY-----", sensitive.CREDENTIAL),
        ("my credit card number is 4111 1111 1111 1111", sensitive.FINANCIAL),
        ("my bank account number is 12345678", sensitive.FINANCIAL),
        ("my iban is GB82WEST12345698765432", sensitive.FINANCIAL),
        ("i was diagnosed with diabetes last year", sensitive.MEDICAL),
        ("my doctor prescribed new medication", sensitive.MEDICAL),
        ("i live at 42 Wallaby Way, Sydney", sensitive.LOCATION),
        ("my home address is 10 Downing Street", sensitive.LOCATION),
        ("my passport number is X1234567", sensitive.IDENTITY_NUMBER),
        ("my ssn is 123-45-6789", sensitive.IDENTITY_NUMBER),
        ("my driver's license number is D1234567", sensitive.IDENTITY_NUMBER),
        ("here is John's phone number to reach him", sensitive.THIRD_PARTY_PRIVATE),
    ],
)
def test_sensitive_categories_detected(text, category):
    match = sensitive.detect_sensitive(text)
    assert match is not None, f"expected {category} for: {text}"
    assert match.category == category


def test_sensitive_match_never_carries_the_value():
    secret = "sk-TOPSECRET0123456789abcdef"
    match = sensitive.detect_sensitive(f"my api key is {secret}")
    assert match is not None
    # The reason is generic — it must not echo the secret.
    assert secret not in match.reason
    assert "hunter" not in sensitive.detect_sensitive("password is hunterX9").reason


@pytest.mark.parametrize(
    "text",
    [
        "my name is Fahad",
        "call me Fahad",
        "i prefer dark roast coffee",
        "don't waste time on pointless hardening",
        "remember that i park in lot B",
        "what time is it",
        "i have a question about the project",
    ],
)
def test_legitimate_turns_not_flagged(text):
    assert sensitive.detect_sensitive(text) is None


# --- extraction: clear signals only -----------------------------------------

def test_extract_identity_fact():
    ex = extract("My name is Fahad")
    assert not ex.is_sensitive and len(ex.upserts) == 1
    up = ex.upserts[0]
    assert up.kind == "fact" and up.canonical_key == "user.name"
    assert up.value == {"name": "Fahad"}
    assert "Fahad" in up.content


def test_extract_name_stops_at_conjunction():
    up = extract("my name is Fahad and i like tea").upserts[0]
    assert up.value == {"name": "Fahad"}


def test_extract_preference_positive_and_imperative():
    pos = extract("I prefer concise answers").upserts[0]
    assert pos.kind == "preference" and pos.predicate == "likes"
    imp = extract("don't waste time on pointless hardening").upserts[0]
    assert imp.kind == "preference"
    assert "waste time" in imp.content


def test_extract_explicit_remember_routes_to_fact():
    up = extract("remember that my name is Fahad").upserts[0]
    assert up.canonical_key == "user.name" and up.confidence >= 0.9


def test_extract_remember_freeform_note():
    up = extract("remember that I park in lot B").upserts[0]
    assert up.kind == "fact" and up.canonical_key.startswith("note.")
    assert "lot b" in up.content.lower()


def test_extract_forget_name_maps_to_key():
    ex = extract("forget my name")
    assert ex.upserts == [] and len(ex.forgets) == 1
    assert ex.forgets[0].canonical_key == "user.name"


def test_extract_ignores_uncertain():
    assert extract("what time is it").empty
    assert extract("the weather looks nice today").empty


def test_extract_sensitive_short_circuits_everything():
    # Even a clear name is refused when the turn also carries a secret.
    ex = extract("my name is Fahad and my password is hunter2value")
    assert ex.is_sensitive and ex.upserts == [] and ex.forgets == []

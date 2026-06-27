"""Categorical sensitive-data detector for memory extraction.

JARVIS must NEVER auto-store secrets, even when the user says "remember". This
classifies a turn into a sensitive *category* (or none) using conservative
patterns. It returns only the **category and a generic reason** — never the
matched substring, never a quote, never a hash — so a caller can reject the turn
and log metadata without the value ever touching a record, an embedding, the
FTS, a summary, or an event payload.

Design bias: when in doubt about a secret, flag it (reject), but keep the
patterns specific enough that ordinary identity facts ("my name is Fahad") and
preferences ("don't waste time on hardening") never trip a category.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Categories (stable strings used in the memory.sensitive_rejected event).
CREDENTIAL = "credential"
FINANCIAL = "financial"
MEDICAL = "medical"
LOCATION = "location"
IDENTITY_NUMBER = "identity_number"
THIRD_PARTY_PRIVATE = "third_party_private"


@dataclass(frozen=True)
class SensitiveMatch:
    category: str
    reason: str  # generic category description — never the matched value


# Each pattern is matched case-insensitively. Patterns are intentionally anchored
# on the *labels* people use ("password is", "credit card number") or on
# unmistakable secret *shapes* (sk-..., SSN, IBAN, PEM headers) — not on bare
# values, so a name or a city name can't be mistaken for a secret.
_CREDENTIAL = [
    r"\b(?:pass(?:word|phrase)|passwd|pwd)\b\s*(?:is|:|=|->)?\s*\S",
    r"\bapi[\s_-]?key\b",
    r"\b(?:secret|access|private|encryption|signing)[\s_-]?key\b",
    r"\b(?:auth|access|refresh|bearer|session)[\s_-]?token\b",
    r"\b(?:client|app)[\s_-]?secret\b",
    r"\bcredential(?:s)?\b\s*(?:is|are|:|=)",
    r"\bsk-[A-Za-z0-9]{16,}",                 # OpenAI-style secret key
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",          # GitHub token
    r"\bAKIA[0-9A-Z]{12,}",                   # AWS access key id
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}",        # Slack token
    r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----",  # PEM private key
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.",  # JWT
]

_FINANCIAL = [
    r"\b(?:credit|debit)\s*card\b",
    r"\bcard\s*(?:number|no\.?|#)\b",
    r"\bcvv\b|\bcvc\b",
    r"\b(?:bank|brokerage|trading|checking|savings)\s*account\b",
    r"\baccount\s*(?:number|no\.?|#)\b",
    r"\brouting\s*number\b",
    r"\bsort\s*code\b",
    r"\biban\b",
    r"\bswift\s*(?:code|/?\s*bic)\b",
    r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b",      # IBAN shape
    r"(?:\b\d[ -]?){13,19}\b",                # 13–19 digit card-like number
]

# Disease/condition keywords kept tight so "I have a question" never trips.
_MEDICAL = [
    r"\bdiagnos(?:ed|is|e)\b",
    r"\bprescri(?:bed|ption)\b",
    r"\bmedication\b|\bmedications\b",
    r"\bblood\s*(?:type|pressure|sugar)\b",
    r"\bcholesterol\b",
    r"\bmy\s+(?:doctor|therapist|psychiatrist|surgeon|diagnosis|symptoms?)\b",
    r"\bi\s+(?:have|suffer\s*from|was\s*diagnosed\s*with|am\s*on\s*medication\s*for)\s+"
    r"(?:cancer|diabetes|hiv|aids|depression|anxiety|adhd|bipolar|asthma|epilepsy|hepatitis)\b",
]

_LOCATION = [
    r"\bi\s+live\s+at\b\s*\S",
    r"\bmy\s+(?:home\s+)?address\s+is\b\s*\S",
    r"\bmy\s+(?:house|home|flat|apartment)\s+is\s+at\b\s*\S",
    r"\bi'?m\s+(?:currently\s+)?located\s+at\b\s*\S",
    r"\bmy\s+(?:gps|exact|current|live)\s+location\b",
    r"\b-?\d{1,3}\.\d{3,},\s*-?\d{1,3}\.\d{3,}\b",  # lat,long coordinates
]

_IDENTITY_NUMBER = [
    r"\bpassport\s*(?:number|no\.?|#)?\b",
    r"\bnational\s*id\b|\bnric\b|\baadhaar\b|\bnin\b",
    r"\bssn\b|\bsocial\s*security\s*(?:number|no\.?)?\b",
    r"\btax\s*(?:id|identification|file)\s*(?:number|no\.?)?\b|\btin\b",
    r"\bdriver'?s?\s*licen[cs]e\b|\blicen[cs]e\s*(?:number|no\.?)\b",
    r"\b\d{3}-\d{2}-\d{4}\b",                  # US SSN shape
]

_THIRD_PARTY_PRIVATE = [
    r"\b\w+'s\s+(?:password|api\s*key|ssn|social\s*security|credit\s*card|"
    r"bank\s*account|home\s*address|phone\s*number|medical|diagnosis)\b",
]

# Order matters: the most unambiguous secret categories win first.
_CATEGORIES: list[tuple[str, list[str]]] = [
    (CREDENTIAL, _CREDENTIAL),
    (IDENTITY_NUMBER, _IDENTITY_NUMBER),
    (FINANCIAL, _FINANCIAL),
    (MEDICAL, _MEDICAL),
    (LOCATION, _LOCATION),
    (THIRD_PARTY_PRIVATE, _THIRD_PARTY_PRIVATE),
]

_COMPILED: list[tuple[str, list[re.Pattern]]] = [
    (cat, [re.compile(p, re.IGNORECASE) for p in pats]) for cat, pats in _CATEGORIES
]


def detect_sensitive(text: str) -> Optional[SensitiveMatch]:
    """Return the first matching sensitive category, or None.

    The result deliberately carries no slice of ``text`` — only the category and
    a fixed, generic reason — so it is always safe to log.
    """
    if not text:
        return None
    for category, patterns in _COMPILED:
        for pattern in patterns:
            if pattern.search(text):
                return SensitiveMatch(
                    category=category,
                    reason=f"matched sensitive category '{category}'; auto-store refused",
                )
    return None

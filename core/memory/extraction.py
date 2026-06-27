"""Conservative, no-LLM extraction of durable memory from one turn.

Runs immediately after ``conversation.received`` and before recall/LLM. It only
recognises *clear* signals — direct identity facts, explicit preferences,
explicit remember/forget — and ignores uncertain implications. There is no broad
LLM auto-extraction here by design (P2: fail to nothing rather than mis-remember).

Sensitive content is checked FIRST: if a turn trips a sensitive category, the
whole turn is refused (no salvage), so a value can never reach a record, an
embedding, the FTS, or an event payload.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from core.memory.config import KIND_FACT, KIND_PREFERENCE
from core.memory.sensitive import SensitiveMatch, detect_sensitive


@dataclass(frozen=True)
class Upsert:
    """A fact/preference to learn (or confirm/correct against the active record)."""

    kind: str
    canonical_key: str
    content: str
    value: dict
    subject: Optional[str] = None
    predicate: Optional[str] = None
    confidence: float = 0.7
    importance: float = 0.5


@dataclass(frozen=True)
class Forget:
    """A retraction request, by exact key when known, else by content anchor."""

    canonical_key: Optional[str] = None
    kind: Optional[str] = None
    match_text: Optional[str] = None


@dataclass(frozen=True)
class Extraction:
    sensitive: Optional[SensitiveMatch] = None
    upserts: list[Upsert] = field(default_factory=list)
    forgets: list[Forget] = field(default_factory=list)

    @property
    def is_sensitive(self) -> bool:
        return self.sensitive is not None

    @property
    def empty(self) -> bool:
        return not self.upserts and not self.forgets


# --- helpers ---------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip(".!?,;: ")


def _slug(text: str, limit: int = 48) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    slug = "_".join(words)[:limit].strip("_")
    return slug or "note"


def _clean_name(raw: str) -> str:
    # Cut at the first conjunction/clause boundary so "Fahad and i like tea"
    # yields just "Fahad".
    chunk = re.split(r"\s+(?:and|but|,|;|\.|because|who|which)\b", raw, maxsplit=1)[0]
    name = _norm(chunk)
    name = re.sub(r"[^A-Za-z .'\-]", "", name).strip()
    if name and name.islower():
        name = name.title()
    return name


# --- patterns --------------------------------------------------------------

_NAME = [
    re.compile(r"\bmy name is\s+(.+)", re.I),
    re.compile(r"\b(?:you can\s+)?call me\s+(.+)", re.I),
    re.compile(r"\bi(?:'m| am) called\s+(.+)", re.I),
    re.compile(r"\bi go by\s+(.+)", re.I),
    re.compile(r"\bname'?s\s+(.+)", re.I),
]

_PREF_POS = re.compile(r"\bi (?:really |do )?(?:prefer|like|love|enjoy|favou?r)\s+(.+)", re.I)
_PREF_NEG = re.compile(
    r"\bi (?:really )?(?:dislike|hate|don'?t like|do not like|can'?t stand|do not want|don'?t want)\s+(.+)",
    re.I,
)
_PREF_IMPERATIVE = re.compile(
    r"^\s*(?:please\s+)?(don'?t|do not|never|always|avoid|stop|make sure|keep)\b\s*(.+)", re.I
)
_PREF_WANT = re.compile(r"\bi (?:'d like|would like|want) you to\s+(.+)", re.I)

_REMEMBER = re.compile(r"\b(?:remember|note|keep in mind|don'?t forget)\b(?:\s+that)?\s+(.+)", re.I)
_FORGET = re.compile(
    r"\b(?:forget|don'?t remember|stop remembering|erase)\b(?:\s+(?:that|about|my))?\s*(.*)", re.I
)


def _name_upsert(text: str, *, confidence: float, importance: float) -> Optional[Upsert]:
    for pattern in _NAME:
        m = pattern.search(text)
        if not m:
            continue
        name = _clean_name(m.group(1))
        if not name or len(name) > 60:
            continue
        return Upsert(
            kind=KIND_FACT,
            canonical_key="user.name",
            subject="user",
            predicate="name",
            value={"name": name},
            content=f"The user's name is {name}. The user prefers to be called {name}.",
            confidence=confidence,
            importance=importance,
        )
    return None


def _preference_upsert(text: str, *, confidence: float) -> Optional[Upsert]:
    m = _PREF_POS.search(text)
    if m:
        obj = _norm(m.group(1))
        if obj:
            return Upsert(
                kind=KIND_PREFERENCE,
                canonical_key=f"preference.likes.{_slug(obj)}",
                subject="user",
                predicate="likes",
                value={"polarity": "positive", "object": obj},
                content=f"The user likes {obj}.",
                confidence=confidence,
                importance=0.6,
            )
    m = _PREF_NEG.search(text)
    if m:
        obj = _norm(m.group(1))
        if obj:
            return Upsert(
                kind=KIND_PREFERENCE,
                canonical_key=f"preference.dislikes.{_slug(obj)}",
                subject="user",
                predicate="dislikes",
                value={"polarity": "negative", "object": obj},
                content=f"The user dislikes {obj}.",
                confidence=confidence,
                importance=0.6,
            )
    m = _PREF_WANT.search(text)
    if m:
        obj = _norm(m.group(1))
        if obj:
            return Upsert(
                kind=KIND_PREFERENCE,
                canonical_key=f"preference.directive.{_slug(obj)}",
                subject="assistant",
                predicate="should",
                value={"directive": obj},
                content=f"The user wants the assistant to {obj}.",
                confidence=confidence,
                importance=0.6,
            )
    m = _PREF_IMPERATIVE.match(text)
    if m:
        directive = _norm(f"{m.group(1)} {m.group(2)}")
        obj = _norm(m.group(2))
        if obj:
            return Upsert(
                kind=KIND_PREFERENCE,
                canonical_key=f"preference.directive.{_slug(obj)}",
                subject="assistant",
                predicate="directive",
                value={"directive": directive},
                content=f"The user instructs the assistant: {directive}.",
                confidence=confidence,
                importance=0.6,
            )
    return None


def _note_upsert(text: str, *, confidence: float) -> Optional[Upsert]:
    body = _norm(text)
    if not body:
        return None
    return Upsert(
        kind=KIND_FACT,
        canonical_key=f"note.{_slug(body)}",
        subject="user",
        predicate="note",
        value={"text": body},
        content=body if body[0].isupper() else body[0].upper() + body[1:],
        confidence=confidence,
        importance=0.5,
    )


def extract(text: str) -> Extraction:
    """Pull clear durable memory operations out of one user turn."""
    if not text or not text.strip():
        return Extraction()

    sensitive = detect_sensitive(text)
    if sensitive is not None:
        # Whole-turn refusal — never try to salvage a non-sensitive clause.
        return Extraction(sensitive=sensitive)

    stripped = text.strip()

    # 1) Explicit forget wins (it's a direct command, not a new fact).
    fm = _FORGET.search(stripped)
    if fm:
        remainder = _norm(fm.group(1))
        if re.search(r"\bname\b", remainder, re.I) or not remainder:
            return Extraction(forgets=[Forget(canonical_key="user.name", kind=KIND_FACT)])
        return Extraction(forgets=[Forget(match_text=remainder)])

    # 2) Explicit remember: parse the remainder for a structured fact/preference,
    #    else store it as a high-confidence note.
    rm = _REMEMBER.search(stripped)
    if rm:
        remainder = rm.group(1).strip()
        up = (
            _name_upsert(remainder, confidence=0.9, importance=0.9)
            or _preference_upsert(remainder, confidence=0.85)
            or _note_upsert(remainder, confidence=0.85)
        )
        return Extraction(upserts=[up] if up else [])

    # 3) Direct identity fact.
    name = _name_upsert(stripped, confidence=0.9, importance=0.9)
    if name:
        return Extraction(upserts=[name])

    # 4) Clear preference.
    pref = _preference_upsert(stripped, confidence=0.75)
    if pref:
        return Extraction(upserts=[pref])

    # Otherwise: nothing clear enough to remember.
    return Extraction()

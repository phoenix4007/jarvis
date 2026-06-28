"""Conversation turn handler — voice text in, spoken response out (task 1.5).

One turn ties the pieces together inside jarvis-core:

  voice.transcribed (from jarvis-voice)
    -> conversation.received      (caused by voice.transcribed)
    -> [LLM sidecar /complete]
    -> conversation.responded     (caused by conversation.received)
    -> [jarvis-voice /speak]
    -> voice.spoken               (caused by conversation.responded, in jarvis-voice)

The whole turn shares one ``correlation_id``. A failure is recorded as
``conversation.response_failed`` with a ``stage`` (``llm`` | ``speech`` |
``turn_handler``) so an LLM problem is distinguishable from a Piper problem.

Privacy: ``CONVERSATION_STORE_TEXT=false`` (default) stores only metadata — no
raw text and no hash. The live turn still uses the real text to answer; only the
event log is redacted. (``VOICE_WAKE_STORE_TRANSCRIPT`` stays separate.)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Optional
from uuid import UUID

from core.event_log import append_event
from core.llm import client as llm_client
from core.llm.config import get_llm_settings
from core.llm.models import CompletionResult
from features.voice.feature import VoiceFeature

ACTOR = "jarvis-core"

CompleteFn = Callable[..., CompletionResult]
SpeakFn = Callable[[str, Optional[str], Optional[str]], None]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class ConversationSettings:
    # Default off: the event log keeps only metadata, never the raw turn text.
    store_text: bool = field(default_factory=lambda: _env_bool("CONVERSATION_STORE_TEXT", False))
    # Spoken replies are short — shape/truncate to roughly this many characters.
    max_response_chars: int = field(
        default_factory=lambda: _env_int("CONVERSATION_MAX_RESPONSE_CHARS", 320)
    )


def get_conversation_settings() -> ConversationSettings:
    return ConversationSettings()


def shape_for_speech(text: str, max_chars: int) -> str:
    """Flatten an LLM reply into one short, speech-friendly line.

    Strips code fences / inline code / markdown bullet+heading markers, collapses
    whitespace, then truncates at a sentence boundary (falling back to a word
    boundary) so Piper never reads markup or a wall of text.
    """
    if not text:
        return ""
    cleaned = text.replace("```", " ")
    cleaned = re.sub(r"`([^`]*)`", r"\1", cleaned)  # inline code -> its text
    cleaned = cleaned.replace("**", "").replace("__", "")  # bold emphasis markers
    cleaned = re.sub(r"^\s*[#>*\-]+\s*", "", cleaned, flags=re.MULTILINE)  # bullets/headings
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    clipped = cleaned[:max_chars]
    for sep in (". ", "! ", "? "):
        idx = clipped.rfind(sep)
        if idx >= max_chars * 0.5:
            return clipped[: idx + 1].strip()
    space = clipped.rfind(" ")
    if space >= max_chars * 0.5:
        clipped = clipped[:space]
    return clipped.strip() + "…"


def _received_payload(text: str, source: str, runtime: str, store_text: bool) -> dict:
    payload = {
        "text_stored": store_text,
        "text_chars": len(text),
        "source": source,
        "runtime": runtime,
    }
    if store_text:
        payload["text"] = text
    return payload


def _responded_payload(
    result: CompletionResult,
    speech: str,
    store_text: bool,
    persona_version: Optional[str] = None,
    address: Optional[str] = None,
) -> dict:
    payload = {
        "text_stored": store_text,
        "response_chars": len(speech),
        "runtime": result.runtime,
        "model": result.model,
        "latency_s": result.latency_s,
    }
    # Persona provenance is metadata (version + the configured form of address);
    # both are non-sensitive (config, not memory) and never a prompt/body.
    if persona_version is not None:
        payload["persona_version"] = persona_version
    if address is not None:
        payload["address"] = address
    if result.usage is not None:
        payload["usage"] = result.usage
    if store_text:
        payload["response_text"] = speech
    return payload


def _persona() -> tuple[Optional[str], Optional[str], Optional[str]]:
    """(system_prompt, persona_version, address) for this turn — best-effort.

    Disabled or broken personality returns all-None: the turn still runs (ordinary
    memory unaffected), it just carries no system prompt and no persona metadata.
    The persona is static + non-sensitive (no name, no memory) — see
    features.personality.prompt.
    """
    try:
        from features.personality import get_personality_settings, system_prompt
        from features.personality.prompt import PERSONA_VERSION

        settings = get_personality_settings()
        if not settings.enabled:
            return None, None, None
        return system_prompt(settings), PERSONA_VERSION, settings.address_term
    except Exception:
        return None, None, None


def _default_speak(text: str, correlation_id: Optional[str], causation_id: Optional[str]) -> None:
    VoiceFeature().speak_text(text, correlation_id=correlation_id, causation_id=causation_id)


def _fail(
    stage: str, error: str, correlation_id: Optional[str], causation_id: Optional[UUID]
) -> dict:
    append_event(
        "conversation.response_failed",
        actor=ACTOR,
        payload={"stage": stage, "error": error},
        correlation_id=correlation_id,
        causation_id=str(causation_id) if causation_id else None,
    )
    return {"status": "failed", "stage": stage, "error": error}


def _learn_and_recall(
    text: str, source: str, correlation_id: Optional[str], causation_id: str
) -> str:
    """Learn eligible memory from the turn, then recall relevant context for it.

    Both halves are best-effort and fully isolated: a memory failure (including
    the subsystem being unavailable) must never break a conversation. Memory
    events are caused by ``conversation.received`` and share its correlation id.
    Returns a bounded, escaped, provenance-stamped context block (or "").

    Imported lazily so jarvis-core's turn handler has no import-time dependency on
    the memory stack (pgvector/fastembed) — images without it degrade to nothing.
    """
    context = ""
    try:
        from core.memory import retrieval, store

        store.learn_from_turn(
            text, source=source, correlation_id=correlation_id, causation_id=causation_id
        )
        context, _ = retrieval.recall_for_turn(
            text, source=source, correlation_id=correlation_id, causation_id=causation_id
        )
    except Exception as exc:  # subsystem missing/broken — fail to nothing
        try:
            append_event(
                "memory.learning_failed",
                actor=ACTOR,
                payload={"error": str(exc), "source": source, "stage": "turn_memory"},
                correlation_id=correlation_id,
                causation_id=causation_id,
            )
        except Exception:
            pass
    return context


def handle_turn(
    text: str,
    source: str,
    correlation_id: Optional[str],
    causation_id: Optional[str],
    *,
    complete_fn: Optional[CompleteFn] = None,
    speak_fn: Optional[SpeakFn] = None,
) -> dict:
    """Run one conversation turn and return a small status dict.

    ``complete_fn`` / ``speak_fn`` are injectable so tests can drive the chain
    without a live LLM sidecar or voice service.
    """
    # Reject blank/whitespace at the boundary, before any immutable event, LLM
    # call, or speech — there is nothing to answer. The stripped value is then
    # used consistently for completion and event metadata/storage.
    text = text.strip()
    if not text:
        return {"status": "ignored", "reason": "blank_text"}

    complete_fn = complete_fn or llm_client.complete
    speak_fn = speak_fn or _default_speak
    convo = get_conversation_settings()
    llm_settings = get_llm_settings()

    received_id = append_event(
        "conversation.received",
        actor=ACTOR,
        payload=_received_payload(text, source, llm_settings.runtime, convo.store_text),
        correlation_id=correlation_id,
        causation_id=causation_id,
    )

    # --- Memory stage (learn, then recall) --------------------------------
    # Runs after conversation.received, before the LLM. Best-effort: a memory
    # problem degrades to no context, never a failed turn.
    memory_context = _learn_and_recall(text, source, correlation_id, str(received_id))

    # --- Persona stage ----------------------------------------------------
    # The versioned system prompt is built per turn and passed SEPARATELY from the
    # user text and the memory block, so the three stay distinct through the
    # sidecar. Disabled personality simply sends no system prompt.
    system_prompt, persona_version, address = _persona()

    # --- LLM stage --------------------------------------------------------
    try:
        result = complete_fn(
            text,
            max_output_tokens=llm_settings.max_output_tokens,
            correlation_id=correlation_id,
            system_prompt=system_prompt,
            memory_context=memory_context,
        )
    except Exception as exc:  # unexpected client error
        return _fail("turn_handler", str(exc), correlation_id, received_id)
    if not result.ok:
        return _fail("llm", result.error or "llm completion failed", correlation_id, received_id)

    speech = shape_for_speech(result.text, convo.max_response_chars)
    if not speech:
        return _fail("llm", "llm returned an empty completion", correlation_id, received_id)

    responded_id = append_event(
        "conversation.responded",
        actor=ACTOR,
        payload=_responded_payload(result, speech, convo.store_text, persona_version, address),
        correlation_id=correlation_id,
        causation_id=str(received_id),
    )

    # --- Speech stage -----------------------------------------------------
    try:
        speak_fn(speech, correlation_id, str(responded_id))
    except Exception as exc:
        return _fail("speech", str(exc), correlation_id, responded_id)

    return {
        "status": "responded",
        "runtime": result.runtime,
        "model": result.model,
        "response_chars": len(speech),
        "correlation_id": correlation_id,
    }

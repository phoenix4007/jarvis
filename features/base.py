"""The Feature contract — every feature implements this exact interface.

The orchestrator discovers features, registers their tools with the LLM router,
and manages their lifecycle generically (PRD §3). Tools are named
``feature.verb_noun``; features emit ``feature.past_tense`` events.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable


class Feature(ABC):
    """Uniform interface the orchestrator relies on for every capability."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Lowercase domain noun, e.g. ``trading``, ``comms``, ``system``."""

    @abstractmethod
    def tools(self) -> dict[str, Callable]:
        """LLM-callable tools, keyed ``feature.verb_noun``."""

    @abstractmethod
    def start(self) -> None:
        """Start any background work. Must be idempotent."""

    @abstractmethod
    def stop(self) -> None:
        """Stop background work and release resources. Must be idempotent."""

    @abstractmethod
    def health(self) -> dict:
        """Report readiness, e.g. ``{"status": "ok"}``."""

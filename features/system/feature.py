"""Stub ``system`` feature — exposes ``system.ping``.

Smallest possible feature: proves discovery, tool registration, and the
lifecycle/health contract end-to-end without any external dependency.
"""

from __future__ import annotations

from typing import Callable

from features.base import Feature


class SystemFeature(Feature):
    @property
    def name(self) -> str:
        return "system"

    def tools(self) -> dict[str, Callable]:
        return {"system.ping": self.ping}

    def ping(self) -> dict:
        """Liveness tool. Returns a small, deterministic payload."""
        return {"status": "ok", "pong": True}

    def start(self) -> None:  # nothing to start
        pass

    def stop(self) -> None:  # nothing to stop
        pass

    def health(self) -> dict:
        return {"status": "ok"}

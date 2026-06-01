"""Orchestrator — discovers features and registers their tools generically.

Features are treated uniformly through the Feature contract (features/base.py);
nothing feature-specific lives here. Trading, when it lands, is discovered the
same way as any other feature.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Callable

import features
from features.base import Feature


def discover_features() -> list[Feature]:
    """Find and instantiate every Feature implementation under ``features/``.

    Convention: each feature is a package exposing a ``feature.py`` module that
    defines a concrete ``Feature`` subclass.
    """
    found: list[Feature] = []
    for modinfo in pkgutil.iter_modules(features.__path__):
        if not modinfo.ispkg:
            continue
        module = importlib.import_module(f"features.{modinfo.name}.feature")
        for obj in vars(module).values():
            if (
                isinstance(obj, type)
                and issubclass(obj, Feature)
                and obj is not Feature
            ):
                found.append(obj())
    return found


class Orchestrator:
    """Registers features and exposes their tools to the LLM router."""

    def __init__(self) -> None:
        self.features: dict[str, Feature] = {}
        self.tools: dict[str, Callable] = {}

    def register(self, feature: Feature) -> None:
        self.features[feature.name] = feature
        for tool_name, fn in feature.tools().items():
            self.tools[tool_name] = fn

    def discover(self) -> None:
        for feature in discover_features():
            self.register(feature)

    def start_all(self) -> None:
        for feature in self.features.values():
            feature.start()

    def stop_all(self) -> None:
        for feature in self.features.values():
            feature.stop()

    def health(self) -> dict[str, dict]:
        return {name: f.health() for name, f in self.features.items()}

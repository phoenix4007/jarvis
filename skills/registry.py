"""Skills registry — the in-memory index of learned skills.

Skills are descriptive ``verb_noun`` callables learned at runtime, committed to
Git for permanence (PRD §3), and indexed for discovery. Task 1.1 ships the
registry surface; pgvector-backed discovery lands with the memory system (1.6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class Skill:
    name: str
    fn: Callable
    description: str = ""
    active: bool = True


@dataclass
class SkillsRegistry:
    _skills: dict[str, Skill] = field(default_factory=dict)

    def register(self, name: str, fn: Callable, description: str = "") -> Skill:
        skill = Skill(name=name, fn=fn, description=description)
        self._skills[name] = skill
        return skill

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)

    def deactivate(self, name: str) -> None:
        """Failing skills go inactive — never erased (PRD: Git is permanence)."""
        if name in self._skills:
            self._skills[name].active = False

    def list(self, *, active_only: bool = False) -> list[Skill]:
        skills = list(self._skills.values())
        return [s for s in skills if s.active] if active_only else skills


# Process-wide default registry.
registry = SkillsRegistry()

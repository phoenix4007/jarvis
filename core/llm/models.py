"""The one completion shape every runtime returns.

``CompletionResult`` is the contract between the sidecar runtimes and the
core-side client: ``text`` + provenance (``runtime``/``model``), ``latency_s``,
a ``status`` (``ok``/``failed``), optional ``usage``, and an ``error`` when it
failed. It serialises to a plain dict for the HTTP boundary and back.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional

OK = "ok"
FAILED = "failed"


@dataclass
class CompletionResult:
    text: str
    runtime: str
    model: str
    latency_s: float
    status: str = OK
    usage: Optional[dict[str, Any]] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status == OK

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def failure(
        cls, runtime: str, model: str, error: str, *, latency_s: float = 0.0
    ) -> "CompletionResult":
        return cls(
            text="",
            runtime=runtime,
            model=model,
            latency_s=latency_s,
            status=FAILED,
            error=error,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CompletionResult":
        return cls(
            text=data.get("text", ""),
            runtime=data.get("runtime", "unknown"),
            model=data.get("model", "unknown"),
            latency_s=float(data.get("latency_s", 0.0)),
            status=data.get("status", FAILED),
            usage=data.get("usage"),
            error=data.get("error"),
        )

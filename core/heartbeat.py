"""jarvis-core entrypoint — the heartbeat loop (PRD P3: heartbeat is code).

Task 1.1 ships a minimal always-on loop: discover features, start them, then
idle. Readiness is proven separately by ``core.readiness`` (the Docker
healthcheck). Deterministic monitoring logic lands in Week 4 (task 4.3).
"""

from __future__ import annotations

import time

from core.orchestrator import Orchestrator

HEARTBEAT_INTERVAL_SECONDS = 15


def main() -> None:
    orchestrator = Orchestrator()
    orchestrator.discover()
    orchestrator.start_all()
    print(
        "jarvis-core up. features="
        + ", ".join(sorted(orchestrator.features)) or "(none)",
        flush=True,
    )
    try:
        while True:
            time.sleep(HEARTBEAT_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        orchestrator.stop_all()


if __name__ == "__main__":
    main()

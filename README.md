# JARVIS: a self-hosted voice assistant with long-term memory

JARVIS is a personal AI agent that runs on one Linux machine as a set of Docker services. You talk to it by voice. It wakes on "hey jarvis", transcribes speech on the local GPU, answers through a pluggable LLM runtime and speaks back. Every interaction is written to an append-only event log, which also serves as its long-term memory.

**Status:** Week 1 (foundation) is complete: voice loop, memory, persona and readiness checks. Next up: a browser-automation agent.

## What works today

- **Wake word, offline:** continuous on-device wake-word detection ("hey jarvis") with openWakeWord, and WebRTC VAD to detect the end of an utterance.
- **Speech in and out:** faster-whisper speech-to-text (GPU first, CPU fallback) and Piper text-to-speech, played through the host's audio.
- **Pluggable LLM runtimes:** an internal LLM sidecar behind one interface. Any OpenAI-compatible endpoint (cloud or local), the Claude Code CLI, the Codex CLI, or a stub for tests.
- **Durable memory:**
  - An append-only Postgres event log that cannot be changed after writing; a test checks that nothing is updated or deleted.
  - pgvector projections with local embeddings (BAAI/bge-small-en-v1.5 via fastembed, CPU-only).
  - Hybrid recall in a single SQL query (vector similarity + full-text search + structured filters), MMR re-ranking, and a bounded memory block injected into each prompt.
- **Persona and preferences:** a versioned system prompt, plus user preferences seeded into memory at startup.
- **Production-style services:** every container has a real readiness health check (Postgres with the `vector` extension, Redis, the LLM sidecar, the core API), and dependents start only when those are healthy.
- **Tests:** 186 pytest tests run inside Docker.

## Architecture

```mermaid
flowchart LR
    U(("User")) -- speech --> V["jarvis-voice<br/>openWakeWord · VAD<br/>faster-whisper · Piper"]
    V -- text --> C["jarvis-core (FastAPI)<br/>orchestrator · LLM router<br/>persona · feature registry"]
    C -- prompt + memory --> L["jarvis-llm sidecar<br/>OpenAI-compatible ·<br/>Claude Code CLI · Codex CLI"]
    L -- reply --> C
    C -- reply --> V
    V -- speech --> U
    C <--> P[("Postgres + pgvector<br/>event log · memory")]
    C <--> R[("Redis")]
    W["jarvis-web"] --> C
```

| Path | Contents |
|---|---|
| `core/` | Infrastructure only: API, orchestrator, LLM router and runtimes, event log, memory (store, retrieval, embeddings, extraction), readiness checks |
| `features/` | Capabilities, each behind one Feature contract (`tools()`, `start()/stop()`, `health()`): `voice`, `personality`, `system` |
| `interfaces/web` | Web interface |
| `db/` | Database initialisation and migrations |
| `tests/` | Unit and integration tests |
| `docs/` | Product requirements and the build guide |

## Run it

```bash
cp .env.example .env        # choose LLM_RUNTIME and add any keys
docker compose up -d --build
docker compose ps           # wait until every service reports "healthy"
```

Voice needs a microphone and speakers on the host (PulseAudio). Speech-to-text uses an NVIDIA GPU when one is available.

## How it is built

I wrote the product spec, the architecture, the build plan and the acceptance tests. The code is written by AI coding agents (Claude Code and Codex) under a written build contract (`CLAUDE.md`):
- one task at a time
- each task must pass its tests in Docker before it is committed
- progress and handoffs are tracked in `PROGRESS_LOG.md`

I review and verify every task.

## Roadmap

- Browser agent (a Playwright container)
- Telegram interface
- Tool use and computer control
- Skills versioned in Git

# JARVIS — Progress Log

**This is your memory of the project.** Read the top before every session. Claude Code appends a new entry at the end of every session (this is a rule, not a suggestion). Newest entry goes directly under "Daily Entries".

---

## ⬛ ACTIVE HANDOFF
*(The pausing agent fills this when a limit is near; the resuming agent reads it first. Empty = no handoff in progress.)*

- **Task:** (none)
- **Done:** —
- **Left:** —
- **Files touched:** —
- **Last test result:** —
- **Exact next step:** —
- **Gotchas:** —
- **WIP branch:** —

---

## ⬛ WHERE I AM RIGHT NOW
*(Claude Code updates these 3 lines at the end of every session.)*

- **Phase / Week:** Week 1 — Foundation
- **Last completed:** Task 1.1 — core skeleton + event log + dockerized services (all healthy), committed + pushed (ffba7bd)
- **Next task:** Week 1 task 1.2 — `voice` container, Piper TTS (route to Claude Code)

---

## ⬛ NEXT UP (the immediate queue)
1. **Task 1.2** — build the `voice` container with audio passthrough (`/dev/snd` + Pulse/PipeWire socket); Piper TTS speaks a test phrase. Route to **Claude Code**.
2. One-time manual verification (Build Guide / CLAUDE.md): confirm the real push path once with `JARVIS_GIT_PUSH_ENABLED=true` against a throwaway branch — left to Fahad, tests never push.
3. Then 1.3 (Whisper STT) → 1.4 (Porcupine wake word) → 1.5 (voice ↔ core ↔ router loop) → 1.6 (memory, Claude Code) → 1.7 (personality).

---

## ⬛ BACKLOG (ideas for later — do NOT build now)
*(v2 / out-of-scope ideas land here so they don't derail the MVP.)*
- (empty)

---

## ⬛ BLOCKERS (anything currently stopping progress)
- (none)

---

## How to Use This Log

**Every session start:** read "Where I Am Right Now" + "Next Up."
**Every session end:** Claude Code appends an entry below using the template.
**Template for each entry:**

```
### [YYYY-MM-DD] — [Week X, Day Y] — [one-line summary]
**Did:** what was built/changed today (bullet points)
**Decisions:** any choices made and why
**State:** what works now / what's running
**Blockers:** anything stuck (or "none")
**Next:** the single next task
**Commits:** key commit hashes/messages
```

---

## ⬛ DAILY ENTRIES
*(Newest first. Append here.)*

### [2026-06-01] — [Week 1, Day 1] — Routing correction: task 1.2 belongs to Claude Code
**Did:**
- Updated the shared routing state so Week 1 task 1.2 (`voice` container + Piper TTS/audio passthrough) routes to Claude Code, not Codex.
- Updated `CLAUDE.md`, `docs/JARVIS_BUILD_GUIDE.md`, and the top of this Progress Log so both agents see the same next-task owner.
**Decisions:**
- Fahad explicitly wants task 1.2 written by Claude Code.
**State:** Task 1.1 remains complete and healthy; next implementation task is unchanged, but its owner is now Claude Code.
**Blockers:** none
**Next:** Task 1.2 — `voice` container + Piper TTS/audio passthrough, route to Claude Code.
**Commits:** `6da4422` Route task 1.2 to Claude Code

### [2026-06-01] — [Week 1, Day 1] — Task 1.1 done: skeleton + event log + dockerized services all healthy
**Did:**
- Scaffolded the repo per PRD §3: `core/` (config, db, event_log, llm_router, orchestrator, readiness, heartbeat, git_helper), `features/` with `base.py` Feature contract + stub `system` feature (`system.ping`), `skills/registry.py`, `interfaces/web/app.py`.
- uv packaging: `pyproject.toml` (Python 3.12 pinned, package=false) + generated and committed `uv.lock`; `Dockerfile` on official `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`, `uv sync --frozen`. uv runs in-container only — lockfile generated via a throwaway uv container, no host uv.
- `docker-compose.yml`: `jarvis-postgres` (pgvector/pgvector:pg16), `jarvis-redis`, `jarvis-core`, `jarvis-web`. Real readiness healthchecks — postgres `pg_isready` + `vector` extension confirmed, redis `ping`, core append-an-event probe (`python -m core.readiness`), web `/ready` (reaches Postgres + vector). Dependents use `depends_on: condition: service_healthy`.
- Event log: `db/init/001_event_log.sql` — lean immutable `events` table (id/event_type/actor/payload JSONB/occurred_at/correlation_id/causation_id/created_at); `vector` + `pgcrypto` enabled; triggers reject UPDATE/DELETE/TRUNCATE at the DB level. `append_event` / `query_events` API; append can join a caller transaction for atomic fact+embedding writes later.
- LLM router stub: `complete(task_type, prompt)` dispatches via a one-line route table (code→claude_code, reasoning→claude, bulk→codex; default codex).
- Auto-commit helper: real local `commit` under the JARVIS identity; `push` gated behind `JARVIS_GIT_PUSH_ENABLED=true`, never fires implicitly.
- 22 tests, all passing inside Docker against live Postgres/Redis: feature discovery + tool registration, router stub, event append/query, vector+pgcrypto present, immutability (update/delete/truncate rejected), service readiness (core report + web /health & /ready), and a REAL local commit in an isolated temp repo with no push.
**Decisions:**
- `jarvis-web` reuses the image `jarvis-core` builds (single `build:`), avoiding a parallel buildx export race on the shared `jarvis-app:latest` tag.
- Readiness probe appends inside a transaction it rolls back — side-effect free, never pollutes the canonical log (test enforces this).
**State:** `docker compose ps` shows all four services **healthy**. Web `/health`→`{ok}`, `/ready`→`{ready, vector_extension:true}`. Router dispatches a stub call. Push remains gated off.
**Blockers:** none
**Next:** Task 1.2 — `voice` container + Piper TTS (route to Claude Code).
**Commits:** `ffba7bd` Task 1.1: core skeleton, event log, dockerized services with readiness healthchecks.

### [Day 0] — Project scoped — PRD, Build Guide, and this log created
**Did:**
- Finalized the MVP scope through full discussion (4-week build, wealth-scaling deferred to v2)
- Locked architecture: heartbeat-is-code, LLM router (Claude Code / Claude / Codex), Computer Control via Claude Code delegation
- Locked permanence model: append-only event log (Postgres) for memory, Git + GitHub for skills/code, auto-commit on verification
- Decided everything dockerized except two host-bridges (voice, MT5)
- Confirmed OS = Linux Ubuntu; updated all docs so MT5 and voice are fully containerized
- Added `features/scout/` (leverage advisor) + scout-before-building practice
- Created CLAUDE.md (agent contract, auto-loaded by Claude Code; copy to AGENTS.md for Codex)
- Locked preference: extract only useful code, never vendor whole repos, keep repo clean
- Orchestration: Codex = primary builder + planner (abundant budget); Claude Code = specialist for critical/hard modules (scarce Pro budget, ~10–45 prompts/5h shared with chat+Cowork); handoff via ACTIVE HANDOFF block + `wip/` branches when limits hit
- AGENTS.md is a symlink to CLAUDE.md (one contract, no drift)
- Memory store: Postgres + pgvector (single store for events + structured + embeddings) — ChromaDB dropped; atomic fact+embedding writes, one backup
- Health checks: production standard (real readiness probes, depends_on service_healthy, acceptance = healthy not merely running)
- Locked Decisions recorded in CLAUDE.md: uv packaging, lean-immutable event log, pgvector memory, gated auto-commit, health-check standard
- Produced: CLAUDE.md, docs/JARVIS_PRD_MVP.md, docs/JARVIS_BUILD_GUIDE.md, PROGRESS_LOG.md

**Decisions:**
- OS is Linux (Ubuntu) — Docker runs natively (no Desktop VM)
- Postgres over SQLite (multi-container shared access in Docker)
- MT5 fully dockerized via Wine+VNC image (e.g. gmag11/MetaTrader5-Docker) + `mt5linux` RPyC bridge — no host MT5 install needed
- Voice containerized with audio passthrough (`/dev/snd` + Pulse/PipeWire); fall back to host only if passthrough fights us
- Claude Code delegation from core container via mounted CLI/creds or thin host agent
- Git/GitHub replaces homegrown skill versioning
- Trading ships in MVP on demo; "going live" deferred (60-day gate runs itself in background)
- Claude Code/Codex write all code; the human is architect + verifier
- Code organization locked: `core/` + `features/` (trading is one feature among many, implements a shared Feature contract); consistent naming for tools/events/containers/config from task 1.1

**State:** Planning complete. No code yet. Setup not started.

**Blockers:** none

**Next:** One-time setup (Build Guide §2), then Week 1 task 1.1

**Commits:** (none yet — repo not created)

---

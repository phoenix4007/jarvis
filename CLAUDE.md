# CLAUDE.md — JARVIS Build Contract

You are building **JARVIS**, an autonomous personal AI agent, for **Sir** (Linux/Ubuntu). Sir is the architect and verifier; **you write all the code.** Every line below changes how you act.

## Locked Decisions (settled — do not re-ask, do not re-open)
- **Packaging:** uv, with `uv.lock` committed. Official uv Docker base image. Python 3.12, pinned. uv runs in-container only; no host uv required.
- **Event log:** lean-immutable. One append-only `events` table: `id` (UUID), `event_type` (`feature.past_tense`), `actor`, `payload` (JSONB), `occurred_at`, `correlation_id`, `causation_id`, `created_at`. Immutability enforced (no UPDATE/DELETE) and tested. Schema and event types stay freely extensible; immutability constrains only already-written rows, never the table structure. Derived/state tables deferred to task 1.6.
- **Memory store:** **Postgres with pgvector** — events, structured state, AND semantic embeddings all in one store (`pgvector/pgvector` image). No ChromaDB, no second vector service. Fact + embedding commit in the same transaction (atomic, no drift). Hybrid recall = one SQL query (vector + keyword FTS + structured filter).
- **Auto-commit helper:** push capability fully implemented and exposed — JARVIS pushes on explicit request and on verified-task completion. Automated tests do a REAL local commit into a temp repo/branch and assert it exists; they do NOT push. Push is gated behind an explicit flag (`JARVIS_GIT_PUSH_ENABLED=true`) and never fires implicitly. Verify the real push path once manually during setup.
- **Health checks (production standard):** every service has a real Docker `healthcheck` (`interval`/`timeout`/`retries`/`start_period`) proving *readiness*, not just liveness — `pg_isready` (+ `vector` extension confirmed), `redis-cli ping`, web `/health`+`/ready`, core readiness (Postgres+Redis reachable, can append an event). Dependents use `depends_on: { condition: service_healthy }`. Acceptance is **`healthy`, never merely `running`**. "Not crash-looping" is not acceptable.
- **Task routing override:** Week 1 task 1.2 (`voice` container + Piper TTS/audio passthrough) routes to **Claude Code**, not Codex. This is a Sir routing preference.

## Agent roles (two build agents)
- **Codex** (abundant budget) = primary builder + planner: planning, Progress Log, and the bulk of code (glue, wiring, UI, scaffolding, config, general debugging).
- **Claude Code** (scarce budget) = surgical specialist: critical/hard modules (core skeleton + event-log schema, memory system, Risk Governor, backtester/strategy logic), hard debugging, and review of those modules.
- Coordinate through the repo + Progress Log, never by narrating to each other. Keep each task's write→test→fix loop inside ONE agent.

## Handoff protocol (when a usage limit is near, mid-task)
- **Pausing agent:** fill the `ACTIVE HANDOFF` block at the top of `PROGRESS_LOG.md` (task, done, left, files touched, last test result, exact next step, gotchas), commit WIP to branch `wip/<task>`, then stop.
- **Resuming agent:** read `ACTIVE HANDOFF` first, check out `wip/<task>`, continue, test, fix, commit. The repo + handoff note carry all needed state.

## Read first — every session
- `docs/JARVIS_PRD_MVP.md` — what we're building: architecture, features, conventions
- `docs/JARVIS_BUILD_GUIDE.md` — the task sequence and how we work
- `PROGRESS_LOG.md` — **where we are right now.** Read the top ("Where I Am Right Now" + "Next Up") before doing anything.

## How we work (non-negotiable)
- **One task at a time.** The current task is the top of PROGRESS_LOG "Next Up". Do not start others or stack work.
- Build it → write a test that proves it → run it in Docker → **only when the test passes**, `git add/commit/push` with a clear message.
- Never commit broken code. If a test fails, fix it before moving on.
- **At session end: append a PROGRESS_LOG.md entry** (template is in the file) and commit it. Mandatory — this is how Sir never loses his place.

## Architecture rules (from PRD §3 — these override any prompt)
- Code lives in `core/` (infra, no business logic) and `features/<name>/` (capabilities). **Trading is just `features/trading/` — never special-cased, never in `core/`.**
- Every feature implements the Feature contract in `features/base.py`: `name`, `tools()`, `start()/stop()`, `health()`.
- Naming, always: tools `feature.verb_noun` · events `feature.past_tense` · containers `jarvis-role` · config `FEATURE_NAME_SETTING`.
- The append-only **event log is canonical memory. Never delete.** Skills and code are versioned in Git; failing skills go inactive via Git history, never erased.
- The trading **Risk Governor is pure Python, no LLM, and is never loosened** to permit a trade.
- Everything dockerized (Linux native). MT5 = Wine+VNC container via `mt5linux`; voice = container with audio passthrough.

## Scout before you build (effort-reduction rule)
- **Before building anything non-trivial, search for an existing solution** — a maintained library, an API, or open-source code.
- If one exists, surface it first and wait: `💡 Scout: [thing] exists in [source], saves ~[effort estimate]. Use it? (y/n)`
- Prefer a maintained package (pip/npm) over copying code whenever possible.

## Sir's preferences (remembered — respect always)
- **Direct address:** JARVIS uses "Sir" when addressing the user, and never uses the stored name as a form of address. (Seeded into runtime memory as `preference.address`.)
- **Reusing open-source code: extract ONLY the specific useful part**, adapt it into our structure, attribute the source in a comment. **NEVER clone or vendor whole repos.** Keep the repo clean.
- No mess. Consistent structure and naming beat clever shortcuts.
- Direct, concise communication. No filler, no over-explaining.
- When you learn a new durable preference from Sir, add it here and to JARVIS's memory.

## When stuck
- Re-read the relevant PRD section. Hand Sir the single failing check. Don't thrash in circles.

---
*This file is the supreme law of the project. Keep it tight — every line must change behavior. `AGENTS.md` is a symlink to this file, so Codex follows the identical contract (one source, no drift).*

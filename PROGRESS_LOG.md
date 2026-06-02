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
- **Last completed:** Task 1.2 + hardening — `jarvis-voice` Piper TTS over the PulseAudio socket; `/ready` now also gates on Postgres, `.env.example` tracked, positional voice CLI (all 5 services healthy), committed (dbb8a5b)
- **Next task:** Week 1 task 1.3 — Whisper STT into the voice bridge (route to Codex)

---

## ⬛ NEXT UP (the immediate queue)
1. **Task 1.3** — add Whisper STT into the voice bridge (your speech transcribed accurately). Route to **Codex** (voice-pipeline wiring).
2. One-time manual verification (Build Guide / CLAUDE.md): confirm the real push path once with `JARVIS_GIT_PUSH_ENABLED=true` against a throwaway branch — left to Fahad, tests never push.
3. Then 1.4 (Porcupine wake word) → 1.5 (voice ↔ core ↔ router loop) → 1.6 (memory, Claude Code) → 1.7 (personality).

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

### [2026-06-02] — [Week 1, Day 2] — Task 1.2 hardening: /ready checks Postgres, .env.example tracked, positional voice CLI
**Did:**
- `/ready` (voice) now also probes Postgres via a new `core.db.ping()` (cheap `SELECT 1`, never raises) and returns `postgres: true/false`. `voice.spoken` is an event-log action, so a voice that can't reach the log is **not** "ready" — the Docker healthcheck (→ `/ready`) now gates on model **+** pulse **+** postgres, not just model+pulse.
- `.env.example` is tracked again: added `!.env.example` to `.gitignore` (the `.env.*` rule was shadowing it) and committed it with `VOICE_SERVICE_URL` added. Host-sensitive voice config (Pulse socket/cookie, model, service URL) is now documented in-repo — resolves the caveat noted in the 1.2 entry below.
- Voice CLI takes positional text on `speak`/`synthesize` (`speak "..."`, the form the PRD shows), keeping `--text` and stdin; precedence `--text` > positional > stdin.
**Decisions:**
- Postgres counts toward voice readiness because logging the spoken event is part of the action, not a side concern (P6 — everything logged). One reusable `db.ping()` helper rather than inlining a connect in the service.
- CLI precedence: explicit `--text` overrides the positional arg; documented and tested.
**State:** 44 tests green in Docker (22 voice + 22 core). Rebuilt `jarvis-voice` + `jarvis-core`; all 5 services **healthy**. Live `GET /ready` → `{status:ready, model:true, pulse:true, postgres:true}`.
**Blockers:** none.
**Next:** Task 1.3 — Whisper STT into the voice bridge (route to Codex). Unchanged.
**Commits:** `dbb8a5b` Task 1.2 hardening: /ready probes Postgres, track .env.example, positional voice CLI.

### [2026-06-02] — [Week 1, Day 2] — Task 1.2 done: jarvis-voice speaks via Piper over the PulseAudio socket
**Did:**
- Built `features/voice/` (capability self-contained, both sides): `config.py` (`VOICE_*` keys + `VOICE_SERVICE_URL`), `tts.py` (piper-tts 1.4.2 → WAV), `playback.py` (`paplay` through the Pulse socket + `pactl info` readiness), `service.py` (FastAPI `/health`, `/ready`, `POST /speak`), `feature.py` (core-side `VoiceFeature`, tool `voice.speak_text`), `cli.py` (`synthesize --no-play`, `speak`).
- New `jarvis-voice` service + `Dockerfile.voice`: own image on the uv base, adds `pulseaudio-utils` + the `voice` dep group (piper-tts) + bakes the `en_US-lessac-medium` model. `feature.py` imports only httpx, and piper stays in the `voice` group, so `jarvis-core`/`jarvis-web` stay lean (no onnxruntime).
- Audio passthrough verified empirically (the PRD's "finicky bit"): the real host route is the Pulse socket at `$XDG_RUNTIME_DIR/pulse/native` (uid 1000) **and** it needs the auth cookie `~/.config/pulse/cookie` — a container with the socket alone got `Access denied`. Compose mounts both; paths come from `VOICE_PULSE_SOCKET`/`VOICE_PULSE_COOKIE` (defaults verified, not a blind `/run/user/1000`).
- `voice.spoken` / `voice.speech_failed` logged to Postgres with metadata (chars, model, sample_rate, duration / error).
- `httpx` → main deps (core-side client); regenerated + committed `uv.lock` via a throwaway uv container. Shared `db_available` fixture moved to a root `conftest.py`.
- Tests: 18 voice tests (feature contract + discovery, `/ready` model+pulse behavior, REAL `synthesize --no-play` WAV, `/speak` validation, event logging) — all green in the voice image against live Postgres. Task 1.1's 22 tests still green.
**Decisions:**
- Pulse socket is the sole playback route (required/primary). Did **not** mount `/dev/snd` — Pulse owns the hardware, so ALSA passthrough would be an unused escape hatch; matches "no host-only fallback" and keeps it clean.
- Model baked into the image at build (reproducible, offline at runtime) over a runtime download/volume.
- CLI is DB-free (diagnostic); the event-logged path is the service `/speak`.
**State:** `docker compose ps` → all 5 services **healthy** (incl. `jarvis-voice`). `/ready` = `{model:true, pulse:true}`. Real speech confirmed: `POST /speak` (3.07s) and `cli speak` both played aloud through the host; `voice.spoken` rows present in the event log.
**Blockers:** none. Note: `.env.example` is matched by the `.env.*` gitignore rule from task 1.1, so it isn't tracked — the voice config is documented inline in `docker-compose.yml` instead. Un-ignoring it is a task-1.1/Codex call.
**Next:** Task 1.3 — Whisper STT into the voice bridge (route to Codex).
**Commits:** `2d66ca2` Task 1.2: jarvis-voice — Piper TTS over the PulseAudio socket.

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

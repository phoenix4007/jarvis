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

- **Phase / Week:** Pre-build — setup not started
- **Last completed:** Nothing yet (project just scoped)
- **Next task:** One-time setup (Build Guide §2), then Week 1 task 1.1

---

## ⬛ NEXT UP (the immediate queue)
1. Install Docker Engine + Compose, Git, Claude Code CLI, Codex CLI
2. Create private GitHub repo `jarvis`; gather GitHub PAT, Telegram bot token, Tavily key, Google OAuth creds, Exness demo login
3. Create local repo `~/projects/jarvis` (Build Guide §2): baseline files in place, `ln -s CLAUDE.md AGENTS.md`, `.gitignore` excludes `.env`, commit + push
4. Open **Codex** → kickoff message (Build Guide §1) → it plans Week 1 and routes task 1.1 to **Claude Code**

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

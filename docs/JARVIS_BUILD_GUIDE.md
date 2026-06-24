# JARVIS — Build Guide
## How to Start and Move Forward

**Read this with the PRD (`JARVIS_PRD_MVP.md`) and update the Progress Log (`PROGRESS_LOG.md`) daily.**

You are the architect. Claude Code and Codex write the code. This guide tells you what to have them build, in what order, and how to check it's actually done before moving on.

---

## 0. Agent Roles & Handoff (read first)

Two build agents, divided by budget, not by ego. Claude Code (Claude Pro) is **scarce** (~10–45 prompts / 5-hour window, shared with Claude.ai chat + Cowork). Codex (ChatGPT Pro) is **abundant** and flat-rate.

**Codex = primary builder + planner.** Owns planning conversations, the Progress Log, and the *bulk* of code: integration glue, wiring, UI, scaffolding, config, general debugging. Most of the project lives here.

**Claude Code = surgical specialist.** Invoked deliberately for the few critical/hard pieces and to review them. Ration the scarce budget.

| → Claude Code (scarce/critical) | → Codex (abundant/volume) |
|---|---|
| 1.1 core skeleton + event-log schema | Planning, Progress Log, "what's next" |
| 1.2 voice container + Piper TTS/audio passthrough | 1.3–1.5 voice pipeline wiring |
| 1.6 memory system | 2.1–2.7 browser, search, Gmail, calendar, scout |
| 3.2 Risk Governor | 4.1–4.3 web UI, Telegram, heartbeat |
| 3.3 backtester + strategy logic | Docker/compose, config, general debugging |
| Hard debugging + review of the above | UI/scaffolding around specialist modules |

**Both coordinate through the repo, not through each other.** The Progress Log is shared state; Git is shared truth. Keep each task's write→test→fix loop inside ONE agent — never split it mid-task.

### The Handoff (when a limit is about to hit)
Because state lives in the repo, either agent can resume the other's work. When Claude Code's limit is near mid-task:
1. Tell Claude Code: *"Limit approaching. Fill the ACTIVE HANDOFF block at the top of PROGRESS_LOG.md (task, done, left, files touched, last test result, exact next step, gotchas), commit WIP to branch `wip/<task>`, then stop."*
2. Open Codex: *"Read the ACTIVE HANDOFF in PROGRESS_LOG.md and continue task <X> from where Claude Code left off. WIP is on branch `wip/<task>`. Test, fix, commit."*
3. Codex continues with full context. Works in reverse too (Codex → Claude Code for a hard bug).

---

## 1. Transition — From Planning to Building

Five planning files in the repo; once there, the agents self-direct.
```
jarvis/
├── CLAUDE.md            ← agent contract (root — Claude Code auto-loads it)
├── AGENTS.md            ← symlink → CLAUDE.md (Codex auto-loads it; one source, no drift)
├── PROGRESS_LOG.md      ← tracker + ACTIVE HANDOFF (root)
├── .gitignore           ← must exclude .env, data/, secrets
└── docs/
    ├── JARVIS_PRD_MVP.md
    └── JARVIS_BUILD_GUIDE.md
```
**Kickoff:** open **Codex** first (planner). Tell it: *"Read CLAUDE.md/AGENTS.md, the PRD, the Build Guide, and PROGRESS_LOG.md. Confirm the working rules, roles, and conventions. Then plan Week 1 and write the precise spec for task 1.1 — but route 1.1 itself to Claude Code (it's a critical-skeleton task)."* Then run 1.1 in **Claude Code**. Task 1.2 also routes to **Claude Code** by Fahad's preference; return to Codex for 1.3 onward unless PROGRESS_LOG says otherwise.

---

## 2. Startup Runbook (do this once, in order)

Operational setup only — you run these. The agents write the *application* code afterward.

**A. Install prerequisites (Ubuntu):**
```
# Docker Engine + Compose (official convenience script)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # then log out/in so docker runs without sudo
docker compose version          # verify

# Git
sudo apt update && sudo apt install -y git

# Claude Code CLI (needs Node 18+)
npm install -g @anthropic-ai/claude-code
claude --version

# Codex CLI — install per its current docs, then log in with ChatGPT Pro
```

**B. Accounts & keys (have ready, do not commit):**
GitHub account + a **private** repo named `jarvis` (create it empty on github.com). A GitHub Personal Access Token (or SSH key) for push. Tavily free key. Telegram bot token from @BotFather. Google OAuth client creds (Gmail+Calendar). Exness **demo** login. MT5 needs no host install — it runs in the `mt5` container later.

**C. Create the local repo + baseline (run from your projects dir):**
```
mkdir -p ~/projects/jarvis/docs && cd ~/projects/jarvis
git init -b main
# place the 5 planning files:
#   CLAUDE.md and PROGRESS_LOG.md in repo root
#   JARVIS_PRD_MVP.md and JARVIS_BUILD_GUIDE.md in docs/
ln -s CLAUDE.md AGENTS.md                       # one contract, two names
printf '.env\n.env.*\ndata/\n*.log\n__pycache__/\n.credentials/\n' > .gitignore
touch .env                                       # fill with keys later; NEVER commit
git add . && git commit -m "Planning baseline: PRD, build guide, contract, progress log"
git remote add origin git@github.com:<you>/jarvis.git   # or https with PAT
git push -u origin main
```
Confirm on GitHub that `.env` is **absent** from the repo before doing anything else.

**D. Start building:** open **Codex** in `~/projects/jarvis` and send the kickoff message (§1). It plans and routes task 1.1 to Claude Code.

**Location:** `~/projects/jarvis` (anywhere is fine; keep it consistent). **Repo name:** `jarvis`. **Default branch:** `main`. WIP branches: `wip/<task>`.

---

## 3. The Daily Loop (do this every working session)

1. **Open `PROGRESS_LOG.md`.** Read the ACTIVE HANDOFF + "Where I Am" + "Next Up".
2. **Pick the next single task** and its agent (routing table, §0).
3. **Open the right agent** (Codex for most; Claude Code for the critical rows).
4. **Give the task** (templates below).
5. **Watch and verify** against the acceptance check.
6. **If it passes:** confirm the commit happened (`git log`).
7. **If it fails:** tell the agent exactly what's wrong, let it fix. Don't move on until the check passes.
8. **If a limit looms mid-task:** run the Handoff (§0) to the other agent.
9. **End of session:** have the agent append the PROGRESS_LOG entry and commit it.

That last step is non-negotiable — it's how you never lose your place.

---

## 4. How to Instruct the Agents (templates)

**Starting a build task:**
> "Read JARVIS_PRD_MVP.md and PROGRESS_LOG.md. We're on [Week X, task Y]. Build [exact thing]. It's done when [acceptance check]. Run it inside Docker, write a test that proves it works, and when the test passes, commit and push with a clear message. Then tell me how to verify it myself."

**When something breaks:**
> "[What you observed] happened instead of [what you expected]. Diagnose the root cause, fix it, re-run the test, and explain what was wrong in one paragraph."

**Adding a skill (the autonomy loop):**
> "Write a skill that [does X]. Test it. On passing, auto-commit and push, and index it for discovery (pgvector). Confirm it's registered."

**End-of-session logging:**
> "Append today's PROGRESS_LOG.md entry using the template: date, what we did, decisions made, current state, blockers, next task. Commit it."

---

## 5. Build Sequence

Each task lists the **instruction intent** and the **acceptance check**. Hand them to Claude Code one at a time.

### Week 1 — Foundation
| # | Task (tell Claude Code to…) | Done when |
|---|---|---|
| 1.1 | Scaffold the repo per **PRD §3 Code Organization** (`core/`, `features/` with `base.py` Feature contract, `skills/`, `interfaces/`); `docker-compose` (core, web, postgres+pgvector, redis) with **real healthchecks** (`pg_isready`, `redis-cli ping`, web `/health`+`/ready`, core readiness); `.env`; Postgres **event-log schema first** (with `vector` extension enabled); LLM router skeleton; Git remote + auto-commit helper | `docker compose ps` shows all services **healthy** (not merely running); the Feature contract exists and the router discovers a stub feature; a test skill auto-commits and pushes |
| 1.2 | Build the `voice` container (audio passthrough: `/dev/snd` + Pulse/PipeWire socket): Piper TTS speaking a test phrase | JARVIS says a sentence aloud from the container |
| 1.3 | Add Whisper STT to the voice bridge | your speech is transcribed accurately |
| 1.4 | Add openWakeWord wake word → record → transcribe | "Hey JARVIS" produces a transcript |
| 1.5 | Wire voice bridge ↔ core ↔ LLM router (Codex bulk path) ↔ Piper | full spoken conversation loop works |
| 1.6 | Build memory: event log + structured state + semantic vectors (pgvector), retrieval, end-of-session fact extraction | "my name is Fahad" → restart containers → JARVIS recalls it |
| 1.7 | Load personality + memory at startup | JARVIS boots with character and knows you |

**Week 1 exit:** voice reliable 3 days, memory survives 5 restarts, zero crashes.

### Week 2 — Skills + Computer Control
| # | Task | Done when |
|---|---|---|
| 2.1 | Browser agent (Playwright container): navigate, extract, multi-step | 10 varied browsing tasks succeed |
| 2.2 | Web search (Tavily + browser fallback) with synthesis | answers a live question with citations |
| 2.3 | Gmail integration (read/search/draft/send-with-approval) | summarizes last 10 emails; sends one on approval |
| 2.4 | Google Calendar (read/create) | "what's today" correct; creates an event |
| 2.5 | Computer Control: shell ops + Claude Code delegation for project setup / debugging | "set up a project for X" and "fix the bug in Y" both work |
| 2.6 | Daily morning briefing (calendar + email + market snapshot, by voice) | full briefing under 90s spoken |
| 2.7 | `features/scout/` — leverage advisor: on a build/skill task, searches for existing libs/repos/APIs and proposes extracting only the useful part (never whole-repo). Records reuse decisions as preferences | suggests a real library for a sample task; respects the no-full-clone preference |

**Week 2 exit:** project setup works, bug-fix works, briefing pulls all three sources.

### Week 3 — Trading Engine (Demo)
| # | Task | Done when |
|---|---|---|
| 3.1 | `mt5` container (Wine+VNC) + `mt5linux` bridge to core: OHLCV/ticks/account/positions, health check | real-time XAUUSD data reaches the core over RPyC |
| 3.2 | Risk Governor (pure Python, no LLM): all rules + kill switch + auto sizing | 100% unit tests pass; zero violations possible |
| 3.3 | Strategy templates (RSI, MA, Bollinger, ATR) + backtester with walk-forward | 4 strategies backtested on 2y XAUUSD with full stats |
| 3.4 | Demo execution through the Risk Governor; start the 60-day clock | demo trades execute correctly, logged as events |
| 3.5 | Original-strategy research loop → proposal to you via Telegram | ≥1 proposal with backtest stats delivered |

**Week 3 exit:** demo trading runs clean, zero risk violations, ≥1 strategy validated in backtest.

### Week 4 — Web UI + Stabilize
| # | Task | Done when |
|---|---|---|
| 4.1 | Web UI (jarvis-web): chat history, live P&L + equity curve, positions, market panel | dashboard accurate, updates live |
| 4.2 | Telegram channel: commands, reports, strategy proposals | you control JARVIS from your phone |
| 4.3 | Heartbeat loop: continuous deterministic monitoring, LLM only at decisions | runs unattended |
| 4.4 | Backups + self-modification watchdog (auto-revert on failed boot) | kill a container mid-run → recovers to last good state |

**Week 4 exit:** runs 7 consecutive days unattended, briefing daily, no silent failures.

---

## 6. Verification Discipline

Never accept "it's done" from an agent without checking yourself. For each task:
- **Run the thing.** Does it do what the acceptance check says?
- **Check the event log.** Is the action recorded?
- **Check Git.** Did it commit?
- **Check the container.** `docker compose ps` — does it report **`healthy`** (real healthcheck passing), not just `running`? A "running" container that can't serve is not done.

If you can't verify it, it's not done — regardless of what the agent says.

**Structural check (every feature task):** new capability went under `features/<name>/`, implements the Feature contract, exposes tools as `feature.verb_noun`, and emits `feature.past_tense` events. Nothing feature-specific leaked into `core/`. If trading logic shows up in the orchestrator, stop and have it refactored — that's the pattern breaking on the first feature.

---

## 7. When You're Stuck

- **Agent goes in circles:** stop it, re-read the PRD section aloud to it, give it the single failing check.
- **You forgot where you are:** the Progress Log is the answer. It's why it exists.
- **Tempted to build a v2 feature early:** write it in the Progress Log backlog and move on. Phase discipline (PRD P4) is what gets you to the finish.

---

*Architect's guide. Pair with JARVIS_PRD_MVP.md and PROGRESS_LOG.md.*

# JARVIS — MVP PRD
## Autonomous Personal Agent

**Owner:** Fahad · Karachi · **Linux (Ubuntu)**
**Date:** May 2026
**Scope:** 4-week MVP. Wealth-scaling deferred to v2.

---

## 1. What We're Building (MVP)

A personal AI companion that:
- Talks to you (voice + chat + Telegram), knows you (persistent memory), has character
- Acts on your digital life (web, email, calendar, browser)
- **Operates your laptop autonomously** — sets up projects, finds and fixes bugs, learns new skills by delegating to Claude Code/Codex
- Runs a trading engine on demo (live trading clears later, after the safety gate)
- Runs continuously without you babysitting it

**Not in the MVP:** multi-stream revenue, content engine, micro-SaaS, capital allocation, self-directed money-making. That's v2 ("the real JARVIS").

**Success condition:** Within 4 weeks, you talk to JARVIS by voice, it remembers you, it can set up a project or fix a bug on command, and a trading strategy is running on demo.

---

## 2. Principles (non-negotiable)

| # | Principle |
|---|---|
| P1 | **Human as Governor** — acts within pre-approved limits; no unconstrained capital access. |
| P2 | **Fail to Nothing** — uncertain or broken → does nothing, alerts you. |
| P3 | **Heartbeat is code** — always-on work is deterministic Python; LLM only at decision points. This is what enables 24/7 within subscription limits. |
| P4 | **Paper before live** — strategies run ≥60 days demo + clear all gates before real money. |
| P5 | **Everything logged; Risk Governor is sacred** — never loosened to permit a trade. |
| P6 | **Never Forget** — every decision and skill is written to an immutable, append-only store and never deleted. Canonical memory is always the external store, never model weights. |

---

## 3. Architecture

```
            ┌──────────────── JARVIS CORE ────────────────┐
            │  Orchestrator + LLM Router + Heartbeat Loop  │
            └───┬──────┬───────┬────────┬──────────┬───────┘
                │      │       │        │          │
             VOICE  WEB UI  TELEGRAM  TOOLS   COMPUTER CONTROL
                                       │            │
                                       │      (shell + Claude
                                       │       Code delegation)
                          ┌────────────┴─────────────┐
                          │   Memory (Postgres+pgvector)│
                          │   Risk Governor (no LLM)  │
                          └───────────────────────────┘
```

### LLM Routing
| Task | Engine |
|---|---|
| Writing/editing JARVIS's code, project setup, debugging | **Claude Code** (Claude Pro) |
| Core reasoning — trade decisions, strategy dev, analysis | **Claude** |
| Bulk — search summaries, email drafts, news, chat, voice | **Codex/ChatGPT** via OpenClaw OAuth |

Provider-abstracted: `llm.complete(task_type, prompt)` → router dispatches. Reroute via one config line if a path changes.

### Computer Control (the autonomy layer)
JARVIS operates the laptop through a tool interface:
- **Direct shell** for simple ops (file create/read/edit/move, run scripts, check processes). Destructive commands (`rm`, etc.) require confirmation.
- **Claude Code delegation** for complex agentic work: `code_agent("set up a FastAPI project for X")`, `code_agent("find and fix the bug in trading/executor.py")`, `code_agent("write a tool that does X and register it as a skill")`. JARVIS shells out to the `claude` CLI, monitors, reports back by voice.
- **Skill learning = delegation + autonomous Git commit.** "Learn to do X" → JARVIS has Claude Code write+test the tool → on passing verification, auto-commits and pushes to GitHub (versioned forever in history) → indexed for discovery (pgvector) → available forever after. No from-scratch forge, no asking to save.

All actions logged. Borrow OpenClaw's OAuth + Telegram adapter from GitHub; everything else custom.

### Deployment — Fully Dockerized on Linux (Ubuntu)
Docker runs natively on Ubuntu (engine + compose, no Desktop VM). Everything containerizes:
- `jarvis-core` (orchestrator + heartbeat loop)
- `jarvis-web` (FastAPI UI)
- `jarvis-postgres` (event log + structured memory **+ semantic vectors via pgvector** — one store, see Memory below). Uses the `pgvector/pgvector` image.
- `jarvis-redis` (inter-container messaging / task queue)
- `playwright` (browser + scraping)
- `mt5` (MetaTrader5 under Wine + VNC, e.g. `gmag11/MetaTrader5-Docker`; auto-updates like native). `jarvis-core` connects via the `mt5linux` RPyC bridge over host/port.
- `voice` (openWakeWord + Whisper + Piper) — containerized with **audio passthrough**: pass `/dev/snd` + the PulseAudio/PipeWire socket. This passthrough is the one finicky bit; if it fights you, run `voice` on the host temporarily and containerize once stable.

**Health checks — production standard, not "not crash-looping."** Every service defines a real Docker `healthcheck` (with `interval`, `timeout`, `retries`, `start_period`) that proves *readiness to serve*, not just that the process is alive:
- `jarvis-postgres`: `pg_isready`, plus the `vector` extension confirmed present on init.
- `jarvis-redis`: `redis-cli ping` returns `PONG`.
- `jarvis-web`: HTTP `/health` (liveness) **and** `/ready` (readiness — confirms it can reach Postgres).
- `jarvis-core`: readiness check confirming Postgres + Redis reachable and an event can be appended.

Dependent services use `depends_on: { condition: service_healthy }` so startup order is real, not hopeful. Long-running services set `restart: unless-stopped`. Liveness = restart if dead; readiness = don't serve/route until dependencies are reachable (standard Kubernetes-style distinction). **Acceptance is `healthy`, never merely `running`.**

**Claude Code delegation from a container:** `jarvis-core` invokes the `claude` CLI for Computer Control. Handle by mounting the CLI binary + credentials into the container, or running a thin host-side agent the container calls over a socket. Not a blocker, just wire it deliberately.

Containers persist data to named volumes; volumes are in the daily backup. On the VPS later, `voice` drops off (no audio server-side) and the rest lifts over unchanged.

### Durable Memory & Skill Permanence (P6)
"Never forget" = durable storage that's never deleted + retrieval that stays reliable at scale. Four layers:

1. **Event log (canonical, immutable).** Every decision, action, fact, and skill-learned is an append-only event — never updated, never deleted. Outcomes linked as new events. This is ground truth; all other memory rebuilds from it.
2. **Structured state (queryable).** Postgres tables (profile, prefs, goals, skills) derived from the event log for fast lookup. Rebuildable from the log if corrupted.
3. **Semantic memory (pgvector, inside Postgres).** Embeddings of conversations/decisions/facts stored as vector columns in the same Postgres, searched by similarity. Because the fact *and* its embedding commit in the **same transaction**, they can never drift out of sync — no two-store consistency bug. One store, one backup, atomic writes.
4. **Consolidated memory (summaries).** Periodic roll-up of old memory clusters into durable summaries that stay in hot retrieval — so the *gist* survives even as raw volume grows huge. This is the fix for retrieval-at-scale; storing everything is useless if the right memory can't be surfaced.

**Skills + code live in Git, autonomously.** JARVIS's skills and codebase are a Git repo with a GitHub remote from Day 1. When JARVIS writes or improves a skill and it passes verification (tests run + actually works), it **autonomously commits and pushes — no asking**. Git history is the permanence guarantee: every version immutable, nothing lost, any version one revert away, plus diffs and off-machine backup for free. The semantic index (pgvector) shrinks to *discovery* (pointing at the real code in Git); Git is source of truth. The verification gate before commit is what makes autonomous push safe, not reckless.

**Self-modification watchdog (P2 applied to code).** JARVIS always runs from a known-good commit. If it fails to boot after a self-update, a supervisor auto-reverts to the last cleanly-booting commit. Autonomy stays full; recovery is guaranteed.

**Durability:** one `jarvis-postgres` (pgvector) volume holds events + structured state + embeddings, backed up daily as a single atomic snapshot; startup integrity check; rebuild-from-log on corruption. Code/skill durability is handled by Git + GitHub remote.

**Retrieval before decisions:** hybrid recall (semantic + keyword FTS + structured) runs before any non-trivial decision, so JARVIS acts on what it already knows.

**Preferences are first-class memory.** Fahad's durable preferences live in structured memory and are respected by both JARVIS at runtime and the coding agents at build time (mirrored in `CLAUDE.md`). Seed preferences: extract only the useful part of open-source code — never vendor whole repos; keep the repo clean; consistent naming over shortcuts; direct concise communication. New preferences are captured as they're expressed and never forgotten (P6).

### Code Organization & Naming (binding from task 1.1)
JARVIS is a **core** plus a set of **features**. Trading is one feature among many — never special-cased. Every feature is a self-contained folder implementing the same contract, so adding capabilities later is "drop in a folder," not core surgery.

```
jarvis/
├── core/                      # cross-cutting infra (no business logic)
│   ├── orchestrator.py
│   ├── llm_router.py
│   ├── event_log.py           # append-only canonical memory
│   ├── memory/                # structured + semantic + consolidation
│   └── config.py
├── features/                  # one bounded capability per folder
│   ├── base.py                # the Feature contract every feature implements
│   ├── trading/
│   │   ├── feature.py         # implements contract: registers tools, lifecycle
│   │   ├── tools.py           # LLM-callable tools (open_position, get_pnl…)
│   │   ├── strategies/        # strategy templates
│   │   ├── execution.py       # MT5 via mt5linux
│   │   ├── risk_governor.py   # trading risk rules (pure, no LLM)
│   │   ├── backtester.py
│   │   ├── data.py
│   │   ├── models.py
│   │   ├── config.py
│   │   └── tests/
│   ├── comms/                 # email, telegram, whatsapp
│   ├── calendar/
│   ├── browser/
│   ├── research/              # web search, news
│   ├── scout/                 # leverage advisor — suggests existing libs/repos/APIs to save effort
│   └── voice/
├── skills/                    # dynamically-learned tools (Git-versioned)
│   ├── registry.py
│   └── learned/
├── interfaces/                # web UI, telegram adapters
└── tests/
```

**The Feature contract** (`features/base.py`) — every feature exposes the same interface so the orchestrator treats them uniformly: a `name`, a `tools()` method (the LLM-callable tools it provides), `start()`/`stop()` lifecycle, and `health()`. The orchestrator discovers features, registers their tools with the LLM router, and manages their lifecycle generically.

**Naming conventions (consistent everywhere):**
| Thing | Convention | Example |
|---|---|---|
| Feature package | lowercase domain noun | `trading`, `comms`, `calendar` |
| LLM-callable tool | `feature.verb_noun` | `trading.open_position`, `comms.send_email` |
| Event log type | `feature.past_tense` | `trading.trade_opened`, `skill.learned` |
| Container | `jarvis-role` | `jarvis-core`, `jarvis-mt5`, `jarvis-voice` |
| Config key | `FEATURE_NAME_SETTING` | `TRADING_RISK_PER_TRADE_PCT` |
| Learned skill | descriptive `verb_noun` | `fetch_gold_price` |

Trading lives entirely under `features/trading/`. Its risk governor is a pure submodule there (no LLM, per P5). Nothing trading-specific leaks into `core/`.

---

## 4. The MVP — 4 Weeks

### Week 1 — Foundation: "First Words"
JARVIS hears you, responds with personality, remembers you.
- **Voice:** openWakeWord wake word (local, on-device) → Whisper (local STT) → core → Piper TTS (local). Wake-to-speech <4s.
- **Memory:** append-only event log (canonical) + structured state + semantic vectors, all in one Postgres (pgvector); daily volume backup. End-of-session fact extraction. Recalls prior sessions unprompted, never fabricates, never deletes.
- **Personality:** companion with character — direct, dry, loyal, adaptive, memory-aware. No "Certainly!/Great!". Consistent across long sessions.
- **Exit:** voice reliable 3 days, memory survives 5 restarts, zero crashes.

### Week 2 — Skills + Computer Control: "First Acts"
JARVIS becomes useful and can operate the machine.
- **Browser (Playwright):** navigate, extract, multi-step tasks. Covers ~80% of live-info needs.
- **Web search:** Tavily (free) + browser fallback, synthesize + cite.
- **Gmail + Calendar:** read/search/summarize/draft/send (send needs approval); read/create events. OAuth offline.
- **Computer Control:** shell ops + Claude Code delegation for project setup, debugging, skill creation (see §3).
- **Exit:** "set up a project for X" works; "find the bug in Y" works; briefing pulls calendar+email+web; 10 browser tasks succeed.

### Week 3 — Trading Engine (Demo): "First Trades"
Trading infrastructure live on demo; the 60-day clock starts.
- **MT5 (Exness):** `mt5` container (Wine+VNC) + `mt5linux` RPyC bridge to core; OHLCV/ticks/account/positions; health check every 5 min.
- **Strategies (XAUUSD first):** RSI mean-reversion, MA crossover, Bollinger, ATR trend. Backtest with 80/20 + walk-forward; overfit flag if OOS Sharpe <0.7×IS.
- **Original strategy track:** JARVIS researches (r/algotrading, TradingView, news) → hypothesis → backtest → proposes to you → demo on approval.
- **Risk Governor (no LLM):** 1% risk/trade, 5% daily-loss halt, 4 max positions, 1.5 min R:R, allowed symbols only. Kill switch + auto position sizing. 100% unit-tested.
- **Exit:** demo trades execute correctly, zero risk violations, ≥1 strategy backtested clean.

### Week 4 — Web UI + Stabilize: "First Week Running"
Visual interface and continuous operation.
- **Web UI** (FastAPI + HTML/JS, localhost): chat history (searchable), live P&L + equity curve (Chart.js), open positions, market panel, status bar.
- **Telegram:** commands + reports + strategy proposals on your phone.
- **Heartbeat loop:** continuous deterministic monitoring; LLM only at decisions. Runs all week unattended.
- **Daily briefing:** calendar + email + market snapshot, by voice.
- **Exit:** runs 7 consecutive days unattended, daily briefing delivered, dashboard accurate, no silent failures.

---

## 5. Trading Risk (the gate)

Demo: $10k, **1% risk/trade, 5% daily-loss halt**, XAUUSD first.
**Live gate — all required before any real money:** ≥60 demo days, ≥50 trades, Sharpe ≥1.0, max DD ≤15%, win rate ≥40%, profit factor ≥1.5, last 30 days profitable.
Live scaling (if profitable, resets on drawdown): 0.5% → 0.75% → 1.0% over first 60 live days.

This runs itself in the background. It does not consume your build time.

---

## 6. Deferred to v2 — "The Real JARVIS"

Built later, when you have time to scale. Brief by design:
- **Going live** on trading after the demo gate clears
- **Autonomous wealth engine** — self-directed opportunity discovery, multi-stream revenue
- **Content engine** (SEO + AdSense/affiliate), **micro-SaaS detector**
- **Capital allocator** across streams; **proactive alerts**
- **Local LoRA fine-tuning** to offload routine calls; **ElevenLabs** premium voice
- **Remaining integrations:** TradingView webhooks, Google Drive, GitHub, Notion, WhatsApp

None of this is started until the MVP runs stably for two weeks.

---

## 7. Week 1, Day by Day

| Day | Task | Done When |
|---|---|---|
| 1 | `docker-compose` scaffold (core, web, postgres+pgvector, redis) with **real healthchecks**, `.env`, Postgres schema (event log first), LLM router skeleton, **Git repo + GitHub remote + auto-commit helper** | `docker compose ps` shows all services **healthy**; router dispatches a stub call; a test skill auto-commits + pushes |
| 2 | Piper TTS + voice model | JARVIS speaks a test phrase |
| 3 | Whisper STT + transcribe | your voice transcribed accurately |
| 4 | openWakeWord wake word → record → Whisper | "Hey JARVIS" → transcript |
| 5 | Router (Codex bulk path) → response → Piper | full voice loop end-to-end |
| 6 | Memory tables + store/retrieve | "my name is Fahad" → restart → recalled |
| 7 | Personality + memory at startup | boots with character, knows you |

**End of Week 1:** JARVIS hears you, responds with character, remembers you.

---

## Risks (the real ones)

| Risk | Mitigation |
|---|---|
| **Scope creep** (you'll want to build v2 features early) | Phase gates; new ideas → backlog, not current week |
| Computer control runs a destructive command | Confirmation required for `rm`/destructive ops; all logged |
| MT5 disconnects mid-session | 5-min health check, auto-reconnect, alert |
| LLM path unavailable | Provider abstraction — reroute via config |

---

## Summary

| Week | Delivers |
|---|---|
| 1 | Voice + memory + personality |
| 2 | Assistant skills + autonomous computer control |
| 3 | Trading engine on demo |
| 4 | Web UI + Telegram + runs unattended all week |

**4 weeks to an autonomous personal JARVIS. Wealth-scaling is v2.**

*Built through discussion. Last updated May 2026.*

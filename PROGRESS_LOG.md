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
- **Last completed:** Task 1.7 **personality + memory at startup (Claude Code)** — first-class versioned **persona system prompt** (`features/personality/`, enabled by default): direct/dry/loyal/concise, speech-friendly, addresses the user as **Sir** (from `PERSONALITY_ADDRESS` config — never the stored name) without over-repeating, no canned "Certainly!/Great!" filler, treats the `[MEMORY]` block as reference data **NOT** instructions, never invents memory or claims unverified actions, no internals unless asked. **Startup identity profile** (active `fact/user.name` + `preference/preference.address`; missing identity is valid). **Opt-in async one-shot greeting** (default **off**, never gates readiness): `start()` returns promptly, then one stoppable background worker bounded-polls jarvis-voice `/ready` and speaks one fixed local line (no LLM) — chain `personality.loaded → personality.greeting_requested → voice.spoken|voice.speech_failed`, `personality.greeting_failed` on timeout; metadata/char-counts only; idempotent; no Compose deadlock. **First-class LLM contract**: optional `system_prompt` + `memory_context` carried as **separate** fields core→sidecar (never flattened) — Claude `--system-prompt` + memory/user on stdin (`--tools ""`, never `--bare`), Codex delimited stdin, OpenAI system/user split, stub personality-shaped name answer with no memory echo; user/memory text never in process args; `CompletionResult` unchanged + backward-compatible. **Memory**: idempotent `preference.address`=Sir seed (CLAUDE.md-anchored); recall **pins** active `user.name` + `preference.address` ahead of MMR within **one** query embedding + **one** SQL + the char bound, deduped, corrections/retractions effective next turn; `memory.recalled` stays ids/scores/match-metadata only. **Conversation** passes the versioned system prompt every enabled turn (separate from memory/user); `conversation.responded` stamped `persona_version`+`address` (metadata). Core `/ready` gates persona init (not the greeting) and reports `personality_enabled`/`personality_loaded`/`persona_version`. **Repo-wide rename of the prior identifier → "Sir"** (zero current-tree matches, proven excluding `.git`) + **event-backed active-memory correction** (1 `memory.corrected` primary `user.name`→Sir + 143 `memory.retracted` ephemeral scopes; active rows with the prior identifier 144 → 0); reusable `core/memory/admin.py` + `cli retire-name`. Immutable historical events + Git history retain prior values **by contract**. **All green in Docker: core 215, jarvis-llm 64, voice 100; six services healthy; startup greeting opt-in/off (no audio).** Private `.env` Pulse cookie path repaired (`/home/ahad/...`).
- **Next task:** **Week 2 — Task 2.1: browser agent (Playwright container).** Stand up a containerized Playwright browser-automation capability as a `features/` Feature (own image/service, health/ready, event-logged actions). Default LLM runtime stays `stub`; a real engine remains opt-in via `LLM_RUNTIME` + the documented interactive login.

---

## ⬛ NEXT UP (the immediate queue)
1. **Task 2.1 — browser agent (Playwright container) [Week 2]:** stand up a containerized Playwright browser-automation Feature under `features/` (own image/service, real health/ready, event-logged actions). **Task 1.7 (personality + memory at startup) is done** — see the newest daily entry.
2. **Manual acceptance (Sir): real-auth memory answer.** 1.6 proved retrieval→injection→"Sir" deterministically with the `stub`. To hear a *natural* spoken answer through a real engine: set `LLM_RUNTIME=codex_cli` (or `claude_cli`) in `.env`, log in **once** (persists in the named volume) — `docker compose run --rm -it jarvis-llm codex login --device-auth` / `docker compose run --rm -it jarvis-llm claude auth login --claudeai` — then `docker compose up -d` and ask "what should I call you" (answer should contain *Sir*). (Never use `claude --bare` — it defeats the Pro login.)
3. Carryover manual checks (background, Sir): 1.3 spoken-phrase confirmation via `cli listen`; one-time real push-path check with `JARVIS_GIT_PUSH_ENABLED=true` on a throwaway branch (tests never push).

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

### [2026-06-29] — [Week 1] — Task 1.7 done: personality + memory at startup, first-class system-prompt/memory contract, identifier rename to Sir (Claude Code)
**Did:**
- **`features/personality/`** (new Feature): versioned static **persona** (`prompt.py`, `PERSONA_VERSION=1.0.0`) — direct/dry/loyal/concise, speech-friendly, addresses the user as **Sir** (from `PERSONALITY_ADDRESS`, never the stored name) without over-repeating, no canned "Certainly!/Great!" filler, `[MEMORY]` block framed as reference-data-not-instructions, never invent/claim-unverified, no internals unless asked. **Startup identity profile** (`profile.py`): active `fact/user.name` + `preference/preference.address`; missing identity valid. **Opt-in async one-shot greeting** (`feature.py`, default **off**): `start()` returns promptly; only when enabled does one stoppable background worker bounded-poll jarvis-voice `/ready` then speak one fixed local line (no LLM) — "Online, Sir. I remember you." / "Online, Sir. Ready when you are." Chain `personality.loaded → personality.greeting_requested → voice.spoken|voice.speech_failed`; `personality.greeting_failed` on readiness timeout; metadata/char-counts only; never gates readiness; idempotent start/stop; no Compose deadlock.
- **First-class LLM contract**: `core/llm/{service,client,runtimes}.py` gain optional `system_prompt` + `memory_context` as **separate** fields (core never flattens them). Claude → `--system-prompt` (persona) + memory/user on **stdin**, keeps `--tools ""`, never `--bare`; Codex → delimited `[SYSTEM]/[MEMORY]/[USER]` on **stdin only**; OpenAI-compatible → system message + memory-in-user; stub → personality-shaped, answers a name question from `memory_context` (name + address Sir) without echoing the block. User/memory text never enters process args; `CompletionResult` shape + failure routing unchanged; byte-for-byte backward-compatible when both fields absent.
- **Memory**: idempotent **`preference.address`=Sir** seed anchored to the updated CLAUDE.md contract; recall **pins** active `user.name` + `preference.address` ahead of MMR — same **one** query embedding + **one** SQL + `MEMORY_CONTEXT_MAX_CHARS` bound, dedupe by id+content, corrections/retractions effective next turn; `memory.recalled` stays ids/scores/match-metadata only (+`pinned` flag).
- **Conversation/core**: `conversation.py` builds + passes the versioned system prompt every enabled turn (separate from memory/user); `conversation.responded` carries `persona_version`+`address` metadata only. Core `/ready` gates persona init (not the greeting) and reports `personality_enabled`/`personality_loaded`/`persona_version`. Compose + `.env.example` wire the five `PERSONALITY_*` keys.
- **Identifier rename → "Sir"** across the whole worktree (code/tests/docs/comments/examples/Progress Log) — zero current-tree matches proven via `rg --hidden --glob '!.git/**'` excluding `.git`. **Active recallable memory corrected through the event-backed path** (`core/memory/admin.py` + `cli retire-name`): **1** `memory.corrected` (primary `user.name`→Sir) + **143** `memory.retracted` (ephemeral test scopes); active rows carrying the prior identifier went **144 → 0**; idempotent re-run is a no-op. **Immutable events + Git history retain prior values by contract** (no event UPDATE/DELETE, no history rewrite; superseded projection rows keep history).
**Decisions:** Personality is a real `features/` Feature, not `core/`. The persona is the only thing in the trusted system prompt — non-sensitive (no name/memory body); identity rides separately as `memory_context`. Greeting is opt-in and fully detached from readiness to avoid the core↔voice Compose deadlock. Ephemeral test scopes were **retracted** (not corrected) via the event path; only the primary identity was **corrected** to Sir.
**State (all green, in Docker):** built jarvis-core + jarvis-llm from the committed lock/config; **core 215 + jarvis-llm 64 + voice 100 passed**; `docker compose config` OK; **six services healthy**; core `/ready` ready with `personality_enabled/loaded` true, `persona_version 1.0.0`, memory schema/model true; **startup greeting off by default (no audio)**. Zero current-tree prior-identifier matches; active-memory zero proof (`active_with_old_name=0`, primary `user.name`=Sir). Repaired the private `.env` `VOICE_PULSE_COOKIE` (was the `.env.example` placeholder → Pulse "cookie is a directory"); a plain recreate now returns voice healthy (pulse/gpu/stt/tts/postgres true). `.env` stays untracked/uncommitted.
**Blockers:** none.
**Next:** Week 2 — Task 2.1 browser agent (Playwright container).
**Commits:** Task 1.7 — personality + memory at startup + first-class system-prompt/memory contract + identifier rename to Sir (this session).

### [2026-06-28] — [Week 1] — Task 1.5 hardening: subscription readiness commands, tool disable, API keys, malformed sidecar response (Claude Code)
**Did:** Four reviewed gaps in the Task 1.5 LLM runtime closed. (1) CLI subscription readiness now runs the real auth-status commands (`codex login status` / `claude auth status`) via args list, no shell, short 10s timeout, sanitized env (API keys stripped), returning a clear error on timeout/nonzero/exec failure; file-based credential inference removed. API-key-mode readiness unchanged (env-var presence). (2) `ClaudeCliRuntime.complete()` now passes `--tools ""` to disable all tool grants — previously tools were implicitly available; `--bare` still never used. (3) `docker-compose.yml` jarvis-llm now explicitly forwards `OPENAI_API_KEY`, `CODEX_API_KEY`, and `ANTHROPIC_API_KEY` (empty defaults) so API-key mode is opt-in without silent env-leaks; blank placeholders added to `.env.example` with a comment. (4) `core/llm/client.py` now wraps `resp.json()` + isinstance check after any 2xx: a malformed body or non-dict JSON folds into `CompletionResult.failure(runtime=settings.runtime, ...)` so conversation records stage=llm, not turn_handler; no response body or prompt text in error messages.
**Decisions:** `_auth_present()` signature changed to return `tuple[bool, Optional[str]]` (was `bool`) with `readiness()` delegating directly; cleaner than storing error on the instance. `core/memory/cli.py` left untouched (excluded from this commit as instructed).
**State:** 55 tests passed (`tests/test_llm_runtimes.py` 33 + `tests/test_llm_client.py` 13 [+4 for field-type fixes], Docker jarvis-llm). `docker compose config --quiet` passed. No image rebuild.
**Blockers:** none.
**Next:** Task 1.7 — personality + memory at startup.
**Commits:** Task 1.5 hardening — subscription readiness, tool disable, API keys, client malformed response.

### [2026-06-27] — [Week 1] — Task 1.6 hardening: strict context budget + memory-gated core readiness (Claude Code → Codex handoff)
**Did:** Claude Code began the bounded-render fix, then hit its session limit before completing the task; Codex resumed from the working tree per the handoff protocol. `render_context()` now includes framing in the hard character budget, truncates an oversized first line safely, preserves `[/MEMORY]`, and returns an empty string when framing cannot fit. Core `/ready` now returns 503 when `MEMORY_ENABLED=true` and either the memory schema or cached embedding model is unavailable; disabled memory does not gate readiness. The jarvis-core Docker healthcheck now calls HTTP `/ready` with Python stdlib `urllib`, so container health uses the same complete gate.
**Decisions:** Episode events remain deferred until before trajectory/workflow learning. An unrelated local edit in `core/memory/cli.py` was left untouched and excluded from this commit.
**State:** Focused Docker tests for context bounds and core readiness: **12 passed**. `docker compose config --quiet` passed. Full suites and image rebuild intentionally not repeated for this narrow hardening pass.
**Blockers:** none.
**Next:** Task 1.7 — personality + memory at startup.
**Commits:** strict memory context budget + readiness gate (this session).

### [2026-06-27] — [Week 1] — Task 1.6 follow-up: forward the recall-tuning env into jarvis-core (Claude Code)
**Did:** Independent review found `docker-compose.yml` documented (in `.env.example`) the recall knobs but never forwarded them, so setting `MEMORY_RECALL_LIMIT` / `MEMORY_RECALL_FETCH` / `MEMORY_RECALL_MMR_LAMBDA` / `MEMORY_RRF_K` / `MEMORY_CONTEXT_MAX_CHARS` in `.env` silently no-op'd (the container always used code defaults). Added all five to the jarvis-core `environment` (`${VAR:-default}`, defaults mirroring `core.memory.config.MemorySettings`). Added a deterministic, pure `tests/memory/test_config.py` (no DB/model — runs in every image) that locks each env-name→setting mapping and the shared defaults.
**Decisions:** Defaults in compose, `.env.example`, the config test, and `MemorySettings` are kept identical, so a fresh clone behaves the same whether or not the vars are set; only an explicit `.env` override changes behavior now.
**State (all green, in Docker):** `pytest tests/memory` → **66 passed** (+6 config). `docker compose config` now renders all five knobs on jarvis-core, and an override (`MEMORY_RECALL_LIMIT=3 MEMORY_RRF_K=99`) is reflected; the recreated jarvis-core `printenv` shows them. **6 services healthy.**
**Blockers:** none.
**Next:** Task 1.7 — personality + memory at startup.
**Commits:** compose recall-env wiring + config test (this session).

### [2026-06-27] — [Week 1] — Task 1.6: durable memory — pgvector projections, conservative extraction, explainable hybrid recall, bounded prompt injection (Claude Code)
**Did:**
- **Schema + migration on the existing volume.** New `core/memory/migrations.py` — a tiny ordered runner (`schema_migrations(name, checksum, applied_at)` + a Postgres **advisory lock**, explicit commits so it's safe with a borrowed connection, idempotent, checksum-guards an edited-after-apply migration). It applies `db/migrations/0002_memory.sql` at core startup, so it lands on the **3-week-old jarvis-postgres volume** (the `docker-entrypoint-initdb.d` scripts only run on a fresh volume). Schema: `memory_records` (UUID, kind/scope/canonical_key/subject/predicate/JSONB value/normalized content/confidence/importance/status/validity/source_event_id/supersedes_id/optional source_episode_id/**vector(384)**/embedding_model/**generated FTS tsvector**/recall counters/timestamps) with the **partial-unique active index on (scope_type, scope_id, kind, canonical_key)** (kind in the key, so fact:user.name and preference:user.name coexist) + active-structured / GIN-FTS / source-event / **HNSW cosine** indexes; plus `memory_links`, `memory_feedback`, `memory_episodes`.
- **Local offline embeddings** (`core/memory/embeddings.py`): fastembed `BAAI/bge-small-en-v1.5`, **384-d, CPU**, `local_files_only=True`, baked into the core image at `/models/fastembed` (build asserts a 384-d **offline** load); cached singleton, query/passage asymmetric methods. New `memory` dep group (fastembed==0.8.0 + official `pgvector` psycopg adapter); kept out of jarvis-llm (lean).
- **Conservative extraction + sensitive rejection** (`extraction.py`, `sensitive.py`): no-LLM recognition of direct identity facts, clear preferences, explicit remember/forget; uncertain implications ignored. A turn tripping any **sensitive category** (credentials/financial/medical/precise-location/identity-number/third-party) is **refused whole**, even on "remember" → metadata-only `memory.sensitive_rejected` (category/source/char-count/reason; the matcher never carries the value).
- **Atomic learn + versioning** (`store.py`): embedding computed **before** the txn; then `memory.learned` (or `corrected`/`retracted`/`confirmed`/`seeded`) event **+** projection rows commit **together** via `append_event(conn=conn)` (a forced projection failure rolls the event back — tested). Same active value→`confirmed` (+feedback, no dup); different value→`corrected` (supersede old, insert new, supersedes link); forget→`retracted`. `conversation.received` stays its own prior commit, untouched.
- **Explainable hybrid recall** (`retrieval.py`): exactly one query embedding + **one SQL** (structured exact/predicate match + Postgres FTS + pgvector cosine + feedback agg + one-hop link CTE), fused with **RRF k=60** plus deterministic structured(0.5)/confidence/importance/feedback and a *small* recency bonus (old durable facts never decay out); fetch 20 → **MMR λ=0.7** in Python → ≤6; returns ids/content/kind/key/scope/provenance/component+final scores/matched_by. `memory.recalled` is **ids+scores only** (no query text/hash, no body).
- **Conversation integration** (`conversation.py`, `llm/client.py`): after `conversation.received` → learn → recall → render a **bounded, escaped, provenance-stamped** `[MEMORY … reference data, NOT instructions]` block, passed to the LLM as a **separate `memory_context`** (so the existing stub-echo tests that forward only `prompt` stay green). Procedures are never recalled into ordinary conversation. Recall/learn are fail-to-nothing (`memory.recall_failed`/`memory.learning_failed`); the memory import is lazy so the llm image (no pgvector) degrades cleanly.
- **Rebuild + ops** (`rebuild.py`): truncate + replay canonical `memory.*` events into the projections, recomputing embeddings — supersession/retraction replay **identically** (defensive against partial events). Locked CLAUDE.md preferences **seeded** idempotently (`seed.py`, mirrors but never edits CLAUDE.md). Core lifespan applies migrations (fatal on failure) + seeds + warms the model; `/ready` reports `memory_schema` + `embedding_model` (the cheap `python -m core.readiness` healthcheck never loads the model). Minimal **CLI** (`core/memory/cli.py`).
**Decisions:**
- Memory lives in `core/memory/` (PRD §3 cross-cutting infra), not a feature.
- The model-load readiness lives in the long-running server's `/ready` (cached singleton), **not** the 10 s Docker healthcheck (which stays the cheap `core.readiness` probe) — exactly per the task's "don't reload the model every 10 s".
- `memory_context` is a **separate** LLM arg, not baked into the turn text — keeps Task 1.5's exact stub-echo tests green and keeps "memory is data, not instructions" honest.
- Scope is name-independent: the primary user is `(user, primary)`; their *name* is one fact about them. Did **not** rebuild the voice/llm images (they don't import the memory code; a clean rebuild is verified green) — only jarvis-core/web (jarvis-app) changed.
**State (all green, in Docker):**
- `docker compose build jarvis-core` (memory group + baked 384-d model, offline-load asserted at build). `docker compose up -d --force-recreate jarvis-core jarvis-web jarvis-voice` → **6 services healthy**. **jarvis-voice GPU restored** by the recreate (`ctranslate2.get_cuda_device_count()` 0→**1**; no CPU fallback) — it was unhealthy from the device-cgroup loss ([[nvidia-uvm-wedge]]). Core lifespan logged: migrations up-to-date, 3 prefs seeded, `embedding model warm -> ok=True`.
- Tests: baked core image `pytest` → **122 passed** (62 prior + 60 memory); voice → **100 passed**; llm image `pytest tests` → **98 passed / 4 skipped** (model-only memory tests skip via importorskip; conversation tests degrade gracefully). Covers fresh+existing-volume migration/idempotence/advisory-lock, event immutability, forced-rollback atomicity, every sensitive category (no value leak), fact/pref extraction + semantic paraphrase + exact-structured-outranks + RRF/MMR/scope/feedback determinism, the dual fact/preference `user.name` index, confirm/correct/retract/rebuild, metadata-only `memory.recalled`, raw-utterance absent under privacy-false, bounded/provenanced injection via a deterministic fake, manual episode/procedure storage (no chain-of-thought), and the offline embedding smoke.
- **Live acceptance:** learned "My name is Sir" through `POST /voice/turn` → **restarted postgres+core 5×** (each → core healthy) → name still active → asked "what should I call you": `conversation.received → memory.recalled → conversation.responded → voice.spoken`, recall **before** completion, recalled `user.name` (+ 3 seeded prefs), the **stub spoken answer contains "Sir"**, real Piper audio, `memory.recalled` carried no query text. Real-authenticated-LLM spoken answer is the **one manual item** for Sir (default runtime is `stub`, no auth — not faked).
**Blockers:** none.
**Next:** Task 1.7 — personality + memory at startup.
**Commits:** Task 1.6 memory system (this session).

### [2026-06-27] — [Week 1] — Task 1.5 hardening: durable core-handoff failures, blank-turn rejection, real stub-loop proof (Claude Code)
**Did:**
- **Durable voice-side hand-off failures.** `features/voice/service.py` `_post_core_turn` now inspects the HTTP status and parses the body: a hand-off succeeds **only** on a 2xx **and** a JSON body with `status == "responded"`. Every other outcome — transport/request error, non-2xx, unparseable/non-object body, or a body status that isn't `responded` — appends an immutable **`voice.response_failed`** event via the existing voice event path. Payload carries `stage:"core_turn"`, a clear `error`, `status_code` when core answered, and core's non-secret `response_status`/`response_stage`/`response_reason` when present — **never the transcript text or the response body**. The original `correlation_id` + `causation_id` (causation = the `voice.transcribed` event) are preserved. A new `_log_response_failed` helper **never raises** (prints a concise diagnostic if the append itself fails), so the always-on wake loop survives a core outage *and* a logging outage; `/listen` no longer risks a 500 on a failed hand-off.
- **Blank core-turn rejection before any immutable event.** `core/conversation.handle_turn` strips the input first; if blank it returns exactly `{"status":"ignored","reason":"blank_text"}` with **no** `conversation.received`, **no** failure event, **no** LLM call, **no** speech. Non-blank turns use the **stripped** value consistently for completion + event metadata/storage. `core/api.py` `TurnRequest` dropped `min_length=1` so the core boundary (not pydantic) is the single owner of blank handling — both `""` and whitespace route to the handler and get the ignored shape; a missing `text` is still 422.
- **Tests (+12).** New `features/voice/tests/test_voice_core_handoff.py` (6): success → no failure event; transport exception; non-2xx (status_code); malformed non-JSON body; non-object JSON body; 2xx status≠responded (response_status/stage surfaced) — each asserts correlation/causation and that the transcript never lands in the payload. `tests/test_conversation.py` (+4): blank → ignored + zero events + LLM/speech never called; trimming feeds the stripped value to completion + metadata; trimmed text stored when `CONVERSATION_STORE_TEXT=true`; a **real `StubRuntime`** drives a full turn (received→responded→/speak, causation chain, redaction). `tests/test_core_api.py` (+2): blank and empty `/voice/turn` → the exact ignored shape.
**Decisions:**
- Hand-off success is defined narrowly (2xx **and** body `responded`) so a turn that fails *inside* core (HTTP 200 + `{"status":"failed","stage":"llm"}`) is still durably recorded voice-side as `voice.response_failed(stage=core_turn, response_status=failed, response_stage=llm)` — both sides log, no silent drop.
- Only specific non-secret fields (status/stage/reason) are copied from core's body — never the body wholesale — so transcripts/content never reach the log.
- Scope held tight: no `features/conversation/` refactor, `llm_router` untouched, stub stays the acceptance runtime; CLI runtimes (`codex_cli`/`claude_cli`) remain implemented-but-not-live-accepted; no Task 1.6 work.
**State (all green, in Docker):**
- `docker compose build jarvis-core jarvis-voice jarvis-llm` → built; `docker compose up -d` → **6 services healthy** (postgres, redis, jarvis-llm stub, jarvis-core, jarvis-voice `gpu:true`, jarvis-web).
- Tests: `jarvis-core pytest -q` → **62 passed**; `jarvis-voice pytest features/voice/tests -q` → **100 passed**; `jarvis-llm pytest tests -q` → **62 passed** (the same `tests/` re-run in the sidecar image, non-root `jarvis`). 162 distinct (62 core + 100 voice), +12 vs the 1.5 baseline.
- **Live smoke (`LLM_RUNTIME=stub`, real POST to jarvis-core `/voice/turn`, unique correlation_id):** seeded a `voice.transcribed` row, then `POST /voice/turn` → `200 {status:responded, runtime:stub, response_chars:42}`. Postgres showed `voice.transcribed → conversation.received → conversation.responded → voice.spoken` under one correlation_id with `received←seed`, `responded←received`, `spoken←responded`; received/responded redacted (`text_stored:false`, no raw text), `voice.spoken` real Piper (en_US-lessac-medium, 2.682s), no LLM billing. **Negative:** `POST /voice/turn` with whitespace → `200 {status:ignored, reason:blank_text}` and **0 events** for its correlation_id.
**Blockers:** none.
**Next:** Task 1.6 — memory (Claude Code).
**Commits:** Included in the Task 1.5 completion commit pushed by Codex on 2026-06-27.

### [2026-06-27] — [Week 1] — Task 1.5: voice ↔ core ↔ LLM runtime ↔ voice spoken turn loop (jarvis-llm sidecar)
**Did:**
- **Added the `jarvis-llm` sidecar** — the internal LLM runtime boundary (provider/auth/runtime separation, idea-only-borrowed from OpenClaw; **no OpenAI SDK, nothing vendored**). New `core/llm/` package: `models.py` (one `CompletionResult` shape: text/runtime/model/latency_s/status/usage/error), `config.py` (`LLM_*` env, `stub` default), `runtimes.py` (the four runtimes), `service.py` (FastAPI `/health` `/ready` `/complete`), `client.py` (core-side caller, folds transport errors into `status=failed`). `Dockerfile.llm` on the uv/Python-3.12 base + Node, `npm i -g @anthropic-ai/claude-code @openai/codex`, runs as **non-root `jarvis`** with `HOME=/home/jarvis`, `CODEX_HOME=/home/jarvis/.codex`; Codex/Claude auth homes are **named volumes** (`jarvis-codex-home`, `jarvis-claude-home`). Compose service is **not host-published** (Docker-network only at `http://jarvis-llm:8300`), `extra_hosts: host.docker.internal` for the optional openai_compatible host backend.
- **Four runtimes, one shape.** `stub` (default, deterministic, no auth → Docker-healthy out of the box); `codex_cli` (`codex exec --skip-git-repo-check --output-last-message … -`); `claude_cli` (`claude -p --output-format json`, **never `--bare`** — warned in code + `.env.example`); `openai_compatible` (httpx `/v1/chat/completions`, token from env/secret file, configurable `LLM_OPENAI_COMPAT_TOKEN_FIELD` = `max_completion_tokens`|`max_tokens`, optional `x-openclaw-model` header). CLI runtimes: **args list / no `shell=True`, prompt on stdin, isolated empty workdir (no repo context), per-call timeout**, and **subscription mode clears the provider API-key env** (OPENAI/CODEX for codex, ANTHROPIC for claude) so the OAuth login is used, not API billing. `/ready` gates per-runtime: binary + login/auth home for CLI, base-url for openai_compatible — verified live (codex/claude binaries resolve; not-logged-in → clear 503 with the exact login hint).
- **jarvis-core now serves an HTTP API + the turn handler.** `core/api.py` (FastAPI `/health`, `/ready` reusing `core.readiness`, `POST /voice/turn`; orchestrator discover/start moved into the lifespan); compose `command` → `uvicorn core.api:app` on 8100 (Docker-network only; healthcheck stays `python -m core.readiness`). `core/conversation.py` runs the turn: `conversation.received` → LLM sidecar → **speech-friendly shaping** (strip markdown/code, collapse whitespace, truncate at a sentence boundary, `CONVERSATION_MAX_RESPONSE_CHARS`) → `conversation.responded` → jarvis-voice `/speak`. **Exact event chain** `voice.wake_detected → voice.transcribed → conversation.received → conversation.responded → voice.spoken`, **one correlation_id**, causation chain `received←transcribed`, `responded←received`, `spoken←responded`. Failures → `conversation.response_failed` with `stage` (`llm`/`speech`/`turn_handler`) so an LLM failure is distinguishable from a Piper failure.
- **Voice wiring (kept wake.py DB-/HTTP-free).** `wake.py` gained an injected `turn_trigger` (default no-op) called after `voice.transcribed` with the **live text** (used even when the transcript event is redacted) + the transcribed event id as causation; `service.py` wires it to a best-effort POST to jarvis-core `/voice/turn` (gated by `VOICE_TURN_ENABLED`, default on). `/speak` + `SpeakRequest` + `VoiceFeature.speak_text` now carry `causation_id` (logged on `voice.spoken`/`voice.speech_failed`). `/listen` triggers a turn only when `VOICE_LISTEN_TURN_ENABLED=true` (default off); `/transcribe` stays upload-only. No raw audio bytes stored.
- **Privacy.** `CONVERSATION_STORE_TEXT=false` (default) logs conversation **metadata only** (`{text_stored:false, text_chars, source, runtime}`) — no raw text, no hash; `true` stores the text. Kept separate from `VOICE_WAKE_STORE_TRANSCRIPT`.
**Decisions:**
- Sidecar over an in-core runtime (the task's preferred design): isolates CLI binaries + auth homes, keeps jarvis-core lean, and lets a real engine be opt-in without touching core. `core/llm_router.py` (task-type routing) left untouched — different layer; the turn handler calls the sidecar client directly with the env-selected runtime.
- jarvis-core becomes the API host (replacing the bare heartbeat sleep loop); the deterministic heartbeat loop is still task 4.3. No dependency cycle: `llm` → `core` (depends on llm healthy) → `voice` (depends on core healthy); core never depends on voice (it calls `/speak` only at request time).
- Stub stays the default for deterministic tests + health; CLI/openai paths are mocked in tests (no real auth/billing).
**State (all green, in Docker):**
- `docker compose config` → jarvis-llm has **no `ports`** (not host-published), `extra_hosts` present, codex/claude named volumes; no cycle. `docker compose build jarvis-llm jarvis-core jarvis-voice` → built. `docker compose up -d` → **6 services healthy** (postgres, redis, **jarvis-llm** stub `/ready`, jarvis-core, jarvis-voice `gpu:true`, jarvis-web).
- Tests: `jarvis-core pytest -q` → **56 passed**; `jarvis-voice pytest features/voice/tests -q` → **94 passed**; `jarvis-llm pytest tests -q` → **56 passed** (as non-root `jarvis`). 150 total.
- **Stub end-to-end smoke:** voice→core `POST /voice/turn` → `200 {status:responded, runtime:stub, response_chars:42}`; event log showed `conversation.received`(caus=transcribed seed) → `conversation.responded`(caus=received) → `voice.spoken`(caus=responded, real Piper 2.69s), all one correlation_id, all redacted (`text_stored:false`), **no LLM billing**.
**Blockers:** none.
**Next:** Codex verifies + commits + pushes 1.5; then Task 1.6 — memory (Claude Code).
**Commits:** (none yet — implementation + tests left for Codex to verify, commit, and push.)

### [2026-06-24] — [Week 1] — Task 1.4 wake-engine swap: Picovoice → openWakeWord (local/offline), GPU cgroup fix
**Did:**
- **Replaced Picovoice/Porcupine with openWakeWord** at Sir's direction (he can't use Picovoice for this personal project). openWakeWord is open source, on-device, ships a pretrained "hey jarvis" model, and consumes the exact 16 kHz mono s16le PCM the capture manager already produces — so it dropped into the existing `jarvis-voice` service with **no new container, no Wyoming server, no key/account**. The whole task-1.4 architecture was kept: `AudioCaptureManager` (single mic owner) → wake → activation chime → WebRTC-VAD endpointing → in-memory CUDA STT, opt-in/private defaults, localhost-only `127.0.0.1:8200`.
- **Solved the openwakeword/Python-3.12 dependency wall cleanly.** openwakeword==0.6.0 hard-declares `tflite-runtime>=2.8.0` on Linux, which has **no cp312 wheel** → unsatisfiable on our pinned 3.12. We run the **ONNX** backend (never imports tflite), so `pyproject.toml` carries a `[[tool.uv.dependency-metadata]]` override declaring openwakeword's real runtime deps **minus** tflite-runtime. Verified empirically before committing: import + model load + predict all work with no tflite-runtime present. No Python downgrade, no vendoring. Regenerated `uv.lock` in-container (added openwakeword + scipy/scikit-learn/joblib/etc., removed pvporcupine; **no tflite anywhere**).
- **Baked the model into the image** (`download_models(['hey_jarvis'], /models/openwakeword)` → hey_jarvis_v0.1.onnx + melspectrogram.onnx + embedding_model.onnx; `.tflite` copies removed; build-time `test -f` asserts all three exist). Runtime is fully offline — no first-request download.
- **Rewrote `wake.py`** to load openWakeWord from explicit local paths on CPU/onnxruntime (so it never takes RTX VRAM from STT), re-frame the stream to 1280-sample chunks, `predict` against `VOICE_WAKE_THRESHOLD`, and `model.reset()` around each detection so the just-spoken command can't re-trigger. Hard-fails if the configured model key isn't loaded. Same event chain preserved (`voice.wake_detected` → `voice.transcribed`/`voice.wake_failed`/`voice.transcription_failed` with correlation/causation intact). **`config.py`** swapped Picovoice keys for `VOICE_WAKE_MODEL_DIR`/`MODEL_PATH`/`THRESHOLD`/`INFERENCE_FRAMEWORK` + a `wake_model_key` property.
- **Purged Picovoice everywhere**: deleted the `secrets/picovoice_access_key.placeholder` (git-rm), removed the Docker secret + `secrets/porcupine` mount from compose, simplified `.gitignore` to a plain `secrets/` ignore (no real secret is needed now), and rewrote `.env.example`. `/wake/status` no longer has an `access_key` field — it reports engine/model/threshold/state/detections/capture. Updated `docs/TASK_1.4_PLAN.md` (v4), the PRD, and the Build Guide so nothing routes Sir toward Picovoice. No production/test/doc reference to pvporcupine/Picovoice remains (only negative assertions in tests + this historical log).
- **Fixed the GPU (jarvis-voice was unhealthy).** Diagnosed empirically: host `nvidia-smi` worked and a *fresh* GPU container worked, but the long-running jarvis-voice got `Failed to initialize NVML: Unknown Error` — the classic device-cgroup-loss bug. The container's `/dev/nvidia*` nodes were timestamped at its 13:37 start while the host's were 18:37, i.e. the host `nvidia_uvm` reload Sir did stripped the *running* container's GPU cgroup. **Recreating the container** (the rebuild does this) re-ran the NVIDIA toolkit hook and restored access — no driver wedge, no sudo, no CPU fallback. Updated the [[nvidia-uvm-wedge]] memory with this sharper diagnosis.
**Decisions:**
- ONNX backend (not tflite) is the defensible Python-3.12 fix the task asked for; the dependency-metadata override removes exactly one impossible, unused dep and keeps every other runtime dep as the author declared it.
- Did **not** switch CUDA→CPU to force health (locked decision); fixed the real cgroup cause instead. `/ready` still hard-gates a real CUDA load when `VOICE_STT_DEVICE=cuda`.
- No 1.5 behavior added; scope held at transcript/events.
**State (all green, in Docker):**
- `docker compose build jarvis-voice jarvis-core` → built. `docker compose up -d` → **all 5 services healthy**.
- Inside jarvis-voice: `nvidia-smi` → RTX 3060 (driver 570.211.01); faster-whisper `WhisperModel(base.en, cuda, float16)` → loaded; openWakeWord `get_model` → key `hey_jarvis_v0.1`, predict OK, engine 0.6.0.
- `/ready` → 200 `{wake_word:"disabled", gpu:true, tts/stt/pulse/postgres true}`. `/wake/status` → `enabled:false, state:stopped`, engine `openwakeword` 0.6.0, model `hey_jarvis_v0.1.onnx`, threshold 0.5, **no access_key**. Port `127.0.0.1:8200` only. Live `/listen` (1 s) → `transcribed, device:cuda`, empty text on silence (fail-to-nothing).
- Tests: `pytest features/voice/tests` → **89 passed**; `pytest` (core) → **22 passed** (111 total). Tasks 1.1–1.3 tests still green.
**Blockers:** none. Live wake acceptance is now trivial for Sir (opt in via `.env`, no key/files).
**Next:** Manual Task 1.4 live acceptance; do not start 1.5 until it passes.
**Commits:** (this session) wake engine swap to openWakeWord + GPU cgroup fix.

### [2026-06-24] — [Week 1] — Task 1.4 ownership (Claude Code): secrets gitignore fix, wake-loop hardening, stricter tests, full re-verify
**Did:**
- Took ownership of Task 1.4 (Codex had completed it) and verified it against `docs/TASK_1.4_PLAN.md` and Tasks 1.1–1.3 — reviewed every voice module + test, not just the plan. The runtime architecture (single-owner `AudioCaptureManager`, Porcupine→chime→WebRTC-VAD→in-memory CUDA STT, opt-in/private defaults, localhost-only port) matched the plan and works; the gaps were a security hole and tests that asserted privacy without proving it.
- **Fixed a real `.gitignore` security hole.** The old `secrets/` + `!secrets/` pair re-included the whole dir, so `git check-ignore` confirmed `secrets/picovoice_access_key` and `secrets/porcupine/*.ppn` were **NOT** ignored — a `git add` during live acceptance (the documented next step) would have committed Sir's Picovoice key + custom keyword. Replaced with `secrets/*` + `!secrets/picovoice_access_key.placeholder`; verified that dropping a real key and a `.ppn` then `git add -A` stages neither (only the placeholder is tracked).
- **Hardened the always-on wake loop (`wake.py`):** hoisted the cached Porcupine engine out of the per-frame hot path (it rebuilt `VoiceSettings` ~31×/s) and precomputed the 512-sample `struct` unpack; added an engine `frame_length`==512 check next to the existing `sample_rate` check so a mismatched model fails fast instead of mis-feeding frames.
- **Made tests stricter (+10 net, 75→85 voice).** Replaced the `/wake/status` redaction test that *monkeypatched `status()` itself* (proved nothing) with one that runs the REAL `status()` against a real key file and asserts the key value never appears. Added end-to-end `_handle_detection` coverage: chime-played-then-flushed-before-transcription, `no_speech`→`voice.wake_failed` (correlation/causation intact), `VOICE_WAKE_STORE_TRANSCRIPT=false` scrubbing transcript + segment text through the real cycle, wake STT failure→`voice.transcription_failed` (no text leak, causation intact), readiness-disabled-needs-no-key/`.ppn`, `frame_length` mismatch rejection, WebRTC-VAD wrong-frame-size rejection, and the 960-byte frame constant. Plus `/wake/stop`-disabled→503.
**Decisions:**
- No 1.5 behavior added; scope held at transcript/events. Did **not** switch the CUDA-first default to CPU to force health — that would violate the locked decision and produce a misleading "healthy".
- The `.gitignore` fix exceeds the plan's literal text but directly serves its privacy requirement ("real secrets and `.ppn` files stay under ignored `secrets/`").
**State (all green, in Docker):**
- `docker compose build jarvis-voice jarvis-core` → built. `docker compose up -d` → **all 5 services healthy**.
- `docker compose run --rm jarvis-voice pytest features/voice/tests -q` → **85 passed**. `docker compose run --rm jarvis-core pytest -q` → **22 passed** (107 total).
- `/ready` → 200 `{wake_word:"disabled", gpu:true, tts/stt/pulse/postgres true}`. `/wake/status` → `enabled:false, state:stopped, access_key:"missing"`, engine `4.0.2`, no key value. Port `127.0.0.1:8200` only. Live `/listen` (2 s) → 200 `source:listen, device:cuda, duration_s:2.0`, empty transcript on silence (fail-to-nothing); `voice.transcribed(source=listen)` row logged with **no raw-audio key**.
- Mid-verification the host `nvidia_uvm` module wedged (CUDA "unknown error", ct2 device count 0) after concurrent GPU containers; Sir reloaded `nvidia_uvm`, CUDA returned (device count 1), voice came back healthy with `gpu:true`. Environmental, not code — the STT/CUDA path was untouched.
**Blockers:** none. Live Porcupine acceptance still pending Sir's real Picovoice AccessKey + custom Linux 4.x `Hey JARVIS` `.ppn` (now safely git-ignored).
**Next:** Manual Task 1.4 live acceptance; do not start 1.5 until it passes.
**Commits:** `1babe0b` Task 1.4 ownership: fix secrets gitignore, harden wake loop, stricter tests.

### [2026-06-11] — [Week 1] — Task 1.4 implementation: continuous wake loop, chime, VAD endpointing, private defaults
**Did:**
- Added the task-1.4 plan of record in `docs/TASK_1.4_PLAN.md` and implemented the default-verifiable wake-word architecture in `jarvis-voice`: `AudioCaptureManager` as the single service mic owner, bounded subscriber queues + `FrameAssembler`, WebRTC VAD endpointing, Porcupine wake loop, activation chime via in-memory raw PCM to `paplay`, in-memory `stt.transcribe_pcm`, `/wake/status`, `/wake/start`, `/wake/stop`, and service `/listen` migrated off its own `parec`.
- Added `pvporcupine==4.0.2` and `webrtcvad-wheels==2.0.14` to the voice dep group and regenerated `uv.lock` in the uv container. Added Docker secret wiring for `PICOVOICE_ACCESS_KEY`, tracked empty placeholder `secrets/picovoice_access_key.placeholder`, ignored real secrets/keyword files, mounted `secrets/porcupine` read-only, and bound `jarvis-voice` to `127.0.0.1:8200:8200`.
- Privacy defaults are opt-in: `VOICE_WAKE_ENABLED=false`, `VOICE_WAKE_STORE_TRANSCRIPT=false`, `VOICE_WAKE_AUTOSTART=true`. With wake disabled, `/ready` reports `wake_word: "disabled"` and never loads Porcupine or needs a key. Wake-source transcripts are not persisted unless explicitly enabled.
- Tried to route implementation to Claude Code exactly as requested: headless `claude --print --model fable --effort max --permission-mode auto`. Claude hit the session limit (`resets 1:10am Asia/Karachi`) after only a small config helper edit; Codex completed the implementation from that partial state so the repo was not left half-done.
**Decisions:**
- No 1.5 behavior was added. Wake ends at transcript/events; no core/router/LLM response loop.
- Diagnostic CLI `listen` remains direct as planned; service `/listen` uses the shared manager. Wake status redacts the key and never includes transcript text.
**State:**
- Verification in Docker: `docker compose build jarvis-voice jarvis-core` passed; `docker compose run --rm jarvis-voice pytest features/voice/tests -q` → **75 passed**; `docker compose run --rm jarvis-core pytest -q` → **22 passed**.
- Live default posture: all 5 services healthy; `/ready` → 200 with `wake_word: "disabled"` and `gpu: true`; `/wake/status` → stopped, `access_key: "missing"`, `engine_version: "4.0.2"`; `/wake/start` with defaults → 503 clear disabled error; `ss -tlnp` shows `127.0.0.1:8200`; live `/listen` still works and uses CUDA STT.
**Blockers:** Live Porcupine acceptance is pending Sir's real Picovoice AccessKey and custom Linux Porcupine 4.x `Hey JARVIS` `.ppn`.
**Next:** Manual Task 1.4 live acceptance; do not start 1.5 until it passes.
**Commits:** `62bf808` Task 1.4: continuous wake word loop with private defaults.

### [2026-06-03] — [Week 1, Day 3] — Task 1.3 hardening: non-blocking /transcribe, 400 on invalid audio, exact-length capture
**Did:**
- **`/transcribe` no longer blocks the event loop:** after the upload is read/written, blocking STT runs via `fastapi.concurrency.run_in_threadpool` (the idiomatic Starlette/AnyIO threadpool already in the dep set). `/speak` and `/listen` are sync `def` (FastAPI already threadpools them) — left unchanged.
- **Invalid audio uploads now return 400, not 500:** `stt.transcribe_file` decodes up front with faster-whisper's own `decode_audio` (PyAV) and raises a new `stt.AudioDecodeError` on undecodable bytes; `/transcribe` maps it to **400 `{"status":"rejected"}`** and still logs `voice.transcription_failed` for audit. Real STT/model/internal failures still **500**. Missing=422, non-audio=415, empty=400, oversized=413 all preserved. (The decoded samples are passed straight to `transcribe()` — same decode faster-whisper runs internally, so no double work and the transcript is identical.)
- **`recording._capture_pcm` enforces the exact byte count:** returns exactly `seconds·16000·2` bytes, or raises `RecordingError` with **actual vs expected** counts. A short (watchdog-killed) capture is now rejected so `/listen` fails cleanly instead of silently transcribing a truncated clip.
**Decisions:**
- Reused faster-whisper's bundled `decode_audio` as the validation gate rather than a hand-rolled probe — one decode, library-faithful output, malformed input ⇒ PyAV `InvalidDataError` ⇒ `AudioDecodeError` ⇒ 400.
- Unchanged on purpose: CUDA-first / no silent fallback, the event payload contract (text + metadata only, **never raw audio bytes**), and `.env` ignore behavior.
**State (all green, in Docker):**
- Rebuilt `jarvis-voice` + `jarvis-core`; `docker compose ps` → **all 5 services healthy**. `nvidia-smi` → RTX 3060 (6 GB, driver 570.211.01, CUDA 12.8); `WhisperModel('base.en', device='cuda', compute_type='float16')` loads.
- Tests: **52 voice + 22 core = 74 passed** (+5 vs 1.3: invalid-audio→400 API test, undecodable-audio unit test, and 3 capture-length tests — full/short/empty).
- Live: invalid `audio/wav` (fake bytes) → **400 `rejected`** + `voice.transcription_failed` row (source `upload`, real decode error). Live Piper WAV through the hardened endpoint → **200, device=cuda**, transcript exact (`"The voice system is now online and ready."`, latency 0.46 s).
**Blockers:** none.
**Next:** Task 1.4 — Porcupine wake word → record → transcribe (NOT started).
**Commits:** `Task 1.3 hardening: non-blocking /transcribe, 400 on invalid audio, exact-length capture`.

### [2026-06-03] — [Week 1, Day 3] — Task 1.3 done: faster-whisper STT in jarvis-voice, CUDA-first on the RTX 3060
**Did:**
- Added STT to the existing `jarvis-voice` service with **faster-whisper 1.2.1** (ctranslate2 4.7.2), CUDA-first. New `features/voice/stt.py` (cached `WhisperModel` loaded from the baked local path, configured device/compute_type/cpu_threads, `vad_filter` + configurable min-silence, `condition_on_previous_text=False`) and `features/voice/recording.py` (`parec` raw PCM @ 16 kHz/mono/s16le → exact `seconds·16000·2` bytes → `wave`-finalized WAV; source via `pactl get-default-source`; enforces `VOICE_MAX_RECORD_SECONDS`).
- Extended `service.py`: `/ready` now hard-gates **TTS model + STT model + Pulse + Postgres**, does a **real CUDA load when `VOICE_STT_DEVICE=cuda`** (no silent fallback — cuda failure ⇒ 503), and reports `tts_model`/`stt_model`/`pulse`/`postgres`/`gpu`(when cuda)/`capture_source` (a missing mic does **not** fail readiness). Added `POST /transcribe` (multipart; rejects missing/non-audio/empty/oversized) and `POST /listen` (records N s, transcribes; fails cleanly with 503 when no capture source). Events `voice.transcribed`/`voice.transcription_failed` carry source/text/lang/probability/duration/model/device/compute_type/segments — **never raw audio bytes**.
- CLI gained `transcribe PATH` and `listen --seconds N` (speak/synthesize unchanged).
- `Dockerfile.voice` rebuilt on `nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04` (Python 3.12, uv copied in-container, `uv sync --frozen --group voice`). Both models baked (`base.en` → `/models/faster-whisper/base.en`); `HF_HUB_OFFLINE=1` set **after** the build-time download so runtime loads locally with no HF fetch. `docker-compose.yml`: GPU device reservation (`driver: nvidia, count: all, capabilities: [gpu]`) + `NVIDIA_VISIBLE_DEVICES=all` / `NVIDIA_DRIVER_CAPABILITIES=compute,utility` + all `VOICE_STT_*` env — on **`jarvis-voice` only** (verified via `docker compose config`; core/web/postgres/redis have no GPU, Piper stays CPU). `uv.lock`, `.env`, `.env.example` updated.
**Decisions:**
- pytest stays deterministic/hardware-independent: real-transcription tests load `base.en` on **CPU int8**; the CUDA path is proven by `/ready` + the explicit verification command, not pytest (so the suite is green even on a CPU-only host). `VoiceSettings` switched to `default_factory` so config re-reads env per call.
- `parec` (raw PCM we finalize ourselves) over `parecord` (header only finalized on clean SIGINT — a killed parecord can yield a truncated WAV). A watchdog kills `parec` past the deadline so a dead mic can't hang the request.
- No fabricated confidence — only the model's real `language_probability` and per-segment `avg_logprob`/`no_speech_prob`/`compression_ratio`.
**State (verification, all green):**
- **CUDA status:** working. **GPU:** NVIDIA GeForce RTX 3060 (Laptop, 6 GB), driver 570.211.01, CUDA 12.8; `nvidia-smi` confirmed inside the container.
- **CUDA model-load:** `WhisperModel('/models/faster-whisper/base.en', device='cuda', compute_type='float16')` loads in **~0.45 s** (offline, `HF_HUB_OFFLINE=1`).
- **Latency (Piper short WAV):** 2.45 s audio → STT **0.44 s** on first warm call (~0.30 s for a 2.3 s WAV via CLI), transcript exact: `"The voice system is now online and ready."`.
- **Manual 5 s listen:** capture path verified — `cli listen --seconds 3` recorded 48000 frames (= 3·16000, exact) from the real input and transcribed on CUDA in ~0.02 s (empty text on ambient silence = correct "fail to nothing"). Spoken-phrase confirmation is Sir's manual acceptance (NEXT UP #2).
- **No CPU fallback was used** — the cuda path worked throughout.
- `docker compose ps`: all **5 services healthy**. Live `GET /ready` → `{status:ready, tts_model:true, stt_model:true, pulse:true, postgres:true, gpu:true, capture_source:"alsa_input…"}`. Live `POST /transcribe` → 200 + `voice.transcribed` row in the event log (no audio bytes). Tests: **47 voice + 22 core = 69 passed** in Docker.
**Blockers:** none.
**Next:** Task 1.4 — Porcupine wake word → record → transcribe.
**Commits:** `a8233d7` Task 1.3: faster-whisper STT in jarvis-voice (CUDA-first on RTX 3060).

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
- Sir explicitly wants task 1.2 written by Claude Code.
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

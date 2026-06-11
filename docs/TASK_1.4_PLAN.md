# Task 1.4 Plan (v3) — Continuous Wake Word

Plan of record for task 1.4: `AudioCaptureManager` + Porcupine wake loop →
activation chime → WebRTC VAD endpointed command capture → faster-whisper
transcription. Task 1.4 ends at transcript/events; task 1.5 consumes that and
adds the core/router/response loop.

## Summary

Make `jarvis-voice` continuously wake-word capable while staying private by
default. A persistent `AudioCaptureManager` is the single microphone owner in
the service process: it holds one `parec` stream on the verified Pulse/PipeWire
socket route and fans raw PCM chunks out to bounded subscribers. `/listen` uses
that manager too; it no longer spawns an independent service-side `parec`.

The wake pipeline is:

1. Porcupine `pvporcupine==4.0.2` scans for Fahad's custom Linux
   `Hey JARVIS` `.ppn`.
2. On detection, `jarvis-voice` plays a short activation chime as the audible
   privacy signal that command recording has started.
3. Chime-period frames are flushed so the chime/echo is not transcribed.
4. WebRTC VAD (`webrtcvad-wheels==2.0.14`) endpointing captures the command
   until trailing silence, no-speech timeout, or max command length.
5. Existing faster-whisper STT transcribes in memory on the configured CUDA
   path, with Silero `vad_filter` still used for final transcription cleanup.

Committed defaults are opt-in and safe:

- `VOICE_WAKE_ENABLED=false`
- `VOICE_WAKE_AUTOSTART=true`
- `VOICE_WAKE_STORE_TRANSCRIPT=false`
- `jarvis-voice` binds `127.0.0.1:8200:8200`
- Picovoice AccessKey is a Docker secret file, not an environment variable
- real secrets and `.ppn` files stay under ignored `secrets/`

## Key Implementation Requirements

- Add `features/voice/capture.py`:
  - one long-lived `parec` stream
  - bounded subscriber queues with drop-oldest overflow
  - `FrameAssembler` for arbitrary chunk splits
  - idempotent start/stop/status
  - restart/failure state
  - borrow semantics so explicit `/listen` can temporarily heat the mic and
    restore it to cold when wake is off

- Add `features/voice/endpointing.py`:
  - WebRTC VAD over exact 30 ms / 16 kHz / mono / s16le frames
  - outcomes: `silence`, `no_speech`, `max_length`
  - injectable VAD object for deterministic tests

- Add `features/voice/wake.py`:
  - cached, lock-protected Porcupine initialization
  - key read from `/run/secrets/picovoice_access_key`
  - keyword loaded from `/run/porcupine/hey_jarvis_linux.ppn`
  - `device="cpu"` by default so Porcupine never takes RTX VRAM from STT
  - activation chime generated in memory and piped to `paplay --raw`
  - no DB imports; event sink is injected and returns event UUIDs for
    `causation_id` chaining
  - loop continues after per-cycle no-speech/STT/capture errors

- Add `stt.transcribe_pcm(pcm, language=None)`:
  - raw s16le PCM → float32 ndarray
  - same result shape as `transcribe_file`
  - no file I/O

- Update service:
  - lifespan owns `AudioCaptureManager` and `WakeWordLoop`
  - autostart only when wake is enabled and autostart is true
  - `/ready` gates wake only when enabled
  - `/wake/status`, `/wake/start`, `/wake/stop`
  - `/listen` uses the shared manager and in-memory STT
  - `/transcribe` upload behavior stays unchanged

- Update Docker/config:
  - add `pvporcupine==4.0.2`, `webrtcvad-wheels==2.0.14`
  - tracked empty `secrets/picovoice_access_key.placeholder`
  - top-level Compose secret:
    `VOICE_PICOVOICE_SECRET_SOURCE:-./secrets/picovoice_access_key.placeholder`
  - mount `${VOICE_WAKE_KEYWORD_HOST_DIR:-./secrets/porcupine}:/run/porcupine:ro`
  - pass all `VOICE_WAKE_*` env keys
  - keep uvicorn single-worker

## Events And Privacy

- `voice.wake_started` / `voice.wake_stopped`: audit mic-hot intervals.
- `voice.wake_detected`: fresh per-cycle `correlation_id`; payload includes
  keyword, sensitivity, capture source, engine version, and chime success.
- `voice.transcribed` with `source:"wake"`: `causation_id` points to
  `voice.wake_detected`. With `VOICE_WAKE_STORE_TRANSCRIPT=false`, payload has
  `text_stored:false` and no transcript text or segment text.
- `voice.wake_failed`: `reason` is `no_speech`, `capture`, `engine`, or
  `endpointing`.
- `voice.transcription_failed` with `source:"wake"` for STT failures.

Raw audio bytes and Picovoice keys are never stored in Postgres, logs, ready
responses, or status responses.

## Tests And Acceptance

Deterministic pytest does not require a real Picovoice key or `.ppn`; Porcupine
is faked. Real WebRTC VAD is exercised in-image.

Required checks:

- `docker compose build jarvis-voice jarvis-core`
- `docker compose up -d`
- `docker compose ps` shows all 5 healthy with wake disabled by default
- `docker compose run --rm jarvis-voice pytest features/voice/tests -q`
- `docker compose run --rm jarvis-core pytest -q`
- `/ready` reports `wake_word: "disabled"` by default
- `/wake/status` reports disabled/stopped and redacts the key
- port 8200 is bound to `127.0.0.1`
- `/listen` still works through the shared manager

Manual live acceptance requires Fahad's real files:

- `secrets/picovoice_access_key`
- `secrets/porcupine/hey_jarvis_linux.ppn` exported for Porcupine 4.x
- `.env`: `VOICE_WAKE_ENABLED=true`,
  `VOICE_WAKE_STORE_TRANSCRIPT=true`,
  `VOICE_PICOVOICE_SECRET_SOURCE=./secrets/picovoice_access_key`

Live acceptance passes when 5 consecutive "Hey JARVIS" → chime → phrase cycles
produce correct transcripts, chime is not transcribed, wake-then-silence
recovers, stop/start controls are audited, and the service runs without restart.

## Deferred

No LLM/core response loop, no spoken reply, no Telegram, no memory tables, and
no task 1.5 behavior. The chime is in scope only as consent signaling.

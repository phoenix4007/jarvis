# Task 1.4 Plan (v4) — Continuous Wake Word (openWakeWord)

Plan of record for task 1.4: `AudioCaptureManager` + openWakeWord wake loop →
activation chime → WebRTC VAD endpointed command capture → faster-whisper
transcription. Task 1.4 ends at transcript/events; task 1.5 consumes that and
adds the core/router/response loop.

> **Engine note (v4):** the wake engine is **openWakeWord** (open source,
> on-device, ONNX). It replaced Picovoice/Porcupine because Fahad cannot use
> Picovoice for this personal project. openWakeWord ships a pretrained
> "hey jarvis" model, needs no account/key, and runs fully local — so the design
> below is unchanged except for the engine and its model handling.

## Summary

Make `jarvis-voice` continuously wake-word capable while staying private by
default. A persistent `AudioCaptureManager` is the single microphone owner in
the service process: it holds one `parec` stream on the verified Pulse/PipeWire
socket route and fans raw PCM chunks out to bounded subscribers. `/listen` uses
that manager too; it no longer spawns an independent service-side `parec`.

The wake pipeline is:

1. openWakeWord (`openwakeword==0.6.0`, ONNX backend) scores 80 ms (1280-sample)
   frames against the pretrained `hey_jarvis_v0.1` model; detection fires when
   the score crosses `VOICE_WAKE_THRESHOLD`.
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
- the wake model is **baked into the image** — no key, no account, no host mount
- no secrets are needed for the wake word at all

## Why openWakeWord (scout result)

- Open source, local/on-device; pretrained "hey jarvis" model included.
- Consumes 16 kHz mono s16le PCM — the exact format `AudioCaptureManager`
  already produces.
- Lives inside the existing `jarvis-voice` service; no separate Wyoming server.
- ONNX backend reuses `onnxruntime` (already pulled in by Piper); the wake/
  melspectrogram/embedding models run on CPU, so they never take RTX VRAM from
  faster-whisper.

**Python 3.12 dependency fix.** openwakeword==0.6.0 hard-declares
`tflite-runtime>=2.8.0` on Linux, which has **no cp312 wheel**, so a plain
resolve is unsatisfiable on our pinned Python 3.12. We run the **ONNX** backend
(which never imports tflite-runtime), so `pyproject.toml` carries a
`[[tool.uv.dependency-metadata]]` override that declares openwakeword's real
runtime deps **minus** tflite-runtime. Verified empirically: import + model load
+ predict all work with no tflite-runtime present. Python stays 3.12; no
downgrade, no vendoring.

## Key Implementation Requirements

- `features/voice/capture.py` (unchanged from v3):
  - one long-lived `parec` stream
  - bounded subscriber queues with drop-oldest overflow
  - `FrameAssembler` for arbitrary chunk splits
  - idempotent start/stop/status, restart/failure state
  - borrow semantics so explicit `/listen` can temporarily heat the mic and
    restore it to cold when wake is off

- `features/voice/endpointing.py` (unchanged):
  - WebRTC VAD over exact 30 ms / 16 kHz / mono / s16le frames
  - outcomes: `silence`, `no_speech`, `max_length`
  - injectable VAD object for deterministic tests

- `features/voice/wake.py`:
  - cached, lock-protected openWakeWord `Model` load from explicit local paths
    (`wake_model_path`, `melspectrogram.onnx`, `embedding_model.onnx`)
  - `inference_framework="onnx"`; runs on CPU so it never competes with STT
  - re-frames the capture stream to exactly 1280 samples and calls
    `model.predict`; `model.reset()` around each detection so the just-spoken
    command can't re-trigger and a capture gap drops the stale buffer
  - hard-fail if the configured model key isn't present in the loaded model
  - activation chime generated in memory and piped to `paplay --raw`
  - no DB imports; event sink is injected and returns event UUIDs for
    `causation_id` chaining
  - loop continues after per-cycle no-speech/STT/capture errors

- `stt.transcribe_pcm(pcm, language=None)` (unchanged):
  - raw s16le PCM → float32 ndarray, same result shape as `transcribe_file`,
    no file I/O

- Service:
  - lifespan owns `AudioCaptureManager` and `WakeWordLoop`
  - autostart only when wake is enabled and autostart is true
  - `/ready` gates wake only when enabled
  - `/wake/status` (reports engine/model/threshold/state/detections/capture —
    **no secret**), `/wake/start`, `/wake/stop`
  - `/listen` uses the shared manager and in-memory STT
  - `/transcribe` upload behavior unchanged

- Docker/config:
  - deps: `openwakeword==0.6.0` (+ the dependency-metadata override) replaces
    `pvporcupine`; `webrtcvad-wheels==2.0.14` stays
  - bake the wake model into the image:
    `download_models(['hey_jarvis'], '/models/openwakeword')` at build time,
    then drop the unused `.tflite` copies; runtime is offline
  - pass `VOICE_WAKE_*` env (`MODEL_DIR`, `MODEL_PATH`, `THRESHOLD`,
    `INFERENCE_FRAMEWORK`, `VAD_*`, endpointing) — **no Picovoice/secret keys**
  - keep uvicorn single-worker (per-process mic owner)

## Events And Privacy

- `voice.wake_started` / `voice.wake_stopped`: audit mic-hot intervals; payload
  carries model + threshold.
- `voice.wake_detected`: fresh per-cycle `correlation_id`; payload includes
  model, threshold, capture source, engine (`openwakeword`) + version, chime ok.
- `voice.transcribed` with `source:"wake"`: `causation_id` points to
  `voice.wake_detected`. With `VOICE_WAKE_STORE_TRANSCRIPT=false`, payload has
  `text_stored:false` and no transcript text or segment text.
- `voice.wake_failed`: `reason` is `no_speech`, `capture`, `engine`, or
  `endpointing`.
- `voice.transcription_failed` with `source:"wake"` for STT failures.

Raw audio bytes are never stored in Postgres, logs, ready responses, or status
responses. There are no wake-word secrets to leak.

## Tests And Acceptance

Deterministic pytest needs no real model files or audio; openWakeWord's `Model`
is faked. Real WebRTC VAD is exercised in-image.

Required checks:

- `docker compose build jarvis-voice jarvis-core`
- `docker compose up -d`
- `docker compose ps` shows all 5 healthy with wake disabled by default
- `docker compose run --rm jarvis-voice pytest features/voice/tests -q`
- `docker compose run --rm jarvis-core pytest -q`
- `/ready` reports `wake_word: "disabled"` by default
- `/wake/status` reports disabled/stopped, engine `openwakeword`, no secret
- port 8200 is bound to `127.0.0.1`
- `/listen` still works through the shared manager
- openWakeWord local model load + predict smoke test inside the image

Manual live acceptance (Fahad) — no key/files to provision, just opt in via
`.env`:

- `VOICE_WAKE_ENABLED=true`
- `VOICE_WAKE_STORE_TRANSCRIPT=true` (only if you want command text logged)

Live acceptance passes when 5 consecutive "Hey JARVIS" → chime → phrase cycles
produce correct transcripts, chime is not transcribed, wake-then-silence
recovers, stop/start controls are audited, and the service runs without restart.
Tune `VOICE_WAKE_THRESHOLD` if activation is too eager or too reluctant.

## Deferred

No LLM/core response loop, no spoken reply, no Telegram, no memory tables, and
no task 1.5 behavior. The chime is in scope only as consent signaling.

"""Voice feature — TTS, STT, and wake-word service over Pulse/PipeWire.

Two sides, both under this package (PRD §3 keeps a capability self-contained):
- ``feature.py`` runs in jarvis-core (HTTP client to the voice service; no piper).
- ``service.py`` / ``tts.py`` / ``stt.py`` / ``wake.py`` / ``capture.py`` /
  ``playback.py`` / ``cli.py`` run in jarvis-voice. jarvis-core never imports
  piper, faster-whisper, openWakeWord, or audio capture dependencies.
"""

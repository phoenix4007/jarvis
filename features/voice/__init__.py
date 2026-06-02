"""Voice feature — Piper TTS spoken through the host PulseAudio/PipeWire socket.

Two sides, both under this package (PRD §3 keeps a capability self-contained):
- ``feature.py`` runs in jarvis-core (HTTP client to the voice service; no piper).
- ``service.py`` / ``tts.py`` / ``playback.py`` / ``cli.py`` run in jarvis-voice
  (piper-tts + paplay). jarvis-core never imports piper.
"""

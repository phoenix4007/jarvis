"""Streaming WebRTC VAD endpointing for wake-command capture."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import webrtcvad

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_BYTES = int(SAMPLE_RATE * FRAME_MS / 1000) * 2  # 30 ms mono s16le


@dataclass(frozen=True)
class EndpointConfig:
    aggressiveness: int = 2
    endpoint_silence_ms: int = 800
    no_speech_timeout_s: float = 5.0
    max_command_s: float = 15.0


class SpeechEndpoint:
    """Incremental speech/silence boundary detector.

    Feed exact 30 ms / 16 kHz / mono s16le frames. Returns ``None`` until the
    command has ended, then one of ``silence``, ``no_speech``, or ``max_length``.
    """

    def __init__(self, config: EndpointConfig, vad: Optional[object] = None):
        self.config = config
        self.vad = vad or webrtcvad.Vad(config.aggressiveness)
        self.frames_seen = 0
        self.speech_seen = False
        self.trailing_silence_ms = 0

    def process(self, frame: bytes) -> Optional[str]:
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"expected {FRAME_BYTES} byte VAD frame, got {len(frame)}")

        self.frames_seen += 1
        is_speech = bool(self.vad.is_speech(frame, SAMPLE_RATE))
        elapsed_s = self.frames_seen * FRAME_MS / 1000

        if is_speech:
            self.speech_seen = True
            self.trailing_silence_ms = 0
        elif self.speech_seen:
            self.trailing_silence_ms += FRAME_MS

        if not self.speech_seen and elapsed_s >= self.config.no_speech_timeout_s:
            return "no_speech"
        if elapsed_s >= self.config.max_command_s:
            return "max_length"
        if self.speech_seen and self.trailing_silence_ms >= self.config.endpoint_silence_ms:
            return "silence"
        return None

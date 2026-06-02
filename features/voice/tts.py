"""Piper TTS — synthesize text to a WAV file.

Wraps ``piper-tts`` (the engine Fahad selected). The voice model is loaded once
and cached; ``synthesize_to_wav`` writes a correctly-formatted WAV and returns
metadata (sample rate, duration) for event logging.

Imported only inside the jarvis-voice image — never pulled into jarvis-core
(``feature.py`` is the only voice module core imports, and it has no piper dep).
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from functools import lru_cache

from piper import PiperVoice

from features.voice.config import get_voice_settings


@dataclass(frozen=True)
class SynthesisResult:
    path: str
    sample_rate: int
    num_frames: int
    duration_s: float


@lru_cache(maxsize=1)
def get_voice() -> PiperVoice:
    """Load the Piper voice once and cache it. Raises if the model is missing."""
    return PiperVoice.load(get_voice_settings().model_path)


def synthesize_to_wav(text: str, out_path: str) -> SynthesisResult:
    """Synthesize ``text`` into the WAV at ``out_path``; return its metadata."""
    voice = get_voice()
    with wave.open(out_path, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    with wave.open(out_path, "rb") as wav_file:
        rate = wav_file.getframerate()
        frames = wav_file.getnframes()
    duration = round(frames / rate, 3) if rate else 0.0
    return SynthesisResult(out_path, rate, frames, duration)

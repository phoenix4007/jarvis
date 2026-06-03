"""faster-whisper STT — CUDA-first, CPU by config only.

The ``WhisperModel`` is loaded once from the **baked local model directory**
(never an HF Hub id) and cached. With ``HF_HUB_OFFLINE=1`` and ``local_files_only``
there is no first-request download. The configured device / compute_type /
cpu_threads are used verbatim — if ``VOICE_STT_DEVICE=cuda`` and CUDA can't load
the model, this raises (no silent CPU fallback; /ready surfaces it).

``transcribe_file`` returns real metadata only — segment ``avg_logprob`` /
``no_speech_prob`` / ``compression_ratio`` and the model's ``language_probability``.
No single fabricated "confidence" is invented.

Runs only inside the jarvis-voice image (ctranslate2 + onnxruntime). jarvis-core
never imports this module.
"""

from __future__ import annotations

import time
from functools import lru_cache
from typing import Any, Optional

from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

from features.voice.config import get_voice_settings

# Whisper consumes 16 kHz mono audio; decode_audio resamples to this rate — the
# same rate faster-whisper would use internally when handed a path.
SAMPLE_RATE = 16000


class AudioDecodeError(ValueError):
    """The input bytes are not decodable audio (the caller's fault → HTTP 400).

    Kept distinct from model/runtime failures so the API can reject malformed
    uploads with 400 instead of masking them as a 500.
    """


def build_model(
    *, model_path: str, device: str, compute_type: str, cpu_threads: int
) -> WhisperModel:
    """Construct a ``WhisperModel`` from an explicit local path + runtime config.

    ``local_files_only=True`` keeps loading offline; ``cpu_threads`` is honored
    only on CPU (ctranslate2 ignores it on CUDA). Kept separate from the cached
    accessor so tests can build a deterministic CPU model.
    """
    return WhisperModel(
        model_path,
        device=device,
        compute_type=compute_type,
        cpu_threads=cpu_threads,
        local_files_only=True,
    )


@lru_cache(maxsize=1)
def get_model() -> WhisperModel:
    """Load (once) and cache the WhisperModel for the configured runtime."""
    s = get_voice_settings()
    return build_model(
        model_path=s.stt_model_path,
        device=s.stt_device,
        compute_type=s.stt_compute_type,
        cpu_threads=s.stt_cpu_threads,
    )


def transcribe_file(path: str, language: Optional[str] = None) -> dict[str, Any]:
    """Transcribe the audio at ``path`` and return text + real metadata.

    VAD (Silero, bundled — runs offline) is applied when enabled, with the
    configured min-silence. ``condition_on_previous_text=False`` so the model
    can't carry a hallucinated prior context forward across segments.
    """
    s = get_voice_settings()
    lang = language or s.stt_language or None

    # Decode up front: undecodable bytes (a fake/corrupt upload) surface here as
    # a clean AudioDecodeError (→ 400) rather than an opaque model failure
    # (→ 500). Passing the decoded samples to transcribe() also avoids decoding
    # twice — this is the same decode_audio faster-whisper runs internally.
    try:
        audio = decode_audio(path, sampling_rate=SAMPLE_RATE)
    except Exception as exc:  # PyAV InvalidDataError et al. on malformed input
        raise AudioDecodeError(f"could not decode audio: {exc}") from exc

    model = get_model()

    vad_parameters = (
        {"min_silence_duration_ms": s.stt_vad_min_silence_ms} if s.stt_vad_enabled else None
    )

    started = time.monotonic()
    segments, info = model.transcribe(
        audio,
        language=lang,
        vad_filter=s.stt_vad_enabled,
        vad_parameters=vad_parameters,
        condition_on_previous_text=False,
    )

    seg_meta: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for seg in segments:  # generator — consuming it runs the transcription
        text_parts.append(seg.text)
        meta: dict[str, Any] = {
            "start": round(seg.start, 3),
            "end": round(seg.end, 3),
            "text": seg.text,
        }
        for attr in ("avg_logprob", "no_speech_prob", "compression_ratio"):
            value = getattr(seg, attr, None)
            if value is not None:
                meta[attr] = value
        seg_meta.append(meta)

    latency_s = round(time.monotonic() - started, 3)
    text = "".join(text_parts).strip()

    return {
        "text": text,
        "language": info.language,
        "language_probability": round(info.language_probability, 4),
        "duration_s": round(info.duration, 3),  # audio length (from faster-whisper)
        "latency_s": latency_s,                  # processing time
        "model": s.stt_model,
        "device": s.stt_device,
        "compute_type": s.stt_compute_type,
        "segments": seg_meta,
    }

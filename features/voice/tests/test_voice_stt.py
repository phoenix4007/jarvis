"""faster-whisper STT — VAD wiring (mocked) + REAL transcription (CPU int8).

The VAD-passing tests use a fake model to assert the exact kwargs handed to
faster-whisper. The correctness tests load the *baked* base.en model on CPU
(int8) for deterministic, hardware-independent results — the CUDA path is
proven separately by /ready and the explicit verification command. Real tests
skip if the model isn't baked in (i.e. running outside the jarvis-voice image).
"""

from __future__ import annotations

import os
import re
import wave

import numpy as np
import pytest

from features.voice import stt, tts
from features.voice.config import VoiceSettings

_MODEL_DIR = VoiceSettings().stt_model_path
_MODEL_PRESENT = os.path.isdir(_MODEL_DIR)
_needs_model = pytest.mark.skipif(
    not _MODEL_PRESENT, reason=f"baked STT model not present at {_MODEL_DIR}"
)

# Decoded samples stand-in for the wiring tests (the fake model ignores them);
# real decoding is covered by the transcription + invalid-audio tests below.
_FAKE_AUDIO = np.zeros(16000, dtype="float32")


# --- VAD wiring (no real model) -------------------------------------------

class _Info:
    language = "en"
    language_probability = 0.97
    duration = 2.0


class _Seg:
    start = 0.0
    end = 1.0
    text = " hello"
    avg_logprob = -0.3
    no_speech_prob = 0.02
    compression_ratio = 1.1


class _FakeModel:
    def __init__(self):
        self.kwargs = None

    def transcribe(self, path, **kwargs):
        self.kwargs = kwargs
        return iter([_Seg()]), _Info()


def test_vad_enabled_is_passed_into_faster_whisper(monkeypatch):
    fake = _FakeModel()
    monkeypatch.setattr(stt, "get_model", lambda: fake)
    monkeypatch.setattr(stt, "decode_audio", lambda *a, **k: _FAKE_AUDIO)
    monkeypatch.setattr(
        stt, "get_voice_settings",
        lambda: VoiceSettings(stt_vad_enabled=True, stt_vad_min_silence_ms=500),
    )

    result = stt.transcribe_file("/tmp/whatever.wav")

    assert fake.kwargs["vad_filter"] is True
    assert fake.kwargs["vad_parameters"] == {"min_silence_duration_ms": 500}
    assert fake.kwargs["condition_on_previous_text"] is False
    assert fake.kwargs["language"] == "en"
    # real metadata surfaced (no fabricated single "confidence")
    assert result["language_probability"] == 0.97
    assert result["segments"][0]["no_speech_prob"] == 0.02
    assert "confidence" not in result


def test_vad_disabled_passes_no_filter(monkeypatch):
    fake = _FakeModel()
    monkeypatch.setattr(stt, "get_model", lambda: fake)
    monkeypatch.setattr(stt, "decode_audio", lambda *a, **k: _FAKE_AUDIO)
    monkeypatch.setattr(stt, "get_voice_settings", lambda: VoiceSettings(stt_vad_enabled=False))

    stt.transcribe_file("/tmp/whatever.wav")

    assert fake.kwargs["vad_filter"] is False
    assert fake.kwargs["vad_parameters"] is None


def test_transcribe_file_rejects_undecodable_audio(tmp_path):
    """Fake/corrupt bytes raise AudioDecodeError (→ 400) before the model runs.

    Decoding happens before ``get_model``, so this needs only PyAV — no model,
    no CUDA, no DB — and never reaches transcription.
    """
    bad = tmp_path / "fake.wav"
    bad.write_bytes(b"RIFFfake-wav-bytes-not-real-audio")

    with pytest.raises(stt.AudioDecodeError):
        stt.transcribe_file(str(bad))


def test_transcribe_pcm_uses_same_model_path(monkeypatch):
    fake = _FakeModel()
    seen = {}

    def transcribe(audio, **kwargs):
        seen["audio"] = audio
        return _FakeModel.transcribe(fake, audio, **kwargs)

    fake.transcribe = transcribe
    monkeypatch.setattr(stt, "get_model", lambda: fake)
    monkeypatch.setattr(stt, "get_voice_settings", lambda: VoiceSettings(stt_vad_enabled=True))

    result = stt.transcribe_pcm(b"\x00\x00" * 1600)

    assert isinstance(seen["audio"], np.ndarray)
    assert seen["audio"].dtype == np.float32
    assert result["text"] == "hello"


# --- REAL transcription on the baked model (CPU int8) ----------------------

@pytest.fixture(scope="session")
def cpu_model():
    return stt.build_model(
        model_path=_MODEL_DIR, device="cpu", compute_type="int8", cpu_threads=0
    )


@pytest.fixture
def use_cpu_model(cpu_model, monkeypatch):
    monkeypatch.setattr(stt, "get_model", lambda: cpu_model)
    monkeypatch.setattr(
        stt, "get_voice_settings",
        lambda: VoiceSettings(
            stt_device="cpu", stt_compute_type="int8", stt_vad_enabled=True
        ),
    )


def _write_silence(path: str, seconds: float = 1.5) -> None:
    with wave.open(path, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"\x00\x00" * int(16000 * seconds))


@_needs_model
def test_near_silent_audio_has_no_useful_hallucinated_text(tmp_path, use_cpu_model):
    wav = tmp_path / "silence.wav"
    _write_silence(str(wav))

    result = stt.transcribe_file(str(wav))

    words = [w for w in re.findall(r"[A-Za-z]+", result["text"]) if len(w) >= 4]
    assert words == [], f"silence produced hallucinated text: {result['text']!r}"


@_needs_model
def test_piper_wav_transcribes_to_expected_words(tmp_path, use_cpu_model):
    wav = tmp_path / "phrase.wav"
    tts.synthesize_to_wav("The voice system is now online and ready.", str(wav))

    result = stt.transcribe_file(str(wav))

    normalized = re.sub(r"[^a-z ]", "", result["text"].lower())
    expected = {"voice", "system", "online", "ready"}
    found = expected & set(normalized.split())
    assert len(found) >= 3, f"expected most of {expected}, got {result['text']!r}"
    # metadata reflects the (CPU) runtime honestly
    assert result["device"] == "cpu"
    assert result["language"] == "en"
    assert result["segments"], "a spoken phrase should yield at least one segment"

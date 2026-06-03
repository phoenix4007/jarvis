"""Raw-PCM recording → valid WAV, max-seconds enforcement, capture-source detect.

No microphone is touched: parec capture (``_capture_pcm``) and
``default_source`` are mocked so the WAV-finalization and guard logic are
tested deterministically.
"""

from __future__ import annotations

import wave

import pytest

from features.voice import recording
from features.voice.recording import (
    CHANNELS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    CaptureSourceUnavailable,
    RecordingError,
)


def test_pcm_to_wav_creates_valid_16k_mono_wav_with_frames(tmp_path):
    # 1 second of silence at 16 kHz mono s16le.
    pcm = b"\x00\x00" * SAMPLE_RATE
    out = tmp_path / "rec.wav"

    result = recording.pcm_to_wav(pcm, str(out))

    assert out.exists()
    assert result.num_frames == SAMPLE_RATE
    with wave.open(str(out), "rb") as wav_file:
        assert wav_file.getframerate() == SAMPLE_RATE
        assert wav_file.getnchannels() == CHANNELS
        assert wav_file.getsampwidth() == SAMPLE_WIDTH
        assert wav_file.getnframes() == SAMPLE_RATE  # has frames


def test_pcm_to_wav_rejects_empty_pcm(tmp_path):
    out = tmp_path / "empty.wav"
    with pytest.raises(RecordingError):
        recording.pcm_to_wav(b"", str(out))


def test_record_to_wav_wraps_captured_pcm(tmp_path, monkeypatch):
    captured = {}

    def fake_capture(seconds, source, **kwargs):
        captured["seconds"] = seconds
        captured["source"] = source
        return b"\x01\x02" * (SAMPLE_RATE // 2)  # 0.5 s of audio

    monkeypatch.setattr(recording, "default_source", lambda *a, **k: "mic.source")
    monkeypatch.setattr(recording, "_capture_pcm", fake_capture)

    out = tmp_path / "listen.wav"
    result = recording.record_to_wav(2, str(out))

    assert captured == {"seconds": 2, "source": "mic.source"}
    assert result.source == "mic.source"
    assert result.num_frames == SAMPLE_RATE // 2
    with wave.open(str(out), "rb") as wav_file:
        assert wav_file.getnframes() > 0


def test_record_to_wav_enforces_max_seconds(tmp_path, monkeypatch):
    monkeypatch.setattr(recording, "default_source", lambda *a, **k: "mic.source")
    out = tmp_path / "too-long.wav"
    with pytest.raises(RecordingError, match="VOICE_MAX_RECORD_SECONDS"):
        recording.record_to_wav(5, str(out), max_seconds=3)


def test_record_to_wav_raises_when_no_capture_source(tmp_path, monkeypatch):
    monkeypatch.setattr(recording, "default_source", lambda *a, **k: None)
    out = tmp_path / "no-src.wav"
    with pytest.raises(CaptureSourceUnavailable):
        recording.record_to_wav(2, str(out))


def test_default_source_parses_pactl_output(monkeypatch):
    class _Proc:
        returncode = 0
        stdout = "alsa_input.pci-0000_00_1f.3.analog-stereo\n"

    monkeypatch.setattr(recording.subprocess, "run", lambda *a, **k: _Proc())
    assert recording.default_source() == "alsa_input.pci-0000_00_1f.3.analog-stereo"


def test_default_source_none_on_placeholder(monkeypatch):
    class _Proc:
        returncode = 0
        stdout = "@DEFAULT_SOURCE@\n"

    monkeypatch.setattr(recording.subprocess, "run", lambda *a, **k: _Proc())
    assert recording.default_source() is None


def test_default_source_none_on_failure(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("pactl missing")

    monkeypatch.setattr(recording.subprocess, "run", boom)
    assert recording.default_source() is None


# --- _capture_pcm exact-byte contract (parec subprocess mocked) -------------

class _FakeStream:
    """One blob of bytes on the first read, then EOF — mimics a closed pipe."""

    def __init__(self, data=b""):
        self._data = data
        self._sent = False

    def read(self, n=-1):
        if self._sent:
            return b""
        self._sent = True
        return self._data if n < 0 else self._data[:n]

    def close(self):
        pass


class _FakeProc:
    def __init__(self, stdout_data=b"", stderr_data=b""):
        self.stdout = _FakeStream(stdout_data)
        self.stderr = _FakeStream(stderr_data)

    def poll(self):
        return 0  # already exited → finally block skips terminate/kill

    def kill(self):
        pass

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


def test_capture_pcm_returns_exact_bytes_on_full_capture(monkeypatch):
    total = int(0.1 * SAMPLE_RATE * SAMPLE_WIDTH)  # 3200 bytes for 0.1 s
    monkeypatch.setattr(
        recording.subprocess, "Popen", lambda *a, **k: _FakeProc(stdout_data=b"\x00\x01" * (total // 2))
    )
    pcm = recording._capture_pcm(0.1, "mic.source")
    assert len(pcm) == total


def test_capture_pcm_rejects_short_nonempty_capture(monkeypatch):
    # 1 s @ 16 kHz s16le = 32000 bytes expected; deliver far fewer (a stalled
    # mic the watchdog killed mid-capture).
    short = b"\x01\x02" * 1000  # 2000 bytes
    monkeypatch.setattr(
        recording.subprocess, "Popen", lambda *a, **k: _FakeProc(stdout_data=short)
    )
    with pytest.raises(RecordingError) as excinfo:
        recording._capture_pcm(1.0, "mic.source")
    msg = str(excinfo.value)
    assert "2000" in msg and "32000" in msg  # actual + expected byte counts


def test_capture_pcm_rejects_empty_capture_with_stderr(monkeypatch):
    monkeypatch.setattr(
        recording.subprocess,
        "Popen",
        lambda *a, **k: _FakeProc(stdout_data=b"", stderr_data=b"connection refused"),
    )
    with pytest.raises(RecordingError, match="no audio"):
        recording._capture_pcm(1.0, "mic.source")

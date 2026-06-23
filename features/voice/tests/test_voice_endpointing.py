"""Streaming WebRTC VAD endpointing."""

from __future__ import annotations

import webrtcvad

from features.voice import endpointing


class _Vad:
    def __init__(self, decisions):
        self.decisions = list(decisions)

    def is_speech(self, frame, sample_rate):
        assert sample_rate == 16000
        return self.decisions.pop(0) if self.decisions else False


def _frame() -> bytes:
    return b"\x00\x00" * 480


def test_endpoint_ends_after_configured_trailing_silence():
    ep = endpointing.SpeechEndpoint(
        endpointing.EndpointConfig(endpoint_silence_ms=60, no_speech_timeout_s=5, max_command_s=10),
        vad=_Vad([True, False, False]),
    )
    assert ep.process(_frame()) is None
    assert ep.process(_frame()) is None
    assert ep.process(_frame()) == "silence"


def test_endpoint_no_speech_timeout():
    ep = endpointing.SpeechEndpoint(
        endpointing.EndpointConfig(no_speech_timeout_s=0.06, max_command_s=10),
        vad=_Vad([False, False]),
    )
    assert ep.process(_frame()) is None
    assert ep.process(_frame()) == "no_speech"


def test_endpoint_max_length_cap():
    ep = endpointing.SpeechEndpoint(
        endpointing.EndpointConfig(no_speech_timeout_s=5, max_command_s=0.06),
        vad=_Vad([True, True]),
    )
    assert ep.process(_frame()) is None
    assert ep.process(_frame()) == "max_length"


def test_real_webrtcvad_accepts_30ms_16khz_frame():
    frame = _frame()
    for mode in range(4):
        assert isinstance(webrtcvad.Vad(mode).is_speech(frame, 16000), bool)


def test_endpoint_rejects_wrong_frame_size():
    """A frame that is not exactly 30 ms / 16 kHz / mono s16le is a contract
    violation — surface it instead of mis-feeding WebRTC VAD."""
    import pytest

    ep = endpointing.SpeechEndpoint(endpointing.EndpointConfig(), vad=_Vad([True]))
    with pytest.raises(ValueError):
        ep.process(b"\x00\x00" * 100)  # 200 bytes, not FRAME_BYTES (960)


def test_frame_bytes_is_30ms_16khz_mono_s16le():
    # 16000 Hz * 0.03 s * 2 bytes = 960 bytes; lock the constant.
    assert endpointing.FRAME_BYTES == 960

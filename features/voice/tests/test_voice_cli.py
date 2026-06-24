"""Voice CLI: ``synthesize --no-play`` does REAL Piper synthesis and no playback.

Runs in the jarvis-voice image (the model is baked in). Playback is mocked so
the tests assert wiring without emitting audio.
"""

from __future__ import annotations

import json
import wave

from features.voice import cli, playback, recording, stt, tts
from features.voice.tts import SynthesisResult

_FAKE_STT = {
    "text": "voice system online",
    "language": "en",
    "language_probability": 0.99,
    "duration_s": 1.2,
    "latency_s": 0.1,
    "model": "base.en",
    "device": "cuda",
    "compute_type": "float16",
    "segments": [],
}


def test_synthesize_no_play_creates_real_wav(tmp_path, monkeypatch):
    played: list = []
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: played.append(a))

    out = tmp_path / "out.wav"
    rc = cli.main(["synthesize", "--no-play", "--text", "JARVIS online.", "--out", str(out)])

    assert rc == 0
    assert out.exists()
    with wave.open(str(out), "rb") as wav_file:
        assert wav_file.getnframes() > 0       # real audio was produced
        assert wav_file.getframerate() > 0
        assert wav_file.getnchannels() == 1
    assert played == []  # --no-play must not touch playback


def test_synthesize_without_no_play_invokes_playback(tmp_path, monkeypatch):
    played: list = []
    monkeypatch.setattr(playback, "play_wav", lambda path, *a, **k: played.append(path))

    out = tmp_path / "out2.wav"
    rc = cli.main(["synthesize", "--text", "Test.", "--out", str(out)])

    assert rc == 0
    assert out.exists()
    assert len(played) == 1  # play path is wired


def test_speak_synthesizes_and_plays(monkeypatch):
    played: list = []
    monkeypatch.setattr(playback, "play_wav", lambda path, *a, **k: played.append(path))

    rc = cli.main(["speak", "--text", "Hello there."])

    assert rc == 0
    assert len(played) == 1


def test_speak_positional_text(monkeypatch):
    """The natural form — `speak "..."` — works without --text."""
    spoken: list = []
    monkeypatch.setattr(
        tts, "synthesize_to_wav",
        lambda text, path: spoken.append(text) or SynthesisResult(path, 22050, 1000, 0.045),
    )
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: None)

    rc = cli.main(["speak", "JARVIS voice container is online."])

    assert rc == 0
    assert spoken == ["JARVIS voice container is online."]


def test_synthesize_positional_text(tmp_path, monkeypatch):
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: None)

    out = tmp_path / "pos.wav"
    rc = cli.main(["synthesize", "--no-play", "--out", str(out), "Positional works."])

    assert rc == 0
    with wave.open(str(out), "rb") as wav_file:
        assert wav_file.getnframes() > 0


def test_text_flag_overrides_positional(monkeypatch):
    """Precedence is --text > positional, as documented."""
    spoken: list = []
    monkeypatch.setattr(
        tts, "synthesize_to_wav",
        lambda text, path: spoken.append(text) or SynthesisResult(path, 22050, 1000, 0.045),
    )
    monkeypatch.setattr(playback, "play_wav", lambda *a, **k: None)

    rc = cli.main(["speak", "POSITIONAL", "--text", "FLAG"])

    assert rc == 0
    assert spoken == ["FLAG"]


def test_transcribe_command_prints_text(capsys, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        stt, "transcribe_file",
        lambda path, language=None: seen.update(path=path, language=language) or dict(_FAKE_STT),
    )

    rc = cli.main(["transcribe", "/tmp/test.wav"])

    assert rc == 0
    assert seen["path"] == "/tmp/test.wav"
    assert "voice system online" in capsys.readouterr().out


def test_listen_command_records_then_transcribes(capsys, monkeypatch):
    rec = recording.RecordingResult("p.wav", 16000, 80000, 5.0, source="mic.source")
    recorded = {}
    monkeypatch.setattr(
        recording, "record_to_wav",
        lambda seconds, path, **k: recorded.update(seconds=seconds) or rec,
    )
    monkeypatch.setattr(stt, "transcribe_file", lambda path, language=None: dict(_FAKE_STT))

    rc = cli.main(["listen", "--seconds", "5"])

    assert rc == 0
    assert recorded["seconds"] == 5.0
    out = capsys.readouterr().out
    assert "mic.source" in out
    assert "voice system online" in out


def test_wake_cli_status_uses_service_http(capsys, monkeypatch):
    requests = []

    class _Resp:
        status_code = 200

        def json(self):
            return {"enabled": False, "state": "stopped", "engine": "openwakeword"}

    class _Client:
        def __init__(self, timeout=None):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def request(self, method, url):
            requests.append((method, url))
            return _Resp()

    monkeypatch.setattr(cli.httpx, "Client", _Client)

    rc = cli.main(["wake", "status"])

    assert rc == 0
    assert requests == [("GET", "http://jarvis-voice:8200/wake/status")]
    assert json.loads(capsys.readouterr().out)["state"] == "stopped"


def test_wake_cli_start_failure_returns_nonzero(capsys, monkeypatch):
    class _Resp:
        status_code = 503

        def json(self):
            return {"status": "failed"}

    class _Client:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def request(self, method, url):
            assert method == "POST"
            assert url.endswith("/wake/start")
            return _Resp()

    monkeypatch.setattr(cli.httpx, "Client", _Client)

    assert cli.main(["wake", "start"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"

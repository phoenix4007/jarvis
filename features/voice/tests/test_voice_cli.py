"""Voice CLI: ``synthesize --no-play`` does REAL Piper synthesis and no playback.

Runs in the jarvis-voice image (the model is baked in). Playback is mocked so
the tests assert wiring without emitting audio.
"""

from __future__ import annotations

import wave

from features.voice import cli, playback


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

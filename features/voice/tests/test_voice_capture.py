"""Shared AudioCaptureManager primitives."""

from __future__ import annotations

from features.voice import capture


def test_frame_assembler_yields_exact_frames_across_odd_chunks():
    asm = capture.FrameAssembler(4)

    assert asm.push(b"a") == []
    assert asm.push(b"bcdef") == [b"abcd"]
    assert asm.push(b"ghij") == [b"efgh"]
    asm.reset()
    assert asm.push(b"12") == []
    assert asm.push(b"3456") == [b"1234"]


def test_subscriber_queue_drops_oldest_when_full():
    manager = capture.AudioCaptureManager(subscriber_chunks=1)
    sub = manager.subscribe()
    try:
        manager._broadcast(b"old")
        manager._broadcast(b"new")
        assert sub.read(timeout=0.01) == b"new"
    finally:
        sub.close()


def test_borrow_restores_stopped_state(monkeypatch):
    manager = capture.AudioCaptureManager()
    calls = []
    monkeypatch.setattr(manager, "start", lambda: calls.append("start"))
    monkeypatch.setattr(manager, "stop", lambda: calls.append("stop"))

    with manager.borrow() as sub:
        assert sub is not None

    assert calls == ["start", "stop"]


def test_borrow_keeps_running_state(monkeypatch):
    manager = capture.AudioCaptureManager()
    manager._state = "running"
    calls = []
    monkeypatch.setattr(manager, "start", lambda: calls.append("start"))
    monkeypatch.setattr(manager, "stop", lambda: calls.append("stop"))

    with manager.borrow():
        pass

    assert calls == []

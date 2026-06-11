"""PulseAudio playback — the primary, required voice output route.

Audio is played through the host PulseAudio / PipeWire-Pulse server over the
mounted socket (``PULSE_SERVER``) using ``paplay`` (from pulseaudio-utils).
``pulse_ready`` probes server reachability with ``pactl info`` for the readiness
check. There is no host-only fallback — the socket is the route (CLAUDE.md /
task 1.2). paplay/pactl read ``PULSE_SERVER`` and ``PULSE_COOKIE`` from the env.
"""

from __future__ import annotations

import subprocess


class PlaybackError(RuntimeError):
    """Playback through the PulseAudio socket failed."""


def pulse_ready(timeout: float = 5.0) -> bool:
    """True when the PulseAudio server is reachable (``pactl info`` succeeds)."""
    try:
        proc = subprocess.run(
            ["pactl", "info"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode == 0
    except Exception:
        return False


def play_wav(path: str, timeout: float = 60.0) -> None:
    """Play a WAV file through the PulseAudio socket. Raises on failure."""
    try:
        proc = subprocess.run(
            ["paplay", path],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise PlaybackError("paplay not found (pulseaudio-utils missing)") from exc
    except subprocess.TimeoutExpired as exc:
        raise PlaybackError(f"paplay timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise PlaybackError(
            f"paplay failed (rc={proc.returncode}): {proc.stderr.strip()}"
        )


def play_pcm(
    pcm: bytes,
    *,
    sample_rate: int = 16000,
    channels: int = 1,
    timeout: float = 5.0,
) -> None:
    """Play raw s16le PCM through PulseAudio without writing an audio file."""
    try:
        proc = subprocess.run(
            [
                "paplay",
                "--raw",
                "--format=s16le",
                f"--rate={sample_rate}",
                f"--channels={channels}",
            ],
            input=pcm,
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise PlaybackError("paplay not found (pulseaudio-utils missing)") from exc
    except subprocess.TimeoutExpired as exc:
        raise PlaybackError(f"paplay raw playback timed out after {timeout}s") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode(errors="replace").strip()
        raise PlaybackError(f"paplay raw playback failed (rc={proc.returncode}): {stderr}")

"""Microphone capture via PulseAudio/PipeWire — raw PCM (``parec``) → WAV.

We capture with ``parec`` (raw PCM to stdout) and finalize the WAV ourselves
with the ``wave`` module, rather than ``parecord``: parecord only writes a valid
WAV header on a clean SIGINT, so a killed parecord can leave a truncated /
unreadable file. With parec we control the exact byte count and always emit a
well-formed WAV.

Capture format is 16 kHz / mono / s16le — faster-whisper's native input, so no
resampling is needed. The capture source is the Pulse default
(``pactl get-default-source``); the socket + cookie are the same route TTS
playback already uses (``PULSE_SERVER`` / ``PULSE_COOKIE`` from the env).
"""

from __future__ import annotations

import subprocess
import threading
import wave
from dataclasses import dataclass
from typing import Optional

from features.voice.config import get_voice_settings

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # s16le → 2 bytes per sample


class RecordingError(RuntimeError):
    """Microphone capture failed."""


class CaptureSourceUnavailable(RecordingError):
    """No PulseAudio capture source is available (no microphone routed in)."""


@dataclass(frozen=True)
class RecordingResult:
    path: str
    sample_rate: int
    num_frames: int
    duration_s: float
    source: str


def default_source(timeout: float = 5.0) -> Optional[str]:
    """The Pulse default source name, or ``None`` if none is available.

    ``pactl get-default-source`` prints the source name. A non-zero exit, an
    empty result, or the literal ``@DEFAULT_SOURCE@`` placeholder all mean "no
    usable capture device" → ``None`` (callers decide whether that's fatal).
    """
    try:
        proc = subprocess.run(
            ["pactl", "get-default-source"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    name = proc.stdout.strip()
    if not name or name == "@DEFAULT_SOURCE@":
        return None
    return name


def _capture_pcm(seconds: float, source: str, *, timeout_pad: float = 5.0) -> bytes:
    """Capture exactly ``seconds`` of 16 kHz mono s16le PCM from ``source``.

    Returns exactly ``seconds * 16000 * 2`` bytes. A watchdog kills parec at
    ``seconds + timeout_pad`` so a stalled/no-data device can't block forever —
    the closed pipe then yields EOF and a short read. A short (truncated) or
    empty capture is rejected with ``RecordingError`` rather than silently
    accepted, so ``/listen`` fails cleanly instead of transcribing a clip
    shorter than was asked for.
    """
    total_bytes = int(seconds * SAMPLE_RATE * SAMPLE_WIDTH)
    cmd = [
        "parec",
        "--format=s16le",
        f"--rate={SAMPLE_RATE}",
        f"--channels={CHANNELS}",
        f"--device={source}",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise RecordingError("parec not found (pulseaudio-utils missing)") from exc

    killer = threading.Timer(seconds + timeout_pad, proc.kill)
    killer.start()
    pcm = bytearray()
    try:
        while len(pcm) < total_bytes:
            chunk = proc.stdout.read(total_bytes - len(pcm))
            if not chunk:  # EOF: parec exited / was killed
                break
            pcm.extend(chunk)
    finally:
        killer.cancel()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        proc.stdout.close()
        stderr = proc.stderr.read().decode(errors="replace").strip()
        proc.stderr.close()

    if len(pcm) < total_bytes:
        detail = f": {stderr}" if stderr else ""
        if not pcm:
            raise RecordingError(f"parec captured no audio from '{source}'{detail}")
        raise RecordingError(
            f"parec captured a short clip from '{source}': got {len(pcm)} bytes, "
            f"expected {total_bytes} ({seconds}s @ {SAMPLE_RATE} Hz){detail}"
        )
    return bytes(pcm)


def pcm_to_wav(pcm: bytes, out_path: str) -> RecordingResult:
    """Wrap raw 16 kHz mono s16le ``pcm`` into a valid WAV at ``out_path``.

    Validates the written file exists and has frames, so a downstream STT call
    never sees a zero-frame WAV.
    """
    with wave.open(out_path, "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(pcm)

    with wave.open(out_path, "rb") as wav_file:
        frames = wav_file.getnframes()
        rate = wav_file.getframerate()
    if frames <= 0:
        raise RecordingError("recording produced a WAV with no frames")
    duration = round(frames / rate, 3) if rate else 0.0
    return RecordingResult(out_path, rate, frames, duration, source="")


def record_to_wav(
    seconds: float,
    out_path: str,
    *,
    max_seconds: Optional[int] = None,
    source: Optional[str] = None,
) -> RecordingResult:
    """Record ``seconds`` from the mic into a valid WAV; return its metadata.

    Enforces ``VOICE_MAX_RECORD_SECONDS``. Raises ``CaptureSourceUnavailable``
    when no capture source is routed in (the caller — /listen — turns this into
    a clean failure rather than a hang).
    """
    limit = max_seconds if max_seconds is not None else get_voice_settings().max_record_seconds
    if seconds <= 0:
        raise RecordingError("seconds must be positive")
    if seconds > limit:
        raise RecordingError(
            f"requested {seconds}s exceeds VOICE_MAX_RECORD_SECONDS={limit}"
        )

    src = source or default_source()
    if not src:
        raise CaptureSourceUnavailable(
            "no capture source available (pactl get-default-source returned none)"
        )

    pcm = _capture_pcm(seconds, src)
    result = pcm_to_wav(pcm, out_path)
    # pcm_to_wav doesn't know the source; stamp it here.
    return RecordingResult(
        result.path, result.sample_rate, result.num_frames, result.duration_s, source=src
    )

"""Voice CLI — synthesize/speak (TTS) and transcribe/listen (STT).

Commands:
  synthesize TEXT --out PATH [--no-play]   write a WAV; play unless --no-play
  speak TEXT                                synthesize and play
  transcribe PATH [--language en]           transcribe an audio file, print text
  listen [--seconds 5]                      record the mic, transcribe, print text

TTS text is given positionally, via ``--text``, or on stdin (precedence:
--text > positional > stdin), so the natural form just works:

  python -m features.voice.cli speak "JARVIS voice container is online."
  python -m features.voice.cli synthesize --no-play --out /tmp/out.wav "Hi"
  python -m features.voice.cli transcribe /tmp/test.wav
  python -m features.voice.cli listen --seconds 5

The CLI is DB-free (a diagnostic) — the event-logged paths are the service's
/speak, /transcribe, /listen. Runs in the jarvis-voice container.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

import httpx

from features.voice import playback, recording, stt, tts
from features.voice.config import get_voice_settings


def _read_text(args: argparse.Namespace) -> str:
    """Resolve the text: ``--text``, then the positional arg, then stdin."""
    if args.text is not None:
        return args.text
    if args.text_pos is not None:
        return args.text_pos
    return sys.stdin.read()


def _add_text_args(sub: argparse.ArgumentParser) -> None:
    """Give a subcommand positional + ``--text`` input (stdin is the fallback)."""
    sub.add_argument(
        "text_pos", nargs="?", metavar="TEXT",
        help="text to speak (positional); falls back to --text, then stdin",
    )
    sub.add_argument("--text", help="text to speak (overrides the positional TEXT)")


def cmd_synthesize(args: argparse.Namespace) -> int:
    result = tts.synthesize_to_wav(_read_text(args), args.out)
    print(f"synthesized {result.duration_s}s @ {result.sample_rate}Hz -> {result.path}")
    if not args.no_play:
        playback.play_wav(result.path)
        print("played")
    return 0


def cmd_speak(args: argparse.Namespace) -> int:
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-voice-")
    os.close(fd)
    try:
        result = tts.synthesize_to_wav(_read_text(args), path)
        playback.play_wav(path)
        print(f"spoke {result.duration_s}s @ {result.sample_rate}Hz")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return 0


def _print_transcript(result: dict) -> None:
    print(
        f"[{result['language']} p={result['language_probability']}] "
        f"audio={result['duration_s']}s stt={result['latency_s']}s "
        f"device={result['device']} compute={result['compute_type']}"
    )
    print(result["text"])


def cmd_transcribe(args: argparse.Namespace) -> int:
    result = stt.transcribe_file(args.path, language=args.language)
    _print_transcript(result)
    return 0


def cmd_listen(args: argparse.Namespace) -> int:
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-listen-")
    os.close(fd)
    try:
        rec = recording.record_to_wav(args.seconds, path)
        print(f"recorded {rec.duration_s}s ({rec.num_frames} frames) from {rec.source}")
        result = stt.transcribe_file(path, language=args.language)
        _print_transcript(result)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return 0


def cmd_wake(args: argparse.Namespace) -> int:
    settings = get_voice_settings()
    path = "/wake/status" if args.action == "status" else f"/wake/{args.action}"
    method = "GET" if args.action == "status" else "POST"
    try:
        with httpx.Client(timeout=settings.request_timeout) as client:
            resp = client.request(method, f"{settings.service_url}{path}")
    except Exception as exc:
        print(f"wake {args.action} failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(resp.json(), indent=2, sort_keys=True))
    return 0 if resp.status_code < 400 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="features.voice.cli", description="JARVIS voice CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    syn = sub.add_parser("synthesize", help="synthesize text to a WAV file")
    _add_text_args(syn)
    syn.add_argument("--out", required=True, help="output WAV path")
    syn.add_argument("--no-play", action="store_true", help="do not play after synthesizing")
    syn.set_defaults(func=cmd_synthesize)

    spk = sub.add_parser("speak", help="synthesize and play text")
    _add_text_args(spk)
    spk.set_defaults(func=cmd_speak)

    tr = sub.add_parser("transcribe", help="transcribe an audio file")
    tr.add_argument("path", help="path to the audio file")
    tr.add_argument("--language", default=None, help="language code (default: VOICE_STT_LANGUAGE)")
    tr.set_defaults(func=cmd_transcribe)

    lis = sub.add_parser("listen", help="record from the mic and transcribe")
    lis.add_argument("--seconds", type=float, default=5.0, help="seconds to record (default 5)")
    lis.add_argument("--language", default=None, help="language code (default: VOICE_STT_LANGUAGE)")
    lis.set_defaults(func=cmd_listen)

    wake = sub.add_parser("wake", help="control the service wake-word loop")
    wake.add_argument("action", choices=["status", "start", "stop"])
    wake.set_defaults(func=cmd_wake)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

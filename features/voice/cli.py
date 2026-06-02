"""Voice CLI — synthesize and speak from the command line.

Commands:
  synthesize TEXT --out PATH [--no-play]   write a WAV; play unless --no-play
  speak TEXT                                synthesize and play

Text is given positionally, via ``--text``, or on stdin (precedence: --text >
positional > stdin), so the natural form just works:

  python -m features.voice.cli speak "JARVIS voice container is online."
  python -m features.voice.cli synthesize --no-play --out /tmp/out.wav "Hi"
  echo "Hi" | python -m features.voice.cli speak

``synthesize --no-play`` proves TTS headlessly (no audio device touched). Runs
in the jarvis-voice container (needs piper + paplay).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile

from features.voice import playback, tts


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

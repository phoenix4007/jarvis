"""Auto-commit helper — skill/code permanence via Git (PRD §3).

JARVIS commits locally on verified-task completion and can push. Push is gated
behind ``JARVIS_GIT_PUSH_ENABLED=true`` and never fires implicitly — disabled by
default, so ``commit_and_maybe_push`` makes a real local commit and reports the
push as skipped unless the flag is explicitly set.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Optional, Sequence

from core.config import get_settings

DEFAULT_AUTHOR_NAME = "JARVIS"
DEFAULT_AUTHOR_EMAIL = "jarvis@localhost"


@dataclass
class CommitResult:
    committed: bool
    sha: Optional[str]
    pushed: bool
    push_reason: str


def _git(repo: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", repo, *args],
        check=True,
        capture_output=True,
        text=True,
    )


def commit(
    repo: str,
    message: str,
    *,
    paths: Optional[Sequence[str]] = None,
    author_name: str = DEFAULT_AUTHOR_NAME,
    author_email: str = DEFAULT_AUTHOR_EMAIL,
) -> str:
    """Stage and commit in ``repo`` under the JARVIS identity. Returns the sha.

    Author/committer identity is passed inline (``-c``) so the helper is
    self-contained and never depends on ambient git config.
    """
    if paths:
        _git(repo, "add", "--", *paths)
    else:
        _git(repo, "add", "-A")
    _git(
        repo,
        "-c", f"user.name={author_name}",
        "-c", f"user.email={author_email}",
        "commit", "-m", message,
    )
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def push_enabled() -> bool:
    """True only when ``JARVIS_GIT_PUSH_ENABLED=true`` (the explicit gate)."""
    return get_settings().git_push_enabled


def push(repo: str, *, remote: str = "origin", branch: Optional[str] = None) -> tuple[bool, str]:
    """Push only if the gate is open. Returns (pushed, reason)."""
    if not push_enabled():
        return False, "push disabled (JARVIS_GIT_PUSH_ENABLED is not 'true')"
    args = ["push", remote]
    if branch:
        args.append(branch)
    _git(repo, *args)
    return True, f"pushed to {remote}"


def commit_and_maybe_push(
    repo: str,
    message: str,
    *,
    paths: Optional[Sequence[str]] = None,
    remote: str = "origin",
    branch: Optional[str] = None,
) -> CommitResult:
    """Always commit locally; push only when the gate is open."""
    sha = commit(repo, message, paths=paths)
    pushed, reason = push(repo, remote=remote, branch=branch)
    return CommitResult(committed=True, sha=sha, pushed=pushed, push_reason=reason)

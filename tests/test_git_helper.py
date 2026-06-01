"""Auto-commit helper: real local commit in an isolated temp repo, no push."""

from __future__ import annotations

import subprocess

import pytest

from core import git_helper
from core.git_helper import commit, commit_and_maybe_push


def _init_repo(path) -> str:
    repo = str(path)
    subprocess.run(["git", "init", "-b", "main", repo], check=True, capture_output=True)
    return repo


def test_commit_creates_real_local_commit(tmp_path):
    repo = _init_repo(tmp_path)
    (tmp_path / "skill.py").write_text("def fetch_gold_price():\n    return 2400\n")

    sha = commit(repo, "Add fetch_gold_price skill")

    # The commit really exists in the temp repo's history.
    log = subprocess.run(
        ["git", "-C", repo, "log", "--oneline"],
        check=True, capture_output=True, text=True,
    ).stdout
    assert sha[:7] in log
    assert "Add fetch_gold_price skill" in log

    head = subprocess.run(
        ["git", "-C", repo, "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    assert head == sha


def test_commit_uses_jarvis_identity(tmp_path):
    repo = _init_repo(tmp_path)
    (tmp_path / "f.txt").write_text("x")
    commit(repo, "msg")
    author = subprocess.run(
        ["git", "-C", repo, "log", "-1", "--pretty=%an <%ae>"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    assert author == "JARVIS <jarvis@localhost>"


def test_push_gated_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_GIT_PUSH_ENABLED", raising=False)
    repo = _init_repo(tmp_path)
    (tmp_path / "f.txt").write_text("x")

    result = commit_and_maybe_push(repo, "msg")

    assert result.committed is True
    assert result.sha is not None
    assert result.pushed is False  # never pushes implicitly
    assert "disabled" in result.push_reason


def test_push_enabled_reads_flag(monkeypatch):
    monkeypatch.setenv("JARVIS_GIT_PUSH_ENABLED", "true")
    assert git_helper.push_enabled() is True
    monkeypatch.setenv("JARVIS_GIT_PUSH_ENABLED", "false")
    assert git_helper.push_enabled() is False

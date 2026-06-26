"""Internal LLM runtime boundary (task 1.5).

The provider/auth/runtime separation lives behind a small HTTP boundary: the
``jarvis-llm`` sidecar (``service.py``) owns the CLI runtimes + their auth homes
and exposes ``/health`` / ``/ready`` / ``/complete``; ``client.py`` is the thin
core-side caller. Every runtime returns the same ``CompletionResult`` shape, so
callers never care which engine answered.

Architecture idea borrowed (only) from OpenClaw: keep provider, auth, and
runtime concerns separate. No OpenClaw code is vendored and no OpenAI SDK is
used — the CLI runtimes shell out to the ``codex`` / ``claude`` binaries.
"""

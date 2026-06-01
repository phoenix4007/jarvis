"""Central configuration, read from the environment.

Core infra only — no feature business logic. Config keys follow the project
convention ``FEATURE_NAME_SETTING``; the cross-cutting infra keys below are the
exception (POSTGRES_*, REDIS_*, JARVIS_*).
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    postgres_user: str = _env("POSTGRES_USER", "jarvis")
    postgres_password: str = _env("POSTGRES_PASSWORD", "jarvis")
    postgres_host: str = _env("POSTGRES_HOST", "jarvis-postgres")
    postgres_port: str = _env("POSTGRES_PORT", "5432")
    postgres_db: str = _env("POSTGRES_DB", "jarvis")
    redis_host: str = _env("REDIS_HOST", "jarvis-redis")
    redis_port: int = int(_env("REDIS_PORT", "6379"))

    @property
    def database_url(self) -> str:
        explicit = os.environ.get("DATABASE_URL")
        if explicit:
            return explicit
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def git_push_enabled(self) -> bool:
        return _env("JARVIS_GIT_PUSH_ENABLED", "false").lower() == "true"


def get_settings() -> Settings:
    """Build settings fresh from the environment (cheap; tests may patch env)."""
    return Settings()

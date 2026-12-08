"""Runtime configuration. Everything comes from environment variables (12-factor)."""

import os
from dataclasses import dataclass

APP_NAME = "tally"
APP_VERSION = "1.4.0"


class ConfigError(RuntimeError):
    """Raised when the environment is missing something the app cannot run without."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_token: str
    git_sha: str = "dev"
    db_connect_retries: int = 30


def _flag(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def docs_enabled(env=None) -> bool:
    """Interactive API docs at /api/docs. On by default, for developers."""
    env = os.environ if env is None else env
    return _flag(env.get("DOCS_ENABLED", "true"))


def _secret(env, name: str) -> str:
    """Read NAME, or the file named by NAME_FILE (a secret mounted as a read-only file)."""
    path = env.get(f"{name}_FILE", "").strip()
    if path:
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read().strip()
        except OSError as exc:
            raise ConfigError(f"{name}_FILE points to {path}, which cannot be read: {exc.strerror}") from exc
    return env.get(name, "")


def load_settings(env=None) -> Settings:
    env = os.environ if env is None else env

    database_url = _secret(env, "DATABASE_URL").strip()
    if not database_url:
        raise ConfigError(
            "DATABASE_URL is not set. Use sqlite:////data/tally.db (a file; four slashes = absolute path) "
            "or memory:// for a throwaway in-memory store on your laptop."
        )
    if not database_url.startswith(("sqlite:///", "memory://")):
        raise ConfigError("DATABASE_URL must start with sqlite:/// or memory://")

    admin_token = _secret(env, "ADMIN_TOKEN")
    if len(admin_token) < 16:
        raise ConfigError("ADMIN_TOKEN is not set or shorter than 16 characters.")

    try:
        retries = int(env.get("DB_CONNECT_RETRIES", "30"))
    except ValueError as exc:
        raise ConfigError("DB_CONNECT_RETRIES must be a whole number") from exc

    return Settings(
        database_url=database_url,
        admin_token=admin_token,
        git_sha=env.get("GIT_SHA", "").strip() or "dev",
        db_connect_retries=max(1, retries),
    )

"""Environment-driven configuration helpers for the secops app.

All defaults fail closed: when environment variables are unset (local dev, CI,
or public forks), every route returns HTTP 404.
"""

from __future__ import annotations

import os


def _as_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def secops_enabled() -> bool:
    return _as_bool(os.environ.get("SECOPS_ENABLED", "false"))


def get_ingest_secret() -> str:
    return (os.environ.get("SECOPS_INGEST_SECRET") or "").strip()


def get_cf_access_team_domain() -> str:
    raw = (os.environ.get("SECOPS_CF_ACCESS_TEAM_DOMAIN") or "").strip()
    return raw.removeprefix("https://").removeprefix("http://").rstrip("/")


def get_cf_access_aud() -> str:
    return (os.environ.get("SECOPS_CF_ACCESS_AUD") or "").strip()


def get_stale_minutes() -> int:
    try:
        return max(1, int(os.environ.get("SECOPS_STALE_MINUTES", "10")))
    except ValueError:
        return 10


def get_retention_days() -> int:
    try:
        return max(1, int(os.environ.get("SECOPS_RETENTION_DAYS", "30")))
    except ValueError:
        return 30

"""Template context processor exposing only a stealth boolean flag."""

from __future__ import annotations

from django.http import HttpRequest

from .settings_helpers import secops_enabled


def secops_flags(request: HttpRequest) -> dict[str, bool]:
    user = getattr(request, "user", None)
    visible = bool(
        secops_enabled()
        and user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "is_superuser", False)
    )
    return {"secops_enabled": visible}

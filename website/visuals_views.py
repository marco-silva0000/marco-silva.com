"""Fallback and local-development static serving for /visuals/."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _

_CONTENT_TYPE_MAP = {
    ".wasm": "application/wasm",
    ".glb": "model/gltf-binary",
    ".wgsl": "text/plain; charset=utf-8",
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".html": "text/html; charset=utf-8",
}


def visuals_serve(request: HttpRequest, subpath: str = "") -> HttpResponse:
    """Serve an externally built /visuals/ bundle if VISUALS_WEB_DIR is set, else fallback."""
    configured_dir = getattr(settings, "VISUALS_WEB_DIR", "")
    if configured_dir:
        root = Path(configured_dir).resolve()
        if (root / "index.html").is_file():
            rel_path = subpath.lstrip("/") or "index.html"
            target = (root / rel_path).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise Http404(_("Visuals asset not found"))

            suffix = target.suffix.lower()
            content_type = (
                _CONTENT_TYPE_MAP.get(suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            )
            response = FileResponse(target.open("rb"), content_type=content_type)
            response["X-Content-Type-Options"] = "nosniff"
            if rel_path == "index.html":
                response["Cache-Control"] = "no-cache"
            else:
                response["Cache-Control"] = "public, max-age=3600"
            return response

    if subpath == "":
        return render(request, "visuals_unavailable.html")
    raise Http404(_("Visuals bundle not configured"))

"""Defense-in-depth authorization, stealth 404 gating, and HMAC ingest checks."""

from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import json
import logging
import time
import urllib.request
from typing import Any, Callable

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse

from .settings_helpers import (
    get_cf_access_aud,
    get_cf_access_team_domain,
    get_ingest_secret,
    secops_enabled,
)

logger = logging.getLogger(__name__)

MAX_INGEST_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap
REPLAY_WINDOW_SECONDS = 120

_JWKS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_JWKS_TTL_SECONDS = 3600

_SECOPS_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self' ws: wss:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def secops_response_headers(response: HttpResponse) -> HttpResponse:
    """Attach strict private, non-indexable, zero-CDN security headers."""
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response["X-Frame-Options"] = "DENY"
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["Content-Security-Policy"] = _SECOPS_CSP
    return response


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _fetch_cf_jwks(team_domain: str, *, force_refresh: bool = False) -> dict[str, Any]:
    now = time.time()
    cached = _JWKS_CACHE.get(team_domain)
    if not force_refresh and cached and (now - cached[0]) < _JWKS_TTL_SECONDS:
        return cached[1]
    url = f"https://{team_domain}/cdn-cgi/access/certs"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "secops-auth/1.0"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    _JWKS_CACHE[team_domain] = (now, data)
    return data


def _find_rsa_jwk(team_domain: str, kid: str) -> dict[str, Any] | None:
    jwks = _fetch_cf_jwks(team_domain)
    match = next(
        (k for k in jwks.get("keys", []) if k.get("kid") == kid and k.get("kty") == "RSA"),
        None,
    )
    if match is None:
        # Handle key rotation cleanly with a single forced refresh.
        jwks = _fetch_cf_jwks(team_domain, force_refresh=True)
        match = next(
            (k for k in jwks.get("keys", []) if k.get("kid") == kid and k.get("kty") == "RSA"),
            None,
        )
    return match


def verify_cf_access_jwt(request: HttpRequest) -> bool:
    """Verify Cloudflare Access RS256 JWT using cryptography (zero extra deps).

    Checks `Cf-Access-Jwt-Assertion` header first, falling back to the
    `CF_Authorization` cookie. When team domain or AUD are unconfigured,
    returns True so Django superuser session auth remains active.
    """
    team_domain = get_cf_access_team_domain()
    aud = get_cf_access_aud()
    if not team_domain or not aud:
        return True

    token = request.META.get("HTTP_CF_ACCESS_JWT_ASSERTION", "").strip()
    if not token:
        token = (request.COOKIES.get("CF_Authorization") or "").strip()
    if not token:
        return False

    try:
        parts = token.split(".")
        if len(parts) != 3:
            return False
        header_b64, payload_b64, sig_b64 = parts
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "RS256":
            return False
        kid = str(header.get("kid") or "").strip()
        if not kid:
            return False

        key_data = _find_rsa_jwk(team_domain, kid)
        if not key_data:
            return False

        n_int = int.from_bytes(_b64url_decode(key_data["n"]), "big")
        e_int = int.from_bytes(_b64url_decode(key_data["e"]), "big")
        public_key = rsa.RSAPublicNumbers(e_int, n_int).public_key()
        public_key.verify(
            _b64url_decode(sig_b64),
            f"{header_b64}.{payload_b64}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )

        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        expected_iss = f"https://{team_domain}"
        if claims.get("iss") != expected_iss:
            return False

        token_aud = claims.get("aud")
        if isinstance(token_aud, list):
            if aud not in token_aud:
                return False
        elif token_aud != aud:
            return False

        now = time.time()
        exp = claims.get("exp")
        if not isinstance(exp, (int, float)) or now >= exp + 60:
            return False
        nbf = claims.get("nbf")
        if nbf is not None and (not isinstance(nbf, (int, float)) or now + 60 < nbf):
            return False
        return True
    except Exception as exc:
        logger.warning("CF Access JWT verification failed: %s", type(exc).__name__)
        return False


def superuser_or_404(view_func: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Stealth gate: return HTTP 404 for disabled app, anonymous, non-superuser, or bad edge JWT."""

    @functools.wraps(view_func)
    def _wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not secops_enabled():
            raise Http404
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated and user.is_active and user.is_superuser):
            raise Http404
        if not verify_cf_access_jwt(request):
            raise Http404
        response = view_func(request, *args, **kwargs)
        return secops_response_headers(response)

    return _wrapped


def verify_ingest_request(request: HttpRequest) -> HttpResponse | None:
    """Validate internal-only HMAC-SHA256 telemetry ingest requests.

    Returns None when authorized, or a JsonResponse error. Raises Http404 when
    disabled, unconfigured, or arriving through the public CDN proxy headers.
    """
    if not secops_enabled():
        raise Http404
    secret = get_ingest_secret()
    if not secret:
        raise Http404

    # Public edge proxy requests MUST NEVER reach the internal ingest endpoint.
    if request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("HTTP_CF_RAY"):
        raise Http404

    body = request.body
    if len(body) > MAX_INGEST_BYTES:
        return secops_response_headers(JsonResponse({"error": "payload_too_large"}, status=413))

    ts_raw = request.META.get("HTTP_X_SECOPS_TIMESTAMP", "").strip()
    sig_raw = request.META.get("HTTP_X_SECOPS_SIGNATURE", "").strip()
    if not ts_raw or not sig_raw.startswith("sha256="):
        return secops_response_headers(JsonResponse({"error": "missing_signature"}, status=403))

    try:
        ts_val = int(ts_raw)
    except ValueError:
        return secops_response_headers(JsonResponse({"error": "invalid_timestamp"}, status=403))

    if abs(time.time() - ts_val) > REPLAY_WINDOW_SECONDS:
        return secops_response_headers(JsonResponse({"error": "stale_timestamp"}, status=403))

    expected = hmac.new(
        secret.encode("utf-8"),
        f"{ts_raw}.".encode("utf-8") + body,
        hashlib.sha256,
    ).hexdigest()
    provided = sig_raw.removeprefix("sha256=")
    if not hmac.compare_digest(expected, provided):
        return secops_response_headers(JsonResponse({"error": "invalid_signature"}, status=403))

    return None

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import Client

from secops.consumers import SecOpsLiveConsumer

User = get_user_model()

SECRET = "a" * 64
ALL_UI_ROUTES = [
    "/security/",
    "/security/nodes/",
    "/security/alerts/",
    "/security/dfir/",
    "/security/runbooks/",
    "/security/topology/",
    "/security/api/snapshot/",
    "/security/api/topology/",
]


def _sign(body: bytes, secret: str = SECRET, ts: int | None = None) -> tuple[str, str]:
    ts_str = str(int(time.time()) if ts is None else ts)
    digest = hmac.new(secret.encode("utf-8"), f"{ts_str}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
    return ts_str, f"sha256={digest}"


@pytest.mark.django_db
@pytest.mark.parametrize("route", ALL_UI_ROUTES)
def test_disabled_returns_404_even_for_superuser(monkeypatch, route):
    monkeypatch.setenv("SECOPS_ENABLED", "false")
    su = User.objects.create_superuser("boss", "boss@example.com", "pw123456!")
    c = Client()
    c.force_login(su)
    assert c.get(route).status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize("route", ALL_UI_ROUTES)
def test_anonymous_and_non_superuser_get_404_not_302_or_403(monkeypatch, route):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    anon = Client()
    assert anon.get(route).status_code == 404

    normal = User.objects.create_user("user1", "u1@example.com", "pw123456!")
    c1 = Client()
    c1.force_login(normal)
    assert c1.get(route).status_code == 404

    staff = User.objects.create_user("staff1", "s1@example.com", "pw123456!", is_staff=True)
    c2 = Client()
    c2.force_login(staff)
    assert c2.get(route).status_code == 404


@pytest.mark.django_db
def test_security_headers_and_stealth_nav(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    anon = Client()
    assert "/security/" not in anon.get("/").content.decode()

    su = User.objects.create_superuser("boss2", "boss2@example.com", "pw123456!")
    c = Client()
    c.force_login(su)
    assert "/security/" in c.get("/").content.decode()

    resp = c.get("/security/")
    assert resp.status_code == 200
    assert "no-store" in resp["Cache-Control"]
    assert "noindex" in resp["X-Robots-Tag"]
    assert resp["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in resp["Content-Security-Policy"]


@pytest.mark.django_db
def test_ingest_rejects_cloudflare_headers_with_404(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    monkeypatch.setenv("SECOPS_INGEST_SECRET", SECRET)
    body = json.dumps({"schema_version": 1, "collector_id": "test"}).encode()
    ts, sig = _sign(body)
    c = Client()

    r1 = c.post(
        "/security/api/ingest/",
        data=body,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=ts,
        HTTP_X_SECOPS_SIGNATURE=sig,
        HTTP_CF_RAY="synthetic-ray-123",
    )
    assert r1.status_code == 404

    r2 = c.post(
        "/security/api/ingest/",
        data=body,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=ts,
        HTTP_X_SECOPS_SIGNATURE=sig,
        HTTP_CF_CONNECTING_IP="203.0.113.5",
    )
    assert r2.status_code == 404


@pytest.mark.django_db
def test_ingest_hmac_and_replay_guards(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    monkeypatch.setenv("SECOPS_INGEST_SECRET", SECRET)
    body = json.dumps({"schema_version": 1, "collector_id": "test"}).encode()
    c = Client()

    # Missing signature
    assert c.post("/security/api/ingest/", data=body, content_type="application/json").status_code == 403

    # Bad signature
    ts, _ = _sign(body)
    r_bad = c.post(
        "/security/api/ingest/",
        data=body,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=ts,
        HTTP_X_SECOPS_SIGNATURE="sha256=" + ("0" * 64),
    )
    assert r_bad.status_code == 403

    # Stale timestamp (>120s)
    stale_ts, stale_sig = _sign(body, ts=int(time.time()) - 300)
    r_stale = c.post(
        "/security/api/ingest/",
        data=body,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=stale_ts,
        HTTP_X_SECOPS_SIGNATURE=stale_sig,
    )
    assert r_stale.status_code == 403

    # Oversized payload (>2 MiB)
    big = b"{" + b" " * (2 * 1024 * 1024 + 10) + b"}"
    big_ts, big_sig = _sign(big)
    r_big = c.post(
        "/security/api/ingest/",
        data=big,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=big_ts,
        HTTP_X_SECOPS_SIGNATURE=big_sig,
    )
    assert r_big.status_code == 413


def test_websocket_closes_4404_for_unauthorized(monkeypatch):
    from asgiref.sync import async_to_sync

    monkeypatch.setenv("SECOPS_ENABLED", "true")

    async def _run():
        comm = WebsocketCommunicator(SecOpsLiveConsumer.as_asgi(), "/ws/security/live/")
        connected, code = await comm.connect()
        assert not connected
        assert code == 4404

    async_to_sync(_run)()


def _b64url_encode(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _make_rsa_jwk_and_key(kid: str):
    from cryptography.hazmat.primitives.asymmetric import rsa

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_nums = priv.public_key().public_numbers()
    n_bytes = pub_nums.n.to_bytes((pub_nums.n.bit_length() + 7) // 8, "big")
    e_bytes = pub_nums.e.to_bytes((pub_nums.e.bit_length() + 7) // 8, "big")
    jwk = {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _b64url_encode(n_bytes),
        "e": _b64url_encode(e_bytes),
    }
    return priv, jwk


def _sign_rs256_jwt(priv, kid: str, claims: dict) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    h_b64 = _b64url_encode(json.dumps({"alg": "RS256", "typ": "JWT", "kid": kid}).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(claims).encode("utf-8"))
    sig = priv.sign(f"{h_b64}.{p_b64}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


@pytest.mark.django_db
def test_cf_access_rs256_jwt_verification_and_rotation(monkeypatch):
    import secops.auth as auth_mod

    team = "team.example.test"
    aud = "1" * 64
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    monkeypatch.setenv("SECOPS_CF_ACCESS_TEAM_DOMAIN", team)
    monkeypatch.setenv("SECOPS_CF_ACCESS_AUD", aud)

    priv1, jwk1 = _make_rsa_jwk_and_key("kid-1")
    priv2, jwk2 = _make_rsa_jwk_and_key("kid-2")
    jwks_state = {"keys": [jwk1], "fetches": 0}

    def fake_fetch(domain: str, *, force_refresh: bool = False):
        assert domain == team
        jwks_state["fetches"] += 1
        if force_refresh:
            jwks_state["keys"] = [jwk1, jwk2]
        return {"keys": jwks_state["keys"]}

    monkeypatch.setattr(auth_mod, "_fetch_cf_jwks", fake_fetch)

    su = User.objects.create_superuser("jwt_boss", "jwt@example.com", "pw123456!")
    c = Client()
    c.force_login(su)
    now = int(time.time())
    base_claims = {"iss": f"https://{team}", "aud": [aud], "exp": now + 300, "nbf": now - 10}

    # Missing JWT -> 404
    assert c.get("/security/").status_code == 404

    # Valid header JWT -> 200
    tok_ok = _sign_rs256_jwt(priv1, "kid-1", base_claims)
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=tok_ok).status_code == 200

    # Valid CF_Authorization cookie fallback -> 200
    c.cookies["CF_Authorization"] = tok_ok
    assert c.get("/security/").status_code == 200
    c.cookies.pop("CF_Authorization", None)

    # Wrong AUD -> 404
    tok_bad_aud = _sign_rs256_jwt(priv1, "kid-1", {**base_claims, "aud": ["2" * 64]})
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=tok_bad_aud).status_code == 404

    # Wrong issuer -> 404
    tok_bad_iss = _sign_rs256_jwt(priv1, "kid-1", {**base_claims, "iss": "https://other.example.test"})
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=tok_bad_iss).status_code == 404

    # Expired token -> 404
    tok_exp = _sign_rs256_jwt(priv1, "kid-1", {**base_claims, "exp": now - 180})
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=tok_exp).status_code == 404

    # Tampered signature -> 404
    parts = tok_ok.split(".")
    parts[2] = parts[2][:-2] + ("AA" if not parts[2].endswith("AA") else "BB")
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=".".join(parts)).status_code == 404

    # Key rotation: kid-2 triggers forced JWKS refresh and succeeds -> 200
    fetches_before = jwks_state["fetches"]
    tok_rot = _sign_rs256_jwt(priv2, "kid-2", base_claims)
    assert c.get("/security/", HTTP_CF_ACCESS_JWT_ASSERTION=tok_rot).status_code == 200
    assert jwks_state["fetches"] >= fetches_before + 2

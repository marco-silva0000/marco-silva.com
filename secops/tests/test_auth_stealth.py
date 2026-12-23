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

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from secops.models import (
    DFIROperation,
    MonitoredNode,
    SecurityAlert,
    SecurityRisk,
    ServiceProbe,
    TelemetrySnapshot,
)
from secops.services import prune_old_telemetry

SECRET = "b" * 64


def _signed_post(client: Client, payload: dict) -> object:
    body = json.dumps(payload).encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(SECRET.encode("utf-8"), f"{ts}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
    return client.post(
        "/security/api/ingest/",
        data=body,
        content_type="application/json",
        HTTP_X_SECOPS_TIMESTAMP=ts,
        HTTP_X_SECOPS_SIGNATURE=f"sha256={sig}",
    )


@pytest.mark.django_db
def test_ingest_atomic_upsert_and_dedup(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    monkeypatch.setenv("SECOPS_INGEST_SECRET", SECRET)
    now = timezone.now().isoformat()
    payload = {
        "schema_version": 1,
        "collector_id": "synthetic-collector",
        "generated_at": now,
        "full_sync": True,
        "summary": {"nodes_total": 1, "probes_online": 1, "probes_total": 1},
        "nodes": [
            {
                "node_key": "alpha-node-1",
                "display_name": "node-alpha-01",
                "site": "site-alpha",
                "node_type": "lxc",
                "role_group": "security",
                "status": "online",
                "wazuh_status": "active",
            }
        ],
        "alerts": [
            {
                "external_id": "alert-dedup-1",
                "source": "wazuh",
                "severity": "high",
                "title": "Test alert",
                "node_key": "alpha-node-1",
                "source_ip": "192.0.2.10",
                "occurred_at": now,
            }
        ],
        "dfir_operations": [
            {
                "flow_or_hunt_id": "H.1",
                "kind": "hunt",
                "artifact_name": "Linux.Sys.Pslist",
                "rows_collected": 42,
            }
        ],
        "service_probes": [
            {"probe_key": "web-check", "display_name": "Web", "group": "Public", "status": "online", "http_status": 200}
        ],
        "risks": [{"risk_id": "R99", "severity": "medium", "status": "open", "title": "Synthetic risk"}],
        "topology": {
            "groups": [],
            "nodes": [{"id": "alpha-node-1", "label": "node-alpha-01", "x": 10, "y": 20}],
            "edges": [],
        },
    }
    c = Client()
    r1 = _signed_post(c, payload)
    assert r1.status_code == 200
    assert r1.json()["ok"] is True

    # Re-ingest same external_id -> must deduplicate, not double-insert
    r2 = _signed_post(c, payload)
    assert r2.status_code == 200
    assert TelemetrySnapshot.objects.count() == 2
    assert MonitoredNode.objects.count() == 1
    assert SecurityAlert.objects.count() == 1
    assert DFIROperation.objects.count() == 1
    assert ServiceProbe.objects.count() == 1
    assert SecurityRisk.objects.count() == 1


@pytest.mark.django_db
def test_ingest_invalid_schema_returns_400(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    monkeypatch.setenv("SECOPS_INGEST_SECRET", SECRET)
    c = Client()
    r = _signed_post(c, {"schema_version": 99, "collector_id": "bad"})
    assert r.status_code == 400


@pytest.mark.django_db
def test_prune_old_telemetry():
    now = timezone.now()
    old_snap = TelemetrySnapshot.objects.create(collector_id="old")
    TelemetrySnapshot.objects.filter(pk=old_snap.pk).update(received_at=now - timedelta(days=45))
    TelemetrySnapshot.objects.create(collector_id="fresh")

    SecurityAlert.objects.create(
        external_id="a-old", source="wazuh", severity="low", title="old", occurred_at=now - timedelta(days=45)
    )
    SecurityAlert.objects.create(external_id="a-fresh", source="wazuh", severity="low", title="fresh", occurred_at=now)

    res = prune_old_telemetry(retention_days=30)
    assert res["snapshots_deleted"] == 1
    assert res["alerts_deleted"] == 1
    assert TelemetrySnapshot.objects.count() == 1
    assert SecurityAlert.objects.count() == 1

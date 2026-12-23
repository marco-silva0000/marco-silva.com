from __future__ import annotations

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client

from secops.models import TopologyNodePosition

User = get_user_model()


@pytest.mark.django_db
def test_superuser_renders_all_views_empty_and_seeded(monkeypatch):
    monkeypatch.setenv("SECOPS_ENABLED", "true")
    su = User.objects.create_superuser("admin_sec", "sec@example.com", "pw123456!")
    c = Client()
    c.force_login(su)

    pages = [
        "/security/",
        "/security/nodes/",
        "/security/alerts/",
        "/security/dfir/",
        "/security/runbooks/",
        "/security/topology/",
    ]
    for url in pages:
        assert c.get(url).status_code == 200

    assert c.get("/security/api/snapshot/").json()["has_data"] is False

    call_command("seed_secops_demo")
    for url in pages:
        resp = c.get(url)
        assert resp.status_code == 200

    snap = c.get("/security/api/snapshot/").json()
    assert snap["has_data"] is True

    # Persist dragged node position and confirm topology API reflects it
    lr = c.post(
        "/security/api/topology/layout/",
        data=json.dumps({"node_key": "alpha-web-01", "x": 333.0, "y": 444.0}),
        content_type="application/json",
    )
    assert lr.status_code == 200
    assert TopologyNodePosition.objects.filter(node_key="alpha-web-01").exists()

    topo = c.get("/security/api/topology/").json()
    moved = next(n for n in topo["nodes"] if n["id"] == "alpha-web-01")
    assert moved["x"] == 333.0
    assert moved["y"] == 444.0
    assert len(topo["edges"]) >= 4
    assert len(topo["layers"]) == 5

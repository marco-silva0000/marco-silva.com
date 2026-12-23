from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from pydantic import ValidationError

from .auth import secops_response_headers, superuser_or_404, verify_ingest_request
from .models import (
    DFIROperation,
    MonitoredNode,
    SecurityAlert,
    SecurityRisk,
    ServiceProbe,
    TelemetrySnapshot,
    TopologyNodePosition,
)
from .schemas import IngestPayloadV1
from .services import (
    build_topology_payload,
    get_alert_trend_24h,
    ingest_telemetry_payload,
    is_snapshot_stale,
)
from .settings_helpers import get_stale_minutes

logger = logging.getLogger(__name__)


def _base_context(active_tab: str) -> dict[str, Any]:
    latest = TelemetrySnapshot.objects.first()
    return {
        "active_tab": active_tab,
        "latest_snapshot": latest,
        "is_stale": is_snapshot_stale(latest),
        "stale_minutes": get_stale_minutes(),
        "quick_links": latest.quick_links_json if latest else [],
    }


@superuser_or_404
@require_GET
def overview(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("overview")
    latest = ctx["latest_snapshot"]
    nodes = MonitoredNode.objects.all()
    ctx.update(
        {
            "summary": latest.summary_json if latest else {},
            "storage_pools": latest.storage_pools_json if latest else [],
            "replication_jobs": latest.replication_jobs_json if latest else [],
            "nodes_total": nodes.count(),
            "nodes_online": nodes.filter(status="online").count(),
            "nodes_degraded": nodes.filter(status__in=("degraded", "offline")).count(),
            "wazuh_active": nodes.filter(wazuh_status="active").count(),
            "wazuh_disconnected": nodes.filter(wazuh_status="disconnected").count(),
            "veloci_active": nodes.filter(velociraptor_status="active").count(),
            "recent_alerts": SecurityAlert.objects.all()[:12],
            "probes": ServiceProbe.objects.all(),
            "open_risks": SecurityRisk.objects.filter(status="open")[:8],
            "trend_24h": get_alert_trend_24h(),
        }
    )
    return render(request, "secops/overview.html", ctx)


@superuser_or_404
@require_GET
def nodes_view(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("nodes")
    qs = MonitoredNode.objects.all()
    q = (request.GET.get("q") or "").strip()
    site = (request.GET.get("site") or "").strip()
    role = (request.GET.get("role") or "").strip()
    status = (request.GET.get("status") or "").strip()
    if q:
        qs = qs.filter(Q(display_name__icontains=q) | Q(node_key__icontains=q))
    if site:
        qs = qs.filter(site=site)
    if role:
        qs = qs.filter(role_group=role)
    if status:
        qs = qs.filter(status=status)

    ctx.update(
        {
            "nodes": qs,
            "sites": MonitoredNode.objects.values_list("site", flat=True).distinct().order_by("site"),
            "roles": MonitoredNode.objects.values_list("role_group", flat=True).distinct().order_by("role_group"),
            "filter_q": q,
            "filter_site": site,
            "filter_role": role,
            "filter_status": status,
        }
    )
    return render(request, "secops/nodes.html", ctx)


@superuser_or_404
@require_GET
def alerts_view(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("alerts")
    qs = SecurityAlert.objects.all()
    source = (request.GET.get("source") or "").strip()
    severity = (request.GET.get("severity") or "").strip()
    if source:
        qs = qs.filter(source=source)
    if severity:
        qs = qs.filter(severity=severity)
    trend = get_alert_trend_24h()
    max_trend = max((b["count"] for b in trend), default=1) or 1
    for b in trend:
        b["height_pct"] = int(round((b["count"] / max_trend) * 100))
    ctx.update(
        {
            "alerts": qs[:150],
            "trend_24h": trend,
            "filter_source": source,
            "filter_severity": severity,
        }
    )
    return render(request, "secops/alerts.html", ctx)


@superuser_or_404
@require_GET
def dfir_view(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("dfir")
    nodes = MonitoredNode.objects.all()
    ctx.update(
        {
            "operations": DFIROperation.objects.all()[:100],
            "veloci_active": nodes.filter(velociraptor_status="active").count(),
            "veloci_stale": nodes.filter(velociraptor_status="stale").count(),
            "veloci_missing": nodes.filter(velociraptor_status="missing").count(),
            "nodes": nodes.exclude(velociraptor_status="not_applicable"),
        }
    )
    return render(request, "secops/dfir.html", ctx)


@superuser_or_404
@require_GET
def runbooks_view(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("runbooks")
    latest = ctx["latest_snapshot"]
    catalog = latest.vault_catalog_json if latest and isinstance(latest.vault_catalog_json, dict) else {}
    ctx.update(
        {
            "services_catalog": catalog.get("services", []),
            "runbooks_catalog": catalog.get("runbooks", []),
            "howtos_catalog": catalog.get("howtos", []),
            "risks": SecurityRisk.objects.all(),
        }
    )
    return render(request, "secops/runbooks.html", ctx)


@superuser_or_404
@require_GET
def topology_view(request: HttpRequest) -> HttpResponse:
    ctx = _base_context("topology")
    return render(request, "secops/topology.html", ctx)


@superuser_or_404
@require_GET
def topology_api(request: HttpRequest) -> JsonResponse:
    return JsonResponse(build_topology_payload())


@superuser_or_404
@require_POST
def topology_layout_api(request: HttpRequest) -> JsonResponse:
    try:
        data = json.loads(request.body.decode("utf-8"))
        node_key = str(data["node_key"]).strip()
        x = float(data["x"])
        y = float(data["y"])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({"error": "invalid_layout_payload"}, status=400)
    if not node_key or len(node_key) > 128:
        return JsonResponse({"error": "invalid_node_key"}, status=400)
    pos, _ = TopologyNodePosition.objects.update_or_create(
        node_key=node_key,
        defaults={"x": x, "y": y},
    )
    return JsonResponse({"ok": True, "node_key": pos.node_key, "x": pos.x, "y": pos.y})


@superuser_or_404
@require_GET
def snapshot_api(request: HttpRequest) -> JsonResponse:
    latest = TelemetrySnapshot.objects.first()
    if not latest:
        return JsonResponse({"has_data": False, "stale": True})
    return JsonResponse(
        {
            "has_data": True,
            "snapshot_id": latest.pk,
            "collector_id": latest.collector_id,
            "received_at": latest.received_at.isoformat(),
            "overall_status": latest.overall_status,
            "stale": is_snapshot_stale(latest),
            "summary": latest.summary_json,
        }
    )


@csrf_exempt
@require_POST
def ingest_api(request: HttpRequest) -> HttpResponse:
    err = verify_ingest_request(request)
    if err is not None:
        return err

    raw = request.body
    try:
        parsed_json = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return secops_response_headers(JsonResponse({"error": "invalid_json"}, status=400))

    try:
        payload = IngestPayloadV1.model_validate(parsed_json)
    except ValidationError as exc:
        logger.warning("Rejected invalid secops payload: %s", exc.error_count())
        return secops_response_headers(JsonResponse({"error": "schema_validation_failed"}, status=400))

    raw_hash = hashlib.sha256(raw).hexdigest()
    snap = ingest_telemetry_payload(payload, raw_hash=raw_hash)
    return secops_response_headers(
        JsonResponse(
            {
                "ok": True,
                "snapshot_id": snap.pk,
                "overall_status": snap.overall_status,
                "nodes_ingested": len(payload.nodes),
                "alerts_ingested": len(payload.alerts),
            }
        )
    )

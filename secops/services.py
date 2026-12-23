"""Business logic for ingestion, aggregation, retention, and topology payload building."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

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
from .settings_helpers import get_retention_days, get_stale_minutes

logger = logging.getLogger(__name__)

CACHE_KEY_LATEST = "secops:latest_snapshot_summary"
CHANNELS_GROUP = "secops_live"


def _compute_overall_status(payload: IngestPayloadV1) -> str:
    if any(a.severity == "critical" for a in payload.alerts):
        return "critical"
    if any(p.status == "offline" for p in payload.service_probes):
        return "degraded"
    if any(n.status == "offline" for n in payload.nodes):
        return "degraded"
    if any(p.get("health") not in (None, "ONLINE") for p in payload.storage_pools):
        return "degraded"
    if any(r.get("status") not in (None, "ok", "healthy") for r in payload.replication_jobs):
        return "degraded"
    return "healthy"


@transaction.atomic
def ingest_telemetry_payload(payload: IngestPayloadV1, raw_hash: str = "") -> TelemetrySnapshot:
    overall = _compute_overall_status(payload)
    snapshot = TelemetrySnapshot.objects.create(
        generated_at=payload.generated_at,
        collector_id=payload.collector_id,
        schema_version=payload.schema_version,
        overall_status=overall,
        summary_json=payload.summary,
        storage_pools_json=payload.storage_pools,
        replication_jobs_json=payload.replication_jobs,
        topology_json=payload.topology,
        vault_catalog_json=payload.vault_catalog,
        quick_links_json=payload.quick_links,
        raw_hash=raw_hash,
    )

    seen_node_keys: set[str] = set()
    for node in payload.nodes:
        seen_node_keys.add(node.node_key)
        MonitoredNode.objects.update_or_create(
            node_key=node.node_key,
            defaults={
                "display_name": node.display_name,
                "site": node.site,
                "node_type": node.node_type,
                "role_group": node.role_group,
                "status": node.status,
                "wazuh_status": node.wazuh_status,
                "wazuh_agent_id": node.wazuh_agent_id,
                "velociraptor_status": node.velociraptor_status,
                "velociraptor_last_seen": node.velociraptor_last_seen,
                "crowdsec_role": node.crowdsec_role,
                "pending_updates": node.pending_updates,
                "cpu_pct": node.cpu_pct,
                "mem_pct": node.mem_pct,
                "disk_pct": node.disk_pct,
                "cores": node.cores,
                "mem_mb": node.mem_mb,
                "doc_path": node.doc_path,
                "extra_json": node.extra_json,
            },
        )
    if payload.full_sync and seen_node_keys:
        MonitoredNode.objects.exclude(node_key__in=seen_node_keys).exclude(status="stopped").update(status="offline")

    for alert in payload.alerts:
        SecurityAlert.objects.update_or_create(
            external_id=alert.external_id,
            defaults={
                "source": alert.source,
                "severity": alert.severity,
                "rule_id": alert.rule_id,
                "rule_level": alert.rule_level,
                "title": alert.title,
                "node_key": alert.node_key,
                "source_ip": alert.source_ip,
                "source_country": alert.source_country,
                "source_asn": alert.source_asn,
                "action_taken": alert.action_taken,
                "occurred_at": alert.occurred_at,
                "metadata_json": alert.metadata_json,
            },
        )

    for op in payload.dfir_operations:
        DFIROperation.objects.update_or_create(
            flow_or_hunt_id=op.flow_or_hunt_id,
            defaults={
                "kind": op.kind,
                "artifact_name": op.artifact_name,
                "target_node_key": op.target_node_key,
                "state": op.state,
                "rows_collected": op.rows_collected,
                "started_at": op.started_at,
                "completed_at": op.completed_at,
            },
        )

    for probe in payload.service_probes:
        ServiceProbe.objects.update_or_create(
            probe_key=probe.probe_key,
            defaults={
                "display_name": probe.display_name or probe.probe_key,
                "group": probe.group,
                "status": probe.status,
                "latency_ms": probe.latency_ms,
                "http_status": probe.http_status,
                "checked_at": probe.checked_at,
                "error_message": probe.error_message,
            },
        )

    for risk in payload.risks:
        SecurityRisk.objects.update_or_create(
            risk_id=risk.risk_id,
            defaults={
                "severity": risk.severity,
                "status": risk.status,
                "title": risk.title,
                "summary": risk.summary,
            },
        )

    cache_payload = {
        "snapshot_id": snapshot.pk,
        "received_at": snapshot.received_at.isoformat(),
        "overall_status": snapshot.overall_status,
        "summary": snapshot.summary_json,
    }
    try:
        cache.set(CACHE_KEY_LATEST, cache_payload, timeout=300)
    except Exception:
        logger.debug("Skipping cache write during ingest")

    broadcast_snapshot_update(cache_payload)
    return snapshot


def broadcast_snapshot_update(payload: dict[str, Any]) -> None:
    try:
        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(
            CHANNELS_GROUP,
            {"type": "secops.snapshot", "payload": payload},
        )
    except Exception:
        logger.debug("Channel layer unavailable for secops broadcast")


def is_snapshot_stale(snapshot: TelemetrySnapshot | None) -> bool:
    if snapshot is None:
        return True
    age = timezone.now() - snapshot.received_at
    return age > timedelta(minutes=get_stale_minutes())


def get_alert_trend_24h() -> list[dict[str, Any]]:
    now = timezone.now()
    buckets = []
    for hours_ago in range(23, -1, -1):
        start = (now - timedelta(hours=hours_ago)).replace(minute=0, second=0, microsecond=0)
        end = start + timedelta(hours=1)
        count = SecurityAlert.objects.filter(occurred_at__gte=start, occurred_at__lt=end).count()
        buckets.append({"label": start.strftime("%H:00"), "count": count})
    return buckets


def build_topology_payload() -> dict[str, Any]:
    latest = TelemetrySnapshot.objects.first()
    base = dict(latest.topology_json) if latest and isinstance(latest.topology_json, dict) else {}

    live_nodes = {n.node_key: n for n in MonitoredNode.objects.all()}
    saved_positions = {p.node_key: (p.x, p.y) for p in TopologyNodePosition.objects.all()}
    high_alert_counts = dict(
        SecurityAlert.objects.filter(
            severity__in=("high", "critical"),
            occurred_at__gte=timezone.now() - timedelta(hours=24),
        )
        .values("node_key")
        .annotate(c=Count("id"))
        .values_list("node_key", "c")
    )

    nodes = []
    for raw in base.get("nodes", []):
        node = dict(raw)
        key = node.get("id", "")
        if key in saved_positions:
            node["x"], node["y"] = saved_positions[key]
        if key in live_nodes:
            ln = live_nodes[key]
            node["status"] = ln.status
            node["label"] = node.get("label") or ln.display_name
            meta = dict(node.get("meta") or {})
            meta.update(
                {
                    "cpu_pct": ln.cpu_pct,
                    "mem_pct": ln.mem_pct,
                    "disk_pct": ln.disk_pct,
                    "wazuh_status": ln.wazuh_status,
                    "velociraptor_status": ln.velociraptor_status,
                    "crowdsec_role": ln.crowdsec_role,
                    "pending_updates": ln.pending_updates,
                    "doc_path": ln.doc_path or meta.get("doc_path", ""),
                }
            )
            node["meta"] = meta
        node["alert_count_24h"] = int(high_alert_counts.get(key, 0))
        nodes.append(node)

    default_layers = [
        {"id": "compute", "label": "Compute & Workloads", "default": True},
        {"id": "network", "label": "Network L1-L3", "default": True},
        {"id": "security", "label": "Security & Containment", "default": True},
        {"id": "storage", "label": "Storage & Replication", "default": False},
        {"id": "ingress", "label": "Public Ingress & Identity", "default": True},
    ]

    return {
        "groups": base.get("groups", []),
        "nodes": nodes,
        "edges": base.get("edges", []),
        "layers": base.get("layers", default_layers),
        "presets": base.get("presets", []),
        "updated_at": latest.received_at.isoformat() if latest else None,
        "stale": is_snapshot_stale(latest),
    }


def prune_old_telemetry(retention_days: int | None = None) -> dict[str, int]:
    days = retention_days if retention_days is not None else get_retention_days()
    cutoff = timezone.now() - timedelta(days=days)
    snaps_deleted, _ = TelemetrySnapshot.objects.filter(received_at__lt=cutoff).delete()
    alerts_deleted, _ = SecurityAlert.objects.filter(occurred_at__lt=cutoff).delete()
    return {"snapshots_deleted": snaps_deleted, "alerts_deleted": alerts_deleted}

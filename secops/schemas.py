"""Strict Pydantic v2 schemas validating v1 telemetry ingest payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class NodePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    node_key: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=128)
    site: str = Field(default="site1", max_length=32)
    node_type: Literal["host", "lxc", "vm", "k8s_pod", "edge"] = "lxc"
    role_group: str = Field(default="infra", max_length=32)
    status: Literal["online", "degraded", "offline", "stopped"] = "online"
    wazuh_status: Literal["active", "disconnected", "not_applicable", "missing"] = "not_applicable"
    wazuh_agent_id: str = Field(default="", max_length=16)
    velociraptor_status: Literal["active", "stale", "missing", "not_applicable"] = "not_applicable"
    velociraptor_last_seen: datetime | None = None
    crowdsec_role: Literal["lapi", "bouncer", "processor", "none"] = "none"
    pending_updates: int | None = None
    cpu_pct: float | None = None
    mem_pct: float | None = None
    disk_pct: float | None = None
    cores: int | None = None
    mem_mb: int | None = None
    doc_path: str = Field(default="", max_length=255)
    extra_json: dict[str, Any] = Field(default_factory=dict)


class AlertPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    external_id: str = Field(min_length=1, max_length=128)
    source: Literal["wazuh", "crowdsec", "velociraptor", "monitor"]
    severity: Literal["info", "low", "medium", "high", "critical"]
    rule_id: str = Field(default="", max_length=64)
    rule_level: int | None = None
    title: str = Field(min_length=1, max_length=255)
    node_key: str = Field(default="", max_length=128)
    source_ip: str | None = None
    source_country: str = Field(default="", max_length=64)
    source_asn: str = Field(default="", max_length=128)
    action_taken: str = Field(default="", max_length=128)
    occurred_at: datetime
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class DFIRPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    flow_or_hunt_id: str = Field(min_length=1, max_length=128)
    kind: Literal["hunt", "triage"] = "triage"
    artifact_name: str = Field(min_length=1, max_length=255)
    target_node_key: str = Field(default="", max_length=128)
    state: str = Field(default="finished", max_length=32)
    rows_collected: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ProbePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    probe_key: str = Field(min_length=1, max_length=128)
    display_name: str = Field(default="", max_length=128)
    group: str = Field(default="General", max_length=64)
    status: Literal["online", "degraded", "offline"] = "online"
    latency_ms: float | None = None
    http_status: int | None = None
    checked_at: datetime | None = None
    error_message: str = Field(default="", max_length=255)


class RiskPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    risk_id: str = Field(min_length=1, max_length=32)
    severity: Literal["info", "low", "medium", "high", "critical"] = "medium"
    status: Literal["open", "accepted", "mitigated", "resolved"] = "open"
    title: str = Field(min_length=1, max_length=255)
    summary: str = ""


class IngestPayloadV1(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: Literal[1] = 1
    collector_id: str = Field(min_length=1, max_length=128)
    generated_at: datetime | None = None
    full_sync: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)
    storage_pools: list[dict[str, Any]] = Field(default_factory=list)
    replication_jobs: list[dict[str, Any]] = Field(default_factory=list)
    nodes: list[NodePayload] = Field(default_factory=list)
    alerts: list[AlertPayload] = Field(default_factory=list)
    dfir_operations: list[DFIRPayload] = Field(default_factory=list)
    service_probes: list[ProbePayload] = Field(default_factory=list)
    risks: list[RiskPayload] = Field(default_factory=list)
    vault_catalog: dict[str, Any] = Field(default_factory=dict)
    quick_links: list[dict[str, Any]] = Field(default_factory=list)
    topology: dict[str, Any] = Field(default_factory=dict)

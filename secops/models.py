from django.db import models


class TelemetrySnapshot(models.Model):
    OVERALL_CHOICES = [
        ("healthy", "Healthy"),
        ("degraded", "Degraded"),
        ("critical", "Critical"),
    ]

    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    collector_id = models.CharField(max_length=128)
    schema_version = models.PositiveSmallIntegerField(default=1)
    overall_status = models.CharField(max_length=16, choices=OVERALL_CHOICES, default="healthy")
    summary_json = models.JSONField(default=dict, blank=True)
    storage_pools_json = models.JSONField(default=list, blank=True)
    replication_jobs_json = models.JSONField(default=list, blank=True)
    topology_json = models.JSONField(default=dict, blank=True)
    vault_catalog_json = models.JSONField(default=dict, blank=True)
    quick_links_json = models.JSONField(default=list, blank=True)
    raw_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-received_at"]

    def __str__(self) -> str:
        return f"Snapshot #{self.pk} ({self.collector_id}, {self.overall_status})"


class MonitoredNode(models.Model):
    NODE_TYPES = [
        ("host", "Host"),
        ("lxc", "LXC"),
        ("vm", "VM"),
        ("k8s_pod", "K8s Pod"),
        ("edge", "Edge"),
    ]
    STATUS_CHOICES = [
        ("online", "Online"),
        ("degraded", "Degraded"),
        ("offline", "Offline"),
        ("stopped", "Stopped"),
    ]
    WAZUH_CHOICES = [
        ("active", "Active"),
        ("disconnected", "Disconnected"),
        ("not_applicable", "N/A"),
        ("missing", "Missing"),
    ]
    VELOCI_CHOICES = [
        ("active", "Active"),
        ("stale", "Stale"),
        ("missing", "Missing"),
        ("not_applicable", "N/A"),
    ]
    CROWDSEC_ROLES = [
        ("lapi", "LAPI"),
        ("bouncer", "Bouncer"),
        ("processor", "Processor"),
        ("none", "None"),
    ]

    node_key = models.SlugField(max_length=128, unique=True)
    display_name = models.CharField(max_length=128)
    site = models.CharField(max_length=32, default="site1", db_index=True)
    node_type = models.CharField(max_length=16, choices=NODE_TYPES, default="lxc")
    role_group = models.CharField(max_length=32, default="infra", db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="online", db_index=True)
    wazuh_status = models.CharField(max_length=20, choices=WAZUH_CHOICES, default="not_applicable")
    wazuh_agent_id = models.CharField(max_length=16, blank=True, default="")
    velociraptor_status = models.CharField(max_length=20, choices=VELOCI_CHOICES, default="not_applicable")
    velociraptor_last_seen = models.DateTimeField(null=True, blank=True)
    crowdsec_role = models.CharField(max_length=16, choices=CROWDSEC_ROLES, default="none")
    pending_updates = models.IntegerField(null=True, blank=True)
    cpu_pct = models.FloatField(null=True, blank=True)
    mem_pct = models.FloatField(null=True, blank=True)
    disk_pct = models.FloatField(null=True, blank=True)
    cores = models.PositiveSmallIntegerField(null=True, blank=True)
    mem_mb = models.PositiveIntegerField(null=True, blank=True)
    doc_path = models.CharField(max_length=255, blank=True, default="")
    extra_json = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["site", "display_name"]

    def __str__(self) -> str:
        return f"{self.site}:{self.display_name} ({self.status})"


class SecurityAlert(models.Model):
    SOURCES = [
        ("wazuh", "Wazuh"),
        ("crowdsec", "CrowdSec"),
        ("velociraptor", "Velociraptor"),
        ("monitor", "Monitor"),
    ]
    SEVERITIES = [
        ("info", "Info"),
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]

    external_id = models.CharField(max_length=128, unique=True)
    source = models.CharField(max_length=20, choices=SOURCES, db_index=True)
    severity = models.CharField(max_length=16, choices=SEVERITIES, db_index=True)
    rule_id = models.CharField(max_length=64, blank=True, default="")
    rule_level = models.PositiveSmallIntegerField(null=True, blank=True)
    title = models.CharField(max_length=255)
    node_key = models.CharField(max_length=128, blank=True, default="", db_index=True)
    source_ip = models.GenericIPAddressField(null=True, blank=True)
    source_country = models.CharField(max_length=64, blank=True, default="")
    source_asn = models.CharField(max_length=128, blank=True, default="")
    action_taken = models.CharField(max_length=128, blank=True, default="")
    occurred_at = models.DateTimeField(db_index=True)
    metadata_json = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-occurred_at"]

    def __str__(self) -> str:
        return f"[{self.severity}] {self.source}: {self.title}"


class DFIROperation(models.Model):
    KINDS = [
        ("hunt", "Hunt"),
        ("triage", "Triage"),
    ]

    flow_or_hunt_id = models.CharField(max_length=128, unique=True)
    kind = models.CharField(max_length=16, choices=KINDS, default="triage")
    artifact_name = models.CharField(max_length=255)
    target_node_key = models.CharField(max_length=128, blank=True, default="")
    state = models.CharField(max_length=32, default="finished")
    rows_collected = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]

    def __str__(self) -> str:
        return f"{self.kind}:{self.artifact_name} ({self.state})"


class ServiceProbe(models.Model):
    STATUS_CHOICES = [
        ("online", "Online"),
        ("degraded", "Degraded"),
        ("offline", "Offline"),
    ]

    probe_key = models.SlugField(max_length=128, unique=True)
    display_name = models.CharField(max_length=128, blank=True, default="")
    group = models.CharField(max_length=64, default="General", db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="online")
    latency_ms = models.FloatField(null=True, blank=True)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    error_message = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["group", "probe_key"]

    def __str__(self) -> str:
        return f"{self.probe_key} ({self.status})"


class SecurityRisk(models.Model):
    STATUS_CHOICES = [
        ("open", "Open"),
        ("accepted", "Accepted"),
        ("mitigated", "Mitigated"),
        ("resolved", "Resolved"),
    ]

    risk_id = models.CharField(max_length=32, unique=True)
    severity = models.CharField(max_length=16, default="medium")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="open")
    title = models.CharField(max_length=255)
    summary = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "risk_id"]

    def __str__(self) -> str:
        return f"{self.risk_id} [{self.severity}] {self.title}"


class TopologyNodePosition(models.Model):
    node_key = models.SlugField(max_length=128, unique=True)
    x = models.FloatField()
    y = models.FloatField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.node_key} ({self.x}, {self.y})"

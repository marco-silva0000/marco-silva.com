from django.contrib import admin

from .models import (
    DFIROperation,
    MonitoredNode,
    SecurityAlert,
    SecurityRisk,
    ServiceProbe,
    TelemetrySnapshot,
    TopologyNodePosition,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(TelemetrySnapshot)
class TelemetrySnapshotAdmin(ReadOnlyAdmin):
    list_display = ("id", "collector_id", "overall_status", "received_at", "generated_at")
    list_filter = ("overall_status", "collector_id")


@admin.register(MonitoredNode)
class MonitoredNodeAdmin(ReadOnlyAdmin):
    list_display = ("node_key", "display_name", "site", "node_type", "role_group", "status", "wazuh_status")
    list_filter = ("site", "node_type", "role_group", "status", "wazuh_status")
    search_fields = ("node_key", "display_name")


@admin.register(SecurityAlert)
class SecurityAlertAdmin(ReadOnlyAdmin):
    list_display = ("external_id", "source", "severity", "title", "node_key", "occurred_at")
    list_filter = ("source", "severity")
    search_fields = ("title", "node_key", "rule_id")


@admin.register(DFIROperation)
class DFIROperationAdmin(ReadOnlyAdmin):
    list_display = ("flow_or_hunt_id", "kind", "artifact_name", "state", "rows_collected", "started_at")
    list_filter = ("kind", "state")


@admin.register(ServiceProbe)
class ServiceProbeAdmin(ReadOnlyAdmin):
    list_display = ("probe_key", "display_name", "group", "status", "http_status", "latency_ms", "checked_at")
    list_filter = ("group", "status")


@admin.register(SecurityRisk)
class SecurityRiskAdmin(ReadOnlyAdmin):
    list_display = ("risk_id", "severity", "status", "title", "updated_at")
    list_filter = ("severity", "status")


@admin.register(TopologyNodePosition)
class TopologyNodePositionAdmin(admin.ModelAdmin):
    list_display = ("node_key", "x", "y", "updated_at")

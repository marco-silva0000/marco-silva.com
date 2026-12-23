from django.urls import path

from . import views

app_name = "secops"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("nodes/", views.nodes_view, name="nodes"),
    path("alerts/", views.alerts_view, name="alerts"),
    path("dfir/", views.dfir_view, name="dfir"),
    path("runbooks/", views.runbooks_view, name="runbooks"),
    path("topology/", views.topology_view, name="topology"),
    path("api/snapshot/", views.snapshot_api, name="api-snapshot"),
    path("api/topology/", views.topology_api, name="api-topology"),
    path("api/topology/layout/", views.topology_layout_api, name="api-topology-layout"),
    path("api/ingest/", views.ingest_api, name="api-ingest"),
]

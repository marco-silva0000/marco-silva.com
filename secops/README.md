# `secops` — Private Security & Operations Dashboard

Documentation follows the Diátaxis framework.

## Explanation

`secops` uses a **zero-trust push architecture**: a read-only collector outside the public web cluster aggregates metrics, security alerts, storage status, probes, and multi-layer topology graphs, signs the JSON payload with HMAC-SHA256, and pushes it over an internal-only route (`POST /security/api/ingest/`). Unauthorized visitors receive HTTP `404` on every route.

## Reference

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SECOPS_ENABLED` | `false` | Master kill switch (`404` when `false`). |
| `SECOPS_INGEST_SECRET` | `""` | HMAC-SHA256 shared secret for `/security/api/ingest/`. |
| `SECOPS_CF_ACCESS_TEAM_DOMAIN` | `""` | Optional Cloudflare Access team domain for JWT checks. |
| `SECOPS_CF_ACCESS_AUD` | `""` | Optional Cloudflare Access Audience tag. |
| `SECOPS_STALE_MINUTES` | `10` | Age threshold displaying the stale-telemetry warning. |
| `SECOPS_RETENTION_DAYS` | `30` | Retention window for `prune_old_telemetry`. |

### Routes

- `/security/` — Overview KPIs, storage pools, replication jobs, recent alerts, probes, open risks.
- `/security/nodes/` — Filterable fleet coverage matrix.
- `/security/alerts/` — Alert explorer with 24h trend chart.
- `/security/dfir/` — DFIR endpoint status, hunts, and triage flows.
- `/security/runbooks/` — Pushed service catalog, runbooks, and risk register.
- `/security/topology/` — Infinite pan/zoom HTML5 Canvas topology explorer with togglable layers.
- `/security/api/ingest/` — Internal-only HMAC-SHA256 push ingest endpoint.

## How-To

### Seed Synthetic Demo Data Locally

```bash
USE_SQLITE=1 SECOPS_ENABLED=true uv run python manage.py migrate
USE_SQLITE=1 SECOPS_ENABLED=true uv run python manage.py seed_secops_demo
```

## Tutorial

1. Set `SECOPS_ENABLED=true` and `SECOPS_INGEST_SECRET=<hex>` in your local `.env`.
2. Run migrations and `seed_secops_demo`.
3. Create a superuser, log in via `/admin/login/`, and visit `/security/` and `/security/topology/`.

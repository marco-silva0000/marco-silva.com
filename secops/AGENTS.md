# Agent Guide — `secops`

Private, owner-only security & operations dashboard app inside `marco-silva.com`.

## Invariants

1. **Zero Public-Repo Leaks**: Never commit real internal IPs, hostnames, container IDs, domains, tokens, or personal topology into `secops/` or test fixtures. Use RFC 5737 (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`) exclusively.
2. **Fail-Closed Stealth (`404`)**: Every UI and read API view MUST be decorated with `@superuser_or_404`. Never return `302` or `403` to unauthorized web callers.
3. **Zero Outbound LAN Credentials**: The web pod never calls internal SIEM/DFIR/hypervisor APIs directly. All telemetry arrives via `POST /security/api/ingest/` signed with HMAC-SHA256 + `±120s` timestamp replay window and blocked whenever `CF-Connecting-IP` or `CF-Ray` is present.
4. **Zero External CDNs**: All CSS/JS (including the infinite HTML5 Canvas topology explorer) live in `secops/static/secops/` and satisfy strict `Content-Security-Policy: default-src 'self'`.

## Verification Commands

```bash
uv run --extra dev ruff check secops/
uv run --extra dev ruff format --check secops/
USE_SQLITE=1 USE_INMEMORY_CHANNELS=1 uv run pytest secops/ -v
```

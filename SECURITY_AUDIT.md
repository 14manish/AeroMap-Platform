# AeroMap Platform — Security Audit (Phase 9 Updated)

**Date:** 2026-12-26  
**Scope:** Full static, unit-test, and live Nginx/Compose security audit.

---

## 1. Vulnerabilities Fixed in Phase 9

| ID | Severity | Finding | Fix Applied | Verification |
|---|---|---|---|---|
| **SEC-01** | **High** | Unescaped `innerHTML` XSS sinks in `static/js/live.js` & `static/js/map_workspace.js` | Replaced with DOM `createElement` + `textContent` | `test_xss_sinks_removed_from_js` **PASS** |
| **SEC-02** | **High** | Missing RBAC on `/api/nodes` (`POST`/`DELETE`) & `/api/tasks/recover` | Enforced `nodes.manage` / `tasks.manage` | `test_node_management_rbac_and_task_recovery` **PASS** |
| **SEC-03** | **High** | Incomplete RBAC across project/upload/task/GIS/GCP/report/AI/spectral/thermal mutating routes (`OPEN-01`) | Added central `_MUTATING_ENDPOINT_PERMS` guard in `app.py` enforcing `ROLE_PERMISSIONS` across all 7 roles | `test_per_route_rbac_org_sharing_and_legacy_drone_token` **PASS** |
| **SEC-04** | **High** | Organization isolation not enforced on project access (`OPEN-02`) | Stored `session["organization_id"]` on login; updated `owned_project_exists()` & `get_owned_project()` for owner + same-org `shared_with_org=1` (strictly `404` across orgs) | `test_per_route_rbac_org_sharing_and_legacy_drone_token` **PASS** |
| **SEC-05** | **Medium** | SSRF / metadata exposure in `validate_nodeodm_url()` | Blocked `169.254.169.254`, `metadata.google.internal`, link-local/multicast/unspecified IPs, and embedded `user:pass@` URLs | `test_nodeodm_ssrf_guard` **PASS** |
| **SEC-06** | **Medium** | Weak default passwords (`change_me`) & legacy static HMAC drone token (`OPEN-03`, `OPEN-06`) | Replaced Compose defaults with required `:?` interpolation (`POSTGRES_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`); disabled legacy static drone tokens in Compose via `ALLOW_LEGACY_DRONE_TOKEN=0` | Compose config valid + test **PASS** |
| **SEC-07** | **Medium** | Missing `Content-Security-Policy` & CDN script dependency (`OPEN-05`) | Vendored Leaflet `1.9.4` + Leaflet.draw `1.0.4` locally; added strict `script-src 'self'` CSP (zero `unpkg.com`) | `test_offline_leaflet_and_csp_no_cdn_scripts` **PASS** + live `/api/health` |
| **SEC-08** | **Low** | Duplicate HTTP security headers behind Nginx | Added `proxy_hide_header` directives in `nginx/nginx.conf` and reloaded live Nginx | Live `curl -i http://127.0.0.1:8080/api/health` verified |

---

## 2. Remaining Deployment-Time Security Items
- **TLS / HTTPS (`OPEN-04`):** Configure SSL certificates (e.g., Certbot / reverse proxy), HSTS, and `COOKIE_SECURE=1` before exposing port `80`/`443` publicly.
- **CSP `'unsafe-inline'` hardening:** Move remaining inline Jinja scripts to static JS modules to eventually drop `'unsafe-inline'`.
- **Redis-backed rate limiter:** Currently in-memory (safe under Gunicorn `--workers 1 --threads 8`); migrate to Valkey/Redis before scaling to multiple `web` replicas.
- **Inactive user check:** Verified active on `/login` (`is_active == 1`).

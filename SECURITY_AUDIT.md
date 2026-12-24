# AeroMap Platform — Security Audit (Phase 9)

**Date:** 2026-12-24  
**Scope:** Full static + live-header audit across `*.py`, `static/js/*.js`, `templates/*.html`, `Dockerfile`, `docker-compose.yml`, and `nginx/nginx.conf`.

---

## 1. Vulnerabilities Fixed in Phase 9

| ID | Severity | Finding | Fix Applied | Verification |
|---|---|---|---|---|
| **SEC-01** | **High** | Stored/Reflected **XSS** in `static/js/live.js:85` (`alertBox.innerHTML` interpolated `a.code`/`a.message`) and `static/js/map_workspace.js:217` (`${lyr.name}` interpolated imported GIS layer filename) | Replaced with safe DOM `createElement` + `textContent` | `test_xss_sinks_removed_from_js` **PASS** |
| **SEC-02** | **High** | **Broken Access Control (RBAC)** on `/api/nodes` (`POST`) and `/api/nodes/<id>` (`DELETE`) — any authenticated user (including `viewer`/`client`) could register/delete processing nodes | Enforced `has_permission(session.get("role"), "nodes.manage")` (`403` for non-admins); also guarded `POST /api/tasks/recover` with `tasks.manage` | `test_node_management_rbac_and_task_recovery` **PASS** |
| **SEC-03** | **Medium** | **SSRF / Metadata Exposure** in `nodeodm_client.py:validate_nodeodm_url()` — allowed `169.254.169.254`, `metadata.google.internal`, link-local/unspecified IPs, and credential-embedded URLs | Blocked link-local, multicast, unspecified IPs, metadata hostnames, and embedded `user:pass@` URLs while preserving valid localhost/Docker/LAN NodeODM nodes | `test_nodeodm_ssrf_guard` **PASS** |
| **SEC-04** | **Low** | **Duplicate HTTP Security Headers** behind Nginx (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` emitted twice) | Added `proxy_hide_header` directives in `nginx/nginx.conf` so each header is emitted exactly once | Compose config valid |

---

## 2. Open Security Findings (MUST Resolve Before Production)

| ID | Severity | Finding | Remediation Required |
|---|---|---|---|
| **OPEN-01** | **High** | **Incomplete RBAC enforcement:** `require_permission()` is defined in `rbac.py` and `admin_routes.py` uses `@require_admin_role`, but project/upload/GIS/GCP/report/spectral/AI routes still check only `@login_required` + `owner_id=?`. A `viewer` or `client` can perform write actions on any project they own. | Apply explicit `require_permission()` decorators across all mutating endpoints in `app.py` and blueprints. |
| **OPEN-02** | **High** | **Organization isolation not enforced:** `org_id`/`organization_id` appears in only 4 locations across `*.py`; `_owns()` checks `owner_id=?` only, preventing true multi-user organization sharing/isolation. | Enforce `organization_id` scoping + project ACL table across all project queries. |
| **OPEN-03** | **Medium** | **Fallback credentials in `docker-compose.yml`:** `${POSTGRES_PASSWORD:-change_me}` and `${MINIO_ROOT_PASSWORD:-change_me_minio}` provide weak defaults if `.env` omits them. | Switch to required syntax (`${POSTGRES_PASSWORD:?required}`) in production Compose override. |
| **OPEN-04** | **Medium** | **No TLS/HTTPS termination in `nginx/nginx.conf`:** Listens on HTTP port `80` only; browser GPS (`/live`) and `COOKIE_SECURE=1` require HTTPS outside `localhost`. | Terminate TLS via Certbot/reverse proxy and enable HSTS + `COOKIE_SECURE=1`. |
| **OPEN-05** | **Medium** | **Remaining `innerHTML` review:** `11` remaining `innerHTML` lines (static strings / templates in `map_workspace.js`, `mesh_viewer.js`, `pointcloud_viewer.js`) should be audited/converted as defense-in-depth alongside a strict `Content-Security-Policy` header. | Add CSP header and finish DOM-API migration. |
| **OPEN-06** | **Low** | **Legacy HMAC drone token (`make_drone_token`)** is non-revocable unless `SECRET_KEY` rotates (revocable `am_*` tokens exist in Phase 7). | Deprecate legacy static token in favor of revocable `drone_api_tokens`. |
| **OPEN-07** | **Low** | **Rate limiter & session state are in-memory** — not shared across multiple Gunicorn workers or replicas. | Move rate limiting to Valkey/Redis and configure shared session store. |

---

## 3. Clean Static Checks Verified
- `shell=True`: **0 occurrences** (only a comment in `processing_config.py`)
- `eval(` / `exec(` / `pickle.loads` / `yaml.load(`: **0 occurrences**
- Raw unparameterized SQL f-strings with user input: **0** (`db.py` uses internal schema constants; `task_queue.py` uses parameterized `?` values with hardcoded column keys from callers)
- `|safe` / `Markup(` in Jinja templates: **0 occurrences**
- Path traversal: `safe_child_path()` + Zip Slip guard in `_safe_extract_zip()` active
- CSRF: Enabled globally (`X-CSRF-Token` / form field) except token-authenticated `/api/drone/push`

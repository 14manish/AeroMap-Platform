# AeroMap Platform — Production Readiness Assessment (Phase 9 Updated)

**Date:** 2026-12-26  
**Repository:** `https://github.com/14manish/AeroMap-Platform`  
**Phase 9 Status:** **IN PROGRESS — INFRASTRUCTURE & SECURITY HARDENED** *(only external blockers remain: real drone datasets, trained `.onnx` weights, TLS cert, and legal/AGPL-3.0 clearance)*

---

## Executive Summary

All critical **runtime infrastructure and security blockers** identified in the initial Phase 9 audit have now been **fixed, rebuilt, and verified live** inside the Docker Compose stack:

| Area | Status | Live Verified Evidence |
|---|---|---|
| Core Flask App & 32 HTML Pages | **Verified** | `32/32` pages HTTP `200`, `154` routes |
| PostgreSQL 16 / PostGIS 3.4.3 Runtime | **Verified Live** | `database.backend: "postgresql"`, `schema_version: 7`, **25 AeroMap tables + `spatial_ref_sys`** created & seeded (`ORGS: 1, NODES: 2`). Fails loudly if unreachable (zero silent SQLite fallback) |
| MinIO / S3 Object Storage | **Verified Live** | `storage.backend: "s3"`, bucket `aeromap` auto-created; live `put_bytes` → `exists` → `get_bytes` → `delete` verified; image uploads mirror to S3 |
| Celery + Valkey/Redis Worker | **Verified Live** | `aeromap-worker` is **`healthy`**; `queue.mode: "celery"`; live `check_node_task.delay(2)` returned `{'ok': True, 'node_id': 2, 'status': 'online'}` |
| Nginx Proxy & Security Headers | **Verified Live** | Zero duplicate headers; strict `Content-Security-Policy` with zero `unpkg.com` script/style sources |
| Gunicorn Single-Writer Safety | **Verified Live** | `--workers 1 --threads 8` preserves live `DroneHub` telemetry consistency while Celery handles heavy jobs |
| RBAC (7 roles) & Org Sharing/Isolation | **Verified** | Central `_MUTATING_ENDPOINT_PERMS` guard blocks `viewer`/`client` (`403`) across project/task/GIS/GCP/report/AI/spectral/node routes; cross-org returns `404` (`test_phase9_full.py`) |
| Secrets & Legacy Token Control | **Verified** | `docker-compose.yml` enforces `:?` required secrets (zero `change_me` defaults); `ALLOW_LEGACY_DRONE_TOKEN=0` in Compose |
| Offline Mapping (Leaflet / Draw) | **Verified** | Leaflet `1.9.4` & Leaflet.draw `1.0.4` vendored locally in `static/vendor/`; zero `unpkg.com` references left in templates |
| Large Dataset Split-and-Merge | **Verified (Config)** | `split`, `split-overlap`, `sfm-algorithm`, `auto-boundary-distance`, `orthophoto-kmz`, `tiles`, `3d-tiles`, plus `Large Dataset (Split-Merge)` preset (8 presets / 28 ODM options, verified against live ODM `3.5.6`) |
| GIS Math Accuracy | **Verified** | `0.000000%` geodesic error vs `pyproj.Geod`; `<= 2 nm` UTM round-trip; `0.00%` exact 2,000 m³ prism & −1,200 m³ pit error |
| Real Drone Survey Dataset (50–1,000 imgs) | **Blocked (External)** | Live `aeromap-nodeodm` (`ODM 3.5.6`, 16 CPUs, 7.57 GiB RAM) is `online`; no real survey imagery bundled locally (`odm_data_bellus` 716 MB / `odm_data_aukerman` 518 MB CC0-1.0 confirmed available on GitHub) |
| AI ONNX Detection Weights | **Blocked (External)** | `onnxruntime 1.32.0` works; `storage/models/` is empty (no trained building/road `.onnx` weights) |
| TLS / HTTPS Termination | **Pending Deployment** | `nginx/nginx.conf` listens on HTTP `80`; mount TLS certs & enable HSTS + `COOKIE_SECURE=1` at deployment |
| Licensing & Commercial Clearance | **Blocked (Legal)** | Upstream `Anish091718/aeromap-ai` has no `LICENSE` file; ODM, NodeODM & MinIO carry **AGPL-3.0** obligations |

---

## Verified Live Docker Compose Stack (2026-12-26)

```
aeromap-web       Up (healthy)    PostgreSQL 16 + MinIO S3 + Celery mode + Gunicorn 1w×8t
aeromap-worker    Up (healthy)    Celery 5.7.0, PYTHONPATH=/app, verified live task execution
aeromap-minio     Up (healthy)    Bucket 'aeromap' auto-created & S3 CRUD verified
aeromap-postgis   Up (healthy)    PostGIS 3.4.3 / PG 16, 26 public relations (25 app + spatial_ref_sys)
aeromap-redis     Up (healthy)    Valkey 8 (PONG)
aeromap-nginx     Up              Zero duplicate headers, strict CSP
aeromap-nodeodm   Up (online!)    NodeODM 2.2.4 / ODM 3.5.6 (verified online via Celery worker)
```

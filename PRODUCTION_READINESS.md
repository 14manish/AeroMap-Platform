# AeroMap Platform — Production Readiness Assessment (Phase 9)

**Date:** 2026-12-24  
**Repository:** `https://github.com/14manish/AeroMap-Platform`  
**Phase 9 Status:** **IN PROGRESS — NOT COMPLETE** *(strictly held open until real drone dataset E2E processing, runtime Postgres/MinIO/Celery wiring, trained ONNX weights, and licensing review are completed)*

---

## Executive Summary

An independent Phase 9 source-code and live-container audit of AeroMap AI confirmed that **all 32 application HTML pages render HTTP 200**, **all 36 automated tests pass** (including new Phase 9 security/recovery/GIS accuracy tests), **GIS geodesic/UTM/volume math matches reference tolerances**, and **live NodeODM 2.2.4 / ODM 3.5.6 is online**.

However, **AeroMap is NOT yet cleared for commercial multi-tenant production deployment** because live container inspection exposed several critical gaps between earlier documentation and actual runtime wiring:

| Area | Status | Evidence / Blocker |
|---|---|---|
| Core Flask App & 32 HTML Pages | **Ready (Single-Node)** | `32/32` pages return `200`; `154` routes registered |
| GIS Math Accuracy (WGS84 / UTM / Cut-Fill) | **Verified** | `0.000000%` geodesic error vs `pyproj.Geod`; `<= 2 nm` UTM round-trip; `0.00%` error on exact 2,000 m³ prism & −1,200 m³ pit |
| Live NodeODM 2.2.4 / ODM 3.5.6 | **Reachable, Unvalidated w/ Real Imagery** | `http://127.0.0.1:3002/info` → `16 CPUs`, `6.16 GB` free RAM, `engineVersion: 3.5.6`. **Blocker:** `0` real survey image datasets present in repo/workspace |
| PostgreSQL 16 / PostGIS 3.4.3 Container | **CRITICAL GAP — Not Wired at Runtime** | Live `aeromap-web` reports `schema_version: 6` on **SQLite** while `aeromap-postgis` holds **0 AeroMap tables**. `db.py` uses `sqlite3` only; `models_pg.py` is not wired into request handling |
| MinIO / S3 Object Storage | **CRITICAL GAP — Not Wired at Runtime** | Live `aeromap-web` reports `storage.backend: "local"`. `S3StorageBackend` is only called by `/api/health`, `/api/system/status`, and `/admin` — not by uploads/downloads |
| Celery + Valkey/Redis Worker | **CRITICAL GAP — Not Dispatched** | Valkey `PONG` works; `aeromap-worker` had inherited web `:5000` healthcheck (`unhealthy` before Compose fix). `task_queue.py` runs in-memory threads and never calls `celery_app.py` |
| Multi-Worker Gunicorn State | **CRITICAL GAP** | `Dockerfile` starts `gunicorn --workers 2`; each worker gets isolated in-memory `TaskQueue`, `DroneHub`, and `rate_limiter` |
| Security (XSS, SSRF, Node RBAC, Headers) | **Improved — Org Isolation Open** | Fixed `live.js`/`map_workspace.js` XSS sinks, added SSRF guard in `nodeodm_client.py`, added `nodes.manage` RBAC on `/api/nodes`, removed duplicate Nginx headers. **Open:** `org_id` isolation & per-route RBAC across project blueprints |
| AI ONNX Object Detection | **Blocked by External Weights** | `onnxruntime 1.32.0` works; `storage/models/` is **empty** (no trained building/road `.onnx` weights bundled) |
| Offline Mapping Assets | **Partially Offline** | 3D/point-cloud viewers & UI CSS are offline; `gcp.html`, `live.html`, `map_viewer.html`, `project.html` still load Leaflet/tiles from `unpkg.com` & `server.arcgisonline.com` |
| Licensing & Commercial Clearance | **Blocked (Unresolved)** | Upstream `Anish091718/aeromap-ai` has **no `LICENSE` file**; ODM, NodeODM, and MinIO carry **AGPL-3.0** obligations |

---

## Live Docker Compose Inspection Snapshot (2026-12-24)

```
aeromap-nginx     nginx:1.27-alpine          Up 3 hours            8080->80
aeromap-web       aeromap-ai-main-web        Up 3 hours (healthy)  5000/tcp (SQLite v6, local storage!)
aeromap-worker    aeromap-ai-main-worker     Up 3 hours (unhealthy before Phase 9 fix)
aeromap-postgis   postgis/postgis:16-3.4     Up 3 hours (healthy)  PostGIS 3.4.3, 0 AeroMap tables
aeromap-redis     valkey/valkey:8-alpine     Up 3 hours (healthy)  PONG
aeromap-minio     minio/minio:latest         Up 3 hours            9011->9001 (no bucket auto-init)
aeromap-nodeodm   opendronemap/nodeodm       Up 3 hours            3002->3000 (ODM 3.5.6, 16 CPUs)
```

*(Host `erp-*` and `wgsp_*` containers were left running and untouched.)*

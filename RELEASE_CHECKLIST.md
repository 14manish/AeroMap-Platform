# AeroMap Platform — Commercial Release Checklist (Phase 9 Updated)

## Completed & Verified Live (Phase 9)
- [x] **PostgreSQL 16 / PostGIS 3.4.3 runtime wired & live** (`database.backend: "postgresql"`, `schema_version: 7`, 26 public relations, zero silent SQLite fallback)
- [x] **MinIO / S3 storage wired & live** (`storage.backend: "s3"`, bucket `aeromap` auto-created, live CRUD verified, upload S3 mirror enabled)
- [x] **Celery + Valkey/Redis dispatch wired & live** (`queue.mode: "celery"`, `aeromap-worker` healthy, live task executed against NodeODM node 2 → `online`)
- [x] **Gunicorn single-writer safety** (`--workers 1 --threads 8` for live `DroneHub` telemetry)
- [x] **Strong required Compose secrets** (`:?` interpolation for `POSTGRES_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`)
- [x] **Per-route RBAC across all 7 roles** (`_MUTATING_ENDPOINT_PERMS` guard verified via `test_phase9_full.py`)
- [x] **Organization sharing & strict cross-org isolation** (`organization_id` + `shared_with_org=1`, `404` across orgs)
- [x] **Legacy static drone token disabled in Compose** (`ALLOW_LEGACY_DRONE_TOKEN=0`)
- [x] **Strict `Content-Security-Policy` + offline vendored Leaflet `1.9.4` / Draw `1.0.4`** (zero `unpkg.com` refs)
- [x] **Duplicate Nginx security headers eliminated & live reloaded**
- [x] **XSS (`live.js`/`map_workspace.js`) & NodeODM SSRF guards verified**
- [x] **ODM 3.5.6 split-merge options added** (`split`, `split-overlap`, `sfm-algorithm`, `Large Dataset (Split-Merge)` preset)
- [x] **GIS reference accuracy verified** (`0.000000%` geodesic error, `<= 2 nm` UTM round-trip, `0.00%` exact prism/pit volume)
- [x] **`32/32` authenticated HTML pages return HTTP `200`**

## Remaining External / Deployment-Time Gates
- [ ] Obtain written license/permission from original `Anish091718/aeromap-ai` author (no `LICENSE` file)
- [ ] Complete legal review of **AGPL-3.0** obligations for OpenDroneMap, NodeODM, and MinIO
- [ ] Configure TLS/HTTPS + HSTS + `COOKIE_SECURE=1` in Nginx
- [ ] Run end-to-end ODM jobs on real open drone datasets (e.g., CC0-1.0 `odm_data_bellus` / `odm_data_aukerman`) & record wall time, RAM, reprojection error, and checkpoint RMSE
- [ ] Install appropriately licensed `.onnx` building/road weights in `storage/models/` and validate georeferenced detections
- [ ] Run backup & restore drill (`scripts/backup.sh` / `backup.ps1`) against live PostGIS + MinIO volumes
- [ ] (Optional scale-out) Move `DroneHub` telemetry, sessions & rate limiter to Valkey/Redis before scaling `web` beyond 1 replica

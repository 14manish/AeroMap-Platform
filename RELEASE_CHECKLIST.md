# AeroMap Platform — Internal Readiness Checklist (Wingspann Global Private Limited)

> **Scope Update (2026-12-26):** Developed exclusively for **internal company use at Wingspann Global Private Limited**. Software licence activation, licence keys, subscription/billing, payment gateways, customer onboarding, and public SaaS packaging are **out of scope**. Existing third-party copyright and licence notices remain preserved in `THIRD_PARTY_LICENSES.md`.

## Verified & Complete
- [x] **PostgreSQL 16 / PostGIS 3.4.3 runtime live** (`database.backend: "postgresql"`, `schema_version: 7`, 26 public relations, zero silent SQLite fallback)
- [x] **MinIO / S3 object storage live** (`storage.backend: "s3"`, bucket `aeromap` auto-created, live CRUD round-trip verified)
- [x] **Celery + Valkey worker live** (`aeromap-worker` healthy, live task executed against NodeODM node 2 → `online`)
- [x] **Live PostgreSQL `pg_dump` backup drill passed** (25 `CREATE TABLE` definitions + seeded data verified)
- [x] **Gunicorn single-writer safety** (`--workers 1 --threads 8` for consistent `DroneHub` live telemetry)
- [x] **Required Compose secrets & disabled legacy static drone token** (`:?` interpolation, `ALLOW_LEGACY_DRONE_TOKEN=0`)
- [x] **Per-route RBAC (7 roles) & organization sharing/isolation** (`403` for unauthorized writes, `404` cross-org)
- [x] **Strict CSP + vendored offline Leaflet `1.9.4` / Draw `1.0.4`** (zero `unpkg.com` dependencies)
- [x] **Duplicate Nginx security headers eliminated & reloaded**
- [x] **XSS (`live.js`/`map_workspace.js`) & NodeODM SSRF guards verified**
- [x] **ODM `3.5.6` split-merge options (`8 presets / 28 options`)**
- [x] **GIS reference accuracy verified** (`0.000000%` geodesic error, `<= 2 nm` UTM round-trip, `0.00%` exact prism/pit volume)
- [x] **`32/32` HTML pages HTTP `200` & `40/40` pytest suite passing**
- [x] **Third-party licence notices preserved** (`THIRD_PARTY_LICENSES.md`)

## Remaining Internal Engineering Items
- [x] **Real-world Aukerman (`CC0-1.0`, 50 images) E2E ODM 3.5.6 processing & output validation** *(Run #6 completed in `238.53 s`, `2.70 GiB` peak RAM; ALL 7 real outputs + GIS/3D/AI validated — see `REAL_DATA_TEST_REPORT.md`)*
- [ ] Install trained `.onnx` building/road model weights in `storage/models/` for internal AI inference
- [ ] Configure internal LAN TLS certificate (HTTPS) in Nginx + `COOKIE_SECURE=1` for browser GPS on remote workstations
- [ ] Optional offline basemap MBTiles server for completely air-gapped field laptops
- [ ] Optional progressive `100` / `500` / `1,000` image tests on ≥32 GB RAM internal workstation

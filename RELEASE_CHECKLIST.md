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
- [x] **`32/32` HTML pages HTTP `200`, `162` Flask routes, & `51/51` pytest suite passing (`1` pre-existing warning, `402.57s`)**
- [x] **Third-party licence notices preserved** (`THIRD_PARTY_LICENSES.md`)
- [x] **Real-world Aukerman (`CC0-1.0`, 50 images) E2E ODM 3.5.6 processing & output validation** *(Run #6 `238.53 s`, Run #7 `907.95 s`, **Native Project `#2` Task `#2` `587.47 s`**, **Native Full-Res 18 MP Pilot Project `#3` Task `#3` `931 s` / `~17.36 GiB` peak / 9/9 auto-registered assets / 6/6 exports HTTP `200` — survived server restart!**)*
- [x] **Offline dependency audit** *(`20/20` rendered pages, `0` external `<script>`/`<link>` leaks, `14/14` local endpoints HTTP `200`)*
- [x] **Pilot release docs & manuals complete** *(`USER_MANUAL.md`, `ADMIN_MANUAL.md`, `PILOT_DEPLOYMENT_GUIDE.md`, `FIELD_VALIDATION_REPORT.md`, `WEBODM_BENCHMARK_REPORT.md`)*
- [x] **Versioned pilot tag prepared** *(`v1.0.0-internal-pilot`)*
- [x] **Offline MBTiles basemap manager & `None (Orthomosaic Only)` mode** *(real 19-tile CC0 Aukerman `.mbtiles` verified 30/30 HTTP `200` in Chrome)*
- [x] **Isolated internal HTTPS/TLS validation** *(Nginx `:8443` `HTTPS 200`, `HTTP->HTTPS 301` redirect, `nosniff`)*
- [x] **Live Hardware Resource UI & Benchmark-Calibrated Estimator** *(verified on `/dashboard` and `/project/2`)*
- [x] **Interactive Chrome QA across real Project `#1` & `#2` outputs**

## Remaining External / Optional Items
- [x] **3 MIT-licensed trained `.onnx` models installed in persistent volume `aeromap-ai-main_aeromap_storage:/app/storage/models` (`162.32 MiB`, 3-way SHA-256 verified, isolated backup/restore drill passed, live Chrome `/ai/1` verified)**
- [x] **True kernel `--network none` offline verification passed** *(DSM, 629 contours, OBJ, 2.64M-pt LAZ, 3 AI detections + overlays + GeoJSON/SHP, MBTiles; multi-service Docker bridge verified locally)*
- [x] **Release `v1.1.0-internal` docs complete** *(`RELEASE_NOTES_V1.1.md`, `FEATURE_SPECIFICATION.md`, `AI_MODEL_INSTALLATION_GUIDE.md`, `AI_MODEL_BACKUP_RESTORE_GUIDE.md`, `FIELD_TESTING_CHECKLIST.md`)*
- [ ] Execute actual Wingspann drone field flights & independent survey/AI ground-truth validation (`FIELD_TESTING_CHECKLIST.md`)
- [ ] Run side-by-side WebODM container benchmark on identical 50 Aukerman images (`WEBODM_BENCHMARK_REPORT.md`)
- [ ] Mount trusted internal LAN TLS certificate (HTTPS) in Nginx + `COOKIE_SECURE=1` at deployment
- [ ] Optional regional MBTiles basemaps for completely air-gapped field laptops
- [ ] Optional progressive `100` / `500` / `1,000` image tests on ≥32 GB RAM internal workstation
- [x] **Local `.git/refs/remotes/origin/*` cache repaired** *(cleanly tracking `origin/main` & `origin/dev/platform-upgrade` with zero warnings)*

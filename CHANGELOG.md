# Changelog

## Unreleased — `dev/platform-upgrade`

### Phase 9 (Part 2) — Live PostGIS/MinIO/Celery Wiring, Full RBAC/Org Isolation, Split-Merge & Offline Leaflet (2026-12-26)
- **Live PostgreSQL 16 / PostGIS 3.4.3 Runtime (`db.py`):** Added transparent psycopg2 adapter with SQLite→PG SQL translator (no silent SQLite fallback when `DATABASE_URL` is configured). Verified live `database.backend: "postgresql"`, `schema_version: 7`, **26 public relations** (25 AeroMap tables + `spatial_ref_sys`).
- **Live MinIO S3 Storage (`storage_backend.py`, `app.py`):** Added `ensure_bucket()` + `put_file()` + upload S3 mirroring; verified live `storage.backend: "s3"`, bucket `aeromap`, `put/exists/get/delete` round-trip.
- **Live Celery + Valkey Dispatch (`task_queue.py`, `Dockerfile`, `docker-compose.yml`):** Added `CELERY_ENABLED=1` dispatch, fixed `PYTHONPATH=/app`, switched Gunicorn to `--workers 1 --threads 8`, required Compose secrets (`:?`), and set `ALLOW_LEGACY_DRONE_TOKEN=0`. Verified `aeromap-worker` **`healthy`** and live `check_node_task.delay(2)` → `{'ok': True, 'node_id': 2, 'status': 'online'}`.
- **Security & Offline Hardening (`app.py`, `security.py`, `static/vendor/`, `templates/*.html`):** Added central `_MUTATING_ENDPOINT_PERMS` RBAC guard, `organization_id` + `shared_with_org` scoping, strict CSP (`script-src 'self'`), and vendored Leaflet `1.9.4` + Leaflet.draw `1.0.4` locally (zero `unpkg.com`). Reloaded Nginx (zero duplicate headers).
- **Large Dataset Split-and-Merge (`processing_config.py`):** Added live-ODM-3.5.6-verified `split`, `split-overlap`, `sfm-algorithm`, `auto-boundary-distance`, `orthophoto-kmz`, `tiles`, `3d-tiles`, plus `Large Dataset (Split-Merge)` preset (8 presets / 28 options).
- **Tests:** Added `tests/test_phase9_full.py` (40 total tests across the suite).

### Phase 9 — Production Readiness Audit & Hardening (In Progress — 2026-12-24)
- **Independent Live-Stack Audit:** Confirmed `32/32` HTML pages return HTTP `200`, `154` routes, live NodeODM `2.2.4` / ODM `3.5.6`, PostGIS `3.4.3`, and Valkey `PONG`. Flagged critical production gaps honestly: `aeromap-web` still runs SQLite v6 + local storage (`aeromap-postgis` has 0 app tables), `celery_app.py` is not dispatched by `task_queue.py`, `aeromap-worker` lacked a Celery healthcheck, `storage/models/` is empty, and `0` real drone datasets are present.
- **Security Fixes:** Removed unescaped `innerHTML` XSS sinks in `static/js/live.js` and `static/js/map_workspace.js`; enforced `nodes.manage` RBAC on `POST /api/nodes` & `DELETE /api/nodes/<id>` and `tasks.manage` on `POST /api/tasks/recover`; added SSRF guard (link-local/metadata/credentials) in `nodeodm_client.py`; removed duplicate security headers in `nginx/nginx.conf`.
- **Reliability & Compose Fixes:** Added `TaskQueueManager.recover_interrupted_tasks()` + `POST /api/tasks/recover`; added Celery worker healthcheck, shared DB/S3 env vars, and MinIO healthcheck in `docker-compose.yml`.
- **Validation & Deliverables:** Validated WGS84 geodesic (`0.000000%`), UTM round-trip (`<= 2 nm`), and exact prism/pit volumes (`0.00%`); added `tests/test_phase9.py` (4 tests) plus `PRODUCTION_READINESS.md`, `REAL_DATA_TEST_REPORT.md`, `PERFORMANCE_BENCHMARKS.md`, `SECURITY_AUDIT.md`, `WEBODM_FEATURE_COMPARISON.md`, `KNOWN_LIMITATIONS.md`, and `RELEASE_CHECKLIST.md`.

### Phase 8 — Final Validation & Commercial Readiness
- **Full Regression Sweep:** Executed `python -m pytest -v tests/` → **32 passed, 0 failed** (272.40s) across Phases 1–7 and unlocked environment tests.
- **Performance Benchmarks:** Measured real wall-clock timings on 16-CPU host (50-image EXIF/quality audit: `0.189s`; `512×512` terrain derivatives: `0.045s`; `256×256` contours: `0.034s`; 100k-point `AMPC` stream pack: `0.003s`). Verified **153 total Flask routes**.
- **Complete Documentation Suite:** Refreshed `README.md`, `TASK_TRACKER.md`, `TEST_REPORT.md`, and `THIRD_PARTY_LICENSES.md` (SBOM inventory); added `API_DOCUMENTATION.md` and `USER_GUIDE.md`.

### Phase 7 — Multispectral, Thermal & Enhanced Live Drone / GCS
- **Database (`db.py`):** Safe additive SQLite schema v7 migration adding `spectral_analyses`, `flight_logs`, and `drone_api_tokens`.
- **Multispectral & Thermal Engine (`spectral_thermal.py`):** Implemented exact `NDVI`, `NDRE`, `GNDVI`, `SAVI`, `VARI` GeoTIFF/PNG generation with vegetation health zones and strict NIR/RedEdge band guards (refuses true NDVI from RGB-only data), plus thermal GeoTIFF analyzer strictly guarding quantitative `°C` values behind explicit radiometric calibration & hotspot detection.
- **Enhanced Live Drone & Read-Only GCS (`drone_live.py`, `phase7_routes.py`, `live.html`, `live.js`):** Added connection-loss & low-battery alerts, live coverage bounds, persistent flight logs (`/api/drone/flights/*`), revocable/rotatable API tokens (`/api/drone/tokens/*`), and read-only GCS API (`/api/gcs/v1/status`).
- **UI (`multispectral.html`, `thermal.html`, `base.html`):** Added Multispectral & Thermal workspaces linked from the sidebar and "Save flight log" button on Live Drone.
- **Tests:** Added `tests/test_phase7.py` (3/3 passed, 0 warnings) + live boot probe.

### Environment & ML Pipeline Fixes
- **Packages Installed & Verified:** Installed `rasterio 1.5.2`, `mercantile 1.2.1`, `reportlab 5.2.0`, `openpyxl 3.1.5`, `pymavlink 2.4.50`, `laspy[lazrs] 2.7.0`, `scikit-learn 1.10.0`, and `onnxruntime 1.32.0` on Python 3.14.6; updated `requirements.txt` (`Pillow>=10.0` for `reportlab 5.2.0`).
- **Bug Fix (`app.py`):** Fixed `sqlite3.IntegrityError: FOREIGN KEY constraint failed` in `/api/projects/<pid>/import-dem` when `rasterio` + `mercantile` were active (`task_id=None` instead of `0`).
- **ONNX Model Registry & Real Inference (`config.py`, `ai_intelligence.py`, `ai_routes.py`, `templates/ai.html`):** Added `MODELS_ROOT` (`storage/models/`), `GET /api/ai/models`, `POST /api/ai/models/upload` (validates with `onnxruntime.InferenceSession`), `DELETE /api/ai/models/<name>`, real CPU `run_onnx_inference()`, and UI upload/run controls.
- **Tests:** Added `tests/test_env_unlocked.py` verifying XYZ tiles, DEM/hillshade tiles, COG export, compressed `.laz` roundtrip, PDF/XLSX exports, `pymavlink`, and `onnxruntime`.

### Phase 6 — AI-Powered Mapping Intelligence
- **Database (`db.py`):** Safe additive SQLite schema v6 migration adding `ai_analyses` (with human review status) and `ai_assistant_messages`.
- **AI Engine (`ai_intelligence.py`):** Added honest `ai_capabilities()` runtime/weights check, image quality & UTM EXIF spatial coverage/spacing gap auditor, DEM local-percentile morphological stockpile detector (GeoJSON polygons + volume estimate), aligned DEM change-cluster extractor (`fill_raised` / `cut_lowered`), and strictly database-grounded AI Survey Assistant with cited sources (never invents survey values).
- **Blueprint & UI (`ai_routes.py`, `templates/ai.html`, `base.html`):** Added `/ai` workspace with analyzer triggers, human approve/reject review controls, grounded assistant chat, and honest HTTP 503 `model_unavailable` gate for ONNX/PyTorch building/road detectors.
- **Tests:** Added `tests/test_phase6.py` (3 tests); updated Phase 5 schema version assertion to use `LATEST_SCHEMA_VERSION`. Verified 26/26 passing across Phases 1–6.

### Phase 5 — Production Infrastructure, RBAC & Docker Deployment
- **Database (`db.py`):** Safe additive SQLite schema v5 migration (auto pre-v5 backup) adding `organizations` (seeds Default Organization), `system_settings`, `notifications`, plus org/active/sharing columns on `users` and `projects`.
- **RBAC (`rbac.py`, `admin_routes.py`, `admin.html`, `settings.html`, `app.py`):** Implemented 7 enterprise roles (`super_admin`, `admin`, `survey_engineer`, `drone_pilot`, `gis_analyst`, `viewer`, `client`), permission matrix & decorators, auto `super_admin` for first signup, `/admin` & `/settings` UIs, `/api/health` public probe, `/api/system/status`, organizations CRUD, user management, audit log viewer, and notifications API.
- **Object Storage (`storage_backend.py`):** Unified `LocalStorageBackend` (with path-traversal guards) and `S3StorageBackend` (MinIO/S3 via `boto3`).
- **PostgreSQL/PostGIS & Celery (`models_pg.py`, `scripts/migrate_sqlite_to_pg.py`, `celery_app.py`):** Added SQLAlchemy 2.0 + GeoAlchemy2 ORM schema, safe non-destructive SQLite→PostgreSQL CLI migration (`--dry-run` verified), and Celery/Redis worker config.
- **Deployment Package (`Dockerfile`, `docker-compose.yml`, `nginx/nginx.conf`, `.env.example`, `scripts/backup.sh`, `scripts/backup.ps1`, `INSTALLATION.md`):** Complete 7-service Docker Compose stack with health checks, Nginx 2G upload proxy, env template (no real secrets), backup scripts, and installation docs.
- **Tests:** Added `tests/test_phase5.py` (3 tests). Verified 23/23 passing across Phases 1–5 with 0 warnings.

### Phase 4 — Professional Survey Features
- **Database (`db.py`):** Safe additive SQLite schema v4 migration (auto pre-v4 backup) adding `ground_control_points`, `survey_comparisons`, and `survey_reports` with indexes.
- **GCP & Accuracy (`survey_accuracy.py`):** Added CSV & ODM `gcp_list.txt` import/export (including image pixel marks), GeoJSON export, `pyproj` WGS84 projection, exact RMSE (X/Y/XY/Z/3D) + ASPRS NSSDA 95% confidence metrics, and honest accuracy tier separation (`unverified_estimated`, `gcp_fit_only`, `independently_verified_checkpoints`).
- **Survey Comparison (`survey_comparison.py`):** Strict CRS-aligned multi-date DEM differencing (refuses zero overlap), cut/fill/net volume change, thresholded changed area stats, and diverging blue/white/red RGBA overlay PNG rendering.
- **Branded Reports (`report_generator.py`):** Self-contained print-ready HTML survey report pulling strictly live project, image, task, asset, measurement, GCP RMSE, comparison, limitations, branding/logo, and signature data; optional ReportLab PDF endpoint.
- **Blueprint & UI (`survey_routes.py`, `gcp.html`, `compare.html`, `reports.html`, `base.html`):** Added `/gcp`, `/compare` (with interactive swipe slider), and `/reports` pages and full REST APIs with CSRF and ownership checks.
- **Tests:** Added `tests/test_phase4.py` (3 analytical & HTTP integration tests). Verified 20/20 passing across Phases 1–4 with 0 warnings.

### Phase 3 — 3D Reconstruction & Point Cloud Viewers
- **3D Mesh Engine (`mesh_processor.py`):** Added strict inspection & parsing for OBJ, PLY (ASCII & binary_little_endian), GLB, and GLTF (real vertex/face/UV/normal counts, bounding box, surface area), plus pure-Python conversions (`OBJ ↔ PLY`, `OBJ/PLY → spec-compliant glTF 2.0 binary .glb` with computed normals).
- **Point Cloud Engine (`pointcloud_processor.py`):** Added binary LAS 1.0–1.4 header & point reader (formats 0–3, 6–8, RGB, ASPRS classes, GeoKey VLR CRS extraction), LAZ compressed header inspection (honestly requires `laspy[lazrs]` to stream points), PLY/XYZ point readers, stride decimation, server-side 3D bbox clipping, compact `AMPC` binary streaming format for GPU WebGL, and PLY/XYZ exports.
- **Phase 3 Blueprint (`viewer3d_routes.py`, `app.py`):** Added `/3d-models`, `/point-clouds`, mesh import/stats/data/preview-GLB/export APIs, and point cloud import/stats/stream(`bin|json`)/export APIs.
- **Offline GPU WebGL Viewers (`mesh_viewer.html`, `mesh_viewer.js`, `pointcloud_viewer.html`, `pointcloud_viewer.js`):** Built self-contained zero-CDN WebGL viewers supporting orbit/pan/zoom/fullscreen, shaded/wireframe/normals mesh modes, RGB/Elevation/ASPRS Classification point cloud coloring, point size, density budget (`10k–200k`), Z clipping box, and double-click 3D coordinate/distance/ΔZ inspection. Clearly separated `/3d-viewer` (Live Drone 3D Flight Path) from photogrammetric 3D Models & Point Clouds.
- **Tests:** Added `tests/test_phase3.py` (3 comprehensive unit & HTTP tests). Verified 17/17 passing across Phases 1–3 with 0 warnings.

### Phase 2 — Advanced GIS & Surveying Workspace
- **Database (`db.py`):** Safe additive SQLite schema v3 migration (auto pre-v3 backup) extending `measurements` with distance/height/cut-fill-net volume/reference plane columns and adding `annotations`, `gis_layers`, and `contour_sets`.
- **Terrain Analysis (`terrain_analysis.py`):** Implemented real DEM grid reader (`rasterio` primary + strict Pillow GeoTIFF tag fallback rejecting non-georeferenced TIFFs), bilinear elevation sampling, 2-point height/slope diff, elevation profile with 3D terrain distance & CSV export, metric UTM cut-and-fill volume (`plane`, `lowest_point`, `mean_boundary`, `best_fit_plane`), slope/aspect/TRI roughness derivatives, georeferenced RGBA overlay PNG renderer, and pure-NumPy marching-squares contour extractor.
- **GIS Import/Export (`gis_io.py`):** Pure-Python exports for GeoJSON, KML 2.2, KMZ, AutoCAD DXF (with Z elevations), ESRI Shapefile ZIP (`.shp`/`.shx`/`.dbf`/`.prj`), and CSV; safe imports for GeoJSON, KML, and KMZ (blocks XML DOCTYPE/ENTITY); honest format matrix (`/api/formats`).
- **GIS Routes (`gis_routes.py`, `app.py`):** Added `/terrain` & `/terrain/<pid>`, `/api/geo/utm`, `/api/projects/<pid>/dems`, `/api/projects/<pid>/terrain/{summary,overlay,elevation,height,profile,volume,contours}`, typed measurement CRUD & multi-format exports, annotations CRUD, and GIS layer import/export. Updated `/api/projects/<pid>/import-dem` to validate and compute stats via `terrain_analysis` even when `rasterio` is absent.
- **UI Workspace (`map_viewer.html`, `map_workspace.js`, `terrain.html`, `measurements.html`, `base.html`, `style.css`):** Upgraded to 4-panel GIS workspace (layer/opacity/import panel, center Leaflet map with compass/fullscreen/WGS84+UTM readout/click-elevation/undo-redo, right survey tool & measurements/annotations manager, collapsible pure-SVG elevation profile linked to map cursor).
- **Tests:** Added `tests/test_phase2.py` (5 analytical & HTTP integration tests). Updated Phase 1 backup filename assertion to match `LATEST_SCHEMA_VERSION`.

### Phase 1 — Core Photogrammetry, Uploads & Security Foundation
- **Security (`security.py`, `app.py`):** Added session CSRF protection across state-changing forms & APIs (token-auth `/api/drone/push` exempt), security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`), sliding-window rate limiting on auth & telemetry push, path traversal guards, audit logging (`audit_logs`), and authenticated private media routes (`/media/uploads/*`, `/media/tiles/*`, `/media/ortho-tiles/*`, `/api/assets/<id>/download`).
- **Database (`db.py`):** Safe additive SQLite schema v2 migration with automatic pre-migration backup (`database/backups/`), WAL mode, and new tables (`processing_nodes`, `processing_tasks`, `task_logs`, `project_assets`, `audit_logs`, `upload_sessions`). Preserved all existing user/project/image/measurement records.
- **Image Upload & Metadata (`image_metadata.py`, `app.py`):** Added real magic-byte/header validation, SHA-256 deduplication, EXIF DMS→decimal WGS84 GPS & camera extraction, OpenCV/NumPy Laplacian blur + over/underexposure + contrast triage scoring, resumable chunked upload API (`/api/uploads/init`, `/chunk`, `/complete`, `/status`), drag-and-drop & folder upload UI, retry button, and pre-processing Leaflet GPS footprint map.
- **Photogrammetry Engine (`processing_config.py`, `nodeodm_client.py`, `odm_processor.py`, `task_queue.py`, `pipeline.py`):** Added validated ODM flag catalog, 7 presets (`fast`, `standard`, `high_accuracy`, `high_resolution`, `3d_reconstruction`, `agricultural`, `custom`), NodeODM HTTP API client, isolated per-task Docker ODM directories (`task_<id>/`), real stage parsing (zero fabricated percentages/ETAs), persistent FIFO background queue, live log streaming (`task_logs`), cooperative cancellation, retry cloning, zip-slip protection, and node health management (`/processing`, `/api/nodes/*`).
- **Raster & Elevation (`raster_processor.py`, `generate_tiles.py`):** Added atomic XYZ tile generation, truthful library capability reporting, GeoTIFF inspection/GSD estimation, external DSM/DTM import endpoint (`/api/projects/<pid>/import-dem`), pure-NumPy hillshade & elevation colorization, and colorized/hillshade DEM tile generation (requires `rasterio` + `mercantile` at runtime).
- **Geodesic Measurements (`geo_utils.py`):** Server-side WGS84 ellipsoidal area & perimeter recomputation on `/save-measurement/<pid>` (never trusts client-submitted area).
- **UI/UX:** Rebuilt templates & `static/css/style.css` into a responsive light/dark aerospace interface with collapsible sidebar, tabbed project workspace, live task log console, and updated `live.js` with CSRF headers. Preserved all existing routes & `DroneHub` live telemetry.
- **Tests:** Added `tests/test_phase1.py` covering migrations, geodesic math, EXIF/quality, ODM presets/stage parsing, NodeODM protocol, hillshade/colorizer, path/zip-slip safety, CSRF/auth/isolation, chunked uploads, task lifecycle, and live drone telemetry.

### Phase 0 — Project Audit
- Audited complete baseline repository (26 files) and runtime environment.
- Added `FEATURES_AUDIT.md`, `DEVELOPMENT_ROADMAP.md`, `ARCHITECTURE.md`, `THIRD_PARTY_LICENSES.md`, and `TASK_TRACKER.md`.
- Initialized Git baseline on `main` (`af2ee33`) and created `dev/platform-upgrade`.

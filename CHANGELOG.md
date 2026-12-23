# Changelog

## Unreleased — `dev/platform-upgrade`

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

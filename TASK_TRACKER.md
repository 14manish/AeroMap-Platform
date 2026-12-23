# AeroMap AI — Task Tracker

**Last Updated:** 2026-12-23  
**Current Branch:** `dev/platform-upgrade` (untouched baseline on `main`: `af2ee33`)

| Phase | Module / Task | Status | Notes |
|---|---|---|---|
| Phase 0 | Full repository & environment audit | Done | 26 files audited; Python 3.14.6, missing 5 req packages noted |
| Phase 0 | `FEATURES_AUDIT.md`, `DEVELOPMENT_ROADMAP.md`, `ARCHITECTURE.md`, `THIRD_PARTY_LICENSES.md` | Done | Committed on `dev/platform-upgrade` (`f770aba`) |
| Phase 0 | Git baseline & `dev/platform-upgrade` branch | Done | Baseline untouched on `main` |
| Phase 1 | Security foundation (CSRF, headers, auth media, rate limit, audit log) | Done | `security.py` + authenticated `/media/*` routes |
| Phase 1 | Additive SQLite schema v2 + auto-backup | Done | `db.py` (`processing_nodes`, `processing_tasks`, `task_logs`, `project_assets`, `audit_logs`, `upload_sessions`) |
| Phase 1 | Image validation, EXIF DMS→decimal, SHA-256 dedup, quality checks | Done | `image_metadata.py` (Pillow + OpenCV/NumPy) |
| Phase 1 | Resumable / chunked / drag-drop / folder uploads + GPS map | Done | `/api/uploads/*` + Leaflet pre-processing map |
| Phase 1 | ODM option catalog & 7 presets | Done | `processing_config.py` (strict validation, no shell injection) |
| Phase 1 | NodeODM HTTP API client | Done | `nodeodm_client.py` (verified against local HTTP stub) |
| Phase 1 | Multi-task isolated Docker ODM + real stage/log parser | Done | `odm_processor.py` (isolated `task_<id>/`, no fake %) |
| Phase 1 | Persistent background FIFO queue, cancel, retry, recovery | Done | `task_queue.py` + compatible `pipeline.py` wrapper |
| Phase 1 | GeoTIFF inspector, DSM/DTM colorized tiles & hillshade | Done | `raster_processor.py` + atomic `generate_tiles.py` (runtime requires `rasterio`/`mercantile` for GeoTIFF I/O) |
| Phase 1 | Server-side geodesic area/perimeter verification | Done | `geo_utils.py` (`pyproj` WGS84 ellipsoidal math) |
| Phase 1 | Enterprise UI shell (sidebar, dark/light, dashboard, project tabs, processing page) | Done | Updated CSS, `app.js`, templates, CSRF in `live.js` |
| Phase 1 | Phase 1 `pytest` suite | Done | Run & recorded in `TEST_REPORT.md` |
| Phase 2 | Advanced 2D GIS workspace, distance/height/volume, contours, profile, terrain | Next | Ready to begin |
| Phase 3 | Three.js 3D mesh viewer & Potree point cloud viewer | Planned | After Phase 2 |
| Phase 4 | GCP, accuracy/RMSE, survey comparison, full PDF reports | Planned | After Phase 3 |
| Phase 5 | PostgreSQL/PostGIS, MinIO, Celery/Redis, WebSockets, RBAC, Docker Compose | Planned | After Phase 4 |
| Phase 6 | AI object/change detection & grounded survey assistant | Planned | After Phase 5 |
| Phase 7 | Multispectral, thermal & enhanced live drone/GCS | Planned | After Phase 6 |
| Phase 8 | Full QA, benchmarking, SBOM & final docs | Planned | After Phase 7 |

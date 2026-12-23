# AeroMap AI — Task Tracker

**Last Updated:** 2026-12-23  
**Current Branch:** `dev/platform-upgrade` (baseline committed on `main`)

| Phase | Module / Task | Status | Notes |
|---|---|---|---|
| Phase 0 | Full repository & environment audit | Done | 26 files audited; Python 3.14.6, missing 5 req packages noted |
| Phase 0 | `FEATURES_AUDIT.md` | Done | Full comparison vs WebODM + security/gap audit |
| Phase 0 | `DEVELOPMENT_ROADMAP.md` | Done | Phases 0–8 with acceptance criteria |
| Phase 0 | `ARCHITECTURE.md` | Done | Target incremental architecture |
| Phase 0 | `THIRD_PARTY_LICENSES.md` | Done | Existing & planned dependency license inventory |
| Phase 0 | Git baseline & `dev/platform-upgrade` branch | Done | Untouched baseline preserved |
| Phase 1 | Dependency verification & installation check | In Progress | Check pip wheels on Python 3.14.6 |
| Phase 1 | Security foundation (CSRF, headers, auth media, audit log) | Pending | `security.py` + `app.py` |
| Phase 1 | Additive SQLite schema upgrade + auto-backup | Pending | `db.py` (`processing_nodes`, `processing_tasks`, `task_logs`, `project_assets`, `audit_logs`, extended `projects` & `project_images`) |
| Phase 1 | Image validation, EXIF DMS→decimal, SHA-256 dedup, quality AI | Pending | `image_metadata.py` (OpenCV + NumPy + Pillow) |
| Phase 1 | Resumable / chunked / drag-drop / folder uploads + GPS map | Pending | `/api/uploads/*` + UI |
| Phase 1 | ODM option catalog & 7 presets | Pending | `processing_config.py` |
| Phase 1 | NodeODM HTTP API client | Pending | `nodeodm_client.py` |
| Phase 1 | Multi-task isolated Docker ODM + real stage/log parser | Pending | `odm_processor.py` |
| Phase 1 | Persistent background FIFO queue, cancel, retry, recovery | Pending | `task_queue.py` / `pipeline.py` |
| Phase 1 | GeoTIFF inspector, DSM/DTM colorized tiles & hillshade | Pending | `raster_processor.py` + `generate_tiles.py` |
| Phase 1 | Server-side geodesic area verification | Pending | `geo_utils.py` (`pyproj` / `shapely`) |
| Phase 1 | Enterprise UI shell (sidebar, dark/light, dashboard, project, logs) | Pending | CSS + Jinja templates + JS |
| Phase 1 | Comprehensive `pytest` test suite & verification | Pending | `tests/` |
| Phase 2 | Advanced 2D GIS workspace, distance/height/volume, contours, profile, terrain | Planned | After Phase 1 |
| Phase 3 | Three.js 3D mesh viewer & Potree point cloud viewer | Planned | After Phase 2 |
| Phase 4 | GCP, accuracy/RMSE, survey comparison, full PDF reports | Planned | After Phase 3 |
| Phase 5 | PostgreSQL/PostGIS, MinIO, Celery/Redis, WebSockets, RBAC, Docker Compose | Planned | After Phase 4 |
| Phase 6 | AI object/change detection & grounded survey assistant | Planned | After Phase 5 |
| Phase 7 | Multispectral, thermal & enhanced live drone/GCS | Planned | After Phase 6 |
| Phase 8 | Full QA, benchmarking, SBOM & final docs | Planned | After Phase 7 |

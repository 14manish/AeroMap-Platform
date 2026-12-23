# AeroMap AI — System Architecture

## 1. Design Principles
- **Incremental evolution:** Preserve existing Flask routes, SQLite data, reporting, and `DroneHub` live telemetry without destructive rewrites.
- **Real processing only:** Every orthomosaic, DSM, DTM, metric, log line, and progress stage comes from real files, ODM/NodeODM execution, or verified geospatial math. Never fabricate percentages, ETAs, NDVI from RGB, or measurements.
- **Project-level isolation:** Processing tasks run in isolated `odm_datasets/project_<pid>/task_<tid>/` directories; multiple tasks and parameter presets coexist per project.
- **Authenticated media access:** Private uploaded images, GeoTIFFs, DSM/DTM rasters, tiles, and reports are served behind authenticated ownership checks (never exposed via unauthenticated `/static/` paths).
- **Decoupled live telemetry:** `drone_live.py` runs independently of photogrammetry workers.

## 2. Phase 1 Architecture

```
                         Browser (Light/Dark Enterprise UI)
    ┌────────────────────────────────────────────────────────────────────┐
    │ Dashboard │ Projects │ Uploader (Chunked/DnD/GPS) │ Map │ Live │3D │
    └──────────────────────────────────┬─────────────────────────────────┘
                                       │ HTTP + CSRF + Session
                                       ▼
                        Flask Application (app.py)
     ├── security.py          (CSRF, security headers, auth helpers, audit log)
     ├── db.py                (SQLite + idempotent migrations + pre-backup)
     ├── image_metadata.py    (magic bytes, EXIF DMS->deg, SHA-256, blur/exposure)
     ├── geo_utils.py         (pyproj/shapely geodesic & UTM area/distance math)
     ├── processing_config.py (validated ODM flag catalog + 7 survey presets)
     ├── nodeodm_client.py    (NodeODM HTTP API client)
     ├── odm_processor.py     (Docker ODM runner + real stdout stage parser)
     ├── task_queue.py        (persistent FIFO queue, concurrency, cancel/retry)
     ├── raster_processor.py  (GeoTIFF inspector, DSM/DTM color+hillshade, stats)
     ├── generate_tiles.py    (XYZ PNG tile generator, alpha & nodata aware)
     └── drone_live.py        (simulator | MAVLink | HTTP push | browser GPS)
```

## 3. Data Model (Phase 1 Additive Schema)

- `users` — accounts (Phase 5 adds `roles`, `organizations`, RBAC permissions).
- `projects` — project metadata, client, survey date, drone/camera, CRS, boundary GeoJSON, archived flag, owner.
- `project_images` — uploaded files, original name, SHA-256 hash, size, dimensions, WGS84 GPS (`lat`, `lon`, `alt`), camera make/model, capture time, quality/blur/exposure metrics, duplicate flag, EXIF JSON.
- `processing_nodes` — local Docker ODM node + optional remote NodeODM endpoints (URL, token, status, max concurrency, last check).
- `processing_tasks` — per-run tasks per project (name, preset, backend, node_id, options JSON, status, real stage, progress_pct nullable, engine_task_id, started/completed/error, output dir).
- `task_logs` — persisted real log lines emitted by ODM/NodeODM/tile/raster stages.
- `project_assets` — registered real outputs (`orthomosaic`, `dsm`, `dtm`, `hillshade_dsm`, `hillshade_dtm`, `point_cloud`, `mesh`, `report`) with CRS, bounds, GSD, dimensions, band count, dtype, stats JSON, and tile metadata.
- `measurements` — saved plot/survey measurements with server-verified area and coordinates.
- `audit_logs` — security/operational events (logins, uploads, task lifecycle, deletes).

## 4. Processing Task State Machine

```
Queued ──► Preparing ──► Running (ODM / NodeODM) ──► Post-Processing (Assets / Tiles) ──► Completed
   │            │                    │                             │
   ▼            ▼                    ▼                             ▼
Cancelled    Failed ◄────────────────┴─────────────────────────────┘
                │
                └──► (Retry) ──► Queued
```

- On server restart, any task left in `Preparing` / `Running` / `Post-Processing` is truthfully marked `Failed` (or re-attached if linked to a live NodeODM `engine_task_id` in Phase 5).
- `progress_pct` is stored as `NULL` whenever the underlying engine does not report a trustworthy numeric percentage (never fabricated).

## 5. Target Production Architecture (Phase 5+)

- Nginx reverse proxy + TLS
- React/TypeScript/Vite frontend OR evolved Flask + WebSocket client
- Backend API + Celery workers + Redis broker
- PostgreSQL + PostGIS (spatial indexes)
- MinIO object storage
- NodeODM processing pool (auto-selected by health & capacity)
- TiTiler dynamic COG tile server
- Docker Compose orchestration

# AeroMap AI — Phase 0 Features & Technical Audit

**Audit Date:** 2026-12-23  
**Audited Path:** `c:\Users\manish\Downloads\aeromap-ai-main\aeromap-ai-main`  
**Reference Project:** [Anish091718/aeromap-ai](https://github.com/Anish091718/aeromap-ai)  
**Functional Reference:** [WebODM](https://github.com/WebODM/WebODM) ([docs.webodm.org](https://docs.webodm.org/))

> **Honesty & Status Legend:**
> - **Implemented & Working** — Code exists and functions as intended (subject to runtime deps noted below).
> - **Partial** — Code exists but lacks major functionality, validation, or reliability.
> - **Stub / Misleading** — Exists in name/UI but does not perform the professional photogrammetry/GIS capability.
> - **Missing** — Not present in the repository.

---

## 1. Existing Repository Snapshot

- **Total source files:** 26 (no `.git` directory, no `LICENSE` file, no tests, no Dockerfile/docker-compose).
- **Primary backend:** Flask 3.x (`app.py`, ~700 logical lines), SQLite (`db.py`), Python threading (`pipeline.py`), Docker ODM CLI wrapper (`odm_processor.py`), `rasterio`/`mercantile` XYZ tile generator (`generate_tiles.py`), PIL EXIF reader (`gps_reader.py`), MAVLink/HTTP/browser/simulator telemetry hub (`drone_live.py`).
- **Primary frontend:** 14 Jinja2 HTML templates, 1 CSS file (`static/css/style.css`, 90 lines), 2 vanilla JS files (`live.js`, `view3d.js`). External CDNs: Leaflet 1.9.4, Leaflet.Draw 1.0.4, Esri World Imagery, OpenStreetMap.
- **Syntax check:** All 8 Python modules pass `python -m py_compile` cleanly (exit code 0).
- **Environment check (Windows, Python 3.14.6, 16 CPUs, Docker CLI 29.5.3 installed; daemon unreachable in sandbox):**
  - **Already installed:** `Flask 3.1.3`, `Werkzeug 3.1.8`, `SQLAlchemy 2.0.51`, `alembic 1.18.5`, `GeoAlchemy2 0.20.0`, `fastapi 0.139.0`, `celery 5.6.3`, `redis 8.0.1`, `boto3 1.43.58`, `numpy 2.5.1`, `scipy 1.18.1`, `opencv-python 5.0.0.93`, `pillow 12.3.0`, `pyproj 3.7.2`, `shapely 2.1.2`, `pyserial 3.5`, `pytest 9.1.1`, `httpx 0.28.1`, `bcrypt 5.0.0`, `cryptography 49.0.0`.
  - **Missing from current Python environment (required by existing `requirements.txt`):** `rasterio`, `mercantile`, `reportlab`, `openpyxl`, `pymavlink`.
  - **Note:** Because `rasterio`, `reportlab`, `openpyxl`, and `mercantile` are missing, `app.py` cannot start in this environment until dependencies are installed in a virtualenv (and wheel compatibility with Python 3.14 must be verified).

---

## 2. Existing Architecture

```
Browser (Jinja2 + Leaflet CDN + Canvas 2D)
   │ HTTP / Form POST / 1s Polling
   ▼
Flask (app.py) ──► SQLite (database/users.db: users, projects, project_images, measurements)
   ├──► pipeline.py (in-memory set + daemon threads)
   │       ├──► odm_processor.py (docker run opendronemap/odm:latest)
   │       └──► generate_tiles.py (rasterio + mercantile -> static/orthomosaic/project_X/tiles/)
   ├──► gps_reader.py (PIL raw EXIF -> printed to stdout, NOT stored)
   └──► drone_live.py (in-memory DroneHub per user: simulator | mavlink | http | browser)
```

---

## 3. Feature Inventory & Comparison Against WebODM

| # | Module / Capability | Existing AeroMap AI | WebODM Equivalent | Status | Gap Summary |
|---|---|---|---|---|---|
| 1 | **Authentication & Users** | Signup/login/logout, Werkzeug password hash, session cookie | User accounts, permissions, organizations, groups, JWT/token API | **Partial** | No RBAC, no org isolation, no CSRF, no refresh tokens, GET `/logout`, no rate limiting |
| 2 | **Dashboard** | 4 KPI cards (projects, images, completed, measurements) + 5 recent projects | Project list with task status, progress, thumbnails, search/sort | **Partial** | Missing processing/failed counts, area, storage, node status, CPU/RAM/GPU, notifications, drone status, search/filter |
| 3 | **Project Management** | Create, view, list, delete project (name, location, description, owner) | Projects with multi-task history, duplicate, edit, delete, permissions, thumbnails | **Partial** | Missing edit, client/survey date/drone/camera/CRS/boundary fields, multi-task per project, duplicate, archive, share, thumbnails, storage stats |
| 4 | **Image Upload & Management** | Basic `<input type="file" multiple>`, delete, lazy thumbnails, legacy `/upload` | Drag-and-drop, folder upload, progress, large uploads, GCP file upload, validation | **Partial** | No drag-and-drop, folder upload, resumable/chunked upload, retry, SHA-256 dedup, EXIF persistence, DMS->decimal GPS, map preview, quality checks |
| 5 | **Photogrammetry Engine** | Docker `opendronemap/odm:latest` CLI, hardcoded `ODM_EXTRA_ARGS=[]` | NodeODM/ClusterODM multi-node, full ODM options, presets, live logs, cancel/restart, queue | **Partial** | No NodeODM, no configurable options/presets, wipes previous run, no log persistence, no cancel/retry/queue, fabricated progress (10%->60%) |
| 6 | **Orthomosaic** | Copies `odm_orthophoto.tif`, builds XYZ PNG tiles (zoom 14–20), upload ready `.tif`, download | Orthophoto GeoTIFF/COG, dynamic tile server, opacity, download, bounds | **Partial** | Only `uint8` RGB GeoTIFFs; no COG, no GDAL/raster metadata inspection (GSD/CRS/size), no dynamic tiling |
| 7 | **DSM (Digital Surface Model)** | Not extracted or visualized | Full DSM generation, color ramp, hillshade, elevation stats, download | **Missing** | Need ODM DSM extraction, GeoTIFF validation, colorized tiles, legend, click elevation |
| 8 | **DTM (Digital Terrain Model)** | Not extracted or visualized | Full DTM generation, ground classification, hillshade, download | **Missing** | Need ODM `--dtm` option, extraction, terrain tiles, limitations notice |
| 9 | **3D Textured Model Viewer** | `view3d.js` draws **drone flight path** on 2D Canvas | Three.js/WebGL textured mesh viewer (OBJ/GLB/GLTF/PLY) | **Stub / Misleading** | Must clearly separate flight-path 3D from actual photogrammetric 3D mesh viewer (Three.js) |
| 10 | **Point Cloud Viewer** | None | Potree WebGL viewer (LAS/LAZ/EPT, RGB/elev/class, clipping, measure) | **Missing** | Need ODM LAZ extraction + Potree/WebGL streaming viewer |
| 11 | **2D Mapping Workspace** | Leaflet + Esri/OSM + orthomosaic overlay + polygon/rect draw | Multi-layer GIS workspace (ortho, DSM, DTM, contours, GCP, cameras, opacity, basemaps) | **Partial** | Missing opacity, layer manager, coordinates readout, fullscreen, line/point/edit/delete, undo/redo, offline fallback |
| 12 | **Survey & Measurement** | Polygon/rectangle geodesic area (`L.GeometryUtil`), save/delete, PDF/Excel export | Distance, area, volume (cut/fill, stockpile), height, elevation profile | **Partial** | Client-computed area trusted verbatim (not server-verified); missing distance, perimeter, height, volume, edit/rename/notes, GeoJSON export |
| 13 | **Contour Lines** | None | Export & view contours (intervals, elevation labels, DXF/SHP/GeoJSON) | **Missing** | Need DSM/DTM contour generation (configurable intervals + exports) |
| 14 | **Elevation Profile** | None | Interactive line profile along DSM/DTM | **Missing** | Need transect sampling, gain/loss/slope stats, linked chart, CSV/PDF export |
| 15 | **GCP & Accuracy Assessment** | None | GCP file upload, GCP editor/image marker, accuracy/RMSE report | **Missing** | Need GCP CRUD, import, checkpoint RMSE, accuracy report |
| 16 | **Terrain Analysis** | None | Slope, aspect, hillshade, roughness, surface diff | **Missing** | Need raster analysis endpoints via Rasterio/GDAL/NumPy |
| 17 | **Multispectral & Thermal** | None | Multispectral presets, NDVI/NDRE/GNDVI/SAVI/VARI, thermal colormaps | **Missing** | Need band validation (never fake NDVI from RGB), radiometric thermal guards |
| 18 | **Survey Comparison** | None | Side-by-side / swipe comparison, elevation & volume diff | **Missing** | Need multi-date task comparison, CRS alignment checks, swipe viewer |
| 19 | **AI Intelligence** | None | Plugins/extensions (external) | **Missing** | Need image quality AI (blur/exposure/dup) in Phase 1/6, object/change detection & grounded assistant in Phase 6 |
| 20 | **Live Drone Monitoring** | `drone_live.py` (simulator, MAVLink, HTTP push, browser GPS), live Leaflet map, GeoJSON download | Not in WebODM (differentiator!) | **Implemented & Working** | Strong existing feature — preserve! Future: telemetry DB recording, WebSocket push, coverage overlay, SITL guide, token rotation |
| 21 | **Reports & Export** | Basic ReportLab PDF table & OpenPyXL Excel of area measurements | Processing PDF quality report, GeoTIFF/LAZ/OBJ/DXF/SHP/KML exports | **Partial** | Missing survey branding, maps/previews, GSD/stats/GCP/limitations, centralized GIS export manager |
| 22 | **Processing Node Mgmt** | Single local Docker CLI | NodeODM / ClusterODM multi-node management, health, concurrency | **Missing** | Need NodeODM HTTP client, node registry, health checks, auto-selection |
| 23 | **Database & Storage** | SQLite (4 tables), local `static/uploads` & `static/orthomosaic` | PostgreSQL + PostGIS, task asset storage | **Partial** | SQLite good for local dev; Phase 5 migrates to PostgreSQL/PostGIS + MinIO + Alembic |
| 24 | **API & Documentation** | Mixed HTML + 6 JSON routes (`/status`, `/api/measurements`, `/api/drone/*`) | Full DRF REST API + OpenAPI/Swagger | **Partial** | Need versioned REST `/api/v1/*`, validation, consistent errors, OpenAPI docs, WebSockets |
| 25 | **Deployment & Offline** | `setup.bat`, `run.bat` | Docker Compose (web, worker, db, redis, nodeodm) | **Missing** | Need Dockerfiles, `docker-compose.yml`, `.env.example`, Linux/Windows guides, local static vendor assets |
| 26 | **Testing & QA** | None | Automated test suite | **Missing** | Need `pytest` suite covering DB, auth, uploads, EXIF, ODM/NodeODM, GIS math, APIs |

---

## 4. Technical Problems & Security Issues Found

| Severity | Area | Finding | Impact |
|---|---|---|---|
| **CRITICAL** | Auth / CSRF | Zero CSRF protection on all state-changing POST forms and API routes. | Cross-site request forgery can delete projects, images, measurements, or trigger ODM jobs. |
| **HIGH** | Access Control | `UPLOAD_FOLDER = static/uploads` and `ORTHO_ROOT = static/orthomosaic`. Flask serves `/static/*` without auth or ownership check. | Any user or unauthenticated visitor knowing a filename/URL can access another user's private images/orthomosaics. |
| **HIGH** | Upload Security | Only file extension checked (`safe_upload_name`). `upload_ortho` overwrites `orthomosaic.tif` before validating it is a valid GeoTIFF. | Malicious/corrupt files or non-georeferenced TIFFs can be stored and break processing or crash Pillow/rasterio. |
| **HIGH** | Dependencies | `rasterio`, `mercantile`, `reportlab`, `openpyxl`, `pymavlink` are missing in the current Python 3.14.6 env. | Application cannot start until installed; Python 3.14 wheel compatibility must be checked. |
| **HIGH** | Progress Integrity | `pipeline.py` sets hardcoded progress `10%` during ODM and jumps to `60%` after exit. | Violates real-progress requirement; hides actual ODM stage and failures from users. |
| **MEDIUM** | Data Loss Risk | `odm_processor.py` runs `shutil.rmtree(root)` on every run. `delete_project` doesn't stop running threads first. | Overwrites previous results; prevents multi-configuration runs; race condition on delete during processing. |
| **MEDIUM** | Integrity | `/save-measurement/<pid>` trusts client-supplied `area_sqm` without server-side verification. | Clients can submit fabricated or inaccurate areas. |
| **MEDIUM** | EXIF / Metadata | `gps_reader.py` returns raw EXIF rational tuples and `app.py` only `print()`s them; nothing saved in DB. | Cannot display image locations on map, camera info, or validate missing GPS before processing. |
| **MEDIUM** | Auth Hygiene | `/logout` uses HTTP GET; no security headers (`X-Content-Type-Options`, `X-Frame-Options`, etc.); no rate limiting on login/signup/telemetry push; `drone_token` cannot be revoked/rotated independently of `SECRET_KEY`. | Weakens production security posture. |
| **MEDIUM** | Tiler Limitations | `generate_tiles.py` rejects non-`uint8` GeoTIFFs, runs single-threaded, and cannot generate DSM/DTM colorized or hillshade tiles. | Blocks multispectral, thermal, and float32 elevation visualization. |
| **MEDIUM** | Offline Fragility | Leaflet, Leaflet.Draw, Esri, and OSM are loaded directly from external CDNs. | Map viewer and live drone page break completely without internet. |
| **LOW** | Hygiene | `templates/public.html` is unused; no `.git` history; no `LICENSE` file; `app.py` has excessive blank lines and mixes HTML/JSON/processing/reporting logic. | Maintainability and commercial licensing risk. |

---

## 5. Reusable Components to Preserve

- `drone_live.py` — Cleanly designed, well-validated `DroneHub` (simulator, MAVLink, HTTP push, browser GPS). Preserve and extend!
- `static/js/live.js` — Working live telemetry UI. Preserve and enhance.
- `generate_tiles.py` — Solid core XYZ tile reprojection logic. Extend for DSM/DTM/hillshade and atomic output.
- `db.py` safe migration pattern — Non-destructive SQLite schema upgrade approach. Extend cleanly.
- Existing HTML routes and URLs (`/dashboard`, `/projects`, `/project/<id>`, `/map-viewer`, `/live`, `/3d-viewer`, `/measurements/<id>`, `/export-measurements/...`, `/api/drone/*`) — Preserve backward compatibility!

---

## 6. Unnecessary / Redundant Items

- `templates/public.html` — Unused duplicate layout template (keep deprecated or remove safely after checking references).
- Excessive vertical blank lines in `app.py` — Will modularize cleanly into Flask Blueprints without breaking routes.
- Avoid pulling duplicate mapping libraries (stick to Leaflet now, evaluate MapLibre/CesiumJS in Phase 2/3 when justified).

---

## 7. Licensing & Commercial Readiness Note

- **Existing repository (`Anish091718/aeromap-ai`)**: **No LICENSE file found** in the local checkout. Permission to modify/redistribute commercially must be confirmed with the copyright holder.
- **OpenDroneMap / NodeODM**: Licensed under **AGPL-3.0**. Running ODM/NodeODM as an external service/container carries copyleft obligations when distributing or offering modified code over a network — consult legal counsel before proprietary commercial redistribution.
- Full dependency audit maintained in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

---

## 8. Database Migration Strategy (SQLite → Production)

1. **Phases 1–4 (Safe SQLite Evolution):**
   - Keep `database/users.db` fully intact with zero data deletion.
   - Use idempotent, additive schema migrations (`CREATE TABLE IF NOT EXISTS` + `ALTER TABLE ... ADD COLUMN` guarded by `PRAGMA table_info`).
   - Add automated backup before running schema migrations when an existing DB is detected.
   - New tables: `processing_nodes`, `processing_tasks`, `task_logs`, `project_assets`, `audit_logs`, (later phases: `gcps`, `annotations`, `comparisons`, `ai_results`, `flight_logs`, `reports`, `notifications`).
2. **Phase 5 (PostgreSQL + PostGIS Migration):**
   - Introduce SQLAlchemy ORM models + Alembic migrations supporting both SQLite (local/dev) and PostgreSQL/PostGIS (production).
   - Provide a tested CLI script (`scripts/migrate_sqlite_to_pg.py`) that copies all tables, verifies row counts and foreign keys, converts GeoJSON columns to PostGIS geometry with spatial indexes, and leaves the original SQLite database untouched as backup.

---

## 9. Recommended Target Architecture

- **Backend (incremental evolution, zero unnecessary rewrite):** Flask app factory + modular Blueprints (`auth`, `projects`, `uploads`, `tasks`, `nodes`, `assets`, `gis`, `measurements`, `telemetry`, `reports`, `admin`) + service layer (`image_metadata`, `processing_config`, `odm_processor`, `nodeodm_client`, `task_queue`, `raster_processor`, `geo_measure`, `security`). Later phases layer in Celery/Redis, PostgreSQL/PostGIS, MinIO, TiTiler, and FastAPI/OpenAPI where appropriate.
- **Frontend:** Upgrade templates with a cohesive, aerospace/geospatial light+dark design system, collapsible sidebar, full-screen mapping workspace, drag-and-drop resumable uploader, real-time log console, and (in Phases 2–3) Three.js mesh viewer + Potree point cloud viewer.

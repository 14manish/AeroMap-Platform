# AeroMap AI — Development Roadmap

This roadmap upgrades AeroMap AI phase by phase from a compact Flask/SQLite prototype into a production-ready drone mapping, photogrammetry, GIS, 3D, AI, and live telemetry platform while **preserving all existing working functionality** and maintaining **zero fabricated data/results**.

---

## Phase 0 — Project Audit ✅ (Completed)
- Inspect complete codebase, runtime environment, dependencies, and Docker status.
- Document architecture, feature inventory, WebODM comparison, gaps, security issues, and licensing.
- Create `FEATURES_AUDIT.md`, `DEVELOPMENT_ROADMAP.md`, `TASK_TRACKER.md`, `THIRD_PARTY_LICENSES.md`, `ARCHITECTURE.md`.
- Initialize Git baseline commit and create `dev/platform-upgrade` branch.

**Acceptance Criteria:** All audit files written, baseline preserved in Git, syntax check passed, gaps and missing packages honestly documented.

---

## Phase 1 — Core Photogrammetry, Uploads & Security Foundation (Current)
**Goals:**
1. **Security & Foundation (`security.py`, `db.py`, `config.py`)**
   - CSRF protection on all state-changing forms and JSON endpoints (exempting token-authenticated `/api/drone/push`).
   - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
   - Authenticated media/asset serving endpoints (`/media/uploads/<pid>/<name>`, `/media/assets/<pid>/<asset_id>`, `/media/tiles/<pid>/<task_id>/<layer>/{z}/{x}/{y}.png`) enforcing ownership checks (with safe migration of templates away from raw `/static/uploads` leaks).
   - Safe additive SQLite migrations + automatic pre-migration backup.
   - New tables: `processing_nodes`, `processing_tasks`, `task_logs`, `project_assets`, `audit_logs`.
   - New columns on `projects` (client, survey_date, drone_model, camera_info, crs, archived, boundary_geojson, updated_at) and `project_images` (original_name, file_hash, file_size, width, height, lat, lon, alt, camera_make, camera_model, captured_at, exif_json, quality_score, blur_score, exposure_status, is_duplicate, uploaded_at).
2. **Professional Image Upload & Metadata (`image_metadata.py`)**
   - Magic-byte / real image decoding validation (JPEG, JPG, PNG, TIF/TIFF).
   - SHA-256 duplicate detection.
   - Real EXIF extraction (DMS → decimal WGS84 GPS, altitude, camera make/model, focal length, capture time, resolution, band/dtype inspection).
   - Real image quality metrics using OpenCV/NumPy (Laplacian blur variance, overexposure/underexposure pixel ratios, composite quality score with explicit thresholds).
   - Multi-file, drag-and-drop, folder upload, **chunked/resumable upload API** (`/api/uploads/init`, `/chunk`, `/complete`, `/status`), client retry on failure, upload progress bar.
   - Pre-processing map showing uploaded image GPS footprints.
3. **Photogrammetry Engine & Presets (`processing_config.py`, `odm_processor.py`, `nodeodm_client.py`, `task_queue.py`)**
   - Real validated ODM option catalog + 7 presets: `Fast Processing`, `Standard Mapping`, `High Accuracy Survey`, `High Resolution Mapping`, `3D Reconstruction`, `Agricultural Mapping`, `Custom Processing`.
   - Dual execution backends: **Local Docker ODM** and **NodeODM HTTP API** (`/task/new/init`, `/upload`, `/commit`, `/info`, `/output`, `/cancel`, `/restart`, `/download/all.zip`).
   - Multi-task per project — each task gets isolated `odm_datasets/project_<pid>/task_<tid>/` storage (no destructive overwrites!).
   - Background persistent FIFO processing queue with configurable concurrency, real stage & log parsing (stdout / NodeODM API persisted to `task_logs`), **NO fabricated progress percentages or fake ETAs**, cancellation, retry/restart, startup recovery.
4. **Orthomosaic, DSM, DTM & GeoTIFF Handling (`raster_processor.py`, `generate_tiles.py`)**
   - Auto-discover and register real ODM outputs (`orthomosaic`, `dsm`, `dtm`, `point_cloud`, `mesh`, `report`) into `project_assets`.
   - Real GeoTIFF validation & metadata inspection (CRS, bounds, GSD, dimensions, bands, dtype, nodata).
   - Atomic external GeoTIFF upload (validate before replacing).
   - Colorized **DSM/DTM** elevation tiles + **hillshade** generation + elevation statistics (`min`, `max`, `mean`, `std`, histogram) using NumPy + Rasterio (with graceful unavailability warning when `rasterio` is not installed).
   - Server-side **geodesic/projected area recomputation** on `/save-measurement/<pid>` using `pyproj` (fixing client-trust bug).
5. **UI/UX Upgrade (Phase 1 Scope)**
   - Enterprise-grade responsive layout (collapsible sidebar, light/dark theme toggle, clean aerospace/geospatial styling).
   - Enhanced Dashboard (real counts: projects, completed, processing, failed, images, storage, node status, system CPU/RAM, drone status, recent activity, search/filter).
   - Enhanced Project Management (create/edit/duplicate/archive/delete with confirmation, metadata fields, task history table, preset selector + advanced ODM options, live log viewer, cancel/retry controls).
   - Interactive image uploader with drag-and-drop, folder picker, chunked progress, retry, duplicate warning, quality badge, and pre-processing GPS map preview.
6. **Testing (`tests/`)**
   - Comprehensive `pytest` suite verifying migrations, CSRF, auth/isolation, EXIF DMS→decimal, blur/exposure/dup detection, chunked uploads, ODM parameter validation & presets, NodeODM HTTP protocol (local stub server), task queue/logs/cancel/retry/recovery, server-side area math, and GeoTIFF processing.

**Acceptance Criteria:**
- Existing auth, projects, measurements, exports, and live drone workflows remain 100% intact.
- All new tests pass with `pytest`.
- Zero fake progress bars, zero fabricated ETAs, zero mock ODM outputs.
- All limitations (e.g., missing `rasterio` wheel or Docker daemon offline) clearly surfaced in UI & API.

---

## Phase 2 — Advanced GIS & Surveying Workspace
- Multi-layer 2D GIS workspace (Layer manager: basemaps, orthomosaic, DSM, DTM, hillshade, contours, GCPs, image points, flight path, annotations, imported GeoJSON/KML).
- Opacity sliders, fullscreen, compass, scale bar, live lat/lon + projected coordinates, elevation-on-click, fit-to-extent, drawing tools, edit/delete, undo/redo.
- Distance (straight, multi-point, horizontal, terrain-following), Area (sqm, ha, acres, km², perimeter), Height & Elevation Difference, Volume (stockpile, excavation, cut-and-fill, custom reference plane).
- Contour line generation (0.5, 1, 2, 5, 10 m, custom) with GeoJSON/SHP/DXF/KML export.
- Elevation profile tool (DSM/DTM toggle, interactive chart, map-linked cursor, gain/loss/slope, CSV/PDF export).
- Terrain analysis (slope, aspect, hillshade, roughness, elevation classification).
- Centralized GIS Import/Export manager (GeoTIFF/COG, GeoJSON, KML/KMZ, SHP, DXF, GeoPackage, CSV, XLSX).

**Acceptance Criteria:** Measurements validated in projected CRS (UTM/local) against known geometric test fixtures; zero screen-pixel math; accurate round-trip GIS exports.

---

## Phase 3 — 3D Reconstruction & Point Cloud Viewers
- Actual photogrammetric 3D textured mesh viewer (**Three.js** + OrbitControls, wireframe/texture toggle, lighting, fullscreen, model stats, OBJ/GLB/GLTF/PLY conversion & download).
- Keep **3D Flight Path View** cleanly separated from **3D Reconstruction Viewer**.
- Dense point cloud pipeline (LAS/LAZ/COPC/EPT via PDAL/pylas) and WebGL/Potree viewer (RGB, elevation, classification coloring, point size/density, clipping box, distance/height/cross-section, coordinate inspect).
- LOD & streaming optimization for large datasets.

**Acceptance Criteria:** Loads real OBJ/GLB/PLY meshes and LAS/LAZ point clouds; reports clear empty state when a project has no 3D/point-cloud assets.

---

## Phase 4 — Professional Survey Features
- Ground Control Points (GCP) management: CSV/TXT import, manual CRUD, map plot, image-based marking, CRS selection, checkpoint separation.
- Survey accuracy assessment: horizontal/vertical residuals, RMSE calculation, RTK/PPK metadata flags, clear distinction between estimated vs independently verified accuracy.
- Multi-date survey comparison: side-by-side, swipe, opacity, aligned elevation difference raster, volume change, change area.
- Professional customizable PDF survey report generator (branding/logo, client/project/drone/camera metadata, processing config, map previews, DSM/DTM/contours, measurements, volumes, GCP RMSE, limitations, signatures).

**Acceptance Criteria:** RMSE math verified against reference datasets; survey comparisons enforce matching CRS/alignment before differencing.

---

## Phase 5 — Production Infrastructure, Multi-Node & RBAC
- SQLAlchemy ORM + Alembic migrations for **PostgreSQL + PostGIS** with spatial indexes.
- Safe SQLite → PostgreSQL migration CLI tool.
- **MinIO** (S3-compatible) object storage with bucket isolation, presigned/authenticated downloads, cleanup, storage stats.
- **Redis + Celery** distributed worker architecture for photogrammetry/GIS/AI jobs.
- **WebSocket** live updates for processing logs/status and drone telemetry.
- Multiple processing nodes (NodeODM pool), health monitoring, auto-selection, concurrency limits.
- Full RBAC (Super Admin, Admin, Survey Engineer, Drone Pilot, GIS Analyst, Viewer, Client) + organization isolation + JWT refresh tokens + audit logs + rate limiting.
- **Docker Compose** deployment (Frontend/Nginx, Backend, PostgreSQL/PostGIS, Redis, Celery worker, NodeODM, MinIO, TiTiler) with Windows/WSL2 & Ubuntu guides, `.env.example`, health checks, backup scripts.
- Local vendoring of JS/CSS assets for full offline operation.

**Acceptance Criteria:** Full Docker Compose stack passes health checks; RBAC isolation verified by tests; SQLite migration verified with zero data loss.

---

## Phase 6 — AI-Powered Mapping Intelligence
- Enhanced image quality analysis (blur, over/underexposure, duplicate clusters, overlap/coverage warnings from EXIF footprint geometry).
- Modular ONNX/PyTorch pipelines: building footprint detection, road extraction, vegetation segmentation, stockpile detection, construction change detection.
- Confidence scores, limitation disclosures, human-in-the-loop review/approval workflow.
- Grounded **AI Survey Assistant** querying real project DB/measurement/raster stats (never fabricates values; cites exact DB/measurement source).

**Acceptance Criteria:** Models gracefully report unavailability if weights/GPU aren't installed; AI assistant answers strictly from verified project data.

---

## Phase 7 — Multispectral, Thermal & Enhanced Live Drone
- Multispectral band validation + calibrated indices: NDVI, NDRE, GNDVI, SAVI, VARI (strictly refuses true NDVI on RGB-only data), zonal stats, agricultural GeoTIFF export & report.
- Thermal orthomosaic visualization, hotspots, temperature statistics (quantitative values only when radiometric calibration data is present).
- Live drone upgrades: persistent flight log DB recording, WebSocket streaming, live survey coverage polygon overlay, connection loss alerts, token rotation, read-only GCS API, ArduPilot SITL testing guide.

**Acceptance Criteria:** Verified band guards on multispectral/thermal; telemetry service decoupled from photogrammetry workers.

---

## Phase 8 — Final Validation & Documentation Suite
- Progressive unit/integration test suite, real timings, and documentation (`API_DOCUMENTATION.md`, `INSTALLATION.md`, `USER_GUIDE.md`, `TEST_REPORT.md`, `CHANGELOG.md`, `THIRD_PARTY_LICENSES.md`).

---

## Phase 9 — Internal Production Readiness & Real-World Validation (Wingspann Global Private Limited)

> **Scope Note (2026-12-26):** AeroMap Platform is developed exclusively for **internal company use at Wingspann Global Private Limited** (not external commercial distribution, resale, or public SaaS). Commercial licence activation, licence keys, subscription/billing, payment gateways, customer onboarding, and public SaaS packaging are **explicitly out of scope** for Phase 9. Existing third-party copyright and licence notices (`THIRD_PARTY_LICENSES.md`) are retained intact.

### Current Engineering Priorities
1. Real drone imagery processing (`odm_data_aukerman`, `CC0-1.0`) through live NodeODM `3.5.6`.
2. Complete photogrammetry workflow validation (Orthomosaic, DSM, DTM, dense point cloud, textured 3D mesh, quality report).
3. GIS & survey measurement accuracy (WGS84 geodesic, UTM transforms, cut/fill volumes, contours, profiles).
4. Complete frontend & backend integration (`32/32` pages, zero dead buttons, offline Leaflet/Draw).
5. AI model integration & validation (image/coverage audit, DEM stockpile/change clusters, ONNX registry).
6. Offline-capable mapping & large dataset processing (`--split` / `--split-overlap`, `Large Dataset (Split-Merge)` preset).
7. Live PostgreSQL 16 / PostGIS 3.4.3, MinIO S3, and Celery + Valkey reliability, plus backup & recovery drill.
8. Internal company network deployment, authentication, RBAC, organization isolation, CSP & security hardening.
9. Internal installation/maintenance docs and full regression testing (zero mandatory paid APIs or cloud dependencies).

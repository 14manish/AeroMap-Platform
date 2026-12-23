# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 1 Test Run (`tests/test_phase1.py`)

**Command:** `python -m pytest -v tests/test_phase1.py`  
**Result:** **9 passed, 0 failed, 0 warnings** (70.40s)

| Test | What It Verified | Result |
|---|---|---|
| `test_legacy_sqlite_migration_preserves_data_and_backs_up` | Upgrades a real v1 SQLite DB, creates pre-v2 backup, preserves user/project/image/measurement rows, auto-assigns single-user owner, recovers interrupted `Processing` rows to `Failed`, seeds default `docker_odm` node | PASSED |
| `test_geodesic_area_perimeter_and_utm` | `pyproj` WGS84 ellipsoidal polygon area, perimeter, polyline distance, and northern/southern hemisphere UTM EPSG estimation | PASSED |
| `test_image_validation_exif_gps_and_quality` | DMS→signed decimal WGS84 conversion (N/E/S/W), spoofed `.jpg` magic-byte rejection, EXIF Make/Model/GPS extraction, sharp vs blurry vs overexposed vs underexposed OpenCV/NumPy quality classification | PASSED |
| `test_odm_presets_validation_and_stage_parser` | All 7 ODM presets validate, CLI & NodeODM JSON conversion, invalid/injection/out-of-range/bad-enum option rejection, real stage log parsing, ODM output file discovery | PASSED |
| `test_nodeodm_client_against_stub_server` | Full NodeODM HTTP protocol (`/info`, `/task/new/init`, `/task/new/upload`, `/task/new/commit`, `/task/<uuid>/info`, `/task/<uuid>/output`, `/task/cancel`) against a local stub HTTP server + unsafe URL rejection | PASSED |
| `test_hillshade_and_colorize_elevation` | Pure-NumPy gradient hillshade & terrain RGBA colorization, NaN transparency handling, zero RuntimeWarnings | PASSED |
| `test_safe_child_path_blocks_traversal` | Path traversal (`..`, `../../etc/passwd`) rejected cleanly | PASSED |
| `test_auth_csrf_uploads_measurements_isolation_and_drone` | Security headers, CSRF rejection/enforcement, signup/login, chunked 2-part upload with EXIF GPS, SHA-256 duplicate flag, GeoJSON footprint API, authenticated private media serving, server-side geodesic override of bogus client `area_sqm`, cross-user 404 isolation, live drone token push (no CSRF) & GeoJSON track export | PASSED |
| `test_task_lifecycle_project_crud_and_zip_slip` | Project edit/duplicate/archive/restore, NodeODM node add/check(offline)/delete, Zip Slip archive attack blocked, `<2` image guard, queued task log retrieval & cancellation API | PASSED |

## Not Yet Runtime-Tested (Environment Constraints)
- **Live Docker ODM container execution** — Docker daemon is not accessible inside the sandbox (and `opendronemap/odm:latest` image is not pulled here).
- **Live GeoTIFF raster I/O & XYZ tile generation (`rasterio` + `mercantile`)** — Packages are not installed in Python 3.14.6 in this offline sandbox. Install via `pip install rasterio mercantile` (or use Python 3.12 / Docker container) to enable runtime GeoTIFF tiling, DSM/DTM colorized tiles, and hillshade tile generation.
- **PDF & Excel report exports (`reportlab`, `openpyxl`)** — Not installed in this offline sandbox; routes return HTTP 503 with exact install command instead of crashing startup.
- **Real MAVLink hardware / ArduPilot SITL (`pymavlink`)** — Not installed in this offline sandbox; simulator and HTTP push were verified.

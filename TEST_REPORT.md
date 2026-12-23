# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 2 Verification Run (`tests/test_phase1.py` + `tests/test_phase2.py`)

- Full run: `python -m pytest -v tests/test_phase1.py tests/test_phase2.py` → 13 passed, 1 test-assertion mismatch (`users_pre_v2_*.db` hardcoded vs bumped `LATEST_SCHEMA_VERSION = 3`).
- Fixed assertion to `f"users_pre_v{db_mod.LATEST_SCHEMA_VERSION}_*.db"` and re-ran `test_legacy_sqlite_migration_preserves_data_and_backs_up` → **1 passed (0.64s)**.
- Combined verified total: **14/14 tests passing, 0 warnings.**

### Phase 2 Test Cases (`tests/test_phase2.py`)

| Test | What It Verified | Result |
|---|---|---|
| `test_analytical_dem_elevation_height_profile_slope` | Real float32 GeoTIFF I/O (rejects no-CRS TIFF), point elevation vs plane `z = 100 + 0.1x + 0.05y`, 2-point height diff & slope %, elevation profile gain/loss/3D distance/CSV, analytical slope magnitude `atan(hypot(0.1, 0.05)) ≈ 6.38°` | PASSED |
| `test_stockpile_volume_accuracy` | Analytical `20m × 20m × 5m = 2000 m³` stockpile box in UTM EPSG:32645 verified within tolerance using both constant `plane` and `best_fit_plane` | PASSED |
| `test_contours_and_terrain_overlays` | Marching squares contours at 2.0 m interval on linear ramp, DEM summary stats, real PNG rendering of `slope`, `aspect`, `hillshade`, `roughness`, `elevation_class` | PASSED |
| `test_gis_exports_and_imports_roundtrip` | GeoJSON, KML & KMZ export/re-import round-trip, XXE/DOCTYPE rejection in KML, AutoCAD DXF entity validation, ESRI Shapefile ZIP (`.shp`/`.shx`/`.dbf`/`.prj`, magic `9994`, shape type `3`), CSV, `/api/formats` matrix | PASSED |
| `test_phase2_http_workspace_terrain_annotations_and_isolation` | DEM import API, `/terrain`, `/terrain/<pid>`, `/map-viewer/<pid>`, `/api/geo/utm`, overlay PNG headers, typed measurements CRUD (distance, height, volume, PATCH rename/notes), 6-format measurement export, contour generate/export (DXF/SHP), profile CSV, annotations & GIS layer import/export, cross-user 404 isolation | PASSED |

### Phase 1 Regression Cases (`tests/test_phase1.py`)
All 9 Phase 1 tests pass (after updating backup filename assertion to match schema v3): legacy SQLite upgrade + auto-backup, geodesic math, EXIF/quality, ODM presets/stage parser, NodeODM HTTP stub protocol, hillshade/colorizer, path traversal guard, CSRF/auth/chunked uploads/isolation/drone telemetry, task lifecycle/project CRUD/zip-slip.

### Live Server Boot Probe
Started `app.py` on `http://127.0.0.1:5059` (non-debug) and probed live:
- `GET /` → `200`
- `GET /login` → `200`
- `GET /signup` → `200`
- `GET /terrain` (unauthenticated) → `302` (redirects to login)
- `GET /api/formats` (unauthenticated) → `401`

## Not Yet Runtime-Tested (Environment Constraints)
- **Live Docker ODM container execution** — Docker daemon inaccessible in sandbox.
- **Compressed/reprojected GeoTIFF & XYZ tile generation (`rasterio` + `mercantile`)** — Not installed in Python 3.14.6 in this offline sandbox (uncompressed single-band EPSG GeoTIFF DEMs DO work via strict Pillow tag reader).
- **PDF & Excel report exports (`reportlab`, `openpyxl`)** — Not installed here; routes return HTTP 503 with exact install command.
- **GeoPackage (`.gpkg`) export** — Planned (requires `fiona`/GDAL).
- **Real MAVLink hardware / ArduPilot SITL (`pymavlink`)** — Not installed here.

# AeroMap AI — Test Report

**Date:** 2026-12-24  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Unlocked Runtime Verification Run (`tests/test_env_unlocked.py` + previously skipped/affected tests)

All 8 previously missing packages are now **installed and verified live** on Python 3.14.6:
- `rasterio 1.5.2`, `mercantile 1.2.1` (real RGB XYZ tiles, DEM colorized + hillshade tiles, COG conversion)
- `reportlab 5.2.0` (real `%PDF-` measurement & Survey Report PDFs)
- `openpyxl 3.1.5` (real `.xlsx` workbook exports)
- `pymavlink 2.4.50` (`mavutil.mavlink_connection` verified)
- `laspy 2.7.0` + `lazrs 0.8.2` (real compressed `.laz` write/read/stream roundtrip)
- `scikit-learn 1.10.0` + `onnxruntime 1.32.0` (real ONNX Model Registry, validation & CPU inference pipeline)

**Targeted Run:** `python -m pytest -v test_phase2::... test_phase4::... test_phase6::... tests/test_env_unlocked.py`  
**Result:** **7 passed, 0 failed, 1 harmless `rasterio` warning** (on intentional no-CRS TIFF rejection test).

**Bug Fixed During Verification:**
- `app.py` `/api/projects/<pid>/import-dem` passed `task_id=0` to `register_raster_asset(...)` when `rasterio` + `mercantile` were installed, triggering `sqlite3.IntegrityError: FOREIGN KEY constraint failed`. Fixed to pass `task_id=None`.
- `tests/test_phase2.py` updated no-CRS regex to accept both `rasterio` (`no coordinate reference system`) and Pillow fallback (`missing georeferencing`).

## Remaining External Prerequisites
- **Docker Desktop daemon** — Installed CLI (`29.5.3`), but Docker Desktop engine is currently stopped (`//./pipe/dockerDesktopLinuxEngine` not running). Start Docker Desktop to run `docker compose up -d --build` (PostGIS, Valkey/Redis, MinIO, NodeODM, Nginx).
- **Trained `.onnx` building/road model weights** — `onnxruntime` is installed and the upload/validation/inference pipeline is live; upload your trained `.onnx` file via `/ai` → ONNX Model Registry (stored in `storage/models/`).

# AeroMap AI — Task Tracker

**Last Updated:** 2026-12-24  
**Current Branch:** `dev/platform-upgrade` (synced with `origin`: `https://github.com/14manish/AeroMap-Platform.git`)

| Phase | Module / Task | Status | Notes |
|---|---|---|---|
| Phase 0 | Full repository & environment audit | Done | Committed (`f770aba`) |
| Phase 1 | Security, DB v2→v7, resumable uploads, EXIF/quality, ODM/NodeODM queue, raster/geo utils, UI | Done | Committed (`7291aac`), 9/9 passing |
| Phase 2 | 4-panel GIS workspace, terrain derivatives, volumes, contours, SVG profile, GIS I/O | Done | Committed (`20c02e1`), 5/5 passing |
| Phase 3 | Offline WebGL 3D mesh (OBJ/PLY/GLB) & point cloud (LAS/LAZ/PLY/XYZ) viewers | Done | Committed (`aade10a`), 3/3 passing |
| Phase 4 | GCP/RMSE accuracy, multi-date survey comparison, branded HTML/PDF reports | Done | Committed (`726c0b6`), 3/3 passing |
| Phase 5 | RBAC (7 roles), orgs, admin/settings UI, PostGIS ORM, S3/MinIO, Celery, Docker Compose | Done | Committed (`e611aaf`), 3/3 passing |
| Phase 6 | AI quality/coverage audit, DEM stockpile & change detectors, grounded survey assistant | Done | Committed (`c4ad69b`), 3/3 passing |
| Env Fix | Unlocked `rasterio`, `mercantile`, `reportlab`, `openpyxl`, `pymavlink`, `laspy[lazrs]`, `scikit-learn`, `onnxruntime` + ONNX registry + live NodeODM 2.2.4 / ODM 3.5.6 check | Done | Committed (`734b36e`, `8da991f`) |
| Phase 7 | Additive SQLite schema v7 (`spectral_analyses`, `flight_logs`, `drone_api_tokens`) | Done | Auto pre-v7 backup ready |
| Phase 7 | Multispectral (`NDVI`, `NDRE`, `GNDVI`, `SAVI`, `VARI`) & Thermal radiometric engine (`spectral_thermal.py`) | Done | Strict NIR/RedEdge & radiometric °C guards tested |
| Phase 7 | Live Drone alerts, coverage bounds, persistent flight logs, revocable tokens & read-only GCS API (`drone_live.py`, `phase7_routes.py`) | Done | Preserves all existing `/api/drone/*` routes |
| Phase 7 | Multispectral & Thermal UIs (`multispectral.html`, `thermal.html`) + Live Save Flight button | Done | 3/3 Phase 7 tests passing, 0 warnings |
| Phase 8 | Final QA, benchmarking, API/USER docs, SBOM & release validation | Next | Ready to begin |

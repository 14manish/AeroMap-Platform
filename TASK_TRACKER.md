# AeroMap AI — Task Tracker

**Last Updated:** 2026-12-23  
**Current Branch:** `dev/platform-upgrade` (untouched baseline on `main`: `af2ee33`)

| Phase | Module / Task | Status | Notes |
|---|---|---|---|
| Phase 0 | Full repository & environment audit | Done | Committed (`f770aba`) |
| Phase 1 | Security, DB v2→v4, resumable uploads, EXIF/quality, ODM/NodeODM queue, raster/geo utils, UI | Done | Committed (`7291aac`), 9/9 passing |
| Phase 2 | 4-panel GIS workspace, terrain derivatives, volumes, contours, SVG profile, GIS I/O | Done | Committed (`20c02e1`), 5/5 passing |
| Phase 3 | Offline WebGL 3D mesh (OBJ/PLY/GLB) & point cloud (LAS/LAZ/PLY/XYZ) viewers | Done | Committed (`aade10a`), 3/3 passing |
| Phase 4 | Additive SQLite schema v4 (`ground_control_points`, `survey_comparisons`, `survey_reports`) | Done | Auto pre-v4 backup verified |
| Phase 4 | GCP/checkpoint import (`gcp_list.txt`/CSV), RMSE & NSSDA 95% accuracy engine (`survey_accuracy.py`) | Done | Separates camera GPS, GCP fit, and independent checkpoints |
| Phase 4 | Aligned multi-date DEM comparison & change detection (`survey_comparison.py`) | Done | Analytical `+300 / -200 / net +100 m³` verified; rejects zero overlap |
| Phase 4 | Branded HTML & optional ReportLab PDF report generator (`report_generator.py`) | Done | Logo embedding, live DB data, signatures, print-to-PDF |
| Phase 4 | Phase 4 Blueprint (`survey_routes.py`) + UI (`gcp.html`, `compare.html`, `reports.html`) | Done | Sidebar wired; interactive swipe slider & Leaflet GCP map |
| Phase 4 | Combined Phase 1–4 `pytest` run & live HTTP boot probe | Done | 20/20 passing, 0 warnings |
| Phase 5 | PostgreSQL/PostGIS, MinIO, Celery/Redis, WebSockets, RBAC, Docker Compose | Next | Ready to begin |
| Phase 6 | AI object/change detection & grounded survey assistant | Planned | After Phase 5 |
| Phase 7 | Multispectral, thermal & enhanced live drone/GCS | Planned | After Phase 6 |
| Phase 8 | Full QA, benchmarking, SBOM & final docs | Planned | After Phase 7 |

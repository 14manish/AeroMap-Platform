# AeroMap AI — Task Tracker

**Last Updated:** 2026-12-23  
**Current Branch:** `dev/platform-upgrade` (untouched baseline on `main`: `af2ee33`)

| Phase | Module / Task | Status | Notes |
|---|---|---|---|
| Phase 0 | Full repository & environment audit | Done | Committed (`f770aba`) |
| Phase 1 | Security, DB v2→v3, resumable uploads, EXIF/quality, ODM/NodeODM queue, raster/geo utils, UI | Done | Committed (`7291aac`), 9/9 passing |
| Phase 2 | 4-panel GIS workspace, terrain derivatives, volumes, contours, SVG profile, GIS I/O | Done | Committed (`20c02e1`), 5/5 passing |
| Phase 3 | 3D mesh inspection & OBJ/PLY/GLB conversion (`mesh_processor.py`) | Done | Valid glTF 2.0 binary `.glb` export & stats verified |
| Phase 3 | Point cloud LAS/LAZ/PLY/XYZ parser, bbox clip, binary `AMPC` stream & conversions (`pointcloud_processor.py`) | Done | LAS 1.2 RGB+ASPRS+GeoKey VLR tested; LAZ decompression truthfully requires `laspy[lazrs]` |
| Phase 3 | Phase 3 Flask Blueprint (`viewer3d_routes.py`) | Done | `/3d-models`, `/point-clouds`, mesh & point cloud REST/stream/export APIs |
| Phase 3 | Offline GPU WebGL viewers (`mesh_viewer.js`, `pointcloud_viewer.js`) + templates | Done | Separated cleanly from `/3d-viewer` (3D Flight Path) |
| Phase 3 | Combined Phase 1–3 `pytest` run & live HTTP boot probe | Done | 17/17 passing, 0 warnings |
| Phase 4 | GCP management, residuals/RMSE accuracy report, multi-date survey comparison, branded PDF reports | Next | Ready to begin |
| Phase 5 | PostgreSQL/PostGIS, MinIO, Celery/Redis, WebSockets, RBAC, Docker Compose | Planned | After Phase 4 |
| Phase 6 | AI object/change detection & grounded survey assistant | Planned | After Phase 5 |
| Phase 7 | Multispectral, thermal & enhanced live drone/GCS | Planned | After Phase 6 |
| Phase 8 | Full QA, benchmarking, SBOM & final docs | Planned | After Phase 7 |

# AeroMap Platform vs WebODM — Feature Comparison Matrix (Phase 9)

**Reference:** `https://github.com/WebODM/WebODM`  
**Allowed Status Labels:** `Implemented and verified` | `Implemented but untested` | `Partially implemented` | `Missing` | `Blocked by external requirements`

| Capability | WebODM | AeroMap Platform Status | Evidence / Notes |
|---|---|---|---|
| User Authentication & Sessions | Yes | **Implemented and verified** | PBKDF2 hashing, CSRF, HttpOnly cookies, rate limiting |
| Multi-user RBAC (7 roles) | Basic/Plugins | **Partially implemented** | `admin_routes.py` & `/api/nodes` enforce RBAC; project/GIS/report mutating routes still check `owner_id` only (`OPEN-01`) |
| Organizations & Project Sharing | Yes | **Partially implemented** | DB tables & `/admin` UI exist; `org_id` query isolation not yet enforced (`OPEN-02`) |
| Project Management (CRUD, archive, duplicate) | Yes | **Implemented and verified** | `test_phase1.py`, `32/32` HTML pages HTTP `200` |
| Resumable Chunked Image & Folder Upload | Yes | **Implemented and verified** | 4 MB chunks, SHA-256 duplicates, EXIF GPS, CV blur/exposure |
| Processing Presets & Validated ODM Options | Yes | **Implemented and verified** | 7 presets, `21/21` options match live ODM `3.5.6` |
| NodeODM Multi-Node Management | Yes | **Implemented and verified** | Live `http://127.0.0.1:3002/info` + SSRF guard + RBAC |
| Real ODM Photogrammetry Job (50–1,000 imgs) | Yes | **Blocked by external requirements** | Live NodeODM ready; `0` real survey image datasets in workspace |
| Interrupted Task Reattachment | Yes | **Partially implemented** | `recover_interrupted_tasks()` + `POST /api/tasks/recover` added; automatic startup loop + NodeODM stream reattach untested on live killed job |
| Large Dataset Split-and-Merge | Yes (`--split`) | **Missing** | `processing_config.py` does not yet expose `--split` / `--split-overlap` |
| Camera Calibration Profiles & Reprojection Report | Yes | **Missing** | `camera-lens` enum exists; dedicated calibration profile DB & reprojection heatmap missing |
| Orthomosaic + XYZ Tiles + COG | Yes | **Implemented and verified** | `rasterio` + `mercantile` tested (`test_env_unlocked.py`) |
| DSM + DTM + Hillshade + Slope/Aspect/TRI | Yes | **Implemented and verified** | `terrain_analysis.py` + `test_phase2.py` |
| Vertical Datum & Geoid Grid Correction | Partial | **Missing** | PostGIS container has `PROJ NETWORK_ENABLED=OFF`; no local `.gtx`/`.tif` geoid grids bundled |
| Contour Lines & CAD/GIS Exports | Yes | **Implemented and verified** | GeoJSON/KML/KMZ/DXF/SHP/CSV exports verified |
| Geodesic Area/Dist/Height/Profile/Volume | Yes | **Implemented and verified** | `0.000000%` geodesic error; `0.00%` exact prism/pit error (`test_phase9.py`) |
| Textured 3D Mesh Viewer (OBJ/PLY/GLB) | Yes | **Implemented and verified** | Offline WebGL viewer (`test_phase3.py`) |
| Point Cloud Viewer (LAS/LAZ/PLY/XYZ) | Potree (LOD) | **Partially implemented** | Offline WebGL `AMPC` stream + Z-clip + `lazrs`; lacks Potree/EPT octree LOD for 10M+ points |
| GCP / Checkpoint RMSE & NSSDA 95% | Yes | **Implemented and verified** | `survey_accuracy.py` + `test_phase4.py` |
| Image-based GCP Marking UI | Yes | **Missing** | Coordinate/CSV/`gcp_list.txt` supported; click-on-raw-photo GCP editor missing |
| RTK/PPK Metadata Workflows | Partial | **Partially implemented** | `gps-accuracy` option & EXIF metadata stored; no dedicated RINEX/PPK solver |
| Multi-Date Survey Comparison & Swipe Slider | Yes | **Implemented and verified** | `survey_comparison.py` + `test_phase4.py` |
| Branded PDF/HTML Survey Reports | Partial | **Implemented and verified** | Base64 logo, ReportLab PDF, HTML preview (`test_phase4.py`) |
| AI Image Audit, Stockpile & Change Clusters | No | **Implemented and verified** | `ai_intelligence.py` + Approve/Reject review (`test_phase6.py`) |
| AI ONNX Building / Road Detection | Plugin | **Blocked by external requirements** | `onnxruntime 1.32.0` + upload registry ready; `storage/models/` is empty (no trained `.onnx` weights) |
| Grounded AI Survey Assistant | No | **Implemented and verified** | Strictly DB-grounded Q&A (`test_phase6.py`) |
| Multispectral (NDVI/NDRE/GNDVI/SAVI/VARI) | Yes | **Implemented and verified** | Band Integrity Guard verified (`test_phase7.py`) |
| Thermal Mapping & Hotspots | Plugin | **Implemented and verified** | Radiometric calibration guard verified (`test_phase7.py`) |
| Live Drone Monitoring (MAVLink/Sim/GPS/HTTP) | No | **Implemented and verified** | Independent `DroneHub`, alerts, flight logs, revocable `am_*` tokens (`test_phase7.py`) |
| Offline Basemap / CDN-Free Maps | Partial | **Missing** | `map_viewer.html`, `gcp.html`, `live.html`, `project.html` still reference `unpkg.com` & ArcGIS CDN |
| Runtime PostgreSQL/PostGIS & MinIO Wiring | Yes | **Missing** | `db.py` is SQLite-only & `storage_backend.py` S3 is health/admin-only at runtime |
| Runtime Celery/Valkey Task Dispatch | Yes | **Missing** | `task_queue.py` runs in-memory threads; `celery_app.py` is not dispatched |
| GeoPackage (`.gpkg`) Export | Yes | **Missing** | `fiona` not installed |
| Commercial Licensing Clearance | AGPL-3.0 | **Blocked by external requirements** | Upstream `Anish091718/aeromap-ai` has no `LICENSE`; ODM/NodeODM/MinIO are AGPL-3.0 |

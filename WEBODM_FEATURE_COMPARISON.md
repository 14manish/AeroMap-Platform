# AeroMap Platform vs WebODM — Feature Comparison Matrix (Phase 9 Updated)

**Reference:** `https://github.com/WebODM/WebODM`  
**Status Labels:** `Implemented and verified` | `Implemented but untested` | `Partially implemented` | `Missing` | `Blocked by external requirements`

| Capability | WebODM | AeroMap Platform Status | Evidence / Notes |
|---|---|---|---|
| User Authentication & Sessions | Yes | **Implemented and verified** | PBKDF2 hashing, CSRF, HttpOnly cookies, `is_active` check, CSP |
| Multi-user RBAC (7 roles) | Basic/Plugins | **Implemented and verified** | Central `_MUTATING_ENDPOINT_PERMS` guard (`test_phase9_full.py`) |
| Organizations & Project Sharing | Yes | **Implemented and verified** | `organization_id` + `shared_with_org=1`; strict `404` cross-org isolation |
| Project Management (CRUD, archive, duplicate) | Yes | **Implemented and verified** | `test_phase1.py`, `32/32` HTML pages HTTP `200` |
| Resumable Chunked Image & Folder Upload | Yes | **Implemented and verified** | 4 MB chunks, SHA-256 duplicates, EXIF GPS, CV blur/exposure, S3 mirror |
| Processing Presets & Validated ODM Options | Yes | **Implemented and verified** | **8 presets, 28 options** verified against live ODM `3.5.6` |
| Large Dataset Split-and-Merge (`--split`) | Yes | **Implemented and verified** | `split`, `split-overlap`, `sfm-algorithm`, `Large Dataset (Split-Merge)` preset |
| NodeODM Multi-Node Management | Yes | **Implemented and verified** | Live `aeromap-nodeodm` verified `online` via Celery + SSRF guard + RBAC |
| Real ODM Photogrammetry Job (50 imgs, CC0 Aukerman) | Yes | **Implemented and verified** | Run #6 (`238.53 s`), **Full-Res 18 MP Run #7 (`907.95 s`, `~17.6 GiB` combined RAM+swap)**, and **Native App Project #2 Task #2 (`587.47 s`, 9/9 auto-registered assets, 6/6 exports HTTP `200`)** |
| Interrupted Task Reattachment | Yes | **Partially implemented** | `recover_interrupted_tasks()` + `POST /api/tasks/recover` tested on orphaned tasks; live mid-job kill reattach untested |
| Camera Calibration Profiles & Reprojection Report | Yes | **Missing** | `camera-lens` enum exists; dedicated calibration DB & reprojection heatmap missing |
| Orthomosaic + XYZ Tiles + COG | Yes | **Implemented and verified** | `rasterio` + `mercantile` tested (`test_env_unlocked.py`) |
| DSM + DTM + Hillshade + Slope/Aspect/TRI | Yes | **Implemented and verified** | `terrain_analysis.py` + `test_phase2.py` |
| Vertical Datum & Geoid Grid Correction | Partial | **Missing** | PostGIS has `PROJ NETWORK_ENABLED=OFF`; local geoid grids not bundled |
| Contour Lines & CAD/GIS Exports | Yes | **Implemented and verified** | GeoJSON/KML/KMZ/DXF/SHP/CSV exports verified |
| Geodesic Area/Dist/Height/Profile/Volume | Yes | **Implemented and verified** | `0.000000%` geodesic error; `0.00%` exact prism/pit error (`test_phase9.py`) |
| Textured 3D Mesh Viewer (OBJ/PLY/GLB) | Yes | **Implemented and verified** | Offline WebGL viewer (`test_phase3.py`) |
| Point Cloud Viewer (LAS/LAZ/PLY/XYZ) | Potree (LOD) | **Partially implemented** | Offline WebGL `AMPC` stream + RGB + Elev + Class + Intensity + Z-clip + `10k–200k` budgets + `lazrs`; lacks octree LOD for 10M+ points |
| GCP / Checkpoint RMSE & NSSDA 95% | Yes | **Implemented and verified** | `survey_accuracy.py` + `test_phase4.py` |
| Image-based GCP Marking UI | Yes | **Missing** | CSV / ODM `gcp_list.txt` supported; raw-photo GCP click editor missing |
| RTK/PPK Metadata Workflows | Partial | **Partially implemented** | `gps-accuracy` option & EXIF metadata stored; no RINEX/PPK solver |
| Multi-Date Survey Comparison & Swipe Slider | Yes | **Implemented and verified** | `survey_comparison.py` + `test_phase4.py` |
| Branded PDF/HTML Survey Reports | Partial | **Implemented and verified** | Base64 logo, ReportLab PDF, HTML preview (`test_phase4.py`) |
| AI Image Audit, Stockpile & Change Clusters | No | **Implemented and verified** | `ai_intelligence.py` + Approve/Reject review (`test_phase6.py`) |
| AI ONNX Building / Road Detection | Plugin | **Blocked by external requirements** | `onnxruntime 1.32.0` + single-image & tiled GeoTIFF pipeline ready; `storage/models/` empty (license-cleared weights needed) |
| Grounded AI Survey Assistant | No | **Implemented and verified** | Strictly DB-grounded Q&A (`test_phase6.py`) |
| Multispectral (NDVI/NDRE/GNDVI/SAVI/VARI) | Yes | **Implemented and verified** | Band Integrity Guard verified (`test_phase7.py`) |
| Thermal Mapping & Hotspots | Plugin | **Implemented and verified** | Radiometric calibration guard verified (`test_phase7.py`) |
| Live Drone Monitoring (MAVLink/Sim/GPS/HTTP) | No | **Implemented and verified** | Independent `DroneHub`, alerts, flight logs, revocable `am_*` tokens (`ALLOW_LEGACY_DRONE_TOKEN=0` in Compose) |
| Offline Leaflet / Draw Assets | Yes | **Implemented and verified** | Vendored locally in `static/vendor/`; zero `unpkg.com` refs |
| Offline Basemap Tiles (MBTiles) | Partial | **Implemented and verified** | `mbtiles_manager.py`, `/api/basemaps*`, `/media/basemaps/*`, `None (Orthomosaic Only)` mode; verified with 19-tile CC0 Aukerman `.mbtiles` (30/30 HTTP `200` in Chrome) |
| Runtime PostgreSQL/PostGIS & MinIO Wiring | Yes | **Implemented and verified** | Verified live (`database.backend=postgresql`, `storage.backend=s3`, 26 public relations, MinIO CRUD OK) |
| Runtime Celery/Valkey Task Dispatch | Yes | **Implemented and verified** | Verified live (`queue.mode=celery`, `aeromap-worker` healthy, live task executed against NodeODM node 2) |
| GeoPackage (`.gpkg`) Export | Yes | **Missing** | `fiona` not installed |
| Internal Third-Party Notices (`THIRD_PARTY_LICENSES.md`) | AGPL-3.0 | **Implemented and verified** | Internal Wingspann use only; commercial SaaS/resale clearance out of scope; all existing notices retained |

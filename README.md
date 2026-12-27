# AeroMap AI — Enterprise Drone Mapping, Photogrammetry & GIS Platform

AeroMap AI is a full-stack drone mapping, photogrammetry, surveying, 3D reconstruction, AI intelligence, multispectral/thermal analysis, and live drone monitoring platform built incrementally on Python/Flask with Docker Compose deployment support for PostgreSQL/PostGIS, MinIO, Valkey/Redis, Celery, NodeODM, and Nginx.

## Key Capabilities (V1.1 — AI-Powered Internal Company Edition)
- **Core Photogrammetry & Uploads:** Resumable 4 MB chunked drag-and-drop & folder uploader, SHA-256 deduplication, magic-byte validation, EXIF DMS→decimal WGS84 GPS & camera extraction, CV blur/exposure quality triage, 7 validated ODM/NodeODM presets (21/21 verified against live ODM 3.5.6 / NodeODM 2.2.4), isolated per-task runs, real stage/log streaming (zero fabricated percentages), cancel/retry, and node health management.
- **2D GIS & Terrain Analysis:** 4-panel mapping workspace, WGS84 geodesic area/distance/perimeter (server-verified), height difference, metric UTM cut-and-fill volume, slope/aspect/hillshade/TRI roughness overlays, marching-squares contours, pure-SVG map-linked elevation profiles, annotations, and GeoJSON/KML/KMZ/DXF/ESRI Shapefile/CSV/XLSX/PDF exports.
- **3D Models & Point Clouds:** Self-contained offline GPU WebGL viewers for photogrammetric meshes (OBJ/PLY/GLB/GLTF + conversions) and dense point clouds (LAS/LAZ via `laspy[lazrs]`, PLY, XYZ, `AMPC` binary streaming, Z clipping, RGB/Elevation/ASPRS class coloring, double-click 3D measurements) — kept clearly separated from the **Live Drone 3D Flight Path** viewer.
- **Professional Surveying:** GCP & independent checkpoint management, ODM `gcp_list.txt` import/export, RMSE & ASPRS NSSDA 95% accuracy reporting, CRS-aligned multi-date survey comparison (swipe slider + volume/area diff), and branded HTML/PDF survey reports with logo & signature blocks.
- **AI Mapping Intelligence & Feature Detection (V1.1):** **3 MIT-licensed offline CPU ONNX models** (`vegetation_openearthmap_unet.onnx` default multi-class, `building_segformer_b0_spacenet.onnx`, `road_unet_massachusetts_256.onnx`) powering independent **Building**, **Road**, and **Vegetation** detection tools with tiled stitching, red/blue/green Leaflet overlays, human Approve/Reject review, `GeoJSON/SHP/KML/KMZ/DXF/CSV` exports, image/coverage audit, DEM stockpile & change clusters, and a strictly DB-grounded **AI Survey Assistant** *(RGB vegetation / ExG is NOT equivalent to calibrated NIR NDVI)*.
- **Multispectral & Thermal:** Calibrated `NDVI`, `NDRE`, `GNDVI`, `SAVI`, `VARI` GeoTIFFs & health zones (strictly refuses NIR indices from RGB-only data), plus thermal hotspot analysis (strictly guards °C behind radiometric calibration).
- **Live Drone & GCS:** Preserved `DroneHub` (Simulator, MAVLink, HTTP push, Browser GPS) enhanced with connection-loss/low-battery alerts, coverage bounds, persistent DB flight logs, revocable `am_*` API tokens, and read-only `/api/gcs/v1/status`.
- **Enterprise Infrastructure:** 7-role RBAC, organizations, audit logging, CSRF/headers/rate-limiting, private authenticated media serving, local + S3/MinIO storage adapter, PostgreSQL/PostGIS SQLAlchemy ORM + safe SQLite migration CLI, Celery/Redis config, and 7-service Docker Compose deployment.

## Quick Start
```bash
# Local development
pip install -r requirements.txt
python app.py
# Open http://127.0.0.1:5000/signup (first account becomes super_admin)

# Full Docker Compose stack
cp .env.example .env
docker compose up -d --build
# Open http://localhost:8080  |  Health: http://localhost:8080/api/health
```

## Documentation
- [INSTALLATION.md](INSTALLATION.md) — Local, Docker Compose, SQLite→PostgreSQL migration & backup guides
- [USER_GUIDE.md](USER_GUIDE.md) — End-to-end operator workflow
- [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — Complete REST API reference
- [ARCHITECTURE.md](ARCHITECTURE.md) — System design & target production topology
- [FEATURES_AUDIT.md](FEATURES_AUDIT.md) — Phase 0 baseline audit vs WebODM
- [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) — Phases 0–8 roadmap
- [TEST_REPORT.md](TEST_REPORT.md) — Test matrix & measured benchmarks
- [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) — License inventory & SBOM
- [USER_MANUAL.md](USER_MANUAL.md), [ADMIN_MANUAL.md](ADMIN_MANUAL.md), [PILOT_DEPLOYMENT_GUIDE.md](PILOT_DEPLOYMENT_GUIDE.md), [FIELD_VALIDATION_REPORT.md](FIELD_VALIDATION_REPORT.md), [WEBODM_BENCHMARK_REPORT.md](WEBODM_BENCHMARK_REPORT.md) — V1.0 Internal Pilot (`v1.0.0-internal-pilot`) manuals, field checklists & benchmarks
- [FINAL_ACCEPTANCE_REPORT.md](FINAL_ACCEPTANCE_REPORT.md) — V1.0 final engineering closure, Tasks 1–10 status & Git ref repair guide
- [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md), [REAL_DATA_TEST_REPORT.md](REAL_DATA_TEST_REPORT.md), [PERFORMANCE_BENCHMARKS.md](PERFORMANCE_BENCHMARKS.md), [FRONTEND_TEST_REPORT.md](FRONTEND_TEST_REPORT.md), [GIS_ACCURACY_REPORT.md](GIS_ACCURACY_REPORT.md), [OFFLINE_VALIDATION_REPORT.md](OFFLINE_VALIDATION_REPORT.md), [AI_MODEL_VALIDATION.md](AI_MODEL_VALIDATION.md), [SECURITY_AUDIT.md](SECURITY_AUDIT.md), [HARDWARE_REQUIREMENTS.md](HARDWARE_REQUIREMENTS.md), [INTERNAL_INSTALLATION_GUIDE.md](INTERNAL_INSTALLATION_GUIDE.md), [BACKUP_RESTORE_GUIDE.md](BACKUP_RESTORE_GUIDE.md), [WEBODM_FEATURE_COMPARISON.md](WEBODM_FEATURE_COMPARISON.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) — V1.0 Internal Company Edition validation & operations docs
- [AeroMap_AI_Complete_User_Manual.pdf](AeroMap_AI_Complete_User_Manual.pdf) — Beginner-friendly 13-page PDF manual
- [RELEASE_NOTES_V1.1.md](RELEASE_NOTES_V1.1.md), [RELEASE_NOTES_V1.1.1.md](RELEASE_NOTES_V1.1.1.md), [FEATURE_SPECIFICATION.md](FEATURE_SPECIFICATION.md), [AI_MODEL_INSTALLATION_GUIDE.md](AI_MODEL_INSTALLATION_GUIDE.md), [AI_MODEL_BACKUP_RESTORE_GUIDE.md](AI_MODEL_BACKUP_RESTORE_GUIDE.md), [FIELD_TESTING_CHECKLIST.md](FIELD_TESTING_CHECKLIST.md) — V1.1 / V1.1.1 (`v1.1.1-internal`) release notes, rollback guide, full feature spec, reproducible AI installation/backup guides & Wingspann field-testing checklist
- [AI_MODEL_REGISTRY.md](AI_MODEL_REGISTRY.md), [AI_DETECTION_USER_GUIDE.md](AI_DETECTION_USER_GUIDE.md) — Curated MIT ONNX model registry & AI operator guide
- [TASK_TRACKER.md](TASK_TRACKER.md) & [CHANGELOG.md](CHANGELOG.md)

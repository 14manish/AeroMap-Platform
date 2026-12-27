# AeroMap Platform V1.1 — Complete Feature Specification

**Version:** `v1.1.1-internal`  
**Organization:** Wingspann Global Private Limited (Internal Use Only)  
**Architecture:** Python 3.12 / Flask + Gunicorn (`--workers 1 --threads 8`) · PostgreSQL 16 / PostGIS 3.4 · Chainguard MinIO S3 · Celery + Valkey 8 · NodeODM / ODM 3.6.2 (offline `OpenPointClass` cacheable) · Nginx 1.27 (localhost-bound override example) · Offline Vendored Leaflet `1.9.4` + WebGL · CPU ONNX Runtime `1.32.0`

---

## 1. Software Feature & Verification Matrix

| Module | Key Capabilities | Status |
|---|---|---|
| **Authentication & RBAC** | 7 roles (`super_admin`, `admin`, `survey_engineer`, `drone_pilot`, `gis_analyst`, `viewer`, `client`), CSRF, rate limiting, audit logs, org-level isolation, `nodes.manage` on AI model upload/delete | **Implemented & Tested** (`403` / `404` verified) |
| **Projects & Drone Image Upload** | Resumable 4 MB chunked drag-and-drop & folder upload, SHA-256 deduplication, EXIF DMS→WGS84 GPS & camera extraction, CV blur/exposure quality check, MinIO S3 + PostgreSQL registration | **Implemented & Tested** (native Projects `#2`, `#3`) |
| **Photogrammetry (ODM / NodeODM)** | `multipart/form-data` NodeODM / ODM 3.6.2 client, **10 presets** / 29 validated options (incl. **`Recommended Daily (max-concurrency=8)`**, `Low Memory`, `Split-Merge`), offline `OpenPointClass` cache verified (`--network none`), real logs/progress, cancel/retry/recover, active-task resource guard | **Implemented & Tested** (`50 × 18 MP` full-res `469.96 s` ODM @ `conc=8`, `0` swap; `12/12` offline `--network none`) |
| **Orthomosaic, DSM & DTM** | Georeferenced GeoTIFF, COG export, XYZ PNG tiles (z14–z20), transparent edge tiles (`200`), DSM/DTM stats, elevation legend, cursor elevation lookup | **Implemented & Tested** (`5.0 cm/px` ortho, `10.0 cm/px` DEM) |
| **Terrain & Contours** | Hillshade, slope, aspect, terrain roughness (TRI), marching-squares contours (`0.5–10 m` / custom), pure-SVG map-linked elevation profiles, metric UTM cut-and-fill & stockpile volumes | **Implemented & Tested** (`0.000000%` geodesic / `0.063%–0.736%` real DSM diff) |
| **2D GIS Mapping Workspace** | 4-panel offline Leaflet `1.9.4` + Draw `1.0.4`, local SQLite MBTiles basemap manager (XYZ→TMS), `None (Orthomosaic Only)` mode, annotations, measurements, layer opacity | **Implemented & Tested** (30/30 MBTiles HTTP `200`) |
| **3D Textured Model Viewer** | Offline GPU WebGL viewer for OBJ/PLY/uncompressed GLB, Shaded / Wireframe (`250k` tris) / Normals modes, MTL/UV/texture metadata, graceful Draco GLB fallback notice | **Implemented & Tested** *(Draco WASM decoder not bundled)* |
| **Point Cloud Viewer** | LAS/LAZ (`laspy[lazrs]`), PLY, XYZ, compact `AMPC` binary streaming (`10k–200k` pts), RGB (8/16-bit fixed), Elevation, ASPRS Class, Intensity coloring, Z-slice clipping, 3D distance/ΔZ | **Implemented & Tested** *(10M+ octree/Potree LOD pending)* |
| **GCP & Survey Accuracy** | CSV & ODM `gcp_list.txt` import/export, checkpoints, RMSE (X/Y/XY/Z/3D), ASPRS NSSDA 95%, honest tier labels | **Implemented & Tested** *(photo click-marking UI pending)* |
| **Survey Comparison** | CRS-aligned multi-date DEM differencing, cut/fill/net volume, diverging RGBA overlay, interactive swipe slider | **Implemented & Tested** |
| **AI Building Detection** | `vegetation_openearthmap_unet.onnx` (cls 8, default) & `building_segformer_b0_spacenet.onnx`; polygon footprints, count, total m², confidence, red overlay, human Approve/Reject, exports | **Implemented & Live Chrome Verified** *(site ground-truth pending)* |
| **AI Road Detection** | `vegetation_openearthmap_unet.onnx` (cls 4, default) & `road_unet_massachusetts_256.onnx`; road polygons, area m², thinned centerline length m, confidence, blue overlay, exports | **Implemented & Live Chrome Verified** *(site ground-truth pending)* |
| **AI Vegetation Detection** | `vegetation_openearthmap_unet.onnx` (cls 2,5,7, default) & built-in `ExG RGB` (*NOT equivalent to NIR NDVI*); polygons, area m², coverage %, green overlay, exports | **Implemented & Live Chrome Verified** *(site ground-truth pending)* |
| **AI Utilities** | CV/EXIF image & coverage auditor, DEM stockpile candidate detector, DEM change clusters, strictly DB-grounded AI Survey Assistant (cited sources) | **Implemented & Tested** |
| **Multispectral & Thermal** | `NDVI`, `NDRE`, `GNDVI`, `SAVI`, `VARI` GeoTIFFs (strict NIR/RedEdge band guards), radiometric thermal °C hotspot detector | **Implemented & Unit-Tested** *(awaiting real multispectral/thermal flight)* |
| **Live Drone / GCS** | `DroneHub` (MAVLink/Sim/HTTP/GPS), alerts, persistent flight logs, revocable `am_*` API tokens, read-only `/api/gcs/v1/status`, separate 3D flight-path viewer | **Implemented & Tested** *(real field MAVLink flight pending)* |
| **Reports & GIS Exports** | Branded HTML & ReportLab PDF reports; GeoJSON, KML, KMZ, DXF, ESRI Shapefile ZIP, CSV, XLSX, OBJ, PLY, GLB, XYZ, GeoTIFF, COG | **Implemented & Tested** (`.gpkg` missing) |
| **Hardware Resource Manager** | Host/container RAM, swap, CPU, disk, GPU detection, benchmark-calibrated estimator (`is_estimate=True`), `Low Memory` preset, OOM exit-137 guidance | **Implemented & Tested** |
| **Backup & Restore** | `scripts/backup.sh` / `.ps1` for PostgreSQL + MinIO + SQLite fallback; isolated restore drills verified for PG, MinIO, and AI ONNX models | **Implemented & Verified** |
| **Internal HTTPS / TLS** | `nginx/nginx-tls.conf.example` verified in isolated container (`HTTPS 200`, `301` redirect) | **Partially Verified** *(awaiting company CA cert)* |
| **Accessibility & UI Hardening** | `<label for>` / `aria-label` across 13 templates (`0` unlabeled controls), wrapped/compact CRS card on `/point-clouds`, bounded Leaflet `tileLayer` on `/ai` (`0` broken border tiles) | **Implemented & Playwright Verified** |
| **Field & Large-Scale Validation** | Real Wingspann flights, independent survey checkpoints, site-labelled AI ground truth, `100–1,000+` image benchmarks, internal HTTPS/CA cert | **Pending** |

---

## 2. Hardware & Software Requirements
- **Minimum Pilot Workstation (up to ~50 × 18 MP images):** Intel i5/i7 (8+ cores), **16 GB RAM** + 16 GB NVMe swap (Docker Desktop ≥ 9.7 GiB RAM), NVMe SSD (≥ 100 GB free).
- **Recommended Internal Server (100–500+ full-res images):** 12–16+ CPU cores, **32–64 GB RAM**, NVMe SSD (≥ 500 GB free), Docker + Docker Compose v2, Ubuntu 22.04/24.04 LTS or Windows 11 WSL2.
- **No GPU or paid cloud APIs required.** All AI models run offline on CPU via ONNX Runtime `1.32.0`.

## 3. Supported Formats
- **Inputs:** JPEG, JPG, PNG, TIFF (multispectral/radiometric thermal), GeoTIFF, CSV / `gcp_list.txt`, LAS/LAZ/PLY/XYZ, OBJ/PLY/GLB/GLTF, MBTiles, `.onnx` models.
- **Exports:** GeoTIFF, COG, PNG, GeoJSON, KML, KMZ, DXF, ESRI Shapefile (ZIP), CSV, XLSX, PDF, HTML, LAS/LAZ (raw ODM), PLY, XYZ, OBJ, GLB.

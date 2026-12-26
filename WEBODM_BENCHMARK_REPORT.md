# AeroMap Platform V1.0 — WebODM Practical Benchmark & Comparison Report

**Date:** 2026-12-26  
**Dataset:** `OpenDroneMap/odm_data_aukerman` (`CC0-1.0`, `50` `SONY DSC-WX220` images)  
**Shared Engine:** `OpenDroneMap 3.5.6` / `NodeODM 2.2.4`  
**Transparency Note:** No standalone WebODM container is installed on this workstation. All AeroMap figures below are **directly measured**; WebODM columns reflect **verified feature/architecture comparison** against `https://github.com/WebODM/WebODM` (`docs.webodm.org`). Side-by-side WebODM container timing is marked **Not Measured** rather than assumed.

---

## 1. Measured AeroMap Processing Benchmarks (Same Dataset, ODM 3.5.6)

| Run | Mode | Images / Resolution | Input Size | Wall Time | Peak RAM + Swap | Outputs Verified |
|---|---|---|---|---|---|---|
| **Run #6** (Engine) | `multipart/form-data` fixed | `50 × 1600×1200` | `35.8 MB` | **`238.53 s`** (`4.0 min`) | `2.70 GiB` RAM | All 7 real outputs (`7.59 cm/px` ortho, `1.08M`-pt `.laz`, `100k`-vert `.glb`) |
| **Run #7** (Engine) | Full-res, zero resize | `50 × 4896×3672` (`18 MP`) | `343.21 MiB` | **`907.95 s`** (`15.1 min`) | `9.15 GiB` RAM + `8.47 GiB` swap (`~17.6 GiB` peak) | All 7 real outputs (`5.0 cm/px` ortho, `2.64M`-pt `.laz`, `94.8k`-vert `.obj` + `.glb`) |
| **Project #2 / Task #2** (Native App) | Full E2E UI/API → S3 → PG → Celery → NodeODM | `50 × 1600×1200` | `34.10 MiB` | **`587.47 s`** (`9.8 min`) | `~7.95 GiB` peak RAM | **9/9 auto-registered assets** (all 7 + 2 hillshades, `189.7k`-vert `.obj`), `6/6` exports HTTP `200` |
| **Project #3 / Task #3** (Native Pilot Full-Res) | Full E2E `50 × 18 MP`, zero resize, **survived server restart** | `50 × 4896×3672` (`18 MP`) | `343.21 MiB` | **`931 s`** (`15.5 min`) | `9,584 MiB` RAM + `8,192 MiB` swap (`~17.36 GiB` peak, CPU `1,071.85%`) | **9/9 auto-registered assets** (`7410×6384` `5.0 cm/px` ortho, `10.0 cm/px` DSM/DTM, `10.48 MB` `.laz`, `14.76 MB` `.obj`, `13.87 MB` PDF, `shots.geojson`), `6/6` exports HTTP `200` |

*Note: AeroMap and WebODM both delegate reconstruction to the exact same `OpenDroneMap / NodeODM` backend, so orthomosaic GSD, DSM/DTM resolution, point cloud density, and mesh geometry are governed primarily by ODM version and flags (`orthophoto-resolution`, `dem-resolution`, `max-concurrency`, `texturing-skip-global-seam-leveling`, `split`).*

---

## 2. Side-by-Side Practical Capability Comparison

| Dimension | AeroMap Platform V1.0 (Measured) | WebODM (Reference) | Practical Advantage / Gap |
|---|---|---|---|
| **Processing Engine** | `NodeODM 2.2.4 / ODM 3.5.6` via Celery + Valkey | `NodeODM / ODM` via Celery + Redis | **Parity** (shared open-source engine) |
| **Processing Presets & Options** | `9` presets / `29` validated options (incl. `Low Memory`, `Split-Merge`) | Presets + custom flags | **Parity** + hardware-aware estimator |
| **Upload Pipeline** | 4 MB resumable chunks, SHA-256 dupes, EXIF GPS, CV blur/exposure → MinIO S3 + PG | Multi-file upload | **AeroMap advantage:** built-in CV quality & duplicate triage |
| **Orthomosaic / DSM / DTM** | GeoTIFF + XYZ PNG tiles + Hillshade + Slope/Aspect/TRI | GeoTIFF + TiTiler/Map tiles | **AeroMap advantage:** built-in derivative overlays |
| **3D Reconstruction Viewer** | Offline WebGL OBJ/PLY/uncompressed GLB (Shaded/Wireframe/Normals) | Textured 3D viewer (Potree/Three.js + texture atlases) | **WebODM advantage:** Draco GLB & full multi-atlas texture streaming |
| **Point Cloud Viewer** | Offline WebGL `AMPC` stream (`10k–200k` pts, RGB/Elev/Class/Intensity, Z-clip) | Potree octree LOD (tens of millions of points) | **WebODM advantage:** octree LOD for 10M+ points |
| **GIS Measurements & Accuracy** | Server-verified WGS84 geodesic (`0.000000%` error), UTM profiles, cut/fill (`0.06%–0.74%` real DSM), contours, GCP RMSE/NSSDA | Area/distance/volume, GCP editor | **WebODM advantage:** click-on-photo GCP editor; **AeroMap advantage:** strict server-side geodesic verification |
| **GIS Export Formats** | GeoJSON, KML, KMZ, DXF, ESRI Shapefile ZIP, CSV, XLSX, PDF, PLY, XYZ, OBJ, GLB | GeoTIFF, LAZ, OBJ, GeoJSON, SHP, GeoPackage | **Gap:** `.gpkg` export missing in AeroMap (`fiona` not installed) |
| **Multispectral & Thermal** | Native `NDVI/NDRE/GNDVI/SAVI/VARI` (band guards) & radiometric thermal | Built-in/plugins | **Parity** with stricter scientific input guards |
| **AI & Grounded Assistant** | Image audit, DEM stockpile/change detector, tiled ONNX pipeline (`503` without weights), **DB-grounded Q&A** | Plugins only | **AeroMap advantage:** built-in grounded Q&A & Approve/Reject review |
| **Live Drone / GCS** | Built-in `DroneHub` (MAVLink/Sim/HTTP/GPS), alerts, flight logs, revocable tokens, read-only GCS API | Not included | **AeroMap advantage:** unified mapping + live civilian telemetry |
| **Offline Operation** | Vendored Leaflet/Draw/icons, inline SVG favicon, SQLite MBTiles manager, `None (Orthomosaic Only)` mode | Offline capable with local tiles | **Parity** |
| **Processing Time / RAM / CPU (Side-by-side)** | Measured above (`238.5 s` / `2.70 GiB` @ 1600px; `907.9 s` / `~17.6 GiB` @ 18MP) | **Not Measured** *(not installed on host)* | Run same 50 Aukerman images on WebODM to capture direct delta |

---

## 3. Priority Feature Gaps vs WebODM
1. **Potree / Octree LOD** for 10M+ point clouds.
2. **Client-side Draco WASM decoder + multi-atlas texture streaming** for compressed ODM `.glb` models.
3. **Interactive raw-photo GCP click-marking UI** (currently CSV / `gcp_list.txt` import/export).
4. **GeoPackage (`.gpkg`) export** (`fiona` package) and **desktop QGIS cross-check**.
5. **Local geoid grids** for orthometric vertical datum corrections (`PROJ NETWORK_ENABLED=OFF`).

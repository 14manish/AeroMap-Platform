# AeroMap Platform — Real-World Data Validation Report (Phase 9)

**Date:** 2026-12-26  
**Deployment Scope:** Internal company operations at **Wingspann Global Private Limited**  
**Dataset:** `OpenDroneMap/odm_data_aukerman` (**`CC0-1.0` Public Domain**), `50` sequential `SONY DSC-WX220` images (`2016-06-29`)  
**Engine:** Live `aeromap-nodeodm` (`NodeODM 2.2.4` / `ODM 3.5.6`, `16` CPUs, `7.57 GiB` WSL2 RAM)

---

## 1. Critical Real-World Bug Caught & Fixed
Running the real Aukerman dataset caught a **major silent bug** in `nodeodm_client.py`:
- NodeODM `2.2.4` parses `POST /task/new/init` using **`multer().none()` (`multipart/form-data`)**.
- AeroMap previously posted `data=form` (`application/x-www-form-urlencoded`), so **NodeODM silently dropped every preset option** (`dsm`, `dtm`, `feature-quality`, `pc-quality`, `mesh-size`, `max-concurrency`, `split`, etc.)!
- **Fix:** Updated `NodeODMClient.new_task_init()` to send `multipart/form-data` and added a strict regression assertion in `tests/test_phase1.py`.
- **Impact on Run #6:** Verified NodeODM received **all `15` options**, cutting wall-clock time **50%** (`476.85 s` → **`238.53 s`**), cutting peak RAM **>55%** (`6.04 GiB` → **`2.70 GiB`**), and producing **real `dsm.tif` and `dtm.tif`**!

---

## 2. Progressive Aukerman Processing Run Log

| Run | Images | Resolution | Options / Key Difference | Result | Wall Time | Peak RAM | Notes |
|---|---|---|---|---|---|---|---|
| #1 | 50 | `4896×3672` (18 MP, `359.9 MB`) | `mesh-size=100k`, urlencoded bug | **OOM at 54%** | `809.5 s` | `4.42 GiB`+ | Passed SfM, dense cloud & OpenMVS; hit `7.57 GiB` WSL2 ceiling in `texrecon` local seam leveling |
| #2 | 50 | `18 MP` (`359.9 MB`) | `max-concurrency=4`, urlencoded bug | Failed at 4.5% | `71.7 s` | `6.11 GiB` | OOM corrupt feature `.npz` in OpenSfM (`max-concurrency` ignored due to bug) |
| #3 | 30 | `18 MP` (`~215 MB`) | `skip-3dmodel=True`, urlencoded bug | **OOM at 54%** | `521.0 s` | `5.98 GiB` | `skip-3dmodel` ignored due to urlencoded bug |
| #4 | 30 | `18 MP` (`~215 MB`) | `fast-orthophoto=True`, urlencoded bug | **OOM at 54%** | `503.2 s` | `2.36 GiB`+ | `fast-orthophoto` ignored due to urlencoded bug |
| #5 | 50 | `1600 px` EXIF-preserved (`35.8 MB`) | Default options (pre-fix) | **COMPLETED** | `476.85 s` | `6.04 GiB` | Real ortho + 4.47M-pt cloud + 203k-vert GLB + PDF report (`dsm`/`dtm` dropped by bug) |
| **#6** | **50** | `1600 px` EXIF-preserved (`35.8 MB`) | Fixed `multipart/form-data` (all 15 opts) | **COMPLETED** | `238.53 s` | `2.70 GiB` | All 7 outputs validated (`8.43 cm/px` avg GSD) |
| **#7** | **50** | **ORIGINAL `4896×3672` (18 MP, `343.21 MiB`)** | **Fixed `multipart/form-data`, `max-concurrency=4`, `9.7 GiB` RAM + `16 GiB` swap** | **COMPLETED** | **`907.95 s`** | **`9.15 GiB` RAM + `8.47 GiB` swap (`~17.6 GiB` peak)** | **ALL 7 full-res outputs validated! (`2.81 cm/px` avg GSD, zero resizing)** |
| **#8 (Native App)** | **50** | `1600 px` (`34.1 MiB`, **Project `#2`, Task `#2`**) | **100% Native UI/API → S3 → PG → Celery → NodeODM `863c9c03-...` (`standard`)** | **COMPLETED** | **`587.47 s`** | `~7.95 GiB` peak | **9/9 auto-registered assets (all 7 outputs + 2 hillshades, auto-selected uncompressed `31.60 MB` `.obj`), measurement `3,255.33 m²`, 6/6 exports HTTP `200`!** |
| **#9 (Native Full-Res Pilot)** | **50** | **ORIGINAL `4896×3672` (18 MP, `343.21 MiB`, Project `#3`, Task `#3`)** | **100% Native UI/API → S3 → PG → Celery → NodeODM (`low_memory`, zero resize, survived restart!)** | **COMPLETED** | **`931 s`** (`15m 31s`) | **`9,584 MiB` RAM + `8,192 MiB` swap (`~17.36 GiB` peak vs `~17.6 GiB` est.!), CPU `1,071.85%`** | **9/9 auto-registered assets (`7410×6384` `5.0 cm/px` ortho, `10.0 cm/px` DSM/DTM, `10.48 MB` `.laz`, `14.76 MB` `.obj`, `13.87 MB` PDF, `shots.geojson`), measurement `3,255.33 m²`, 6/6 exports HTTP `200`!** |

> **Exact Hardware Sizing Finding for Wingspann:** Full-resolution `50 × 18 MP` processing with `texrecon` local seam leveling peaked at **`9,367 MiB` RAM + `8,678 MiB` swap ≈ `17.6 GiB` combined footprint** (`3.4 GB` task disk). That explains why the earlier `7.57 GiB` WSL2 cap (without swap headroom) OOM'd. For smooth zero-swap production runs, provision **≥24–32 GB RAM** for 50–100 image surveys and **≥32–64 GB RAM** + `Large Dataset (Split-Merge)` for 500–1,000+ images.

---

## 3. Verified Run #7 Full-Resolution 18 MP Real Outputs (`6664f3c6-2c76-467b-a070-3f087a28aa2b`)

- **Input:** `50` untouched `SONY DSC-WX220` (`4896×3672`, `343.21 MiB`, `50/50` GPS, `0` duplicates, EXIF audit `7.309 s`, upload `2.53 s`)
- **Hardware Telemetry:** `12` CPUs, peak CPU **`1,144.6%`**, peak RAM **`9,367 MiB`**, peak Swap **`8,678 MiB`**, task disk **`3.4 GB`**, download archive **`423.89 MiB`**
- **ODM Timing:** **`874.45 s`** (`14m 34s`) engine / **`907.95 s`** (`15m 08s`) total wall-clock
- **Survey Coverage & Accuracy (consumer non-RTK GPS, no GCPs):**
  - Area: **`46,358.10 m²` (`4.64 ha`)** | Average GSD: **`2.811 cm/px`**
  - GPS CE90: **`0.746 m`** | LE90: **`1.106 m`** *(42% tighter than `1600 px` Run #6!)*
  - 3D Errors CE90: **`0.169 m`** | LE90: **`0.368 m`** *(41% tighter than `1600 px` Run #6!)*

| Output | File | Size | Real Verified Specs (AeroMap Validators) |
|---|---|---|---|
| **Orthomosaic** | `odm_orthophoto.tif` | **`85.44 MiB`** | `EPSG:32617`, **`7410×5923`**, exact **`5.0 cm/px`** (`3.798 s` inspect) |
| **DSM** | `dsm.tif` | **`12.32 MiB`** | `EPSG:32617`, **`3703×2961`**, exact **`10.0 cm/px`**, `223.61–274.62 m` (mean `245.05 m`, std `8.29 m`, `0.125 s`) |
| **DTM** | `dtm.tif` | **`17.48 MiB`** | `EPSG:32617`, **`3704×2961`**, exact **`10.0 cm/px`**, `216.55–267.51 m` (mean `241.83 m`, std `6.43 m`, `0.114 s`) |
| **Dense Point Cloud** | `odm_georeferenced_model.laz` | **`10.62 MiB`** | **`2,638,481` points** → `AMPC` stream `796,840` bytes (`0.346 s`) |
| **Textured 3D Mesh** | `odm_textured_model_geo.glb` | **`34.94 MiB`** | glTF `2.0`, **`101,260` vertices**, **`133,441` faces**, **`28` textures** (`0.001 s`) |
| **ODM Quality Report** | `report.pdf` | **`13.61 MiB`** | Generated natively by ODM `3.5.6` |
| **Camera Shots** | `shots.geojson` | **`0.02 MiB`** | Reconstructed camera poses |

### Downstream AeroMap GIS & AI Validators on Real Full-Res Run #7 Data
- **2.0 m Contours (`generate_contours_geojson`):** **`657` real GeoJSON contour lines**
- **Elevation Profile (`compute_elevation_profile`):** `191.31 m` horizontal / `200.92 m` terrain distance, gain **`21.88 m`**, loss **`0.54 m`**, avg slope **`11.15%`**, `31/31` valid samples
- **DSM vs DTM Height Diff (`compare_dems`):** `mean_dh = 3.18 m`, `max_dh = 35.85 m`
- **AI DEM Mound/Stockpile Detector (`detect_stockpiles_from_dem`):** **`18`** candidate features flagged for human review

---

## 4. Reference Run #6 (`1600 px`, Fast Validation Baseline)
- **Archive:** `141.44 MB`, **`238.53 s`**, **`2.70 GiB`** peak RAM, `8.43 cm/px` avg GSD, `1,084,566`-pt `.laz`, `100,081`-vert `.glb`, `479` contours, GPS CE90 `1.283 m` / LE90 `1.388 m`.

---

## 4. Independent Reference-Math GIS Validation (Previously Executed & Locked in `test_phase9.py`)
- Geodesic area/perimeter vs `pyproj.Geod(WGS84)` (Equator, `23.35°N`, `60°N`): **`0.000000%` error**
- UTM round-trip error: **`0.000000000 – 0.000000002 m`** (`≤ 2 nm`)
- Exact `20×20×5 m` platform volume: **`2000.0 m³`** (**`0.00%` error**); exact `-1200 m³` pit: **`-1200.0 m³`** (**`0.00%` error**)

---

## 5. Pending Larger-Scale Internal Runs
- `100`, `500`, and `1,000` full-resolution image benchmarks require an internal workstation/server with **≥16–32 GB RAM** (and `Large Dataset (Split-Merge)` for 500–1,000+ images).
- Trained building/road `.onnx` weights are not yet placed in `storage/models/`.

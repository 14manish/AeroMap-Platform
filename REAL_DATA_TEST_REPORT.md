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
| **#6** | **50** | **`1600 px` EXIF-preserved (`35.8 MB`)** | **FIXED `multipart/form-data` (all 15 opts)** | **COMPLETED** | **`238.53 s`** | **`2.70 GiB`** | **ALL 7 real outputs generated & validated!** |

> **Hardware Guidance for Wingspann:** For full-resolution `18–20 MP` raw drone surveys (50–1,000+ images), configure **≥16–32 GB RAM** on the internal Linux server (or WSL2 `.wslconfig`) and use `Large Dataset (Split-Merge)` for 500–1,000+ photo flights.

---

## 3. Verified Run #6 Real Outputs (`7f` → `aad01423-db95-4465-af8a-f81cba888ee6`)

- **Archive:** `141.44 MB` (`all.zip`)
- **Survey Coverage:** **`46,390.20 m²` (`4.64 ha`)**, **`49 / 50`** shots reconstructed (`1` component, `26,909` observations, avg track length **`3.69`**)
- **ODM Accuracy Stats (consumer non-RTK GPS, no GCPs):**
  - GPS CE90: **`1.283 m`** | LE90: **`1.388 m`** | avg error: `1.126 m`
  - 3D errors CE90: **`0.288 m`** | LE90: **`0.689 m`** | avg error: `0.351 m`

| Output | File | Size | Real Verified Specs (AeroMap Validators) |
|---|---|---|---|
| **Orthomosaic** | `odm_orthophoto.tif` | `35.70 MB` | `EPSG:32617`, `4787×3800`, **`7.587 cm/px`**, `4` bands (`0.482 s` inspect) |
| **DSM** | `dsm.tif` | `11.38 MB` | `EPSG:32617`, `3632×2883`, **`10.0 cm/px`**, `220.26–265.64 m` (mean `243.23 m`, std `8.17 m`) |
| **DTM** | `dtm.tif` | `17.47 MB` | `EPSG:32617`, `3632×2883`, **`10.0 cm/px`**, `220.19–263.51 m` (mean `240.74 m`, std `6.84 m`) |
| **Dense Point Cloud** | `odm_georeferenced_model.laz` | `4.90 MB` | **`1,084,566` points** → streamed `49,299` into `789,096`-byte `AMPC` binary in `0.153 s` |
| **Textured 3D Mesh** | `odm_textured_model_geo.glb` | `7.08 MB` | glTF `2.0`, **`100,081` vertices**, **`144,557` faces**, **`15` materials/textures**, `367.2×300.3×45.8 m` (`0.001 s` inspect) |
| **ODM Quality Report** | `report.pdf` | `12.60 MB` | Generated natively by ODM `3.5.6` |
| **Camera Shots** | `shots.geojson` | `0.02 MB` | `49` reconstructed camera poses |

### Downstream AeroMap GIS & AI Validators on Real Run #6 Data
- **DSM vs DTM Height Diff (`survey_comparison.compare_dems`):** `mean_dh = 2.47 m`, `max_dh = 25.81 m` *(real trees/structures separated cleanly from bare-earth terrain)*
- **2.0 m Contours (`terrain_analysis.generate_contours_geojson`):** **`479` real GeoJSON contour lines**
- **Elevation Profile (`compute_elevation_profile`):** `187.11 m` horizontal / `191.19 m` terrain distance, gain **`13.48 m`**, loss **`1.12 m`**, avg slope **`6.61%`**, `31/31` valid samples (`0.464 s` total)
- **AI DEM Mound/Stockpile Detector (`ai_intelligence.detect_stockpiles_from_dem`):** **`20`** candidate features flagged for human review

---

## 4. Independent Reference-Math GIS Validation (Previously Executed & Locked in `test_phase9.py`)
- Geodesic area/perimeter vs `pyproj.Geod(WGS84)` (Equator, `23.35°N`, `60°N`): **`0.000000%` error**
- UTM round-trip error: **`0.000000000 – 0.000000002 m`** (`≤ 2 nm`)
- Exact `20×20×5 m` platform volume: **`2000.0 m³`** (**`0.00%` error**); exact `-1200 m³` pit: **`-1200.0 m³`** (**`0.00%` error**)

---

## 5. Pending Larger-Scale Internal Runs
- `100`, `500`, and `1,000` full-resolution image benchmarks require an internal workstation/server with **≥16–32 GB RAM** (and `Large Dataset (Split-Merge)` for 500–1,000+ images).
- Trained building/road `.onnx` weights are not yet placed in `storage/models/`.

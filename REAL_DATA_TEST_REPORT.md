# AeroMap Platform — Real-World Data Validation Report (Phase 9)

**Date:** 2026-12-24  
**Policy:** Zero fabricated processing results. Missing external datasets or weights are reported explicitly as blockers.

---

## 1. Real Drone Survey Datasets Availability

| Target Scale | Dataset Status | Evidence |
|---|---|---|
| **50 real drone images** | **Blocked by external requirements** | No real survey dataset (`.jpg`/`.tif` with real flight overlap) exists in the repository or workspace |
| **100 real drone images** | **Blocked by external requirements** | Same |
| **500 real drone images** | **Blocked by external requirements** | Same |
| **1,000 real drone images** | **Blocked by external requirements** | Same (also note host Docker RAM is **7.57 GiB** total / **~5.74 GiB** free, which will constrain 500–1,000 image dense reconstructions without split-and-merge or swap) |

### Live Processing Engine Verified Ready for Datasets
- **Endpoint:** `http://127.0.0.1:3002/info` (`aeromap-nodeodm`)
- **Versions:** NodeODM `2.2.4` / ODM `3.5.6`
- **Resources reported:** `16` CPU cores, `8,124,006,400` bytes (`7.57 GiB`) total RAM, `6,160,150,528` bytes (`5.74 GiB`) available RAM, `maxParallelTasks: 1`
- **Option Compatibility:** `21/21` options in `processing_config.py` match live ODM `3.5.6`.

---

## 2. Independent Reference-Math GIS Validation (EXECUTED)

Executed via `gis_validate_phase9.py` and locked into `tests/test_phase9.py`:

| Check | AeroMap Output | Independent Reference | Error | Result |
|---|---|---|---|---|
| Geodesic area — Equator `(0°N, 10°E)` | `12309.072 m²` | `pyproj.Geod(WGS84)`: `12309.072 m²` | `0.000000%` | **PASS** |
| Geodesic perimeter — Equator | `443.788 m` | `pyproj.Geod(WGS84)`: `443.788 m` | `0.000000%` | **PASS** |
| Geodesic area — Ranchi `(23.35°N, 85.33°E)` | `11324.734 m²` | `pyproj.Geod(WGS84)`: `11324.734 m²` | `0.000000%` | **PASS** |
| Geodesic area — High-Lat `(60°N, 10°E)` | `1006986.445 m²` | `pyproj.Geod(WGS84)`: `1006986.445 m²` | `0.000000%` | **PASS** |
| UTM round-trip `(23.35, 85.33)` → `32645` | `0.000000000 m` | WGS84 inverse | `< 1 nm` | **PASS** |
| UTM round-trip `(37.7749, -122.4194)` → `32610` | `0.000000002 m` | WGS84 inverse | `2 nm` | **PASS** |
| UTM round-trip `(-33.8688, 151.2093)` → `32756` | `0.000000000 m` | WGS84 inverse | `< 1 nm` | **PASS** |
| UTM round-trip `(60.1699, 24.9384)` → `32635` | `0.000000002 m` | WGS84 inverse | `2 nm` | **PASS** |
| Exact `20×20×5 m` Platform Volume (`EPSG:32645`) | `cut=2000.0 m³, fill=0.0 m³, net=2000.0 m³` | Exact analytical: `2000.0 m³` | `0.00%` | **PASS** |
| Exact `20×20×3 m` Pit Volume (`EPSG:32645`) | `cut=0.0 m³, fill=1200.0 m³, net=-1200.0 m³` | Exact analytical: `-1200.0 m³` | `0.00%` | **PASS** |

---

## 3. End-to-End Photogrammetry Artifact Matrix

| Output | Unit/Synthetic Verified | Real Drone Imagery Verified |
|---|---|---|
| Orthomosaic + XYZ Tiles + COG | YES (`test_env_unlocked.py`, `rasterio`) | **Pending real dataset** |
| DSM + Hillshade | YES (`test_env_unlocked.py`) | **Pending real dataset** |
| DTM (bare-earth ground filter) | Partially (synthetic import only) | **Pending real dataset** |
| Textured 3D Mesh (OBJ/PLY/GLB) | YES (`test_phase3.py`) | **Pending real dataset** |
| Dense Point Cloud (LAS/LAZ/AMPC) | YES (`test_env_unlocked.py`, `test_phase3.py`) | **Pending real dataset** |
| Contours + Elevation Profiles | YES (`test_phase2.py`) | **Pending real dataset** |
| ODM Quality Report PDF | Not yet generated from real ODM run | **Pending real dataset** |
| ONNX Building / Road Segmentation | Runtime verified (`onnxruntime 1.32.0`) | **Blocked — no trained `.onnx` weights** |

---

## 4. How to Complete Real-Data Validation

1. Download a legally licensed open drone dataset (e.g., OpenDroneMap sample datasets: `aukerman`, `bellus`, or `brighton_beach`, checking each dataset's license).
2. Create a project in AeroMap, upload via **Images & GPS**, select **aeromap-nodeodm** (`http://127.0.0.1:3002`), and run `Standard Mapping` / `High Accuracy Survey`.
3. Record actual wall-clock runtime, peak RAM (`docker stats`), disk output size, ODM reprojection error, and checkpoint RMSE here.

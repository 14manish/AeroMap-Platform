# AeroMap Platform V1.0 — GIS & Survey Accuracy Validation Report

**Date:** 2026-12-26  
**Policy:** No centimetre-level absolute accuracy claims are made without independent ground checkpoints (GCPs/checklists) or verified RTK/PPK control data.

---

## 1. Independent Reference Comparison Table (Synthetic + Real Full-Res Aukerman DSM)

| Measurement / Transform | AeroMap Result | Independent Reference | Abs Diff | % Diff | Accepted Tolerance | Status |
|---|---|---|---|---|---|---|
| Area: Equator `(0°N, 10°E)` ~111 m box | `12,309.072 m²` | `pyproj.Geod(WGS84)`: `12,309.072 m²` *(UTM Shapely: `12,303.003 m²`)* | `0.0000 m²` | **`0.000000%`** *(0.0493% vs UTM)* | `<= 0.01%` geodesic | **PASS** |
| Perimeter: Equator ~111 m box | `443.788 m` | `pyproj.Geod(WGS84)`: `443.788 m` | `0.0000 m` | **`0.000000%`** | `<= 0.01%` | **PASS** |
| Area: Ranchi `(23.35°N, 85.33°E)` ~110 m box | `11,324.734 m²` | `pyproj.Geod(WGS84)`: `11,324.734 m²` *(UTM Shapely: `11,323.824 m²`)* | `0.0000 m²` | **`0.000000%`** *(0.0080% vs UTM)* | `<= 0.01%` geodesic | **PASS** |
| Perimeter: Ranchi ~110 m box | `426.010 m` | `pyproj.Geod(WGS84)`: `426.010 m` | `0.0000 m` | **`0.000000%`** | `<= 0.01%` | **PASS** |
| Area: Aukerman `(41.304°N, -81.752°W)` ~100 m box | `10,044.981 m²` | `pyproj.Geod(WGS84)`: `10,044.981 m²` *(UTM Shapely: `10,037.926 m²`)* | `0.0000 m²` | **`0.000000%`** *(0.0703% vs UTM)* | `<= 0.01%` geodesic | **PASS** |
| Perimeter: Aukerman ~100 m box | `400.900 m` | `pyproj.Geod(WGS84)`: `400.900 m` | `0.0000 m` | **`0.000000%`** | `<= 0.01%` | **PASS** |
| Area: High-Lat `(60°N, 10°E)` ~1 km box | `1,006,986.445 m²` | `pyproj.Geod(WGS84)`: `1,006,986.445 m²` *(UTM Shapely: `1,006,259.136 m²`)* | `0.0000 m²` | **`0.000000%`** *(0.0723% vs UTM)* | `<= 0.01%` geodesic | **PASS** |
| Perimeter: High-Lat ~1 km box | `4,013.950 m` | `pyproj.Geod(WGS84)`: `4,013.950 m` | `0.0000 m` | **`0.000000%`** | `<= 0.01%` | **PASS** |
| Multi-point Distance: Aukerman 3-pt polyline | `141.796 m` | `pyproj.Geod.inv`: `141.796 m` | `0.0000 m` | **`0.000000%`** | `<= 0.01%` | **PASS** |
| Coord RT: Ranchi (`EPSG:32645`) | `0.000000000 m` | Exact inverse `0.0 m` | `< 1 nm` | `0.0000%` | `<= 0.001 m` | **PASS** |
| Coord RT: Aukerman (`EPSG:32617`) | `0.000000000 m` | Exact inverse `0.0 m` | `< 1 nm` | `0.0000%` | `<= 0.001 m` | **PASS** |
| Coord RT: Sydney (`EPSG:32756`) | `0.000000000 m` | Exact inverse `0.0 m` | `< 1 nm` | `0.0000%` | `<= 0.001 m` | **PASS** |
| Coord RT: Helsinki (`EPSG:32635`) | `0.000000002 m` | Exact inverse `0.0 m` | `2 nm` | `0.0000%` | `<= 0.001 m` | **PASS** |
| Exact `20×20×5 m` Synthetic Platform Cut (`EPSG:32645`) | `2,000.0 m³` | Analytical prism: `2,000.0 m³` | `0.00 m³` | **`0.000%`** | `<= 0.5%` | **PASS** |
| Exact `20×20×3 m` Synthetic Pit Fill (`EPSG:32645`) | `1,200.0 m³` | Analytical pit: `1,200.0 m³` | `0.00 m³` | **`0.000%`** | `<= 0.5%` | **PASS** |
| Spot Elevation: Real Aukerman DSM center | `239.81 m` | Independent `rasterio` bilinear: `239.81 m` | `0.0000 m` | **`0.000%`** | `<= 0.01 m` | **PASS** |
| Profile Horizontal Distance (Real DSM) | `144.27 m` | UTM planar `hypot(120,80)`: `144.22 m` | `0.048 m` | **`0.033%`** *(UTM scale factor)* | `<= 0.2%` | **PASS** |
| Profile 3D Terrain Distance (Real DSM) | `144.30 m` | Independent `rasterio` NN 3D sum: `144.25 m` | `0.050 m` | **`0.035%`** | `<= 0.5%` | **PASS** |
| Real DSM Cut Vol (`20×20 m @ 240.0 m` plane) | `442.63 m³` | Independent `rasterio` window sum: `439.40 m³` | `3.23 m³` | **`0.736%`** *(edge pixel inclusion)* | `<= 1.0%` | **PASS** |
| Real DSM Fill Vol (`20×20 m @ 240.0 m` plane) | `62.17 m³` | Independent `rasterio` window sum: `62.13 m³` | `0.04 m³` | **`0.063%`** | `<= 1.0%` | **PASS** |
| Contours (`2.0 m` interval, Real DSM) | `629` lines (`226.0–266.0 m`) | Exact `2.0 m` multiples across DSM range | `0.0 m` | `0.0%` | Exact step multiples | **PASS** |

*Note: Full-resolution Aukerman WGS84 ↔ UTM area differences (`0.008%–0.072%`) reflect the expected Transverse Mercator scale factor vs ellipsoidal geodesic area.*

---

## 2. Real Full-Resolution Survey Metadata (`CC0-1.0` Aukerman, 50 × 18 MP)
- **Coordinate System:** `EPSG:32617` (UTM Zone 17N, WGS84)
- **Survey Area:** `46,358.10 m²` (`4.64 ha`) | **Average Source GSD:** `2.811 cm/px`
- **Exported Orthomosaic:** `7410×5923`, exact `5.0 cm/px` | **DSM/DTM:** `10.0 cm/px`
- **ODM Estimated Errors (consumer non-RTK GPS, NO independent GCPs):**
  - GPS CE90: **`0.746 m`** | LE90: **`1.106 m`**
  - 3D Errors CE90: **`0.169 m`** | LE90: **`0.368 m`**
- **DSM vs DTM Difference:** `mean_dh = 3.18 m`, `max_dh = 35.85 m`

## 3. Known Limitations & Vertical Datum Note
- **Vertical Datum / Geoid Corrections:** PostGIS container runs with `PROJ NETWORK_ENABLED=OFF`; local `.gtx`/`.tif` geoid grids are not yet bundled. Elevations remain in the source datum reported by ODM.
- **No GCPs in Aukerman Sample:** Reported GPS/3D errors above are ODM-estimated from consumer GPS tags only — not independently verified survey-grade accuracy.
- **Independent Desktop QGIS Verification:** Not executed inside this headless environment; reference checks above used independent `pyproj.Geod`, `shapely`, and `rasterio` window math directly.

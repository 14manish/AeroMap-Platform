# AeroMap Platform V1.0 — GIS & Survey Accuracy Validation Report

**Date:** 2026-12-26  
**Policy:** No centimetre-level absolute accuracy claims are made without independent ground checkpoints or verified RTK/PPK control data.

---

## 1. Independent Reference-Math Validation (Synthetic Exact Fixtures)

| Test | AeroMap Output | Independent Reference | Error | Status |
|---|---|---|---|---|
| Geodesic area — Equator `(0°N, 10°E)` | `12309.072 m²` | `pyproj.Geod(WGS84)`: `12309.072 m²` | **`0.000000%`** | **PASS** |
| Geodesic perimeter — Equator | `443.788 m` | `pyproj.Geod(WGS84)`: `443.788 m` | **`0.000000%`** | **PASS** |
| Geodesic area — Ranchi `(23.35°N, 85.33°E)` | `11324.734 m²` | `pyproj.Geod(WGS84)`: `11324.734 m²` | **`0.000000%`** | **PASS** |
| Geodesic area — High-Lat `(60°N, 10°E)` | `1006986.445 m²` | `pyproj.Geod(WGS84)`: `1006986.445 m²` | **`0.000000%`** | **PASS** |
| UTM round-trip `(23.35, 85.33)` → `32645` | `0.000000000 m` | WGS84 inverse | **`< 1 nm`** | **PASS** |
| UTM round-trip `(37.7749, -122.4194)` → `32610` | `0.000000002 m` | WGS84 inverse | **`2 nm`** | **PASS** |
| UTM round-trip `(-33.8688, 151.2093)` → `32756` | `0.000000000 m` | WGS84 inverse | **`< 1 nm`** | **PASS** |
| UTM round-trip `(60.1699, 24.9384)` → `32635` | `0.000000002 m` | WGS84 inverse | **`2 nm`** | **PASS** |
| Exact `20×20×5 m` Platform Volume (`EPSG:32645`) | `cut=2000.0 m³`, `fill=0.0 m³`, `net=2000.0 m³` | Exact analytical: `2000.0 m³` | **`0.00%`** | **PASS** |
| Exact `20×20×3 m` Pit Volume (`EPSG:32645`) | `cut=0.0 m³`, `fill=1200.0 m³`, `net=-1200.0 m³` | Exact analytical: `-1200.0 m³` | **`0.00%`** | **PASS** |

## 2. Real Full-Resolution Survey Validation (`CC0-1.0` Aukerman, 50 × 18 MP)
- **Coordinate System:** `EPSG:32617` (UTM Zone 17N, WGS84)
- **Survey Area:** `46,358.10 m²` (`4.64 ha`) | **Average Source GSD:** `2.811 cm/px`
- **Exported Orthomosaic:** `7410×5923`, exact `5.0 cm/px` | **DSM/DTM:** `10.0 cm/px`
- **ODM Estimated Errors (consumer non-RTK GPS, NO independent GCPs):**
  - GPS CE90: **`0.746 m`** | LE90: **`1.106 m`**
  - 3D Errors CE90: **`0.169 m`** | LE90: **`0.368 m`**
- **DSM vs DTM Difference:** `mean_dh = 3.18 m`, `max_dh = 35.85 m`
- **Contours (`2.0 m`):** `657` real GeoJSON lines
- **Elevation Profile:** `191.31 m` horizontal / `200.92 m` terrain distance, gain `21.88 m`, loss `0.54 m`, avg slope `11.15%`, `31/31` valid samples
- **Unit Handling:** Server-verified `m`, `m²`, `ha`, `acres`, `km²`, and `m³` (never raw screen pixels).

## 3. Known Limitations & Vertical Datum Note
- **Vertical Datum / Geoid Corrections:** PostGIS container runs with `PROJ NETWORK_ENABLED=OFF`; local `.gtx`/`.tif` geoid grids are not yet bundled. Elevations remain in source ellipsoid/orthometric datum reported by ODM.
- **No GCPs in Aukerman Sample:** Absolute accuracy above is ODM-estimated from consumer GPS tags only — not independently verified survey-grade accuracy.

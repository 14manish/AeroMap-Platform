# AeroMap Platform V1.0 — Offline Operation Validation Report

**Date:** 2026-12-26

## 1. External Dependency Audit (`templates/*.html` & `static/js/*.js`)

| Category | Status | Details |
|---|---|---|
| Leaflet `1.9.4` JS/CSS/icons | **100% Offline (Vendored)** | `static/vendor/leaflet/` — zero `unpkg.com` refs |
| Leaflet.draw `1.0.4` JS/CSS/sprites | **100% Offline (Vendored)** | `static/vendor/leaflet-draw/` — zero `unpkg.com` refs |
| WebGL 3D Mesh & Point Cloud Viewers | **100% Offline** | Pure self-contained JS (`mesh_viewer.js`, `pointcloud_viewer.js`) |
| Elevation Profile Charts & UI CSS | **100% Offline** | Pure SVG + `static/css/style.css` |
| Content Security Policy | **Hardened** | `script-src 'self' 'unsafe-inline'` (no external script hosts) |
| Photogrammetry Engine | **100% Offline** | Local `aeromap-nodeodm` container (`ODM 3.5.6`) |
| Database / Storage / Queue | **100% Offline** | Local `postgis`, `minio`, `valkey` containers |
| AI Runtimes | **100% Offline** | Local `onnxruntime 1.32.0`, `scikit-learn`, `scipy` |
| Satellite / Street Background Tiles | **Optional Internet** | Only `6` remaining lines in `gcp.html`, `project.html`, `live.js`, `map_workspace.js` reference ArcGIS/OSM background tiles; users can still work over their own orthomosaic/DEM layers with no basemap |

## 2. Verified Live Offline Assets Check
All `8/8` local vendor & core JS files returned HTTP `200` on `http://127.0.0.1:8080`. Automated test `test_offline_leaflet_and_csp_no_cdn_scripts` enforces zero `unpkg.com` regressions.

## 3. Remaining Optional Offline Improvement
- Bundle a local MBTiles / offline basemap tile server (e.g., GeoPackage/MBTiles of target Indian survey regions) for completely air-gapped field laptops needing street/satellite reference underneath projects before an orthomosaic exists.

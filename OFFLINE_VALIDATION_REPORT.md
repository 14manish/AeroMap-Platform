# AeroMap Platform V1.0 — Offline Operation Validation Report

**Date:** 2026-12-26

## 1. External Dependency Audit (`templates/*.html` & `static/js/*.js`)

| Category | Status | Details |
|---|---|---|
| Leaflet `1.9.4` JS/CSS/icons | **100% Offline (Vendored)** | `static/vendor/leaflet/` including `layers.png` & `layers-2x.png` — zero `unpkg.com` refs |
| Leaflet.draw `1.0.4` JS/CSS/sprites | **100% Offline (Vendored)** | `static/vendor/leaflet-draw/` — zero `unpkg.com` refs |
| Offline MBTiles Basemap Manager | **Implemented & Validated (NEW)** | `mbtiles_manager.py` (pure stdlib `sqlite3`, XYZ→TMS Y translation), `/api/basemaps`, `/api/basemaps/import`, `/api/basemaps/<name>`, `/media/basemaps/<name>/<z>/<x>/<y>.<ext>`, UI import + `Use` switcher in `/map-viewer/<pid>`. Live sample built from CC0-1.0 Aukerman (`aukerman_cc0_offline.mbtiles`, `19` tiles z14–z18, `1.29 MB`) |
| Orthomosaic-Only Base Layer | **Implemented (NEW)** | `None (Orthomosaic Only)` base option in Leaflet layer control — zero external map requests needed |
| Favicon | **100% Offline (Inline SVG)** | `/favicon.ico` returns `200 image/svg+xml` |
| WebGL 3D Mesh & Point Cloud Viewers | **100% Offline** | Pure self-contained JS (`mesh_viewer.js`, `pointcloud_viewer.js`) |
| Elevation Profile Charts & UI CSS | **100% Offline** | Pure SVG + `static/css/style.css` |
| Content Security Policy | **Hardened** | `script-src 'self' 'unsafe-inline'` (no external script hosts) |
| Photogrammetry Engine | **100% Offline** | Local `aeromap-nodeodm` container (`ODM 3.5.6`) |
| Database / Storage / Queue | **100% Offline** | Local `postgis`, `minio`, `valkey` containers |
| AI Runtimes | **100% Offline** | Local `onnxruntime 1.32.0`, `scikit-learn`, `scipy` |
| Satellite / Street Background Tiles | **Optional Online** | Explicitly labeled `(Optional Online)` in Layer Control; core mapping works over MBTiles or `None (Orthomosaic Only)` |

## 2. Verified Automated & Live Checks
- All `10/10` local vendor assets (`leaflet`, `leaflet-draw`, `layers.png`, `layers-2x.png`, `/favicon.ico`, core JS) return HTTP `200`.
- `test_offline_leaflet_and_csp_no_cdn_scripts` enforces zero `unpkg.com` regressions.
- `test_mbtiles_import_tms_xyz_translation_and_api` verifies SQLite MBTiles validation, import, XYZ→TMS translation, tile serving, missing-tile transparent PNG `200`, and deletion.
- Live `aukerman_cc0_offline.mbtiles` (`19` tiles, `1.29 MB`) loaded cleanly in `/app/storage/basemaps/`.

## 3. Remaining Optional Offline Improvement
- Bundle regional MBTiles basemaps (e.g., OpenStreetMap vector/raster extracts for Wingspann Indian survey regions) into `storage/basemaps/` for completely air-gapped field laptops before orthomosaics exist.

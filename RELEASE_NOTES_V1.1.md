# AeroMap Platform V1.1 — Release Notes (`v1.1.0-internal`)

**Release Name:** AeroMap Platform V1.1 — AI-Powered Internal Company Edition  
**Release Tag:** `v1.1.0-internal`  
**Previous Stable Tag:** `v1.0.0-internal-pilot` (`3d81260` — preserved)  
**Company:** Wingspann Global Private Limited  
**Date:** 2026-12-27  
**Verified Base Code Commit:** `882ae65` (`dev/platform-upgrade`)

---

## Highlights
- **3 MIT-Licensed Pretrained ONNX Models Installed & Persisted (`162.32 MiB`):**
  - `vegetation_openearthmap_unet.onnx` (`29.61 MiB`, OpenEarthMap 9-class U-Net — **default** for Building `cls 8`, Road `cls 4`, and Vegetation `cls 2,5,7`)
  - `building_segformer_b0_spacenet.onnx` (`14.32 MiB`, SegFormer-B0 SpaceNet 2 Paris)
  - `road_unet_massachusetts_256.onnx` (`118.39 MiB`, Massachusetts Roads U-Net)
- **Upgraded Tiled GeoTIFF AI Pipeline (`ai_intelligence.py`, `ai_routes.py`):**
  - Hann-window overlapping-tile probability stitching, per-model normalization (`minmax`, `unit_01`, `imagenet`), morphological noise removal, exact `rasterio.features.shapes` WGS84 GeoJSON polygonization, thinned road centerline length (`m`), deterministic `ExG RGB` vegetation option (*explicitly NOT equivalent to NIR NDVI*), georeferenced RGBA overlay PNGs, `GeoJSON / SHP / KML / KMZ / DXF / CSV` exports (**18/18 HTTP `200`**), and active-photogrammetry HTTP `409` conflict guard.
- **3-Tool AI Intelligence Workspace (`templates/ai.html`):**
  - Independent Building (red), Road (blue), and Vegetation (green) panels with model selection, orthomosaic picker, auto-synced threshold slider (`0.50` ONNX ↔ `0.12` `builtin_exg`), lightweight `overlay_layers` map payload, offline Leaflet overlay toggles, Approve/Reject review persistence, single-line `ACTIONS` buttons, tooltips, and accessible `<label for>` attributes.
- **Security & Code Quality Fixes:**
  - Fixed `app.py` RBAC endpoint typo (`api_ai_models_upload`/`delete` → `api_ai_model_upload`/`delete`) — verified `viewer` receives **HTTP `403`**.
  - Replaced `rasterio` `Affine` `*` with `@` in `ai_intelligence.py` (eliminated all 6 `PendingDeprecationWarning`s).
- **Verified Quality Metrics:**
  - Full regression suite: **`51 passed, 1 warning in 402.57s`** (single pass).
  - Live Chrome QA on `/ai/1` (`882ae65`): **7/7 PASS**, **0 console errors**, **0 a11y hints**, **0 HTTP 4xx/5xx**, **0 external requests**.
  - True Linux kernel `--network none` offline test: **VERIFIED** (`Errno 101 Network is unreachable`) for DSM stats, 629 contours, OBJ mesh, 2.64M-pt LAZ, all 3 AI detections + overlays + GeoJSON/SHP exports, PDF bytes, and MBTiles metadata.
  - Isolated AI model backup (`150.4 MiB` `.tar.gz`) & restore into separate Docker volume: **3/3 SHA-256 byte-for-byte match**.

---

## Safe Rollback Procedure (to `v1.0.0-internal-pilot`)

If an issue is discovered after upgrading, roll back code cleanly **without deleting database records, MinIO objects, or AI model weights**:

```powershell
# 1. Inspect current tags and stop ONLY web & worker (do NOT touch db, minio, erp-*, wgsp_*)
git tag -l -n1
docker compose stop web worker

# 2. Check out the previous stable release tag on a detached/rollback branch (never force-push main)
git fetch origin
git checkout -b rollback/v1.0.0-internal-pilot v1.0.0-internal-pilot

# 3. Rebuild and restart ONLY web and worker against the existing persistent volumes
docker compose up -d --build --no-deps web worker

# 4. Verify health
curl -fsS http://127.0.0.1:8080/api/health
```

- **Data safety:** Named volumes `aeromap-ai-main_postgis_data`, `aeromap-ai-main_minio_data`, and `aeromap-ai-main_aeromap_storage` are preserved untouched. Schema `v7` is backward-compatible with `v1.0.0-internal-pilot`.
- **AI weights:** `.onnx` models remain safely in `aeromap-ai-main_aeromap_storage:/app/storage/models` (or remove only if desired).

---

## Scope Reminder
Internal company release for **Wingspann Global Private Limited** only. No commercial license activation, billing, subscriptions, customer onboarding, or mandatory paid cloud APIs are included.

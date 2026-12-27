# AeroMap Platform V1.0 — Frontend & Integration Test Report

**Date:** 2026-12-26  
**Target:** Live Docker Compose Stack (`http://127.0.0.1:8080` → Nginx → Flask → PostgreSQL 16 → MinIO S3 → Celery/Valkey)  
**Data:** Real Project #1 (*Aukerman Full-Res 18MP Validation* — 3 chunked S3 uploads + all 7 full-res 50×18 MP outputs registered)

---

## 1. Live Page & Offline Asset Sweep (Executed)

- **Authenticated Live HTML Pages:** **`21 / 21` returned HTTP `200`**, `0` failures, **`0` `unpkg.com` CDN leaks**:
  - `/dashboard`, `/projects`, `/project/1`, `/processing`, `/map-viewer/1`, `/terrain/1`, `/3d-models/1`, `/point-clouds/1`, `/gcp/1`, `/compare/1`, `/reports/1`, `/ai/1`, `/multispectral/1`, `/thermal/1`, `/live`, `/3d-viewer`, `/upload`, `/admin`, `/settings`, `/orthomosaic/1`, `/measurements/1`
- **Previous Full Test-Client Route Sweep:** **`32 / 32` pages returned HTTP `200`** (`0` failures)
- **Offline Vendor & JS Assets (`8/8` HTTP `200`):**
  - `/static/vendor/leaflet/leaflet.js` (`147,552 B`), `leaflet.css` (`14,806 B`)
  - `/static/vendor/leaflet-draw/leaflet.draw.js` (`67,484 B`), `leaflet.draw.css` (`5,267 B`)
  - `/static/js/map_workspace.js`, `mesh_viewer.js`, `pointcloud_viewer.js`, `live.js`

## 2. Live Real-Data Endpoint Verification (Executed)
- **Orthomosaic Tile (`z18/71541/97990`):** HTTP `200` (`129,868 B` PNG)
- **DEM Summary (`DSM`):** `EPSG:32617`, `223.678–271.398 m` (mean `245.058 m`)
- **Spot Elevation Lookup:** center `(41.30423, -81.75217)` → **`239.81 m`**
- **Saved Contours:** **`657`** real `2.0 m` contour lines
- **3D Textured Mesh Stats:** **`101,260` verts / `133,441` faces / `28` textures** (`36.63 MB` `.glb`)
- **Point Cloud Stream:** **`2,638,481` pts**, streamed `AMPC` binary HTTP `200` (`160,232 B`)
- **Grounded AI Assistant:** Quoted live PostgreSQL `DTM` (`216.552–267.505 m`) & `DSM` stats
- **Branded Report (`Wingspann Global Private Limited`):** HTML preview HTTP `200` (`6,488 B`), PDF HTTP `200` (`2,627 B`, `%PDF-`)
- **Hardware Resource APIs:** `/api/system/resources` (`9.71 GiB` RAM / `8.15 GiB` free / `16.0 GiB` swap / `12` CPUs / `936.57 GiB` free disk), `/api/projects/1/estimate-resources`

## 3. Chrome Interactive Visual QA (Executed & Verified Post-Fix)

- **Status:** **PASS — 7/7 bug-fix & polish re-verification items verified live in Chrome** (`http://127.0.0.1:8080`, remote debugging enabled via `chrome://inspect/#remote-debugging`).
- **Bugs Found During Initial QA & Fixed:**
  1. **`/3d-models/1` Draco GLB crash (`CRITICAL`)** — `odm_textured_model_geo.glb` uses `KHR_draco_mesh_compression` (accessors without `bufferView`). Fixed `odm_processor.py` to prefer uncompressed `.obj` before `.glb`, upgraded `static/js/mesh_viewer.js` to support multi-primitive uncompressed GLBs, bump wireframe threshold to `250k` triangles, display MTL/UV/texture metadata, sync export links before preview parsing, and show a clean user-friendly Draco fallback error message. Registered real Aukerman `odm_textured_model_geo.obj` (`94,808` verts / `133,441` faces / `99,655` UVs) as asset `#10`.
  2. **`/point-clouds/1` solid-black RGB mode (`MAJOR`)** — `pointcloud_processor.py` unconditionally bit-shifted LAS `uint16` RGB values (`>> 8`), zeroing 8-bit `0–255` ODM/PDAL RGB channels to black. Fixed to shift `>> 8` only when `max_rgb > 255` (both uncompressed LAS and compressed LAZ). Synced `.cmode-btn` active button highlight on auto-switch to RGB in `static/js/pointcloud_viewer.js`.
  3. **`/project/1` MinIO S3 thumbnail 404s (`MAJOR`)** — `app.py:media_upload()` only checked `private` / local upload folders and never fetched `storage_backend == 's3'`. Fixed to stream S3 object bytes via `get_storage_backend().get_bytes(...)` with MIME detection.
  4. **`/map-viewer/1` & `/live` missing Leaflet `layers.png` (`MEDIUM`)** — Vendored `static/vendor/leaflet/images/layers.png` (`696 B`) and `layers-2x.png` (`1,259 B`) locally (HTTP `200`).
  5. **`/map-viewer/1` out-of-bounds orthomosaic edge tile 404s (`LOW/MEDIUM`)** — `media_ortho_tile()` and `media_task_tile()` now return a 1×1 transparent PNG (`200 OK`, `max_age=3600`) for missing edge tiles on valid owned projects.
  6. **Polish fixes:** Added `/favicon.ico` inline SVG (`200 image/svg+xml`), `autocomplete="new-password"` / `autocomplete="off"` on Admin Create User form, auto-scroll `#chat-box` on `/ai/1`, and defaulted `#node-select` on `/project/1` to the first `online` node.
- **Post-Fix Chrome Re-Verification Results:**
  - `/project/1` (`Images & GPS`): **PASS** — 3/3 S3 thumbnails HTTP `200`, 3/3 GPS markers; `Photogrammetry` defaults to `Configured NodeODM (nodeodm · online)`.
  - `/map-viewer/1`: **PASS** — `layers.png` HTTP `200`, real `5 cm/px` ortho + `657` contours aligned, **0 console errors, 0 HTTP 404s** across 75 requests.
  - `/3d-models/1`: **PASS** — Real OBJ `#10` renders in **Shaded**, **Wireframe**, and **Normals** WebGL modes (`94,808` verts / `133,441` tris); Draco GLB `#7` displays friendly message with 0 crashes.
  - `/point-clouds/1`: **PASS** — True-color **RGB** aerial points render cleanly (`49,783` of `2,638,481` pts, mean RGB `[120.6, 138.1, 74.9]`).
  - `/ai/1`: **PASS** — Grounded assistant chat auto-scrolls to bottom with cited `Sources:`.
  - `/admin`: **PASS** — Create User form no longer autofills admin credentials.
  - `/live`: **PASS** — `layers.png` HTTP `304`/cached `200`, **0 console errors, 0 HTTP 404s** across 35 requests.
- **Verified Post-Fix Screenshots (local artifact paths):**
  - Project `#1` `Images & GPS`: `steps/309/media_0.png`
  - Map Viewer `#1` (0 404s): `steps/324/media_0.png`
  - 3D Models `#1` OBJ Shaded / Wireframe / Normals: `steps/338/media_0.png`, `steps/342/media_0.png`, `steps/346/media_0.png`
  - Point Clouds `#1` true-color RGB: `steps/366/media_0.png`, `steps/373/media_0.png`
  - AI Intelligence `#1` auto-scrolled chat: `steps/383/media_0.png`
  - *(All under `C:/Users/manish/.gemini/antigravity/brain/a377b218-265d-4bae-94c4-c125ecb7aaf2/.system_generated/`.)*
- **Static XSS checks:** Prior unescaped `innerHTML` sinks in `live.js` and `map_workspace.js` are fixed and locked by `test_xss_sinks_removed_from_js`.
- **Minor Observation (non-blocking):** `evaluate_script` was denied by browser MCP policy during QA; all checks used native clicks, snapshots, console logs, network inspection, and screenshots.
- **Live post-polish check:** `/favicon.ico` (`200 image/svg+xml`, `241 B`), `layers.png` (`200`, `696 B`), `layers-2x.png` (`200`, `1,259 B`).

## 4. V1.0 Final Engineering Closure — Chrome QA Sweep (Projects `#1` & `#2`)
- `/dashboard`: **PASS** — live `Server Hardware Resources` card (`RAM 7.8/9.71 GiB`, `Swap 1.22/16 GiB`, `12 CPUs · 1 active`, `Disk 934.77/1006.85 GiB`). Screenshot: `steps/447/media_0.png`.
- `/project/2` (`Photogrammetry`): **PASS** — calibrated `Resource Estimate` (`50 imgs, 1.92 MP avg, 34.1 MiB → ~4.94 GiB peak, ~0.51 GiB disk, ~5.6 min, recommended: standard`). Screenshot: `steps/460/media_0.png`.
- `/map-viewer/1`: **PASS** — `Offline: Aukerman CC0 Offline (z14-z18)` active (`30/30` MBTiles HTTP `200`), `None (Orthomosaic Only)` option present, **0 console errors, 0 HTTP 404s**. Screenshot: `steps/475/media_0.png`.
- `/point-clouds/1`: **PASS** — initial active button highlight synced to `RGB`; `Intensity` button clickable with **0 JS errors**. Screenshots: `steps/484/media_0.png`, `steps/490/media_0.png`.
- `/3d-models/1`: **PASS** — export links update `#10` → `#7` on dropdown switch + friendly Draco fallback message.
- `/map-viewer/2`: **PASS** — Project `#2` auto-registered orthomosaic (`30/30` tiles HTTP `200`) + `Native E2E Test Polygon ✓` (`3,255.3 m²`). **0 console errors, 0 HTTP 404s**.
- `/3d-models/2`: **PASS** — Project `#2` auto-registered uncompressed `.obj` mesh `#17` (`189,664` verts / `275,149` tris / `197,350` UVs) rendered crisply in WebGL. **0 JS errors, 0 HTTP 404s**. Screenshot: `steps/543/media_0.png`.

## 5. Live AI Feature Detection Chrome QA (`/ai/1`, Post-Deployment)
- **Status:** **PASS — 7/7 live checks verified** (`http://127.0.0.1:8080/ai/1`, all 3 MIT `.onnx` models installed in persistent volume `aeromap_storage:/app/storage/models`).
- **Model Registry & Defaults:** `ml_object_detection: ready`, `onnxruntime: ready`, `weights: 3` (`Loadable`); all 3 cards default to `vegetation_openearthmap_unet.onnx (MIT)` and `0.50`; Vegetation slider auto-switches `0.50` ↔ `0.12` when toggling `builtin_exg`.
- **Live Inference Runs:**
  - `#1 ai_building`: `3` building(s) · `251.32 m²` (`3.63 s`, `approved` persisted across reload & container recreate)
  - `#2 ai_road`: `2,781.13 m²` · `~889.67 m` centerline (`3.38 s`)
  - `#3 ai_vegetation`: `77,782.06 m²` · `91.6%` cover (`3.57 s`)
- **Overlays & Exports:** Red/blue/green PNG overlays (`8.4 KB`, `13.1 KB`, `22.8 KB`, HTTP `200`) align accurately over the Aukerman `5 cm/px` orthomosaic; `Vegetation` checkbox cleanly toggles green layer independently; **18/18 export checks HTTP `200`** (`geojson`/`shp`/`kml`/`kmz`/`dxf`/`csv`, GeoJSON sizes `36,182 B` / `235,253 B` / `744,633 B`).
- **UI Polish Fixed & Re-Verified:** Single-line `GeoJSON / SHP / Approve / Reject` actions, limitation hover tooltip, accessible `<label for>` attributes, lightweight `overlay_layers` payload (no embedded GeoJSON blobs in HTML), and `viewer` RBAC `403` fix on model upload/delete.
- **Offline / Console Audit (Post-Rebuild):** **0 console messages** (0 JS errors, 0 a11y warnings), **0 HTTP 4xx/5xx**, **0 external internet requests** (`37/37` requests hit `127.0.0.1:8080` or `data:`).
- **Verified Screenshots:** `steps/565/media_0.png` (registry + 3 cards), `steps/598/media_0.png` (all 3 overlays), `steps/603/media_0.png` (Buildings + Roads only), `steps/622/media_0.png` (initial history table), `steps/656/media_0.png` (polished single-line Actions table).

## 6. V1.1 Release Smoke Verification (2026-12-27)
- **Live Backend & Page Check (`aeromap-web` + Nginx):** `/api/health` HTTP `200` (`postgresql` v7, `s3`, `celery`), Celery worker `pong`, `18/18` authenticated HTML pages HTTP `200` (`0` CDN leaks), all 5 Nginx security headers confirmed, `2,393 B` PDF report confirmed, all 3 AI analyses persisted across overnight restart (`#1 approved`, `#2/#3 pending`), RBAC `viewer` (`403`/`403`/`403`) and cross-user isolation (`404`).
- **Browser Subagent Note:** Zero code changes occurred between `882ae65` live Chrome QA (Section 5 above, 2026-12-26) and `v1.1.0-internal`. A fresh post-restart Chrome attach attempt on 2026-12-27 could not connect because Chrome remote debugging was not active after the host restart (`DevToolsActivePort` missing).

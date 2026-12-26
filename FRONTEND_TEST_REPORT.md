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

## 3. Chrome Interactive Visual QA Status (Honest Blocker)
- **Status:** **Pending Chrome Remote Debugging** (`DevToolsActivePort` not found — Chrome remote debugging was not enabled on this workstation during automated execution).
- **How to run interactively:** Enable `chrome://inspect/#remote-debugging` in Chrome and re-run visual screenshot capture against `http://127.0.0.1:8080/map-viewer/1`, `/3d-models/1`, and `/point-clouds/1`.
- **Static XSS checks:** Prior unescaped `innerHTML` sinks in `live.js` and `map_workspace.js` are fixed and locked by `test_xss_sinks_removed_from_js`.

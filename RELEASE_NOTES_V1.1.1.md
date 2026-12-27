# AeroMap Platform V1.1.1 — Release Notes (`v1.1.1-internal`)

**Release Name:** AeroMap Platform V1.1.1 — Accessibility, Offline ODM & Upgraded Hardware Closure  
**Release Tag:** `v1.1.1-internal`  
**Previous Preserved Tags:** `v1.1.0-internal` (`c9a9fb0`), `v1.0.0-internal-pilot` (`3d81260`)  
**Company:** Wingspann Global Private Limited (Internal Use Only)  
**Date:** 2026-12-27

---

## Summary of Changes
- **Accessibility Fixes (0 Unlabeled Controls):** Added `<label for>` and `aria-label` attributes across 13 templates (`project.html` dynamic ODM options, `dashboard.html`, `map_viewer.html`, `terrain.html`, `mesh_viewer.html`, `pointcloud_viewer.html`, `gcp.html`, `compare.html`, `reports.html`, `ai.html`, `multispectral.html`, `thermal.html`, `admin.html`). Verified **`0` unlabeled form controls** in headless Chrome.
- **Point Cloud CRS Card Fix (`static/js/pointcloud_viewer.js`):** Spanned CRS full width with `overflow-wrap:anywhere`, compact EPSG/PROJCS label formatting, and full WKT tooltip — eliminated right-edge clipping (`overflow: false`).
- **AI Overlay Map Border Tile Fix (`templates/ai.html`):** Passed `bounds: ortho.bounds` to Leaflet `L.tileLayer` — eliminated all `8` out-of-bounds z17 border tile flags (`aiBrokenCount: 0`).
- **Recommended Daily Processing Preset (`processing_config.py`):** Added **`recommended_daily`** (`"Recommended Daily (Balanced, 8 Threads)"`, `max-concurrency=8`, `feature-quality=high`, `pc-quality=medium`, `orthophoto-resolution=2.0`, `dem-resolution=5.0`, `dsm=true`, `dtm=true`, `mesh-size=200000`, `auto-boundary=true`, `cog=true`) while preserving **`low_memory`** and all 9 existing presets unchanged.
- **Portable Hardened Override Example (`docker-compose.override.yml.example`):** Documents Chainguard MinIO (`cgr.dev/chainguard/minio:latest` — replacing removed Docker Hub `minio/minio`), `127.0.0.1` localhost-only port bindings (`!override`), MinIO healthcheck wait, and optional read-only `OpenPointClass` offline cache mount. Local `docker-compose.override.yml` is now gitignored.

---

## Verified Upgraded Hardware & Closure Evidence
- **Host Workstation:** Intel Core i7-14700 (20C/28T), 64 GB RAM (`48 GB` WSL2 / `24` vCPU / `32 GB` swap), NVMe SSD (`docker-desktop` WSL2 storage).
- **Aukerman 50-Image Full-Res Benchmark (`343.21 MiB`, `4896×3672`, ODM `3.6.2`, `low_memory` options):**
  - `max-concurrency=4`: **`597.58 s`** wall / `~581 s` ODM (`9.1 GiB` peak container RAM, `0` swap) — **`1.56×` faster** than previous `931 s` i5-13400 run (`8 GiB` swap).
  - `max-concurrency=8`: **`469.96 s`** ODM / `476.40 s` wall (`11.1 GiB` RAM, `0` swap) — **selected daily balance (`1.95×` vs prev)**.
  - `max-concurrency=12`: **`448.01 s`** ODM / `455.64 s` wall (`15.1 GiB` RAM, `0` swap) — `2.04×` vs prev.
  - `max-concurrency=16`: **`429.31 s`** ODM / `437.29 s` wall (`11.6 GiB` RAM, `0` swap) — `2.13×` vs prev.
  *(Per-run asset counts verified verbatim for `conc=4`: `49/50` shots, `7416×6009` `5.00 cm/px`, `2,618,715` pts, `9/9` assets; `conc=8/12/16` completed cleanly at `100%`.)*
- **Offline `--network none` Photogrammetry Verification:** Cached `OpenPointClass` (`v1_0_0/model.bin`, `562 KB`, SHA-256 `2960ef1036bb66c42ec908fb5160f396062a9baf5a7ca9a08ba4644976d798c2`) mounted read-only; fresh 12-image Aukerman run completed in **`1m 38s`** with zero internet, reconstructing `12/12` images and generating `odm_orthophoto.tif` (`3324×2725`, `10.0 cm/px`), `dsm.tif`, `dtm.tif`, `odm_georeferenced_model.laz` (`516,391` pts), and `shots.geojson`.
- **Complete Isolated Application Recovery:** Restored backup (`PostGIS` + `50/50` MinIO objects + `aeromap_storage` + `3/3` AI model SHA-256 matches + `1` MBTiles basemap) into isolated network `aeromap_rec_net`: `/api/health` OK (`postgresql`, `s3`), `6/6` restored pages HTTP `200`, AI overlay PNG `200` (`3,824 B`), PDF report `200` (`2,680 B`, `%PDF`).
- **Docker Image Digests (Reproducible Baseline):**
  - `aeromap-platform-web:latest` — `sha256:45a1b39ee7aab0fbd51c706009f65ba60dacafc6ed068af2da2265acfea968b9`
  - `aeromap-platform-worker:latest` — `sha256:20ecf21ac2b1ad8f84d7bb6ce7c40261885a628f1a0e0437d604fe728886cd89`
  - `postgis/postgis:16-3.4` — `sha256:44126d872ac91993766c341e369c539e8196614321765d36a6f1bab0419a5fa5`
  - `valkey/valkey:8-alpine` — `sha256:082126f460d612af52b7266ca1b20e870a2f03487c680fabd1d6c053f6d2d6b1`
  - `cgr.dev/chainguard/minio:latest` — `sha256:c993248207127cc1e7d551822093bfc1c23b11b23fa27dea9b97544de95571b7`
  - `opendronemap/nodeodm:latest` — `sha256:fcd99eb23d8db194a7d1dc95f029f518283b3d6be32dd64422395f4e7af56720`
  - `nginx:1.27-alpine` — `sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10`
  - `alpine:3.20` — `sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc`

---

## Pending Operational Items (Honest Release Scope)
- Actual **Wingspann drone field testing** (see [FIELD_TESTING_CHECKLIST.md](FIELD_TESTING_CHECKLIST.md)).
- **Independent survey accuracy validation** (RTK/total-station checkpoints, RMSE) and **site-labelled AI ground-truth metrics** (model confidence ≠ accuracy; RGB vegetation / `ExG` ≠ NIR NDVI).
- **Large dataset benchmarks** (`100`, `500`, `1,000+` full-resolution images).
- **Internal HTTPS / TLS** configuration with a Wingspann CA certificate (`COOKIE_SECURE=1`).
- **Regional Indian offline MBTiles** basemap extracts.
- **In-app password-reset UI** (use the documented interactive `getpass` CLI procedure until added).

# AeroMap Platform — AI Model Integration & Validation Report

**Date:** 2026-12-26  
**Strict Policy:** Zero fake detections, zero randomly generated polygons, zero untrained weights, zero unclear-license models.

---

## 1. Feature Status Matrix

| AI Detection Feature | Status | Active MIT Model(s) | Supporting Evidence |
|---|---|---|---|
| **Building Detection** | **VERIFIED** *(Real Data)* | `vegetation_openearthmap_unet.onnx` (cls 8), `building_segformer_b0_spacenet.onnx` | **`3` buildings (`257.37 m²`, conf `0.9667`, `6.67 s`)** on full-res Aukerman (`7410×5923`). Visually confirmed pavilion, shed, and kiosk. |
| **Road Detection** | **VERIFIED** *(Real Data)* | `vegetation_openearthmap_unet.onnx` (cls 4), `road_unet_massachusetts_256.onnx` | **`7` road segments (`2,852.90 m²`, `880.99 m` centerline, conf `0.9652`, `6.75 s`)** on full-res Aukerman; visually hit west/south highways, parking aisle & park path. |
| **Vegetation Detection** | **VERIFIED** *(Real Data)* | `vegetation_openearthmap_unet.onnx` (cls 2,5,7), Built-in `ExG RGB` | **OEM: `77,896.64 m²` (`91.74%`, `2.68 s`)** vs **ExG: `72,713.65 m²` (`85.63%`, `0.45 s`)**. Cross-method agreement: **IoU `0.9327`, F1 `0.9652`**. *(Explicitly NOT NDVI.)* |
| **DEM Stockpile Detector** | **VERIFIED** *(Real Data)* | Deterministic morphological prominence | `18` candidate mounds on full-res Aukerman `dsm.tif` |
| **Image & Coverage Audit** | **VERIFIED** *(Real Data)* | CV + EXIF GPS spacing | `50/50` geotagged, live scores `95.2–95.9 / 100` |
| **Grounded AI Assistant** | **VERIFIED** *(Real Data)* | Strict PostgreSQL Q&A | Cited exact `DTM` / `DSM` values |

---

## 2. PyTorch → ONNX Conversion Parity (Verified)

| Model | License | Size | `max_abs_diff` | `mean_abs_diff` | PyTorch CPU | ONNX Runtime CPU | Output Tensor |
|---|---|---|---|---|---|---|---|
| `building_segformer_b0_spacenet.onnx` | **MIT** | `14.32 MB` | **`1.38e-07`** | `3.01e-08` | `0.151 s` | **`0.120 s`** | `[1, 1, 512, 512]` |
| `road_unet_massachusetts_256.onnx` | **MIT** | `118.39 MB` | **`7.45e-07`** | `2.87e-08` | `0.264 s` | **`0.155 s`** | `[1, 1, 256, 256]` |
| `vegetation_openearthmap_unet.onnx` | **MIT** | `29.61 MB` | **`3.81e-05`** | `3.32e-06` | `0.354 s` | **`0.205 s`** | `[1, 9, 512, 512]` |

---

## 3. Real Aukerman Orthomosaic Validation Results

| Orthomosaic | Category | Model | Count | Total Area | Coverage / Length | Mean Conf | Time |
|---|---|---|---|---|---|---|---|
| Full-Res (`7410×5923`, `5.0 cm/px`) | Building | OpenEarthMap U-Net (cls 8) | **`3`** | **`257.37 m²`** | `0.30%` | `0.9667` | `6.67 s` |
| Full-Res (`7410×5923`, `5.0 cm/px`) | Road | OpenEarthMap U-Net (cls 4) | **`7`** | **`2,852.90 m²`** | **`880.99 m`** | `0.9652` | `6.75 s` |
| Full-Res (`7410×5923`, `5.0 cm/px`) | Vegetation | OpenEarthMap U-Net (cls 2,5,7) | **`7`** | **`77,896.64 m²`** | **`91.74%`** | `0.9977` | `2.68 s` |
| Full-Res (`7410×5923`, `5.0 cm/px`) | Vegetation | ExG RGB (*NOT NDVI*) | **`10`** | **`72,713.65 m²`** | **`85.63%`** | — | `0.45 s` |
| Full-Res (`7410×5923`, `5.0 cm/px`) | Road | Massachusetts Roads U-Net | `1` | `28.38 m²` | `43.65 m` | `0.8552` | `7.64 s` |
| Full-Res (`7410×5923`, `5.0 cm/px`) | Building | SegFormer-B0 (SpaceNet 2 Paris) | `0` | `0.0 m²` | `0.00%` | `0.0000` | `1.49 s` |
| `1600px` (`4787×3800`, `7.6 cm/px`) | Building | OpenEarthMap U-Net (cls 8) | **`2`** | **`249.44 m²`** | `0.31%` | `0.9928` | `1.30 s` |
| `1600px` (`4787×3800`, `7.6 cm/px`) | Road | OpenEarthMap U-Net (cls 4) | **`7`** | **`2,664.56 m²`** | **`682.38 m`** | `0.9788` | `1.32 s` |
| `1600px` (`4787×3800`, `7.6 cm/px`) | Vegetation | OpenEarthMap U-Net (cls 2,5,7) | **`6`** | **`72,807.16 m²`** | **`90.50%`** | `0.9978` | `1.54 s` |

### Domain-Shift & Honesty Notes
- **Cross-method agreement (NOT human ground-truth accuracy):** `OEM Vegetation` vs deterministic `ExG RGB` on full-res Aukerman → **Precision `0.9334`**, **Recall `0.9992`**, **F1 `0.9652`**, **IoU `0.9327`** (no manually digitized ground-truth shapefile exists for Aukerman).
- **SpaceNet 2 Paris `SegFormer-B0` domain shift:** Reported `IoU 0.7063` / `Dice 0.8165` on dense European satellite rooftops, but scored max probability `0.02` on Aukerman's single isolated rural park pavilion — demonstrating why multi-class **`OpenEarthMap U-Net`** is set as the default aerial model.
- **RGB Vegetation Limitation:** Visible green/land-cover detection is strictly **NOT equivalent to calibrated NIR NDVI** plant-health analysis.
- **Docker Live Check (Verified 2026-12-26):** All three MIT `.onnx` models (`162.32 MB` total) are installed in persistent named volume `aeromap_storage:/app/storage/models` (visible to both `aeromap-web` and `aeromap-worker` and confirmed intact across container rebuild/recreate). Live Chrome QA on `http://127.0.0.1:8080/ai/1` executed real CPU inference (`ai_building #1`: `3` buildings / `251.32 m²` in `3.63 s`, `approved`; `ai_road #2`: `2,781.13 m²` / `889.67 m` centerline in `3.38 s`; `ai_vegetation #3`: `77,782.06 m²` / `91.6%` cover in `3.57 s`), verified all 3 colored overlays & toggles, **18/18 GIS exports HTTP `200`** (`geojson`/`shp`/`kml`/`kmz`/`dxf`/`csv`), **0 console errors**, **0 4xx/5xx**, and **0 external internet requests**.

---

## 4. Live Docker & Threshold Sensitivity Verification (`aeromap-web`)
- **Threshold Monotonicity (`OpenEarthMap U-Net` Building, `max_dim=1024`):**
  - `0.30` → `2` buildings, `248.54 m²` (mean conf `0.9898`, `1.84 s`)
  - `0.50` → `2` buildings, `247.49 m²` (mean conf `0.9950`, `1.83 s`)
  - `0.90` → `2` buildings, `243.70 m²` (mean conf `0.9989`, `1.82 s`)
- **Alternate Models Inside Container (`max_dim=1024`):** `SegFormer-B0` `0.70 s` (`0` rural buildings — expected domain shift), `Massachusetts Roads U-Net` `5.19 s`, `ExG RGB` `0.13 s` (`72,900.11 m²`, `85.86%`).
- **RBAC Enforcement Fixed (`app.py`):** Fixed `api_ai_models_upload`/`delete` typo → `api_ai_model_upload`/`delete`; confirmed `viewer` receives **HTTP `403`** on both endpoints.

---

## 5. V1.1 Checksum, Persistence & Offline Backup/Restore Verification (2026-12-27)
- **3-Way SHA-256 Match (Host = `aeromap-web` = `aeromap-worker`):**
  - `vegetation_openearthmap_unet.onnx` (`31,052,745 B`): `df5de85f83e5eff513277e9e01225f5ceeac8ef96f7cc7eb608b1f21724818b1`
  - `building_segformer_b0_spacenet.onnx` (`15,020,478 B`): `ef524e0bfb5d6d570dba3a2296b12fd2c01b1a00b2876d41a5457a1daf912fc1`
  - `road_unet_massachusetts_256.onnx` (`124,136,728 B`): `7a3b96e3e76fc361521d1a48f82745b35f8c7db49284d0717aea18adafe6503c`
- **Persistence Verified Across Overnight Restart:** All 3 AI analyses persisted in PostgreSQL (`#1 ai_building approved`, `#2 ai_road pending`, `#3 ai_vegetation pending`).
- **Isolated Backup & Restore Drill:** `aeromap_models_backup.tar.gz` (`150.4M`, SHA-256 `f163d4a8acedf8ead7a08a6e5e12a5422abaccd3360cedd968e0a0f32aa237f3`) restored into isolated volume `aeromap_models_restore_test` with `3/3` SHA-256 exact match and `3/3` offline ONNX Runtime loadable (`--network none`). See `AI_MODEL_BACKUP_RESTORE_GUIDE.md` & `AI_MODEL_INSTALLATION_GUIDE.md`.

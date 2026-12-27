# AeroMap Platform V1.1 — Wingspann Drone Field-Testing Checklist

**Organization:** Wingspann Global Private Limited  
**Honesty Notice:** **No Wingspann field flights have been executed yet.** Use this checklist and log template during pilot missions to collect real survey & AI ground-truth validation data. Do not record estimated values as measured results.

---

## 1. Pre-Flight & Flight Planning
- [ ] Define mission objective: Agricultural / Industrial / Construction / Building-Facade / Stockpile / Terrain.
- [ ] Plan **+20% survey buffer** outside target boundary to preserve edge overlap.
- [ ] Recommended overlap:
  - Terrain: **75% front / 65% side**
  - Agricultural / Stockpile / Industrial / Construction: **80% front / 70–75% side**
  - Buildings / 3D Facades: **85% front / 80% side** + double-grid oblique (`-45°` to `-65°`)
- [ ] Confirm GNSS fix (`>= 12` satellites) and record RTK/PPK base/rover correction status.

## 2. Camera Settings & Image Quality
- [ ] Capture original **JPEG** (or calibrated 16-bit **TIFF** for multispectral/radiometric thermal).
- [ ] Lock focus to infinity, fixed ISO `100–200`, fixed white balance, shutter speed `>= 1/1000 s` (avoid motion blur).
- [ ] Prefer uniform overcast or solar elevation `> 30°`.
- [ ] **Never resize or strip EXIF GPS tags** before upload.

## 3. GCPs, RTK/PPK & Independent Checkpoints
- [ ] Place **>= 5 GCPs** (corners + center) using high-contrast `>= 60 cm` checkerboard targets.
- [ ] Place **>= 3 independent checkpoints** surveyed separately and flagged `is_checkpoint = true` in `/gcp/<pid>` (excluded from ODM bundle adjustment!).
- [ ] Record horizontal/vertical datum, coordinate system (e.g., UTM zone / WGS84), and survey instrument precision.

## 4. Upload & Photogrammetry Processing
- [ ] Create project in AeroMap; upload untouched originals via `/project/<pid>` → `Images & GPS`.
- [ ] Verify GPS footprint markers, `0` duplicate SHA-256 flags, and review CV blur/exposure warnings.
- [ ] Review **Resource Estimate (calibrated)** before launching (`Low Memory` / `Standard` / `High Accuracy` / `Split-Merge`).
- [ ] Record **Task ID, start/end timestamps, wall-clock duration, peak RAM, peak swap, peak CPU, and disk usage**.

## 5. Output Quality Verification
- [ ] **Orthomosaic:** Check seamlines, edge cropping, building roof lean, CRS, and GSD (`cm/px`).
- [ ] **DSM / DTM:** Inspect elevation range, hillshade continuity, and bare-earth filtering under trees/buildings.
- [ ] **GIS Measurements:** Compare at least **3 tape/RTK/total-station ground distances**, **1 known area**, and **1 stockpile volume** against AeroMap measurements. Record absolute & `%` difference.
- [ ] **3D Model & Point Cloud:** Inspect OBJ mesh in Shaded/Wireframe/Normals; inspect LAS/LAZ in RGB/Elevation/Classification/Intensity.

## 6. AI Detection & Manual Ground-Truth Validation
- [ ] Run **Building Detection** (default `vegetation_openearthmap_unet.onnx`, threshold `0.50`).
- [ ] Run **Road Detection** (default `vegetation_openearthmap_unet.onnx`, threshold `0.50`).
- [ ] Run **Vegetation Detection** (`OpenEarthMap U-Net` `0.50` **and** optional `ExG RGB` `0.12` — note RGB vegetation is **NOT** equivalent to NIR NDVI).
- [ ] Export detected GeoJSONs and manually digitize **ground-truth polygons** in QGIS (or independent GIS tool) over representative tiles covering true positives, missed objects, and shadows/clutter.
- [ ] Compute pixel/polygon metrics:
  - **Precision** = `TP / (TP + FP)`
  - **Recall** = `TP / (TP + FN)`
  - **F1 Score** = `2 × (Precision × Recall) / (Precision + Recall)`
  - **IoU** = `Area(Pred ∩ GT) / Area(Pred ∪ GT)`
- [ ] *Do not treat model confidence scores as measured accuracy.*

## 7. Pilot & Engineer Sign-Off Template

| Field | Value (Complete After Flight) |
|---|---|
| Flight Date / Site / Client | *TBD* |
| Drone / Camera / Sensor | *TBD* |
| Images / Resolution / Overlap | *TBD* |
| RTK/PPK Fix / GCPs / Checkpoints | *TBD* |
| AeroMap Task ID / Preset / Wall Time | *TBD* |
| Peak RAM / Swap / CPU / Disk | *TBD* |
| Checkpoint RMSE (XY / Z) | *TBD* |
| AI Building (P / R / F1 / IoU) | *TBD* |
| AI Road (P / R / F1 / IoU) | *TBD* |
| AI Vegetation (P / R / F1 / IoU) | *TBD* |
| Drone Pilot Feedback | *TBD* |
| Survey Engineer Acceptance (`Pass / Hold / Re-fly`) | *TBD* |

## 8. Field Acceptance Criteria
- Photogrammetry completes cleanly with all requested outputs auto-registered.
- No gross orthomosaic tearing, missing patches, or CRS shifts.
- Independent checkpoint RMSE meets project survey specification (verified before any survey-grade claim).
- GIS measurements agree within project tolerance against ground reference.
- AI detections reviewed by engineer (`Approve`/`Reject`), false positives logged, and accuracy metrics reported strictly against manually annotated ground truth.

# AeroMap Platform V1.0 — Wingspann Field Validation & Data Collection Guide

**Date:** 2026-12-26  
**Organization:** Wingspann Global Private Limited  
**Honesty Notice:** **No proprietary Wingspann field flights have been executed or recorded yet.** This document provides the standardized **pre-flight, data capture, upload, and post-processing QA checklist** for pilot flights across all 6 operational survey profiles.

---

## 1. Universal Drone Image Capture Standards
- **Format:** Original JPEG (or 16-bit radiometric TIFF for thermal/multispectral) — **never resize or strip EXIF tags** before uploading.
- **Metadata Required:** Valid WGS84 EXIF GPS latitude/longitude/altitude, camera make/model, focal length, and capture timestamp.
- **Shutter & Exposure:** Mechanical shutter preferred (or high shutter speed `>= 1/1000 s` on electronic shutter to avoid motion blur / rolling shutter); fixed manual ISO `100–200` and locked white balance.
- **Weather / Lighting:** Uniform overcast or mid-day sun (`> 30°` solar elevation) to minimize moving shadows and canopy glare.
- **Ground Control (when survey-grade accuracy is required):** Place **>= 5 well-distributed Ground Control Points (GCPs)** (4 corners + center) plus **>= 3 independent checkpoints** (excluded from ODM bundle adjustment!) surveyed via RTK GNSS / Total Station.

---

## 2. Profile-Specific Flight Parameters & Target Presets

| Survey Profile | Front / Side Overlap | AGL Altitude (typical) | Camera Angle | Recommended AeroMap Preset | Key Outputs & Checks |
|---|---|---|---|---|---|
| **1. Agricultural Land** | `80% / 70%` | `60–100 m` | Nadir (`-90°`) | `Agricultural Mapping` (or `Standard Mapping`) | RGB/multispectral ortho; **true `NDVI/NDRE` ONLY with calibrated NIR/RedEdge bands** (AeroMap blocks RGB-only NDVI) |
| **2. Industrial Areas** | `80% / 75%` | `50–80 m` | Nadir + optional `60°` oblique | `High Resolution Mapping` | Sharp edges on sheds/pipes/tanks; watch reflective metal roof glare & dynamic cranes |
| **3. Construction Sites** | `80% / 75%` | `40–70 m` | Double-grid (`-90°` + `-65°` oblique) | `High Accuracy Survey` | Weekly multi-date `Compare Surveys` + cut/fill volumes; keep GCPs fixed outside active earthworks |
| **4. Buildings & Facades** | `85% / 80%` | `25–50 m` | Cross-grid + `45°` oblique / orbit | `3D Reconstruction` | Textured `.obj` mesh (Shaded/Wireframe/Normals) + dense `.laz` point cloud |
| **5. Stockpiles / Mining** | `80% / 75%` | `40–70 m` | Nadir + perimeter oblique | `High Accuracy Survey` | Toe-line polygon volume (`best_fit_plane` or `lowest_point`), `0.5–1.0 m` contours, AI mound check |
| **6. Terrain Mapping** | `75% / 65%` | `80–120 m` | Nadir (`-90°`) | `Standard Mapping` (or `Split-Merge` if `>= 500` imgs) | Bare-earth `DTM` (note limitations under dense canopy!), `DSM`, hillshade, slope, elevation profiles |

---

## 3. Field Data Collection Checklist (Per Mission)
- [ ] Flight plan covers **+20% buffer** beyond site boundary so edges have full overlap.
- [ ] Camera lens clean, focus locked at infinity (no auto-focus hunting).
- [ ] Time/date & GNSS fix verified (`>= 12` satellites; record RTK/PPK fix mode separately).
- [ ] GCP targets high-contrast checkerboard (`>= 60 cm`), visible from nadir, surveyed with horizontal/vertical precision recorded.
- [ ] Independent checkpoints marked distinctly (`is_checkpoint = true` in AeroMap `/gcp`).
- [ ] Copy SD card to local project folder + run quick visual check for blurry/dark/overexposed frames.
- [ ] Upload untouched originals to AeroMap (`/project/<pid>` → `Images & GPS`) and verify **GPS Footprint Map**, duplicate count (`0`), and CV exposure warnings.
- [ ] Review **Resource Estimate (calibrated)** banner before starting processing (`Low Memory` / `Split-Merge` on 16 GB workstations; ≥32–64 GB RAM server for 500+ full-res images).
- [ ] After completion: record actual wall-clock time, GSD, GPS/3D errors, independent checkpoint RMSE, and save branded PDF report via `/reports/<pid>`.

---

## 4. Field Validation Log Template (To Be Completed by Wingspann Pilots)

| Flight # | Date | Site Type | Location | Drone / Camera | Images / Res | Overlap | GCPs / Checkpoints | Task ID | GSD (cm/px) | Checkpoint RMSE (XY/Z) | Sign-Off |
|---|---|---|---|---|---|---|---|---|---|---|---|
| *TBD* | — | Agricultural | — | — | — | — | — | — | — | — | — |
| *TBD* | — | Industrial | — | — | — | — | — | — | — | — | — |
| *TBD* | — | Construction | — | — | — | — | — | — | — | — | — |
| *TBD* | — | Building | — | — | — | — | — | — | — | — | — |
| *TBD* | — | Stockpile | — | — | — | — | — | — | — | — | — |
| *TBD* | — | Terrain | — | — | — | — | — | — | — | — | — |

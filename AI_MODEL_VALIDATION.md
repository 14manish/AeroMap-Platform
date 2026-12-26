# AeroMap Platform V1.0 — AI Model Integration & Validation Report

**Date:** 2026-12-26  
**Strict Policy:** Zero dummy polygons, random detections, or fabricated confidence values.

---

## 1. Installed AI Runtime & Registry Status
- **ONNX Runtime:** `onnxruntime 1.32.0` (CPUExecutionProvider) installed in both Windows dev environment and Docker image
- **Other ML/CV libs:** `scikit-learn 1.10.0`, `opencv-python`, `scipy`, `numpy`
- **Model Registry (`storage/models/`):** Implemented (`GET /api/ai/models`, `POST /api/ai/models/upload`, `DELETE /api/ai/models/<name>`, real graph validation via `onnxruntime.InferenceSession`). **Current directory contents: EMPTY** — no trained building-footprint or road-extraction `.onnx` weights are bundled yet.
- **UI Honesty:** Deep-learning detection requests return HTTP `503` (`model_unavailable`) until real `.onnx` weights are uploaded.

## 2. Validated Non-Weight AI Analyzers (Tested on Real Aukerman Data)

| Analyzer | Input Validated | Real Result | Human Review |
|---|---|---|---|
| **Image Quality & Coverage Audit** | Real Aukerman `50 × 18 MP` EXIF + CV | `50/50` geotagged, `0` duplicates, live uploads scored `95.2–95.9 / 100` | Supported |
| **DEM Morphological Stockpile / Mound Detector** | Real Run #7 full-res Aukerman `dsm.tif` (`3703×2961`) | **`18` candidate features** (GeoJSON polygons + volume estimate) | **Approve / Reject** UI |
| **Aligned DEM Change-Cluster Extractor** | Synthetic multi-date fixtures (`test_phase6.py`) | Passed (`fill_raised` / `cut_lowered`) | **Approve / Reject** UI |
| **Grounded AI Survey Assistant** | Live Project #1 PostgreSQL DB | Quoted exact live `DTM` (`216.552–267.505 m`, mean `241.83 m`) & `DSM` stats | Source-cited |

## 3. External Blocker for Deep-Learning Segmentation
- Appropriately licensed trained `.onnx` weights for **building footprint segmentation**, **road extraction**, and **vegetation segmentation** (plus tile-based large-orthomosaic stitching & georeferenced polygon conversion) are not yet installed in `storage/models/`. Upload vetted Apache-2.0/MIT/CC-licensed `.onnx` models via `/ai` when available.

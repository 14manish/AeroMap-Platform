# AeroMap Platform V1.0 — AI Model Integration & Validation Report

**Date:** 2026-12-26  
**Strict Policy:** Zero dummy polygons, random detections, or fabricated confidence values.

---

## 1. Installed AI Runtime, Registry & Tiled GeoTIFF Pipeline
- **ONNX Runtime:** `onnxruntime 1.32.0` (`CPUExecutionProvider`) installed in both Windows dev environment and Docker image.
- **Other ML/CV libs:** `scikit-learn 1.10.0`, `opencv-python`, `scipy`, `numpy`, `rasterio`.
- **Single-Image ONNX Pipeline:** `POST /api/projects/<pid>/ai/detect-ml` (now S3-cache-aware; fetches missing local cache from MinIO automatically).
- **Tiled Orthomosaic GeoTIFF Pipeline (NEW in V1.0 closure):** `run_onnx_tiled_geotiff_inference()` + `POST /api/projects/<pid>/ai/detect-ml-ortho` reads windowed tiles from georeferenced orthomosaic GeoTIFFs (`rasterio.windows`), runs real CPU ONNX inference with overlap padding, applies sigmoid normalization for logit outputs, extracts connected components above `threshold`, converts detections to **WGS84 GeoJSON polygons** with mean confidence and area (`m²`), and persists them into `ai_analyses` for human **Approve / Reject** review.
- **Model Registry (`storage/models/`):** Implemented (`GET /api/ai/models`, `POST /api/ai/models/upload`, `DELETE /api/ai/models/<name>`, graph validation via `onnxruntime.InferenceSession`). **Current directory contents: EMPTY.**
- **UI Honesty:** Deep-learning endpoints return HTTP **`503 model_unavailable`** until license-cleared `.onnx` weights are uploaded.

## 2. Licensing Check on Candidate Pretrained Weights
- Checked `geobase/building-footprint-segmentation` on Hugging Face (`onnx/model.onnx`, `~29.9 MB`): listed under license **`"other"`** (custom/proprietary terms, not clearly Apache-2.0 / MIT). **Not bundled or downloaded** into AeroMap to preserve strict licensing hygiene.

## 3. Validated Non-Weight AI Analyzers (Tested on Real Aukerman Data)

| Analyzer | Input Validated | Real Result | Human Review |
|---|---|---|---|
| **Image Quality & Coverage Audit** | Real Aukerman `50 × 18 MP` EXIF + CV | `50/50` geotagged, `0` duplicates, live uploads scored `95.2–95.9 / 100` | Supported |
| **DEM Morphological Stockpile / Mound Detector** | Real Run #7 full-res Aukerman `dsm.tif` (`3703×2961`) | **`18` candidate features** (GeoJSON polygons + volume estimate) | **Approve / Reject** UI |
| **Aligned DEM Change-Cluster Extractor** | Synthetic multi-date fixtures (`test_phase6.py`) | Passed (`fill_raised` / `cut_lowered`) | **Approve / Reject** UI |
| **Grounded AI Survey Assistant** | Live Project #1 PostgreSQL DB | Quoted exact live `DTM` (`216.552–267.505 m`, mean `241.83 m`) & `DSM` stats | Source-cited |

## 4. External Blocker for Pretrained Building/Road/Vegetation Weights
- **Status:** Externally blocked pending license-cleared (Apache-2.0 / MIT / CC-BY) trained `.onnx` weights (e.g., exported from TorchGeo / SMP / in-house Wingspann training) placed into `storage/models/` or uploaded via `/ai`.

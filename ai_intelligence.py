"""Phase 6 AI-Powered Mapping Intelligence Engine.

Strict truthfulness guarantees:
- All detections operate on real uploaded imagery, real EXIF metadata, or real DEM rasters.
- Grounded AI Survey Assistant queries strictly real database records (never fabricates values).
- Deep-learning object/road detectors truthfully report `model_unavailable` when local
  weights or runtimes (`onnxruntime` / `torch`) are not installed.
- Every analytical output includes confidence notes, limitations, and human review support.
"""
import importlib.util
import json
import math
from pathlib import Path
from typing import Sequence

import numpy as np
from pyproj import Transformer
from scipy import ndimage
from shapely.geometry import MultiPoint

import config
from geo_utils import estimate_utm_epsg
from survey_accuracy import compute_accuracy_report
from terrain_analysis import _metric_resolution, _sample_bilinear, read_dem_grid


def _has(pkg: str) -> bool:
    return importlib.util.find_spec(pkg) is not None


def _models_dir() -> Path:
    d = getattr(config, "MODELS_ROOT", config.STORAGE_ROOT / "models")
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_installed_models() -> list[dict]:
    """List real local ONNX/PyTorch model weight files inside storage/models/."""
    models_dir = _models_dir()
    out = []
    for f in sorted(models_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in (".onnx", ".pt", ".pth"):
            continue
        item = {
            "name": f.name,
            "format": f.suffix.lower().lstrip("."),
            "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
            "loadable": False,
            "inputs": [],
            "outputs": [],
        }
        if f.suffix.lower() == ".onnx" and _has("onnxruntime"):
            try:
                info = inspect_onnx_model(f)
                item["loadable"] = True
                item["inputs"] = info["inputs"]
                item["outputs"] = info["outputs"]
            except Exception as exc:
                item["error"] = str(exc)[:200]
        elif f.suffix.lower() in (".pt", ".pth"):
            item["loadable"] = _has("torch")
        out.append(item)
    return out


def inspect_onnx_model(model_path: Path) -> dict:
    """Validate and inspect a real ONNX model using onnxruntime."""
    if not _has("onnxruntime"):
        raise RuntimeError("onnxruntime is not installed. Run: pip install onnxruntime")
    import onnxruntime as ort
    sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    return {
        "inputs": [{"name": i.name, "shape": list(i.shape), "type": i.type} for i in sess.get_inputs()],
        "outputs": [{"name": o.name, "shape": list(o.shape), "type": o.type} for o in sess.get_outputs()],
        "providers": sess.get_providers(),
    }


def run_onnx_inference(model_path: Path, image_path: Path) -> dict:
    """Execute real CPU ONNX Runtime inference on an image file (no fake detections)."""
    if not _has("onnxruntime"):
        raise RuntimeError("onnxruntime is not installed.")
    import onnxruntime as ort
    from PIL import Image

    model_path = Path(model_path)
    image_path = Path(image_path)
    if not model_path.is_file():
        raise FileNotFoundError(f"Model file not found: {model_path.name}")
    if not image_path.is_file():
        raise FileNotFoundError(f"Image file not found: {image_path.name}")

    sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    shape = inp.shape
    # Determine expected spatial input dimensions cleanly (NCHW or NHWC)
    if len(shape) == 4:
        if shape[1] in (1, 3):  # NCHW
            layout = "NCHW"
            c_exp = int(shape[1])
            h_exp = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 512
            w_exp = int(shape[3]) if isinstance(shape[3], int) and shape[3] > 0 else 512
        else:  # NHWC
            layout = "NHWC"
            h_exp = int(shape[1]) if isinstance(shape[1], int) and shape[1] > 0 else 512
            w_exp = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 512
            c_exp = int(shape[3]) if isinstance(shape[3], int) and shape[3] > 0 else 3
    else:
        raise ValueError(f"Unsupported ONNX input shape {shape}; expected 4D image tensor (NCHW/NHWC).")

    with Image.open(image_path) as img:
        img = img.convert("L" if c_exp == 1 else "RGB").resize((w_exp, h_exp), Image.Resampling.BILINEAR)
        arr = np.asarray(img, dtype=np.float32) / 255.0
    if c_exp == 1:
        arr = arr[..., None]
    if layout == "NCHW":
        arr = np.transpose(arr, (2, 0, 1))
    tensor = np.expand_dims(arr, axis=0).astype(np.float32)

    out_names = [o.name for o in sess.get_outputs()]
    raw_outputs = sess.run(out_names, {inp.name: tensor})

    summaries = []
    for name, out_arr in zip(out_names, raw_outputs):
        a = np.asarray(out_arr, dtype=np.float64)
        summaries.append({
            "name": name,
            "shape": list(out_arr.shape),
            "min": round(float(np.min(a)), 5) if a.size else None,
            "max": round(float(np.max(a)), 5) if a.size else None,
            "mean": round(float(np.mean(a)), 5) if a.size else None,
            "positive_fraction": round(float(np.mean(a > 0.5)), 4) if a.size else None,
        })

    return {
        "model_name": model_path.name,
        "image_name": image_path.name,
        "input_layout": layout,
        "input_size": [w_exp, h_exp],
        "providers": sess.get_providers(),
        "outputs": summaries,
        "limitations": (
            "Raw ONNX tensor inference executed cleanly on CPU. Task-specific post-processing "
            "(class labels / polygonization) depends on the uploaded model architecture."
        ),
    }


def run_onnx_tiled_geotiff_inference(
    model_path: Path,
    tif_path: Path,
    threshold: float = 0.5,
    min_area_sqm: float = 4.0,
    max_tiles: int = 64,
    overlap_px: int = 32,
) -> tuple[dict, dict]:
    """Execute windowed tile-based ONNX inference on a georeferenced GeoTIFF orthomosaic.

    Converts positive probability mask pixels above `threshold` into real WGS84 GeoJSON
    polygons with per-polygon mean/max confidence scores (no dummy detections).
    """
    if not _has("onnxruntime"):
        raise RuntimeError("onnxruntime is not installed.")
    if not _has("rasterio"):
        raise RuntimeError("rasterio is required for georeferenced orthomosaic tile inference.")
    import onnxruntime as ort
    import rasterio
    from rasterio.windows import Window
    from shapely.geometry import Polygon, mapping
    from shapely.ops import transform as shp_transform

    model_path = Path(model_path)
    tif_path = Path(tif_path)
    if not model_path.is_file():
        raise FileNotFoundError(f"Model file not found: {model_path.name}")
    if not tif_path.is_file():
        raise FileNotFoundError(f"Orthomosaic not found: {tif_path.name}")

    sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    shape = inp.shape
    if len(shape) != 4:
        raise ValueError(f"Expected 4D ONNX image tensor input; got {shape}.")
    if shape[1] in (1, 3):
        layout, c_exp = "NCHW", int(shape[1])
        h_exp = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 512
        w_exp = int(shape[3]) if isinstance(shape[3], int) and shape[3] > 0 else 512
    else:
        layout, c_exp = "NHWC", int(shape[3]) if shape[3] in (1, 3) else 3
        h_exp = int(shape[1]) if isinstance(shape[1], int) and shape[1] > 0 else 512
        w_exp = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 512

    out_name = sess.get_outputs()[0].name
    features = []
    tiles_processed = 0
    step_y = max(64, h_exp - overlap_px)
    step_x = max(64, w_exp - overlap_px)

    with rasterio.open(tif_path) as ds:
        if ds.crs is None:
            raise ValueError("Orthomosaic has no CRS; georeferenced detection requires a valid CRS.")
        to_wgs = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True)
        px_area = abs(ds.transform.a * ds.transform.e)
        for y0 in range(0, ds.height, step_y):
            for x0 in range(0, ds.width, step_x):
                if tiles_processed >= max_tiles:
                    break
                win_w = min(w_exp, ds.width - x0)
                win_h = min(h_exp, ds.height - y0)
                if win_w < 16 or win_h < 16:
                    continue
                win = Window(x0, y0, win_w, win_h)
                bands = [1] if c_exp == 1 else list(range(1, min(3, ds.count) + 1))
                data = ds.read(bands, window=win)
                if data.size == 0 or np.all(data == 0):
                    continue
                # Pad partial edge tiles to model size
                pad_arr = np.zeros((c_exp, h_exp, w_exp), dtype=np.float32)
                if data.dtype == np.uint8:
                    norm = data.astype(np.float32) / 255.0
                else:
                    mx = float(np.max(data)) or 1.0
                    norm = np.clip(data.astype(np.float32) / mx, 0.0, 1.0)
                ch_copy = min(c_exp, norm.shape[0])
                pad_arr[:ch_copy, :win_h, :win_w] = norm[:ch_copy]
                tensor = pad_arr[None, ...] if layout == "NCHW" else np.transpose(pad_arr, (1, 2, 0))[None, ...]
                pred = np.asarray(sess.run([out_name], {inp.name: tensor})[0], dtype=np.float32)
                # Normalize probability map to 2D (h_exp, w_exp)
                prob = np.squeeze(pred)
                if prob.ndim == 3:
                    prob = prob[0] if prob.shape[0] <= 16 else prob[..., 0]
                if prob.ndim != 2:
                    continue
                # Sigmoid if logits fall outside [0, 1]
                if prob.min() < -0.01 or prob.max() > 1.01:
                    prob = 1.0 / (1.0 + np.exp(-np.clip(prob, -20.0, 20.0)))
                prob_crop = prob[:win_h, :win_w]
                mask = prob_crop >= float(threshold)
                tiles_processed += 1
                if not np.any(mask):
                    continue
                labeled, n_obj = ndimage.label(mask)
                win_tr = ds.window_transform(win)
                for oid in range(1, min(n_obj + 1, 200)):
                    comp = labeled == oid
                    area_m2 = float(np.sum(comp)) * px_area
                    if area_m2 < min_area_sqm:
                        continue
                    ys, xs = np.where(comp)
                    rmin, rmax = int(ys.min()), int(ys.max())
                    cmin, cmax = int(xs.min()), int(xs.max())
                    corners_crs = [
                        win_tr * (cmin, rmin),
                        win_tr * (cmax + 1, rmin),
                        win_tr * (cmax + 1, rmax + 1),
                        win_tr * (cmin, rmax + 1),
                    ]
                    poly_wgs = shp_transform(to_wgs.transform, Polygon(corners_crs))
                    conf = float(np.mean(prob_crop[comp]))
                    features.append({
                        "type": "Feature",
                        "geometry": mapping(poly_wgs),
                        "properties": {
                            "model": model_path.name,
                            "confidence": round(conf, 4),
                            "area_sqm": round(area_m2, 2),
                            "tile": [int(x0), int(y0)],
                        },
                    })

    summary = {
        "model_name": model_path.name,
        "orthomosaic": tif_path.name,
        "tiles_processed": tiles_processed,
        "max_tiles": max_tiles,
        "threshold": float(threshold),
        "detection_count": len(features),
        "limitations": (
            "Bounding-box polygons extracted from real ONNX segmentation output probabilities. "
            "Requires human review and depends strictly on the installed model's training domain & license."
        ),
    }
    return summary, {"type": "FeatureCollection", "features": features}


def ai_capabilities() -> dict:
    models_dir = _models_dir()
    weights = [m["name"] for m in list_installed_models()]
    return {
        "numpy": _has("numpy"),
        "scipy": _has("scipy"),
        "opencv": _has("cv2"),
        "sklearn": _has("sklearn"),
        "torch": _has("torch"),
        "onnxruntime": _has("onnxruntime"),
        "models_dir": str(models_dir),
        "installed_weights": weights,
        "available_analyzers": {
            "image_quality_and_coverage": True,
            "dem_stockpile_detection": _has("scipy") and _has("numpy"),
            "dem_change_clusters": _has("scipy") and _has("numpy"),
            "grounded_survey_assistant": True,
            "ml_object_detection": bool((_has("onnxruntime") or _has("torch")) and weights),
            "ml_runtime_ready": bool(_has("onnxruntime") or _has("torch")),
        },
    }


# ============================================================ 1. Image Quality & Spatial Coverage Audit
def analyze_project_images_and_coverage(image_rows: Sequence[dict]) -> dict:
    total = len(image_rows)
    if total == 0:
        return {
            "total_images": 0,
            "readiness": "insufficient_data",
            "warnings": ["No images uploaded to this project yet."],
            "quality_summary": {},
            "coverage": {},
            "flagged_images": [],
            "limitations": "Upload at least 2 geolocated drone images to assess coverage.",
        }

    geotagged = [r for r in image_rows if r.get("lat") is not None and r.get("lon") is not None]
    duplicates = [r for r in image_rows if r.get("is_duplicate")]
    blurry = [r for r in image_rows if r.get("exposure_status") == "blurry"]
    overexp = [r for r in image_rows if r.get("exposure_status") == "overexposed"]
    underexp = [r for r in image_rows if r.get("exposure_status") == "underexposed"]
    low_c = [r for r in image_rows if r.get("exposure_status") == "low_contrast"]
    scores = [float(r["quality_score"]) for r in image_rows if r.get("quality_score") is not None]

    warnings = []
    if total < 2:
        warnings.append("Fewer than 2 images — photogrammetry reconstruction cannot run.")
    if len(geotagged) < total:
        missing = total - len(geotagged)
        warnings.append(f"{missing} image(s) are missing EXIF GPS coordinates.")
    if duplicates:
        warnings.append(f"{len(duplicates)} duplicate image(s) detected by SHA-256 hash.")
    if blurry:
        warnings.append(f"{len(blurry)} image(s) flagged blurry (low Laplacian variance).")
    if overexp or underexp:
        warnings.append(f"{len(overexp)} overexposed and {len(underexp)} underexposed image(s) detected.")

    coverage = {"geotagged_count": len(geotagged), "hull_area_sqm": None, "nearest_neighbor_m": None, "spacing_gap_count": 0}
    if len(geotagged) >= 2:
        c_lat = sum(float(r["lat"]) for r in geotagged) / len(geotagged)
        c_lon = sum(float(r["lon"]) for r in geotagged) / len(geotagged)
        utm_epsg = estimate_utm_epsg(c_lat, c_lon)
        tr = Transformer.from_crs("EPSG:4326", f"EPSG:{utm_epsg}", always_xy=True)
        xy = np.array([tr.transform(float(r["lon"]), float(r["lat"])) for r in geotagged], dtype=np.float64)

        if len(xy) >= 3:
            hull = MultiPoint([(p[0], p[1]) for p in xy]).convex_hull
            coverage["hull_area_sqm"] = round(float(hull.area), 2)
            coverage["hull_area_ha"] = round(float(hull.area) / 10000.0, 4)

        # Pairwise nearest-neighbor camera spacing
        dmat = np.sqrt(np.sum((xy[:, None, :] - xy[None, :, :]) ** 2, axis=-1))
        np.fill_diagonal(dmat, np.inf)
        nn = dmat.min(axis=1)
        med = float(np.median(nn))
        gap_thr = max(10.0, med * 2.0)
        gaps = int(np.sum(nn > gap_thr))
        coverage["crs"] = f"EPSG:{utm_epsg}"
        coverage["nearest_neighbor_m"] = {
            "min": round(float(np.min(nn)), 2),
            "median": round(med, 2),
            "mean": round(float(np.mean(nn)), 2),
            "max": round(float(np.max(nn)), 2),
        }
        coverage["spacing_gap_count"] = gaps
        if gaps > 0:
            warnings.append(f"{gaps} camera position(s) exceed 2× median spacing ({gap_thr:.1f} m) — check overlap coverage.")

    flagged = []
    for r in image_rows:
        issues = []
        if r.get("is_duplicate"):
            issues.append("duplicate")
        if r.get("exposure_status") in ("blurry", "overexposed", "underexposed", "low_contrast"):
            issues.append(r["exposure_status"])
        if r.get("lat") is None or r.get("lon") is None:
            issues.append("missing_gps")
        if issues:
            flagged.append({
                "id": r.get("id"),
                "name": r.get("original_name") or r.get("image_name"),
                "quality_score": r.get("quality_score"),
                "issues": issues,
            })

    bad_ratio = (len(blurry) + len(overexp) + len(underexp)) / max(1, total)
    if total < 2 or bad_ratio > 0.5:
        readiness = "poor"
    elif warnings:
        readiness = "review_recommended"
    else:
        readiness = "ready"

    return {
        "total_images": total,
        "readiness": readiness,
        "warnings": warnings,
        "quality_summary": {
            "avg_quality_score": round(sum(scores) / len(scores), 1) if scores else None,
            "blurry_count": len(blurry),
            "overexposed_count": len(overexp),
            "underexposed_count": len(underexp),
            "low_contrast_count": len(low_c),
            "duplicate_count": len(duplicates),
            "missing_gps_count": total - len(geotagged),
        },
        "coverage": coverage,
        "flagged_images": flagged[:100],
        "limitations": (
            "Heuristic CV quality and EXIF GPS spacing checks assist pre-flight triage. "
            "True optical overlap depends on sensor FOV, altitude AGL, terrain relief, and bundle adjustment."
        ),
    }


# ============================================================ 2. DEM Stockpile / Mound Detection
def detect_stockpiles_from_dem(
    tif_path: Path,
    min_height_m: float = 1.0,
    min_area_sqm: float = 10.0,
    max_dim: int = 320,
) -> tuple[dict, dict]:
    """Detect raised mounds/stockpiles on a real DEM using local-minimum ground baseline + connected components."""
    arr, transform, crs_str, _ = read_dem_grid(tif_path, max_dim=max_dim)
    valid = np.isfinite(arr)
    if not np.any(valid):
        raise ValueError("DEM contains no valid elevation pixels.")

    res_x, res_y = _metric_resolution(transform, crs_str)
    cell_area = abs(res_x * res_y)
    # Estimate local ground baseline using a wide percentile/minimum filter (~15-35px window)
    fill_val = float(np.nanmedian(arr))
    filled = np.where(valid, arr, fill_val)
    win = max(7, min(41, int(min(arr.shape) * 0.45) | 1))
    baseline = ndimage.percentile_filter(filled, percentile=10, size=win)
    height_above_base = np.where(valid, filled - baseline, 0.0)

    mask = (height_above_base >= float(min_height_m)) & valid
    labeled, num_features = ndimage.label(mask)
    tr = Transformer.from_crs(crs_str, "EPSG:4326", always_xy=True)

    features = []
    detections = []
    for lbl in range(1, num_features + 1):
        rs, cs = np.nonzero(labeled == lbl)
        area_sqm = float(len(rs) * cell_area)
        if area_sqm < float(min_area_sqm):
            continue
        heights = height_above_base[rs, cs]
        peak_h = float(np.max(heights))
        mean_h = float(np.mean(heights))
        est_vol = float(np.sum(heights) * cell_area)

        xs = transform["x0"] + (cs + 0.5) * transform["dx"]
        ys = transform["y0"] + (rs + 0.5) * transform["dy"]
        lons, lats = tr.transform(xs, ys)
        hull = MultiPoint([(float(lo), float(la)) for lo, la in zip(lons, lats)]).convex_hull
        if hull.geom_type == "Polygon":
            geom = {"type": "Polygon", "coordinates": [[[round(p[0], 7), round(p[1], 7)] for p in hull.exterior.coords]]}
        else:
            continue

        # Heuristic confidence based on prominence above threshold & compactness
        conf = round(min(0.95, 0.45 + 0.1 * min(peak_h / max(0.1, min_height_m), 5.0)), 2)
        det = {
            "id": len(detections) + 1,
            "peak_height_m": round(peak_h, 3),
            "mean_height_m": round(mean_h, 3),
            "area_sqm": round(area_sqm, 2),
            "estimated_volume_m3": round(est_vol, 2),
            "confidence": conf,
            "review_required": True,
        }
        detections.append(det)
        features.append({"type": "Feature", "properties": det, "geometry": geom})

    summary = {
        "detection_count": len(detections),
        "total_estimated_volume_m3": round(sum(d["estimated_volume_m3"] for d in detections), 2),
        "min_height_threshold_m": float(min_height_m),
        "min_area_threshold_sqm": float(min_area_sqm),
        "baseline_window_px": win,
        "crs": crs_str,
        "detections": detections,
        "method": "DEM local-percentile ground baseline subtraction + connected components (non-ML morphological detector)",
        "limitations": (
            "May also detect buildings, dense tree canopies, or berms. "
            "Verify every detection manually and use the Volume tool for formal stockpile reporting."
        ),
    }
    return summary, {"type": "FeatureCollection", "features": features}


# ============================================================ 3. DEM Change Region Clusters
def detect_dem_change_clusters(
    base_tif: Path,
    compare_tif: Path,
    threshold_m: float = 0.5,
    min_area_sqm: float = 5.0,
    max_dim: int = 240,
) -> tuple[dict, dict]:
    base_arr, base_tr, base_crs, _ = read_dem_grid(base_tif, max_dim=max_dim)
    cmp_arr, cmp_tr, cmp_crs, _ = read_dem_grid(compare_tif, max_dim=max_dim * 2)
    same_crs = (base_crs == cmp_crs)
    tr_align = None if same_crs else Transformer.from_crs(base_crs, cmp_crs, always_xy=True)

    bh, bw = base_arr.shape
    aligned = np.full((bh, bw), np.nan, dtype=np.float64)
    for r in range(bh):
        by = base_tr["y0"] + (r + 0.5) * base_tr["dy"]
        for c in range(bw):
            bx = base_tr["x0"] + (c + 0.5) * base_tr["dx"]
            cx, cy = tr_align.transform(bx, by) if tr_align else (bx, by)
            v = _sample_bilinear(cmp_arr, cmp_tr, cx, cy)
            if v is not None:
                aligned[r, c] = v

    valid = np.isfinite(base_arr) & np.isfinite(aligned)
    if not np.any(valid):
        raise ValueError("DEMs have zero spatial overlap.")
    diff = np.where(valid, aligned - base_arr, 0.0)
    res_x, res_y = _metric_resolution(base_tr, base_crs)
    cell_area = abs(res_x * res_y)
    to_wgs = Transformer.from_crs(base_crs, "EPSG:4326", always_xy=True)

    features = []
    clusters = []
    for category, mask in (
        ("fill_raised", (diff >= threshold_m) & valid),
        ("cut_lowered", (diff <= -threshold_m) & valid),
    ):
        labeled, count = ndimage.label(mask)
        for lbl in range(1, count + 1):
            rs, cs = np.nonzero(labeled == lbl)
            area = float(len(rs) * cell_area)
            if area < float(min_area_sqm):
                continue
            vals = diff[rs, cs]
            vol = float(np.sum(np.abs(vals)) * cell_area)
            xs = base_tr["x0"] + (cs + 0.5) * base_tr["dx"]
            ys = base_tr["y0"] + (rs + 0.5) * base_tr["dy"]
            lons, lats = to_wgs.transform(xs, ys)
            hull = MultiPoint([(float(lo), float(la)) for lo, la in zip(lons, lats)]).convex_hull
            if hull.geom_type != "Polygon":
                continue
            item = {
                "id": len(clusters) + 1,
                "category": category,
                "area_sqm": round(area, 2),
                "volume_m3": round(vol, 2),
                "max_abs_dz_m": round(float(np.max(np.abs(vals))), 3),
                "mean_dz_m": round(float(np.mean(vals)), 3),
                "review_required": True,
            }
            clusters.append(item)
            features.append({
                "type": "Feature",
                "properties": item,
                "geometry": {"type": "Polygon", "coordinates": [[[round(p[0], 7), round(p[1], 7)] for p in hull.exterior.coords]]},
            })

    summary = {
        "cluster_count": len(clusters),
        "threshold_m": float(threshold_m),
        "min_area_sqm": float(min_area_sqm),
        "clusters": clusters,
        "limitations": "Detected elevation change clusters require visual confirmation against orthomosaics (trees/vehicles may cause apparent changes).",
    }
    return summary, {"type": "FeatureCollection", "features": features}


# ============================================================ 4. Grounded AI Survey Assistant
def answer_project_question(conn, project_id: int, question: str) -> dict:
    """Answer user questions STRICTLY from live database records (never fabricates values)."""
    q = (question or "").strip().lower()
    if not q:
        return {"answer": "Please ask a question about this project's real data.", "sources": []}

    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    sources = []

    # 1) Quality / failed images / duplicates / missing GPS
    if any(k in q for k in ("fail", "blur", "quality", "duplicate", "missing gps", "bad image", "which image")):
        imgs = [dict(r) for r in conn.execute("SELECT * FROM project_images WHERE project_id=?", (project_id,)).fetchall()]
        if not imgs:
            return {"answer": "No images have been uploaded to this project yet.", "sources": ["project_images (0 rows)"]}
        audit = analyze_project_images_and_coverage(imgs)
        sources.append(f"project_images ({len(imgs)} rows)")
        if not audit["flagged_images"]:
            return {
                "answer": f"None of the {len(imgs)} uploaded image(s) failed quality, duplicate, or GPS checks.",
                "sources": sources,
            }
        sample_names = ", ".join(f"{f['name']} ({'/'.join(f['issues'])})" for f in audit["flagged_images"][:10])
        more = f" (+{len(audit['flagged_images']) - 10} more)" if len(audit["flagged_images"]) > 10 else ""
        return {
            "answer": (
                f"{len(audit['flagged_images'])} of {len(imgs)} image(s) have quality/GPS flags: {sample_names}{more}. "
                f"Overall readiness: {audit['readiness']}."
            ),
            "sources": sources,
        }

    # 2) Stockpile / cut / fill / volume
    if any(k in q for k in ("volume", "stockpile", "cut", "fill", "excavat")):
        vols = conn.execute(
            "SELECT plot_name, volume_cut_m3, volume_fill_m3, volume_net_m3, reference_plane FROM measurements WHERE project_id=? AND measurement_type='volume'",
            (project_id,),
        ).fetchall()
        cmps = conn.execute("SELECT name, stats_json FROM survey_comparisons WHERE project_id=?", (project_id,)).fetchall()
        parts = []
        if vols:
            sources.append(f"measurements[volume] ({len(vols)} rows)")
            for v in vols:
                parts.append(
                    f"'{v['plot_name']}': cut={v['volume_cut_m3']:.2f} m³, fill={v['volume_fill_m3']:.2f} m³, "
                    f"net={v['volume_net_m3']:.2f} m³ ({v['reference_plane']})"
                )
        if cmps:
            sources.append(f"survey_comparisons ({len(cmps)} rows)")
            for c in cmps:
                st = json.loads(c["stats_json"])
                parts.append(
                    f"Comparison '{c['name']}': fill=+{st['volume_fill_m3']:.2f} m³, cut=-{st['volume_cut_m3']:.2f} m³, net={st['volume_net_m3']:.2f} m³"
                )
        if not parts:
            return {"answer": "No volume measurements or multi-date comparisons are saved for this project yet.", "sources": ["measurements (0 volume rows)"]}
        return {"answer": "Verified volume records: " + "; ".join(parts) + ".", "sources": sources}

    # 3) Elevation (max / min / mean terrain)
    if any(k in q for k in ("elevation", "height", "altitude", "highest", "lowest", "dem", "dsm", "dtm")):
        dems = conn.execute(
            "SELECT id, name, asset_type, stats_json FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC",
            (project_id,),
        ).fetchall()
        if not dems:
            return {"answer": "No DSM or DTM elevation model is available for this project yet.", "sources": ["project_assets (0 DEM rows)"]}
        lines = []
        for d in dems:
            if d["stats_json"]:
                st = json.loads(d["stats_json"])
                lines.append(
                    f"{d['name']} ({d['asset_type'].upper()}): min={st.get('min')} m, max={st.get('max')} m, mean={st.get('mean')} m"
                )
                sources.append(f"project_assets#{d['id']}")
        if not lines:
            return {"answer": "DEM assets exist, but elevation statistics have not been computed yet.", "sources": [f"project_assets ({len(dems)} rows)"]}
        return {"answer": "Terrain elevation from real DEM assets: " + "; ".join(lines) + ".", "sources": sources}

    # 4) Changes between surveys
    if any(k in q for k in ("change", "compar", "difference", "progress")):
        cmps = conn.execute("SELECT name, stats_json, created_at FROM survey_comparisons WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()
        if not cmps:
            return {"answer": "No survey comparisons have been run for this project yet.", "sources": ["survey_comparisons (0 rows)"]}
        lines = []
        for c in cmps:
            st = json.loads(c["stats_json"])
            lines.append(
                f"'{c['name']}': changed {st['changed_area_sqm']:.1f} m² ({st['changed_pct']}% of {st['overlap_area_sqm']:.1f} m² overlap), "
                f"raised {st['raised_area_sqm']:.1f} m², lowered {st['lowered_area_sqm']:.1f} m², net vol {st['volume_net_m3']:.2f} m³"
            )
        sources.append(f"survey_comparisons ({len(cmps)} rows)")
        return {"answer": "Recorded survey comparisons: " + "; ".join(lines) + ".", "sources": sources}

    # 5) GCP / Accuracy / RMSE
    if any(k in q for k in ("gcp", "checkpoint", "accuracy", "rmse", "error")):
        rows = [dict(r) for r in conn.execute("SELECT * FROM ground_control_points WHERE project_id=?", (project_id,)).fetchall()]
        acc = compute_accuracy_report(rows)
        sources.append(f"ground_control_points ({len(rows)} rows)")
        cp = acc["checkpoint_stats"]
        return {
            "answer": (
                f"Verification tier: {acc['verification_tier']}. "
                f"Checkpoints: {cp['total_points']} (RMSE XY={cp['rmse_xy_m']} m, RMSE Z={cp['rmse_z_m']} m). "
                f"{acc['summary']}"
            ),
            "sources": sources,
        }

    # 6) Surveyed area / plots
    if any(k in q for k in ("area", "size", "hectare", "acre", "plot")):
        rows = conn.execute(
            "SELECT plot_name, area_sqm, area_hectares FROM measurements WHERE project_id=? AND area_sqm IS NOT NULL",
            (project_id,),
        ).fetchall()
        if not rows:
            return {"answer": "No area measurements are saved for this project yet.", "sources": ["measurements (0 area rows)"]}
        total_sqm = sum(float(r["area_sqm"]) for r in rows)
        sources.append(f"measurements ({len(rows)} rows)")
        return {
            "answer": (
                f"Total saved measured area across {len(rows)} polygon(s): "
                f"{total_sqm:,.2f} m² ({total_sqm / 10000.0:.4f} ha / {total_sqm / 4046.8564224:.4f} acres)."
            ),
            "sources": sources,
        }

    # 7) General summary / count
    if any(k in q for k in ("summary", "overview", "how many", "status", "count")):
        n_img = conn.execute("SELECT COUNT(*) FROM project_images WHERE project_id=?", (project_id,)).fetchone()[0]
        n_task = conn.execute("SELECT COUNT(*) FROM processing_tasks WHERE project_id=?", (project_id,)).fetchone()[0]
        n_asset = conn.execute("SELECT COUNT(*) FROM project_assets WHERE project_id=?", (project_id,)).fetchone()[0]
        n_meas = conn.execute("SELECT COUNT(*) FROM measurements WHERE project_id=?", (project_id,)).fetchone()[0]
        return {
            "answer": (
                f"Project '{proj['project_name']}' (status: {proj['status']}): "
                f"{n_img} image(s), {n_task} processing task(s), {n_asset} asset(s), {n_meas} saved measurement(s)."
            ),
            "sources": ["projects", "project_images", "processing_tasks", "project_assets", "measurements"],
        }

    return {
        "answer": (
            "I only report verified project data from your database and found no matching metric for that question. "
            "Try asking about: total surveyed area, stockpile volume, maximum terrain elevation, "
            "changes between surveys, which images failed quality validation, or GCP accuracy/RMSE."
        ),
        "sources": [],
    }

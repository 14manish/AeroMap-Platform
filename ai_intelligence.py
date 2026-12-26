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


# Known metadata for curated, license-cleared pretrained ONNX models.
# Unknown user-uploaded .onnx files still load & run safely using generic metadata.
MODEL_METADATA_REGISTRY: dict[str, dict] = {
    "building_segformer_b0_spacenet.onnx": {
        "category": "building",
        "architecture": "SegFormer-B0",
        "license": "MIT",
        "source_repo": "Abhatta7/building-footprint-segmentation",
        "training_dataset": "SpaceNet 2 Paris Buildings (512x512 RGB)",
        "normalization": "minmax",
        "input_size": [512, 512],
        "output_activation": "identity",  # sigmoid already baked into exported graph
        "reported_metrics": {"iou": 0.7063, "dice": 0.8165, "mean_count_error": 2.02},
        "target_label": "building",
    },
    "building_unet_spacenet.onnx": {
        "category": "building",
        "architecture": "U-Net",
        "license": "MIT",
        "source_repo": "Abhatta7/building-footprint-segmentation",
        "training_dataset": "SpaceNet 2 Paris Buildings (512x512 RGB)",
        "normalization": "minmax",
        "input_size": [512, 512],
        "output_activation": "identity",
        "reported_metrics": {"iou": 0.6256, "dice": 0.7438, "mean_count_error": 2.21},
        "target_label": "building",
    },
    "road_bah_256.onnx": {
        "category": "road",
        "architecture": "PyTorch Semantic Segmentation (TorchScript export)",
        "license": "MIT",
        "source_repo": "manish2607/road_extrcation_model_BAH",
        "training_dataset": "Satellite Road Dataset (256x256 RGB)",
        "normalization": "unit_01",
        "input_size": [256, 256],
        "output_activation": "auto",
        "reported_metrics": {},
        "target_label": "road",
    },
    "road_unet_massachusetts_256.onnx": {
        "category": "road",
        "architecture": "U-Net",
        "license": "MIT",
        "source_repo": "teohyc/Satellite-Road-Segmentation-UNet",
        "training_dataset": "Massachusetts Roads Dataset (256x256 RGB)",
        "normalization": "unit_01",
        "input_size": [256, 256],
        "output_activation": "identity",  # sigmoid baked into exported graph
        "reported_metrics": {},
        "target_label": "road",
    },
    "vegetation_openearthmap_unet.onnx": {
        "category": "vegetation",
        "categories": ["building", "road", "vegetation"],
        "class_map": {
            "building": [8],
            "road": [4],
            "vegetation": [2, 5, 7],
            "water": [6],
        },
        "architecture": "U-Net (OpenEarthMap 9-class)",
        "license": "MIT",
        "source_repo": "odil111/unet-fine-tuned-on-openearthmap",
        "training_dataset": "OpenEarthMap (aerial: Bareland, Rangeland, Developed, Road, Tree, Water, Agriculture, Building)",
        "normalization": "unit_01",
        "input_size": [512, 512],
        "output_activation": "softmax_classes",
        "target_classes": [2, 5, 7],
        "reported_metrics": {"note": "Multi-class aerial model validated on Aukerman 5 cm/px ortho"},
        "target_label": "vegetation",
    },
}


def get_model_metadata(model_name: str) -> dict:
    return MODEL_METADATA_REGISTRY.get(model_name, {
        "category": "generic",
        "architecture": "Custom ONNX",
        "license": "User-supplied",
        "source_repo": "Local upload",
        "training_dataset": "User-supplied",
        "normalization": "unit_01",
        "output_activation": "auto",
        "target_label": "feature",
    })


def list_installed_models() -> list[dict]:
    """List real local ONNX/PyTorch model weight files inside storage/models/."""
    models_dir = _models_dir()
    out = []
    for f in sorted(models_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in (".onnx", ".pt", ".pth"):
            continue
        meta = get_model_metadata(f.name)
        item = {
            "name": f.name,
            "format": f.suffix.lower().lstrip("."),
            "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
            "loadable": False,
            "inputs": [],
            "outputs": [],
            **meta,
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


_CATEGORY_COLORS = {
    "building": (239, 68, 68, 150),    # Red-500
    "road": (59, 130, 246, 155),       # Blue-500
    "vegetation": (34, 197, 94, 135),  # Green-500
    "generic": (245, 158, 11, 145),    # Amber-500
}


def _estimate_centerline_length_m(mask: np.ndarray, res_x: float, res_y: float) -> float:
    """Estimate road centerline length (m) using pure-NumPy/SciPy iterative morphological thinning."""
    if not np.any(mask):
        return 0.0
    if _has("cv2"):
        import cv2
        img = (mask.astype(np.uint8) * 255)
        skel = np.zeros_like(img)
        elem = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        work = img.copy()
        for _ in range(128):
            eroded = cv2.erode(work, elem)
            temp = cv2.dilate(eroded, elem)
            temp = cv2.subtract(work, temp)
            skel = cv2.bitwise_or(skel, temp)
            work = eroded
            if cv2.countNonZero(work) == 0:
                break
        px_count = int(np.count_nonzero(skel))
    else:
        # Distance-transform ridge approximation fallback
        dt = ndimage.distance_transform_edt(mask)
        local_max = dt == ndimage.maximum_filter(dt, size=3)
        px_count = int(np.count_nonzero(mask & local_max & (dt > 0.5)))
    avg_res = (abs(res_x) + abs(res_y)) * 0.5
    return round(px_count * avg_res, 2)


def _save_mask_overlay_png(mask: np.ndarray, category: str, out_path: Path) -> None:
    from PIL import Image
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgba = np.zeros((mask.shape[0], mask.shape[1], 4), dtype=np.uint8)
    rgba[mask] = _CATEGORY_COLORS.get(category, _CATEGORY_COLORS["generic"])
    Image.fromarray(rgba, mode="RGBA").save(out_path, optimize=True)


def _vectorize_mask_to_geojson(
    mask: np.ndarray,
    prob_map: np.ndarray | None,
    transform,
    crs,
    category: str,
    model_name: str,
    min_area_sqm: float,
    max_features: int = 500,
) -> tuple[list[dict], float]:
    """Vectorize a binary mask into exact georeferenced WGS84 GeoJSON polygons."""
    from rasterio.features import shapes as rio_shapes
    from shapely.geometry import shape as shp_shape, mapping
    from shapely.ops import transform as shp_transform

    to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    px_area = abs(transform.a * transform.e)
    features: list[dict] = []
    total_area = 0.0

    # Simplify tolerance (~0.4 pixel) keeps polygons crisp without huge JSON payloads
    simp_tol = max(abs(transform.a), abs(transform.e)) * 0.4

    for geom_dict, val in rio_shapes(mask.astype(np.uint8), mask=mask, transform=transform):
        if int(val) != 1:
            continue
        poly_crs = shp_shape(geom_dict)
        if not poly_crs.is_valid:
            poly_crs = poly_crs.buffer(0)
        area_m2 = float(poly_crs.area)
        if area_m2 < min_area_sqm:
            continue
        total_area += area_m2
        if len(features) >= max_features:
            continue
        conf = None
        if prob_map is not None:
            minx, miny, maxx, maxy = poly_crs.bounds
            inv = ~transform
            c0, r0 = inv * (minx, maxy)
            c1, r1 = inv * (maxx, miny)
            r0i, r1i = max(0, int(min(r0, r1))), min(mask.shape[0], int(max(r0, r1)) + 1)
            c0i, c1i = max(0, int(min(c0, c1))), min(mask.shape[1], int(max(c0, c1)) + 1)
            sub_m = mask[r0i:r1i, c0i:c1i]
            sub_p = prob_map[r0i:r1i, c0i:c1i]
            if np.any(sub_m):
                conf = round(float(np.mean(sub_p[sub_m])), 4)
        poly_simp = poly_crs.simplify(simp_tol, preserve_topology=True)
        if poly_simp.is_empty:
            poly_simp = poly_crs
        poly_wgs = shp_transform(to_wgs.transform, poly_simp)
        features.append({
            "type": "Feature",
            "geometry": mapping(poly_wgs),
            "properties": {
                "category": category,
                "model": model_name,
                "confidence": conf,
                "area_sqm": round(area_m2, 2),
                "approx_pixels": int(round(area_m2 / max(px_area, 1e-9))),
            },
        })
    return features, round(total_area, 2)


def _normalize_tile(arr_chw: np.ndarray, mode: str) -> np.ndarray:
    """Normalize RGB tile (C, H, W) float32 matching the source model's training preprocessing."""
    x = arr_chw.astype(np.float32)
    if mode == "minmax":
        lo, hi = float(np.min(x)), float(np.max(x))
        return (x - lo) / (hi - lo + 1e-6)
    if mode == "imagenet":
        x = x / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)[:, None, None]
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)[:, None, None]
        return (x - mean) / std
    return np.clip(x / 255.0, 0.0, 1.0)


def _peak_ram_mib() -> float | None:
    try:
        p = Path("/proc/self/status")
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.startswith("VmHWM:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        pass
    return None


def _read_working_rgb_geotiff(tif_path: Path, max_dim: int = 1536):
    """Read RGB bands (3, H, W) uint8, valid-pixel mask, affine transform, CRS, WGS84 bounds."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import Affine

    with rasterio.open(tif_path) as ds:
        if ds.crs is None:
            raise ValueError("Orthomosaic has no CRS; georeferenced detection requires a valid CRS.")
        scale = max(1.0, max(ds.width, ds.height) / float(max_dim))
        out_w = max(64, int(round(ds.width / scale)))
        out_h = max(64, int(round(ds.height / scale)))
        bands = list(range(1, min(3, ds.count) + 1))
        rgb = ds.read(bands, out_shape=(len(bands), out_h, out_w), resampling=Resampling.bilinear)
        if rgb.shape[0] == 1:
            rgb = np.repeat(rgb, 3, axis=0)
        if rgb.dtype != np.uint8:
            mx = float(np.max(rgb)) or 1.0
            rgb = np.clip((rgb.astype(np.float32) / mx) * 255.0, 0, 255).astype(np.uint8)
        # Valid mask: alpha band if present (ODM ortho has band 4), else non-black pixels
        if ds.count >= 4:
            alpha = ds.read(4, out_shape=(out_h, out_w), resampling=Resampling.nearest)
            valid = alpha > 0
        else:
            valid = np.any(rgb > 0, axis=0)
        tr = ds.transform * Affine.scale(ds.width / float(out_w), ds.height / float(out_h))
        to_wgs = Transformer.from_crs(ds.crs, "EPSG:4326", always_xy=True)
        w, s = to_wgs.transform(ds.bounds.left, ds.bounds.bottom)
        e, n = to_wgs.transform(ds.bounds.right, ds.bounds.top)
        bounds_wgs = [[float(s), float(w)], [float(n), float(e)]]
        return rgb, valid, tr, ds.crs, bounds_wgs, (ds.width, ds.height)


def run_onnx_tiled_geotiff_inference(
    model_path: Path,
    tif_path: Path,
    category: str | None = None,
    threshold: float = 0.5,
    min_area_sqm: float = 6.0,
    max_tiles: int = 64,
    overlap_px: int = 64,
    max_dim: int = 1536,
    overlay_path: Path | None = None,
) -> tuple[dict, dict]:
    """Run stitched overlapping-tile CPU ONNX inference on a real georeferenced RGB orthomosaic."""
    import time
    if not _has("onnxruntime"):
        raise RuntimeError("onnxruntime is not installed.")
    if not _has("rasterio"):
        raise RuntimeError("rasterio is required for georeferenced orthomosaic tile inference.")
    import onnxruntime as ort

    t0 = time.time()
    model_path = Path(model_path)
    tif_path = Path(tif_path)
    if not model_path.is_file():
        raise FileNotFoundError(f"Model file not found: {model_path.name}")
    if not tif_path.is_file():
        raise FileNotFoundError(f"Orthomosaic not found: {tif_path.name}")

    meta = get_model_metadata(model_path.name)
    cat = (category or meta.get("category") or "generic").lower()
    norm_mode = meta.get("normalization", "unit_01")
    act_mode = meta.get("output_activation", "auto")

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

    # Category-specific target classes for multi-class models (e.g. OpenEarthMap 9-class U-Net)
    class_map = meta.get("class_map") or {}
    target_classes = class_map.get(cat, meta.get("target_classes", [0]))

    out_name = sess.get_outputs()[0].name
    rgb, valid, tr, crs, bounds_wgs, orig_wh = _read_working_rgb_geotiff(tif_path, max_dim=max_dim)
    _, H, W = rgb.shape

    prob_sum = np.zeros((H, W), dtype=np.float32)
    weight_sum = np.zeros((H, W), dtype=np.float32)

    # Smooth cosine/Hann weight window reduces tile seam artifacts during overlap blending
    wy = np.hanning(h_exp).astype(np.float32)
    wx = np.hanning(w_exp).astype(np.float32)
    win_weight = np.outer(np.maximum(wy, 0.05), np.maximum(wx, 0.05))

    step_y = max(32, h_exp - min(overlap_px, h_exp // 2))
    step_x = max(32, w_exp - min(overlap_px, w_exp // 2))
    ys = list(range(0, max(1, H - h_exp + 1), step_y))
    xs = list(range(0, max(1, W - w_exp + 1), step_x))
    if ys[-1] + h_exp < H:
        ys.append(max(0, H - h_exp))
    if xs[-1] + w_exp < W:
        xs.append(max(0, W - w_exp))

    tiles_processed = 0
    for y0 in ys:
        for x0 in xs:
            if tiles_processed >= max_tiles:
                break
            th = min(h_exp, H - y0)
            tw = min(w_exp, W - x0)
            if not np.any(valid[y0:y0 + th, x0:x0 + tw]):
                continue
            patch = np.zeros((3, h_exp, w_exp), dtype=np.uint8)
            patch[:, :th, :tw] = rgb[:, y0:y0 + th, x0:x0 + tw]
            inp_patch = patch[:1] if c_exp == 1 else patch
            norm = _normalize_tile(inp_patch, norm_mode)
            tensor = norm[None, ...] if layout == "NCHW" else np.transpose(norm, (1, 2, 0))[None, ...]
            pred = np.asarray(sess.run([out_name], {inp.name: tensor})[0], dtype=np.float32)
            p = np.squeeze(pred)
            if p.ndim == 3:
                if act_mode == "softmax_classes":
                    ex = np.exp(p - np.max(p, axis=0, keepdims=True))
                    sm = ex / np.sum(ex, axis=0, keepdims=True)
                    p = np.sum(sm[[c for c in target_classes if c < sm.shape[0]]], axis=0)
                else:
                    p = p[0] if p.shape[0] <= 16 else p[..., 0]
            if p.ndim != 2:
                continue
            if act_mode == "auto" and (float(p.min()) < -0.01 or float(p.max()) > 1.01):
                p = 1.0 / (1.0 + np.exp(-np.clip(p, -20.0, 20.0)))
            p = np.clip(p, 0.0, 1.0)
            prob_sum[y0:y0 + th, x0:x0 + tw] += p[:th, :tw] * win_weight[:th, :tw]
            weight_sum[y0:y0 + th, x0:x0 + tw] += win_weight[:th, :tw]
            tiles_processed += 1

    prob_full = np.where(weight_sum > 0, prob_sum / np.maximum(weight_sum, 1e-6), 0.0)
    raw_mask = (prob_full >= float(threshold)) & valid

    # Morphological noise removal (keep real geometry crisp)
    clean_mask = ndimage.binary_opening(raw_mask, structure=np.ones((3, 3), dtype=bool))
    if cat == "building":
        clean_mask = ndimage.binary_fill_holes(clean_mask)

    if overlay_path is not None:
        _save_mask_overlay_png(clean_mask, cat, Path(overlay_path))

    features, total_area = _vectorize_mask_to_geojson(
        clean_mask, prob_full, tr, crs, cat, model_path.name, min_area_sqm=float(min_area_sqm)
    )
    valid_area = float(np.count_nonzero(valid)) * abs(tr.a * tr.e)
    coverage_pct = round((total_area / max(valid_area, 1e-6)) * 100.0, 2) if valid_area > 0 else 0.0
    duration_s = round(time.time() - t0, 2)

    summary = {
        "category": cat,
        "model_name": model_path.name,
        "architecture": meta.get("architecture", "ONNX"),
        "license": meta.get("license", "User-supplied"),
        "source_repo": meta.get("source_repo", "Local"),
        "orthomosaic": tif_path.name,
        "original_size": list(orig_wh),
        "working_size": [int(W), int(H)],
        "crs": str(crs),
        "bounds_wgs84": bounds_wgs,
        "tiles_processed": tiles_processed,
        "tile_size": [int(w_exp), int(h_exp)],
        "overlap_px": int(overlap_px),
        "threshold": float(threshold),
        "detection_count": len(features),
        "total_area_sqm": total_area,
        "coverage_pct": coverage_pct,
        "valid_area_sqm": round(valid_area, 2),
        "mean_confidence": round(float(np.mean(prob_full[clean_mask])), 4) if np.any(clean_mask) else 0.0,
        "duration_s": duration_s,
        "peak_ram_mib": _peak_ram_mib(),
        "has_overlay": overlay_path is not None,
    }
    if cat == "building":
        summary["building_count"] = len(features)
        summary["total_building_area_sqm"] = total_area
    elif cat == "road":
        summary["road_area_sqm"] = total_area
        summary["road_length_m"] = _estimate_centerline_length_m(clean_mask, tr.a, tr.e)
    elif cat == "vegetation":
        summary["vegetation_area_sqm"] = total_area
        summary["vegetation_coverage_pct"] = coverage_pct

    summary["limitations"] = (
        f"Real CPU ONNX Runtime inference ({model_path.name}, license: {summary['license']}). "
        "Satellite-pretrained models may show domain shift on ultra-high-resolution drone imagery; "
        "manual human review is required before survey use."
        + (" RGB/land-cover vegetation detection is NOT equivalent to calibrated NIR NDVI." if cat == "vegetation" else "")
    )
    return summary, {"type": "FeatureCollection", "features": features}


def detect_vegetation_rgb_exg(
    tif_path: Path,
    threshold: float = 0.12,
    min_area_sqm: float = 8.0,
    max_dim: int = 1536,
    overlay_path: Path | None = None,
) -> tuple[dict, dict]:
    """Deterministic Excess Green (ExG = 2g - r - b) RGB vegetation segmentation.

    Explicitly NOT equivalent to calibrated NIR NDVI — measures visible green canopy only.
    """
    import time
    t0 = time.time()
    rgb, valid, tr, crs, bounds_wgs, orig_wh = _read_working_rgb_geotiff(Path(tif_path), max_dim=max_dim)
    _, H, W = rgb.shape
    r = rgb[0].astype(np.float32)
    g = rgb[1].astype(np.float32)
    b = rgb[2].astype(np.float32)
    denom = r + g + b + 1e-6
    exg = (2.0 * g - r - b) / denom
    # Map ExG roughly into [0, 1] confidence score for display
    conf_map = np.clip((exg + 0.5) / 1.0, 0.0, 1.0)
    raw_mask = (exg >= float(threshold)) & valid
    clean_mask = ndimage.binary_opening(raw_mask, structure=np.ones((3, 3), dtype=bool))
    clean_mask = ndimage.binary_closing(clean_mask, structure=np.ones((3, 3), dtype=bool))

    if overlay_path is not None:
        _save_mask_overlay_png(clean_mask, "vegetation", Path(overlay_path))

    features, total_area = _vectorize_mask_to_geojson(
        clean_mask, conf_map, tr, crs, "vegetation", "ExG RGB Greenness Index", min_area_sqm=float(min_area_sqm)
    )
    valid_area = float(np.count_nonzero(valid)) * abs(tr.a * tr.e)
    coverage_pct = round((total_area / max(valid_area, 1e-6)) * 100.0, 2) if valid_area > 0 else 0.0
    summary = {
        "category": "vegetation",
        "model_name": "ExG RGB Greenness Index (deterministic)",
        "architecture": "Excess Green (2g - r - b) / (r + g + b)",
        "license": "Built-in (Public domain formula)",
        "orthomosaic": Path(tif_path).name,
        "original_size": list(orig_wh),
        "working_size": [int(W), int(H)],
        "crs": str(crs),
        "bounds_wgs84": bounds_wgs,
        "threshold": float(threshold),
        "detection_count": len(features),
        "vegetation_area_sqm": total_area,
        "total_area_sqm": total_area,
        "vegetation_coverage_pct": coverage_pct,
        "coverage_pct": coverage_pct,
        "valid_area_sqm": round(valid_area, 2),
        "mean_confidence": round(float(np.mean(conf_map[clean_mask])), 4) if np.any(clean_mask) else 0.0,
        "duration_s": round(time.time() - t0, 2),
        "peak_ram_mib": _peak_ram_mib(),
        "has_overlay": overlay_path is not None,
        "limitations": (
            "RGB-only Excess Green (ExG) visible canopy detector. "
            "Strictly NOT equivalent to calibrated near-infrared NDVI vegetation health analysis."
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

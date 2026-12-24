"""Phase 7 Multispectral (NDVI/NDRE/GNDVI/SAVI/VARI) & Radiometric Thermal Engine.

Strict scientific honesty guarantees:
- REFUSES to compute NDVI, NDRE, GNDVI, or SAVI from standard RGB imagery lacking
  a declared NIR (and RedEdge for NDRE) spectral band.
- Allows VARI strictly as a visible-light index on RGB imagery.
- Displays quantitative temperatures (°C) ONLY when radiometric calibration is
  explicitly provided; otherwise reports normalized relative intensity only.
"""
import io
import math
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import transform_bounds

from raster_processor import colorize_elevation

VEG_RAMP = [
    (0.00, 140, 38, 30),     # bare/stressed
    (0.25, 217, 119, 36),    # low
    (0.50, 234, 214, 72),    # sparse/moderate
    (0.75, 116, 196, 82),    # healthy
    (1.00, 20, 108, 46),     # dense vigor
]


def _colorize_custom(arr: np.ndarray, valid: np.ndarray, ramp, vmin: float, vmax: float) -> np.ndarray:
    h, w = arr.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    if not np.any(valid):
        return rgba
    span = (vmax - vmin) if vmax > vmin else 1.0
    safe = np.where(valid, arr, vmin)
    norm = np.clip((safe - vmin) / span, 0.0, 1.0)
    xs = [s[0] for s in ramp]
    rgba[..., 0] = np.where(valid, np.interp(norm, xs, [s[1] for s in ramp]), 0).astype(np.uint8)
    rgba[..., 1] = np.where(valid, np.interp(norm, xs, [s[2] for s in ramp]), 0).astype(np.uint8)
    rgba[..., 2] = np.where(valid, np.interp(norm, xs, [s[3] for s in ramp]), 0).astype(np.uint8)
    rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)
    return rgba


def _safe_ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    out = np.full(num.shape, np.nan, dtype=np.float32)
    mask = np.isfinite(num) & np.isfinite(den) & (np.abs(den) > 1e-6)
    out[mask] = (num[mask] / den[mask]).astype(np.float32)
    return out


def _read_band(src, band_idx: int | None, name: str) -> np.ndarray:
    if band_idx is None:
        raise ValueError(f"Missing required spectral band '{name}'.")
    b = int(band_idx)
    if not (1 <= b <= src.count):
        raise ValueError(
            f"Band '{name}' index {b} is out of range — raster only has {src.count} band(s). "
            "Do not calculate NIR indices from RGB-only imagery."
        )
    arr = src.read(b).astype(np.float64)
    if src.nodata is not None and math.isfinite(float(src.nodata)):
        arr = np.where(arr == float(src.nodata), np.nan, arr)
    return arr


def compute_vegetation_index(
    src_tif: Path,
    index_name: str,
    bands: dict,
    out_tif: Path,
    savi_l: float = 0.5,
) -> tuple[dict, bytes]:
    """Compute a real calibrated multispectral vegetation index GeoTIFF + RGBA overlay PNG."""
    idx = (index_name or "").strip().lower()
    if idx not in ("ndvi", "ndre", "gndvi", "savi", "vari"):
        raise ValueError("index_name must be one of: ndvi, ndre, gndvi, savi, vari.")

    src_tif = Path(src_tif)
    out_tif = Path(out_tif)
    out_tif.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(src_tif) as src:
        if src.crs is None:
            raise ValueError("Source raster has no CRS.")

        if idx == "ndvi":
            if not bands.get("nir") or not bands.get("red"):
                raise ValueError("NDVI strictly requires both 'nir' and 'red' spectral bands (cannot compute true NDVI from RGB).")
            nir = _read_band(src, bands["nir"], "nir")
            red = _read_band(src, bands["red"], "red")
            res = np.clip(_safe_ratio(nir - red, nir + red), -1.0, 1.0)
            vmin, vmax = -0.2, 1.0
        elif idx == "ndre":
            if not bands.get("nir") or not bands.get("red_edge"):
                raise ValueError("NDRE strictly requires both 'nir' and 'red_edge' spectral bands.")
            nir = _read_band(src, bands["nir"], "nir")
            re_b = _read_band(src, bands["red_edge"], "red_edge")
            res = np.clip(_safe_ratio(nir - re_b, nir + re_b), -1.0, 1.0)
            vmin, vmax = -0.2, 0.9
        elif idx == "gndvi":
            if not bands.get("nir") or not bands.get("green"):
                raise ValueError("GNDVI strictly requires both 'nir' and 'green' spectral bands.")
            nir = _read_band(src, bands["nir"], "nir")
            grn = _read_band(src, bands["green"], "green")
            res = np.clip(_safe_ratio(nir - grn, nir + grn), -1.0, 1.0)
            vmin, vmax = -0.2, 1.0
        elif idx == "savi":
            if not bands.get("nir") or not bands.get("red"):
                raise ValueError("SAVI strictly requires both 'nir' and 'red' spectral bands.")
            nir = _read_band(src, bands["nir"], "nir")
            red = _read_band(src, bands["red"], "red")
            L = float(savi_l)
            res = np.clip(_safe_ratio((nir - red) * (1.0 + L), nir + red + L), -1.0, 1.0)
            vmin, vmax = -0.2, 1.0
        else:  # vari (RGB visible-light index)
            if not bands.get("red") or not bands.get("green") or not bands.get("blue"):
                raise ValueError("VARI requires 'red', 'green', and 'blue' bands.")
            red = _read_band(src, bands["red"], "red")
            grn = _read_band(src, bands["green"], "green")
            blu = _read_band(src, bands["blue"], "blue")
            res = np.clip(_safe_ratio(grn - red, grn + red - blu), -1.0, 1.0)
            vmin, vmax = -0.5, 0.5

        profile = src.profile.copy()
        profile.pop("blockxsize", None)
        profile.pop("blockysize", None)
        profile.update(count=1, dtype="float32", nodata=-9999.0, compress="DEFLATE")
        out_arr = np.where(np.isfinite(res), res, -9999.0).astype(np.float32)
        with rasterio.open(out_tif, "w", **profile) as dst:
            dst.write(out_arr, 1)

        west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds, densify_pts=21)
        crs_str = str(src.crs)

    valid = np.isfinite(res)
    vals = res[valid]
    if vals.size == 0:
        raise ValueError("Index raster produced zero valid pixels.")

    zones = {}
    if idx in ("ndvi", "savi", "gndvi"):
        zones = {
            "bare_or_water_pct": round(float(np.mean(vals < 0.1) * 100.0), 2),
            "low_vigor_pct": round(float(np.mean((vals >= 0.1) & (vals < 0.3)) * 100.0), 2),
            "moderate_vigor_pct": round(float(np.mean((vals >= 0.3) & (vals < 0.6)) * 100.0), 2),
            "high_vigor_pct": round(float(np.mean(vals >= 0.6) * 100.0), 2),
        }

    rgba = _colorize_custom(res, valid, VEG_RAMP, vmin, vmax)
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")

    stats = {
        "index_name": idx.upper(),
        "is_calibrated_nir": idx != "vari",
        "min": round(float(np.min(vals)), 4),
        "max": round(float(np.max(vals)), 4),
        "mean": round(float(np.mean(vals)), 4),
        "std": round(float(np.std(vals)), 4),
        "p5": round(float(np.percentile(vals, 5)), 4),
        "p95": round(float(np.percentile(vals, 95)), 4),
        "valid_pct": round(float(valid.size and np.mean(valid) * 100.0), 2),
        "zones": zones,
        "bounds": [[float(south), float(west)], [float(north), float(east)]],
        "crs": crs_str,
        "bands_used": bands,
        "note": (
            "VARI is a visible-light RGB index — not equivalent to NIR-based NDVI."
            if idx == "vari"
            else "Ensure imagery underwent radiometric calibration before multi-date comparison."
        ),
    }
    return stats, buf.getvalue()


def analyze_thermal_raster(
    src_tif: Path,
    out_tif: Path,
    is_radiometric: bool = False,
    scale: float = 1.0,
    offset: float = 0.0,
    input_unit: str = "celsius",
    hotspot_sigma: float = 2.0,
) -> tuple[dict, bytes]:
    """Analyze a single-band thermal GeoTIFF with strict radiometric calibration guarding."""
    src_tif = Path(src_tif)
    out_tif = Path(out_tif)
    out_tif.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(src_tif) as src:
        if src.crs is None:
            raise ValueError("Thermal GeoTIFF has no CRS.")
        raw = src.read(1).astype(np.float64)
        valid = np.isfinite(raw)
        if src.nodata is not None and math.isfinite(float(src.nodata)):
            valid &= (raw != float(src.nodata))
        if not np.any(valid):
            raise ValueError("Thermal raster has no valid pixels.")

        if is_radiometric:
            vals_c = raw * float(scale) + float(offset)
            if input_unit.lower() == "kelvin":
                vals_c = vals_c - 273.15
            out_data = np.where(valid, vals_c, -9999.0).astype(np.float32)
            unit = "°C"
            analysis_arr = vals_c
            note = "Quantitative temperatures derived from supplied radiometric calibration parameters."
        else:
            lo = float(np.min(raw[valid]))
            hi = float(np.max(raw[valid]))
            span = (hi - lo) if hi > lo else 1.0
            rel = (raw - lo) / span
            out_data = np.where(valid, rel, -9999.0).astype(np.float32)
            unit = "relative (0–1)"
            analysis_arr = rel
            note = "Non-radiometric thermal imagery: values are normalized relative intensity only — NOT quantitative temperatures."

        profile = src.profile.copy()
        profile.pop("blockxsize", None)
        profile.pop("blockysize", None)
        profile.update(count=1, dtype="float32", nodata=-9999.0, compress="DEFLATE")
        with rasterio.open(out_tif, "w", **profile) as dst:
            dst.write(out_data, 1)

        west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds, densify_pts=21)
        crs_str = str(src.crs)

    v = analysis_arr[valid]
    mean_v = float(np.mean(v))
    std_v = float(np.std(v))
    hot_thr = mean_v + float(hotspot_sigma) * std_v
    hot_pct = float(np.mean(v >= hot_thr) * 100.0)

    rgba = colorize_elevation(analysis_arr, valid, cmap_name="inferno", vmin=float(np.percentile(v, 2)), vmax=float(np.percentile(v, 98)))
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")

    stats = {
        "is_radiometric": bool(is_radiometric),
        "unit": unit,
        "min": round(float(np.min(v)), 3),
        "max": round(float(np.max(v)), 3),
        "mean": round(mean_v, 3),
        "std": round(std_v, 3),
        "hotspot_threshold": round(hot_thr, 3),
        "hotspot_pct": round(hot_pct, 2),
        "bounds": [[float(south), float(west)], [float(north), float(east)]],
        "crs": crs_str,
        "note": note,
    }
    return stats, buf.getvalue()

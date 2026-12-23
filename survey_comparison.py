"""Multi-date survey comparison & elevation/volume change detection.

Strictly aligns the compare DEM onto the base DEM's grid and CRS via pyproj
before computing differences (never subtracts misaligned rasters!).
"""
import io
import math
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer

from terrain_analysis import _grid_bounds_wgs84, _metric_resolution, _sample_bilinear, read_dem_grid


def _colorize_diverging_diff(diff: np.ndarray, valid: np.ndarray, vmax: float) -> np.ndarray:
    """Blue (cut/lowered) -> White (unchanged) -> Red (fill/raised) RGBA overlay."""
    h, w = diff.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    if not np.any(valid):
        return rgba
    vmax = max(0.05, float(vmax))
    norm = np.clip(np.where(valid, diff, 0.0) / vmax, -1.0, 1.0)
    # Negative (blue): (29, 78, 216) -> (255, 255, 255)
    # Positive (red):  (255, 255, 255) -> (220, 38, 38)
    neg = norm < 0
    t_neg = np.clip(-norm, 0.0, 1.0)
    t_pos = np.clip(norm, 0.0, 1.0)

    r = np.where(neg, 255.0 - t_neg * (255.0 - 29.0), 255.0 - t_pos * (255.0 - 220.0))
    g = np.where(neg, 255.0 - t_neg * (255.0 - 78.0), 255.0 - t_pos * (255.0 - 38.0))
    b = np.where(neg, 255.0 - t_neg * (255.0 - 216.0), 255.0 - t_pos * (255.0 - 38.0))
    alpha = np.where(valid, np.clip(60 + np.abs(norm) * 190, 0, 235), 0)

    rgba[..., 0] = r.astype(np.uint8)
    rgba[..., 1] = g.astype(np.uint8)
    rgba[..., 2] = b.astype(np.uint8)
    rgba[..., 3] = alpha.astype(np.uint8)
    return rgba


def compare_dems(
    base_tif: Path,
    compare_tif: Path,
    change_threshold_m: float = 0.25,
    max_dim: int = 300,
) -> tuple[dict, bytes]:
    """Align compare_tif onto base_tif grid, compute real ΔZ & volume changes, and render diff PNG."""
    thr = abs(float(change_threshold_m))
    base_arr, base_tr, base_crs, _ = read_dem_grid(base_tif, max_dim=max_dim)
    cmp_arr, cmp_tr, cmp_crs, _ = read_dem_grid(compare_tif, max_dim=max_dim * 2)

    same_crs = (base_crs == cmp_crs)
    tr = None if same_crs else Transformer.from_crs(base_crs, cmp_crs, always_xy=True)

    bh, bw = base_arr.shape
    aligned_cmp = np.full((bh, bw), np.nan, dtype=np.float64)
    for r in range(bh):
        by = base_tr["y0"] + (r + 0.5) * base_tr["dy"]
        for c in range(bw):
            bx = base_tr["x0"] + (c + 0.5) * base_tr["dx"]
            if tr is not None:
                cx, cy = tr.transform(bx, by)
            else:
                cx, cy = bx, by
            val = _sample_bilinear(cmp_arr, cmp_tr, cx, cy)
            if val is not None:
                aligned_cmp[r, c] = val

    valid = np.isfinite(base_arr) & np.isfinite(aligned_cmp)
    overlap_cells = int(np.sum(valid))
    if overlap_cells == 0:
        raise ValueError(
            "Selected DEMs have zero spatial overlap after CRS alignment. "
            "Verify both rasters cover the same site and have accurate CRS definitions."
        )

    diff = aligned_cmp - base_arr  # + = raised/fill, - = lowered/cut
    vals = diff[valid]
    res_x, res_y = _metric_resolution(base_tr, base_crs)
    cell_area_m2 = abs(res_x * res_y)

    fill_m3 = float(np.sum(vals[vals > 0]) * cell_area_m2)
    cut_m3 = float(np.sum(-vals[vals < 0]) * cell_area_m2)
    net_m3 = fill_m3 - cut_m3

    raised_cells = int(np.sum(vals >= thr))
    lowered_cells = int(np.sum(vals <= -thr))
    changed_cells = raised_cells + lowered_cells
    overlap_area_m2 = float(overlap_cells * cell_area_m2)

    vmax = float(max(thr, np.percentile(np.abs(vals), 98)))
    rgba = _colorize_diverging_diff(diff, valid, vmax=vmax)
    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")

    stats = {
        "base_crs": base_crs,
        "compare_crs": cmp_crs,
        "crs_reprojected": not same_crs,
        "bounds": _grid_bounds_wgs84(base_tr, base_crs),
        "change_threshold_m": round(thr, 3),
        "overlap_cells": overlap_cells,
        "overlap_area_sqm": round(overlap_area_m2, 2),
        "changed_area_sqm": round(changed_cells * cell_area_m2, 2),
        "raised_area_sqm": round(raised_cells * cell_area_m2, 2),
        "lowered_area_sqm": round(lowered_cells * cell_area_m2, 2),
        "changed_pct": round(changed_cells / overlap_cells * 100.0, 2),
        "mean_diff_m": round(float(np.mean(vals)), 4),
        "min_diff_m": round(float(np.min(vals)), 4),
        "max_diff_m": round(float(np.max(vals)), 4),
        "std_diff_m": round(float(np.std(vals)), 4),
        "rmse_diff_m": round(float(math.sqrt(float(np.mean(vals * vals)))), 4),
        "volume_fill_m3": round(fill_m3, 3),   # material added (compare > base)
        "volume_cut_m3": round(cut_m3, 3),     # material removed (compare < base)
        "volume_net_m3": round(net_m3, 3),
        "legend": {"min": round(-vmax, 2), "max": round(vmax, 2), "unit": "m (blue=cut, red=fill)"},
    }
    return stats, buf.getvalue()

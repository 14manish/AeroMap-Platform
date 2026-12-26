"""Raster inspection, elevation stats, hillshade, colorization, and DSM/DTM tiling.

Uses NumPy & Pillow for core math (always available). Uses rasterio & mercantile
when installed for GeoTIFF I/O and reprojection — never fabricates data when absent.
"""
import importlib.util
import json
import math
import shutil
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image
from pyproj import Transformer

from config import DEM_MAX_ZOOM, MIN_ZOOM, TILE_SIZE


def _has_pkg(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def capabilities() -> dict:
    """Return honest availability status of GIS/photogrammetry/export libraries."""
    return {
        "rasterio": _has_pkg("rasterio"),
        "mercantile": _has_pkg("mercantile"),
        "gdal": _has_pkg("osgeo"),
        "pyproj": _has_pkg("pyproj"),
        "shapely": _has_pkg("shapely"),
        "opencv": _has_pkg("cv2"),
        "numpy": _has_pkg("numpy"),
        "scipy": _has_pkg("scipy"),
        "pillow": _has_pkg("PIL"),
        "reportlab": _has_pkg("reportlab"),
        "openpyxl": _has_pkg("openpyxl"),
        "pymavlink": _has_pkg("pymavlink"),
        "httpx": _has_pkg("httpx"),
        "sqlalchemy": _has_pkg("sqlalchemy"),
    }


def require_raster_deps():
    caps = capabilities()
    missing = [k for k in ("rasterio", "mercantile") if not caps[k]]
    if missing:
        raise RuntimeError(
            f"GeoTIFF processing requires missing package(s): {', '.join(missing)}. "
            "Install with: pip install rasterio mercantile"
        )


# Color ramps as (stop_position, R, G, B)
COLOR_RAMPS = {
    "terrain": [
        (0.00, 34, 84, 156),
        (0.20, 44, 148, 128),
        (0.42, 108, 184, 96),
        (0.62, 224, 206, 108),
        (0.80, 176, 118, 68),
        (0.92, 142, 92, 74),
        (1.00, 245, 245, 245),
    ],
    "viridis": [
        (0.00, 68, 1, 84),
        (0.25, 59, 82, 139),
        (0.50, 33, 145, 140),
        (0.75, 94, 201, 98),
        (1.00, 253, 231, 37),
    ],
    "inferno": [
        (0.00, 0, 0, 4),
        (0.25, 87, 16, 110),
        (0.50, 188, 55, 84),
        (0.75, 249, 142, 9),
        (1.00, 252, 255, 164),
    ],
    "grayscale": [
        (0.00, 20, 20, 20),
        (1.00, 245, 245, 245),
    ],
}


def compute_hillshade(
    dem: np.ndarray,
    res_x: float = 1.0,
    res_y: float = 1.0,
    azimuth: float = 315.0,
    altitude: float = 45.0,
    z_factor: float = 1.0,
) -> np.ndarray:
    """Compute 8-bit hillshade (0..255) from a 2D elevation array using Horn-style gradients."""
    arr = np.asarray(dem, dtype=np.float64)
    if arr.ndim != 2 or arr.size == 0:
        raise ValueError("DEM must be a non-empty 2D array.")
    rx = abs(float(res_x)) or 1.0
    ry = abs(float(res_y)) or 1.0
    dy, dx = np.gradient(arr * float(z_factor), ry, rx)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    az = math.radians(float(azimuth))
    alt = math.radians(float(altitude))
    shaded = (
        math.sin(alt) * np.cos(slope)
        + math.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    )
    shaded = np.clip(shaded, 0.0, 1.0)
    return (shaded * 255.0).astype(np.uint8)


def colorize_elevation(
    dem: np.ndarray,
    valid_mask: np.ndarray | None = None,
    cmap_name: str = "terrain",
    vmin: float | None = None,
    vmax: float | None = None,
) -> np.ndarray:
    """Colorize a 2D elevation array to uint8 RGBA using linear ramp interpolation."""
    arr = np.asarray(dem, dtype=np.float64)
    if valid_mask is None:
        valid_mask = np.isfinite(arr)
    else:
        valid_mask = np.asarray(valid_mask, dtype=bool) & np.isfinite(arr)

    h, w = arr.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    if not np.any(valid_mask):
        return rgba

    vals = arr[valid_mask]
    lo = float(np.min(vals)) if vmin is None else float(vmin)
    hi = float(np.max(vals)) if vmax is None else float(vmax)
    span = (hi - lo) if hi > lo else 1.0
    safe_arr = np.where(valid_mask, arr, lo)
    norm = np.clip((safe_arr - lo) / span, 0.0, 1.0)

    ramp = COLOR_RAMPS.get(cmap_name, COLOR_RAMPS["terrain"])
    xs = [s[0] for s in ramp]
    rs = [s[1] for s in ramp]
    gs = [s[2] for s in ramp]
    bs = [s[3] for s in ramp]

    rgba[..., 0] = np.where(valid_mask, np.interp(norm, xs, rs), 0).astype(np.uint8)
    rgba[..., 1] = np.where(valid_mask, np.interp(norm, xs, gs), 0).astype(np.uint8)
    rgba[..., 2] = np.where(valid_mask, np.interp(norm, xs, bs), 0).astype(np.uint8)
    rgba[..., 3] = np.where(valid_mask, 255, 0).astype(np.uint8)
    return rgba


def _estimate_gsd_cm(src) -> float | None:
    """Estimate ground sampling distance in cm/pixel using CRS units or WGS84 transform."""
    try:
        rx = abs(float(src.res[0]))
        ry = abs(float(src.res[1]))
        if src.crs is None:
            return None
        if not src.crs.is_geographic:
            return round(((rx + ry) / 2.0) * 100.0, 3)
        # Geographic CRS (degrees): approximate meters at raster center
        cx = (src.bounds.left + src.bounds.right) / 2.0
        cy = (src.bounds.bottom + src.bounds.top) / 2.0
        # Estimate UTM
        zone = max(1, min(60, int((cx + 180.0) // 6.0) + 1))
        epsg = (32600 + zone) if cy >= 0 else (32700 + zone)
        tr = Transformer.from_crs(src.crs, f"EPSG:{epsg}", always_xy=True)
        x0, y0 = tr.transform(cx, cy)
        x1, _ = tr.transform(cx + rx, cy)
        _, y1 = tr.transform(cx, cy + ry)
        mx = math.hypot(x1 - x0, 0.0)
        my = math.hypot(0.0, y1 - y0)
        return round(((mx + my) / 2.0) * 100.0, 3) if mx > 0 and my > 0 else None
    except Exception:
        return None


def inspect_geotiff(tif_path: Path, compute_stats: bool = True) -> dict:
    """Validate and inspect a GeoTIFF file using rasterio."""
    require_raster_deps()
    import rasterio
    from rasterio.warp import transform_bounds

    tif_path = Path(tif_path)
    if not tif_path.is_file():
        raise FileNotFoundError(f"GeoTIFF not found: {tif_path}")

    with rasterio.open(tif_path) as src:
        if src.crs is None:
            raise ValueError("GeoTIFF has no coordinate reference system (CRS).")
        west, south, east, north = transform_bounds(
            src.crs, "EPSG:4326", *src.bounds, densify_pts=21
        )
        info = {
            "file_size": int(tif_path.stat().st_size),
            "width": int(src.width),
            "height": int(src.height),
            "bands": int(src.count),
            "dtype": str(src.dtypes[0]),
            "crs": str(src.crs),
            "nodata": None if src.nodata is None else float(src.nodata),
            "bounds_native": [float(src.bounds.left), float(src.bounds.bottom), float(src.bounds.right), float(src.bounds.top)],
            "bounds": [[float(south), float(west)], [float(north), float(east)]],
            "res": [float(src.res[0]), float(src.res[1])],
            "gsd_cm": _estimate_gsd_cm(src),
            "stats": None,
        }
        if compute_stats and src.count == 1:
            info["stats"] = compute_elevation_stats(tif_path)
    return info


def compute_elevation_stats(tif_path: Path, max_sample_dim: int = 1024, bins: int = 16) -> dict:
    """Compute real min/max/mean/std/percentile elevation stats from a single-band DEM."""
    require_raster_deps()
    import rasterio
    from rasterio.enums import Resampling

    with rasterio.open(tif_path) as src:
        scale = max(src.width / max_sample_dim, src.height / max_sample_dim, 1.0)
        out_w = max(1, int(src.width / scale))
        out_h = max(1, int(src.height / scale))
        data = src.read(
            1,
            out_shape=(out_h, out_w),
            resampling=Resampling.bilinear,
            masked=True,
        )
        arr = np.asarray(data.data, dtype=np.float64)
        mask = np.asarray(np.ma.getmaskarray(data), dtype=bool)
        if src.nodata is not None and math.isfinite(float(src.nodata)):
            mask |= (arr == float(src.nodata))
        valid = arr[(~mask) & np.isfinite(arr)]
        if valid.size == 0:
            raise ValueError("DEM contains no valid elevation pixels.")
        hist_counts, hist_edges = np.histogram(valid, bins=bins)
        return {
            "min": round(float(np.min(valid)), 3),
            "max": round(float(np.max(valid)), 3),
            "mean": round(float(np.mean(valid)), 3),
            "std": round(float(np.std(valid)), 3),
            "median": round(float(np.median(valid)), 3),
            "p2": round(float(np.percentile(valid, 2)), 3),
            "p98": round(float(np.percentile(valid, 98)), 3),
            "valid_pct": round(float(valid.size / max(1, arr.size) * 100.0), 2),
            "sample_pixels": int(valid.size),
            "histogram": {
                "counts": [int(c) for c in hist_counts],
                "edges": [round(float(e), 3) for e in hist_edges],
            },
        }


def generate_dem_tiles(
    tif_path: Path,
    output_dir: Path,
    hillshade_dir: Path | None = None,
    cmap_name: str = "terrain",
    min_zoom: int = MIN_ZOOM,
    max_zoom: int = DEM_MAX_ZOOM,
    progress: Callable[[float], None] | None = None,
) -> dict:
    """Generate colorized XYZ tiles (and optional hillshade tiles) from a DSM/DTM GeoTIFF."""
    require_raster_deps()
    import mercantile
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject, transform_bounds

    tif_path = Path(tif_path)
    output_dir = Path(output_dir)
    stats = compute_elevation_stats(tif_path)
    vmin, vmax = stats["p2"], stats["p98"]
    if vmax <= vmin:
        vmin, vmax = stats["min"], stats["max"]

    staging = output_dir.parent / f".{output_dir.name}.tmp"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    hs_staging = None
    if hillshade_dir is not None:
        hillshade_dir = Path(hillshade_dir)
        hs_staging = hillshade_dir.parent / f".{hillshade_dir.name}.tmp"
        if hs_staging.exists():
            shutil.rmtree(hs_staging, ignore_errors=True)
        hs_staging.mkdir(parents=True, exist_ok=True)

    try:
        with rasterio.open(tif_path) as src:
            if src.crs is None:
                raise ValueError("DEM GeoTIFF has no CRS.")
            west, south, east, north = transform_bounds(
                src.crs, "EPSG:4326", *src.bounds, densify_pts=21
            )
            src_nodata = src.nodata
            total = max(1, max_zoom - min_zoom + 1)

            for idx, zoom in enumerate(range(min_zoom, max_zoom + 1)):
                for tile in mercantile.tiles(west, south, east, north, zoom):
                    b = mercantile.xy_bounds(tile)
                    dst_transform = from_bounds(b.left, b.bottom, b.right, b.top, TILE_SIZE, TILE_SIZE)
                    dst = np.full((TILE_SIZE, TILE_SIZE), np.nan, dtype=np.float32)
                    reproject(
                        source=rasterio.band(src, 1),
                        destination=dst,
                        src_transform=src.transform,
                        src_crs=src.crs,
                        src_nodata=src_nodata,
                        dst_transform=dst_transform,
                        dst_crs="EPSG:3857",
                        dst_nodata=np.nan,
                        resampling=Resampling.bilinear,
                    )
                    valid = np.isfinite(dst)
                    if not np.any(valid):
                        continue

                    rgba = colorize_elevation(dst, valid, cmap_name=cmap_name, vmin=vmin, vmax=vmax)
                    out_file = staging / str(zoom) / str(tile.x) / f"{tile.y}.png"
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(rgba, mode="RGBA").save(out_file)

                    if hs_staging is not None:
                        filled = np.where(valid, dst, float(np.median(dst[valid])))
                        res_x = abs(b.right - b.left) / TILE_SIZE
                        res_y = abs(b.top - b.bottom) / TILE_SIZE
                        hs = compute_hillshade(filled, res_x=res_x, res_y=res_y)
                        hs_rgba = np.dstack([hs, hs, hs, np.where(valid, 200, 0).astype(np.uint8)])
                        hs_file = hs_staging / str(zoom) / str(tile.x) / f"{tile.y}.png"
                        hs_file.parent.mkdir(parents=True, exist_ok=True)
                        Image.fromarray(hs_rgba, mode="RGBA").save(hs_file)

                if progress:
                    progress((idx + 1) / total)

        meta = {
            "bounds": [[float(south), float(west)], [float(north), float(east)]],
            "min_zoom": min_zoom,
            "max_zoom": max_zoom,
            "cmap": cmap_name,
            "stats": stats,
        }
        (staging / "bounds.json").write_text(json.dumps(meta), encoding="utf-8")

        def _replace_dir(src: Path, dst: Path) -> None:
            import time
            for attempt in range(5):
                try:
                    if dst.exists():
                        shutil.rmtree(dst, ignore_errors=False)
                    src.rename(dst)
                    return
                except PermissionError:
                    if attempt == 4:
                        shutil.copytree(src, dst, dirs_exist_ok=True)
                        shutil.rmtree(src, ignore_errors=True)
                        return
                    time.sleep(0.08 * (attempt + 1))

        _replace_dir(staging, output_dir)

        if hs_staging is not None and hillshade_dir is not None:
            (hs_staging / "bounds.json").write_text(json.dumps(meta), encoding="utf-8")
            _replace_dir(hs_staging, hillshade_dir)

        return meta
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        if hs_staging is not None:
            shutil.rmtree(hs_staging, ignore_errors=True)
        raise


def convert_to_cog_if_supported(src_tif: Path, dst_tif: Path) -> tuple[bool, str]:
    """Convert a GeoTIFF into a Cloud Optimized GeoTIFF if rasterio/GDAL COG driver supports it."""
    try:
        require_raster_deps()
        import rasterio
        from rasterio.shutil import copy as rio_copy
    except Exception as exc:
        return False, str(exc)
    try:
        dst_tif = Path(dst_tif)
        dst_tif.parent.mkdir(parents=True, exist_ok=True)
        rio_copy(
            str(src_tif),
            str(dst_tif),
            driver="COG",
            compress="DEFLATE",
            overview_resampling="AVERAGE",
        )
        return True, "Converted to Cloud Optimized GeoTIFF (COG)."
    except Exception as exc:
        return False, f"COG driver unavailable or failed: {exc}"

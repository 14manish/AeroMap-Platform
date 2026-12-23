"""Real terrain analysis, elevation profiling, contours, and cut/fill volume engine.

All calculations run on real elevation rasters (never fabricated values):
- Reads GeoTIFFs via `rasterio` when installed, or via strict Pillow GeoTIFF tag
  parsing for uncompressed single-band georeferenced TIFFs (refuses non-georeferenced files).
- Performs volume calculations in a metric projected CRS (auto-UTM via pyproj).
- Extracts contour lines via pure-NumPy marching squares (supports NaN holes).
"""
import csv
import io
import math
import struct
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image
from pyproj import CRS, Transformer
from shapely.geometry import Point, Polygon
from shapely.ops import transform as shapely_transform

from geo_utils import compute_polyline_distance, estimate_utm_epsg, validate_latlon_point, validate_latlon_ring
from raster_processor import COLOR_RAMPS, capabilities, colorize_elevation, compute_hillshade


# ============================================================ GeoTIFF Reader
def _parse_geokey_epsg(geo_keys) -> int | None:
    """Extract EPSG code from TIFF GeoKeyDirectoryTag (34735)."""
    if not geo_keys or len(geo_keys) < 4:
        return None
    # Header: (KeyDirectoryVersion, KeyRevision, MinorRevision, NumberOfKeys)
    num_keys = int(geo_keys[3])
    proj_epsg = None
    geog_epsg = None
    for i in range(num_keys):
        base = 4 + i * 4
        if base + 3 >= len(geo_keys):
            break
        key_id, tiff_tag_loc, count, val_offset = (int(x) for x in geo_keys[base:base + 4])
        if tiff_tag_loc == 0 and count == 1:
            if key_id == 3072 and val_offset != 32767:   # ProjectedCSTypeGeoKey
                proj_epsg = val_offset
            elif key_id == 2048 and val_offset != 32767: # GeographicTypeGeoKey
                geog_epsg = val_offset
    return proj_epsg or geog_epsg


def _read_dem_via_pillow(tif_path: Path) -> tuple[np.ndarray, dict, str, float | None]:
    """Strict reader for uncompressed single-band georeferenced TIFFs via Pillow tags."""
    with Image.open(tif_path) as img:
        tags = img.tag_v2
        scale = tags.get(33550)     # ModelPixelScaleTag (sx, sy, sz)
        tiepoint = tags.get(33922)  # ModelTiepointTag (i, j, k, x, y, z)
        geokeys = tags.get(34735)   # GeoKeyDirectoryTag
        nodata_raw = tags.get(42113) # GDAL_NODATA ASCII tag

        if not scale or not tiepoint or len(scale) < 2 or len(tiepoint) < 6:
            raise ValueError(
                "GeoTIFF is missing georeferencing tags (ModelPixelScaleTag/ModelTiepointTag). "
                "Export it with a valid CRS."
            )
        epsg = _parse_geokey_epsg(geokeys)
        if not epsg:
            raise ValueError(
                "GeoTIFF has no recognizable EPSG CRS in GeoKeyDirectoryTag. "
                "Install rasterio for full WKT/PROJ GeoTIFF support."
            )
        if img.mode not in ("F", "I", "I;16", "I;16B", "I;16L", "L"):
            raise ValueError(f"Expected single-band DEM GeoTIFF, got Pillow mode '{img.mode}'.")

        arr = np.asarray(img, dtype=np.float64)
        if arr.ndim != 2:
            raise ValueError("Expected 2D single-band elevation raster.")

        nodata = None
        if nodata_raw is not None:
            try:
                nodata = float(str(nodata_raw).strip().strip("\x00"))
            except ValueError:
                nodata = None

        sx, sy = float(scale[0]), float(scale[1])
        i0, j0, _, x0, y0, _ = (float(v) for v in tiepoint[:6])
        origin_x = x0 - i0 * sx
        origin_y = y0 + j0 * sy
        transform = {
            "x0": origin_x,
            "y0": origin_y,
            "dx": sx,
            "dy": -sy,   # north-up raster
            "width": int(arr.shape[1]),
            "height": int(arr.shape[0]),
        }
        if nodata is not None and math.isfinite(nodata):
            arr = np.where(arr == nodata, np.nan, arr)
        return arr, transform, f"EPSG:{epsg}", nodata


def read_dem_grid(tif_path: Path, max_dim: int | None = None) -> tuple[np.ndarray, dict, str, float | None]:
    """Read a real DEM GeoTIFF into (float64 array with NaN nodata, transform dict, crs_str, nodata).

    Transform dict keys: x0 (left), y0 (top), dx (+west->east), dy (-north->south), width, height.
    """
    tif_path = Path(tif_path)
    if not tif_path.is_file():
        raise FileNotFoundError(f"DEM file not found: {tif_path}")

    if capabilities()["rasterio"]:
        import rasterio
        from rasterio.enums import Resampling

        with rasterio.open(tif_path) as src:
            if src.crs is None:
                raise ValueError("DEM GeoTIFF has no coordinate reference system (CRS).")
            scale = 1.0
            if max_dim and max(src.width, src.height) > max_dim:
                scale = max(src.width / max_dim, src.height / max_dim)
            out_w = max(1, int(round(src.width / scale)))
            out_h = max(1, int(round(src.height / scale)))
            data = src.read(1, out_shape=(out_h, out_w), resampling=Resampling.bilinear, masked=True)
            arr = np.asarray(data.data, dtype=np.float64)
            mask = np.asarray(np.ma.getmaskarray(data), dtype=bool)
            nodata = None if src.nodata is None else float(src.nodata)
            if nodata is not None and math.isfinite(nodata):
                mask |= (arr == nodata)
            arr = np.where(mask | (~np.isfinite(arr)), np.nan, arr)
            t = src.transform
            sx = float(t.a) * (src.width / out_w)
            sy = float(t.e) * (src.height / out_h)
            transform = {
                "x0": float(t.c),
                "y0": float(t.f),
                "dx": sx,
                "dy": sy,
                "width": out_w,
                "height": out_h,
            }
            return arr, transform, str(src.crs), nodata

    # Fallback: strict Pillow reader for uncompressed georeferenced single-band GeoTIFFs
    arr, transform, crs_str, nodata = _read_dem_via_pillow(tif_path)
    if max_dim and max(arr.shape) > max_dim:
        step = max(1, int(math.ceil(max(arr.shape) / max_dim)))
        arr = arr[::step, ::step]
        transform = {
            **transform,
            "dx": transform["dx"] * step,
            "dy": transform["dy"] * step,
            "width": int(arr.shape[1]),
            "height": int(arr.shape[0]),
        }
    return arr, transform, crs_str, nodata


def _metric_resolution(transform: dict, crs_str: str) -> tuple[float, float]:
    """Return pixel size (res_x_m, res_y_m) in meters."""
    crs = CRS.from_user_input(crs_str)
    dx = abs(float(transform["dx"]))
    dy = abs(float(transform["dy"]))
    if not crs.is_geographic:
        return dx or 1.0, dy or 1.0
    cx = transform["x0"] + transform["dx"] * transform["width"] * 0.5
    cy = transform["y0"] + transform["dy"] * transform["height"] * 0.5
    utm_epsg = estimate_utm_epsg(cy, cx)
    tr = Transformer.from_crs(crs, f"EPSG:{utm_epsg}", always_xy=True)
    x0, y0 = tr.transform(cx, cy)
    x1, _ = tr.transform(cx + dx, cy)
    _, y1 = tr.transform(cx, cy + dy)
    return abs(x1 - x0) or 1.0, abs(y1 - y0) or 1.0


def _grid_bounds_wgs84(transform: dict, crs_str: str) -> list[list[float]]:
    """Return [[south, west], [north, east]] in EPSG:4326."""
    x_min = min(transform["x0"], transform["x0"] + transform["dx"] * transform["width"])
    x_max = max(transform["x0"], transform["x0"] + transform["dx"] * transform["width"])
    y_min = min(transform["y0"], transform["y0"] + transform["dy"] * transform["height"])
    y_max = max(transform["y0"], transform["y0"] + transform["dy"] * transform["height"])
    tr = Transformer.from_crs(crs_str, "EPSG:4326", always_xy=True)
    xs = [x_min, x_max, x_min, x_max]
    ys = [y_min, y_min, y_max, y_max]
    lons, lats = tr.transform(xs, ys)
    return [[float(min(lats)), float(min(lons))], [float(max(lats)), float(max(lons))]]


def _sample_bilinear(arr: np.ndarray, transform: dict, x: float, y: float) -> float | None:
    """Bilinear sample at raster CRS coordinate (x, y) treating pixel centers at col+0.5, row+0.5."""
    col = (x - transform["x0"]) / transform["dx"] - 0.5
    row = (y - transform["y0"]) / transform["dy"] - 0.5
    h, w = arr.shape
    if col < -0.5 or row < -0.5 or col > w - 0.5 or row > h - 0.5:
        return None
    col = max(0.0, min(w - 1.000001, col))
    row = max(0.0, min(h - 1.000001, row))
    c0, r0 = int(math.floor(col)), int(math.floor(row))
    c1, r1 = min(w - 1, c0 + 1), min(h - 1, r0 + 1)
    dc, dr = col - c0, row - r0

    vals = [arr[r0, c0], arr[r0, c1], arr[r1, c0], arr[r1, c1]]
    weights = [(1 - dr) * (1 - dc), (1 - dr) * dc, dr * (1 - dc), dr * dc]
    num = 0.0
    den = 0.0
    for v, wt in zip(vals, weights):
        if np.isfinite(v) and wt > 0:
            num += float(v) * wt
            den += wt
    if den <= 0:
        return None
    return num / den


# ============================================================ Point & Height
def sample_point_elevation(tif_path: Path, lat: float, lon: float) -> dict:
    lat_f, lon_f = validate_latlon_point((lat, lon))
    arr, transform, crs_str, _ = read_dem_grid(tif_path)
    tr = Transformer.from_crs("EPSG:4326", crs_str, always_xy=True)
    x, y = tr.transform(lon_f, lat_f)
    elev = _sample_bilinear(arr, transform, x, y)
    if elev is None:
        return {"found": False, "lat": lat_f, "lon": lon_f, "elevation_m": None, "crs": crs_str}
    return {
        "found": True,
        "lat": lat_f,
        "lon": lon_f,
        "elevation_m": round(elev, 3),
        "crs": crs_str,
    }


def compute_height_difference(tif_path: Path, p1_latlon: Sequence, p2_latlon: Sequence) -> dict:
    lat1, lon1 = validate_latlon_point(p1_latlon)
    lat2, lon2 = validate_latlon_point(p2_latlon)
    arr, transform, crs_str, _ = read_dem_grid(tif_path)
    tr = Transformer.from_crs("EPSG:4326", crs_str, always_xy=True)
    x1, y1 = tr.transform(lon1, lat1)
    x2, y2 = tr.transform(lon2, lat2)
    z1 = _sample_bilinear(arr, transform, x1, y1)
    z2 = _sample_bilinear(arr, transform, x2, y2)
    if z1 is None or z2 is None:
        raise ValueError("One or both points lie outside valid DEM coverage.")
    horiz = compute_polyline_distance([(lat1, lon1), (lat2, lon2)])["total_distance_m"]
    dz = z2 - z1
    dist_3d = math.hypot(horiz, dz)
    slope_pct = (dz / horiz * 100.0) if horiz > 0 else 0.0
    return {
        "p1": {"lat": lat1, "lon": lon1, "elevation_m": round(z1, 3)},
        "p2": {"lat": lat2, "lon": lon2, "elevation_m": round(z2, 3)},
        "elevation_diff_m": round(dz, 3),
        "abs_height_m": round(abs(dz), 3),
        "horizontal_distance_m": round(horiz, 3),
        "slope_distance_m": round(dist_3d, 3),
        "slope_pct": round(slope_pct, 2),
        "crs": crs_str,
    }


# ============================================================ Elevation Profile
def compute_elevation_profile(
    tif_path: Path,
    coords_latlon: Sequence,
    num_samples: int = 120,
) -> dict:
    if not isinstance(coords_latlon, (list, tuple)) or len(coords_latlon) < 2:
        raise ValueError("At least 2 polyline vertices are required.")
    pts = [validate_latlon_point(p) for p in coords_latlon]
    num_samples = max(10, min(500, int(num_samples)))

    arr, transform, crs_str, _ = read_dem_grid(tif_path)
    tr = Transformer.from_crs("EPSG:4326", crs_str, always_xy=True)

    # Build cumulative horizontal distances along vertices
    dist_info = compute_polyline_distance(pts)
    total_horiz = dist_info["total_distance_m"]
    if total_horiz <= 0:
        raise ValueError("Transect line must have non-zero length.")
    cum_dists = [0.0]
    for s in dist_info["segments_m"]:
        cum_dists.append(cum_dists[-1] + s)

    samples = []
    for k in range(num_samples + 1):
        target_d = total_horiz * (k / num_samples)
        # Locate segment
        seg_idx = 0
        while seg_idx < len(cum_dists) - 2 and cum_dists[seg_idx + 1] < target_d:
            seg_idx += 1
        d0, d1 = cum_dists[seg_idx], cum_dists[seg_idx + 1]
        frac = (target_d - d0) / (d1 - d0) if d1 > d0 else 0.0
        lat = pts[seg_idx][0] + (pts[seg_idx + 1][0] - pts[seg_idx][0]) * frac
        lon = pts[seg_idx][1] + (pts[seg_idx + 1][1] - pts[seg_idx][1]) * frac
        rx, ry = tr.transform(lon, lat)
        elev = _sample_bilinear(arr, transform, rx, ry)
        samples.append({
            "distance_m": round(target_d, 2),
            "lat": round(lat, 7),
            "lon": round(lon, 7),
            "elevation_m": round(elev, 3) if elev is not None else None,
        })

    valid = [s for s in samples if s["elevation_m"] is not None]
    if not valid:
        raise ValueError("No valid elevation samples found along the selected line.")

    elevs = [s["elevation_m"] for s in valid]
    gain = 0.0
    loss = 0.0
    terrain_len = 0.0
    max_slope_pct = 0.0
    for a, b in zip(valid[:-1], valid[1:]):
        dd = b["distance_m"] - a["distance_m"]
        dz = b["elevation_m"] - a["elevation_m"]
        if dz > 0:
            gain += dz
        else:
            loss += -dz
        terrain_len += math.hypot(dd, dz)
        if dd > 0:
            max_slope_pct = max(max_slope_pct, abs(dz / dd * 100.0))

    avg_slope_pct = (
        abs(valid[-1]["elevation_m"] - valid[0]["elevation_m"]) / total_horiz * 100.0
        if total_horiz > 0 else 0.0
    )
    return {
        "samples": samples,
        "stats": {
            "horizontal_distance_m": round(total_horiz, 2),
            "terrain_distance_m": round(terrain_len, 2),
            "min_elevation_m": round(min(elevs), 3),
            "max_elevation_m": round(max(elevs), 3),
            "avg_elevation_m": round(sum(elevs) / len(elevs), 3),
            "elevation_gain_m": round(gain, 3),
            "elevation_loss_m": round(loss, 3),
            "max_slope_pct": round(max_slope_pct, 2),
            "avg_slope_pct": round(avg_slope_pct, 2),
            "valid_samples": len(valid),
            "total_samples": len(samples),
            "crs": crs_str,
        },
    }


def profile_to_csv(profile: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["distance_m", "lat", "lon", "elevation_m"])
    for s in profile.get("samples", []):
        w.writerow([s["distance_m"], s["lat"], s["lon"], "" if s["elevation_m"] is None else s["elevation_m"]])
    return buf.getvalue()


# ============================================================ Terrain Derivatives
def compute_slope_aspect_roughness(
    dem: np.ndarray,
    res_x: float = 1.0,
    res_y: float = 1.0,
) -> dict[str, np.ndarray]:
    """Compute real slope (deg & %), aspect (deg 0..360, -1 flat), and TRI roughness (m)."""
    arr = np.asarray(dem, dtype=np.float64)
    valid = np.isfinite(arr)
    filled = np.where(valid, arr, float(np.nanmedian(arr)) if np.any(valid) else 0.0)
    rx = abs(float(res_x)) or 1.0
    ry = abs(float(res_y)) or 1.0

    # np.gradient returns [d/drow (southward), d/dcol (eastward)]
    d_south, d_east = np.gradient(filled, ry, rx)
    d_north = -d_south
    slope_rad = np.arctan(np.hypot(d_east, d_north))
    slope_deg = np.degrees(slope_rad)
    slope_pct = np.tan(slope_rad) * 100.0

    # Compass aspect: direction of steepest descent (0 = North, 90 = East, 180 = South, 270 = West)
    aspect = (np.degrees(np.arctan2(-d_east, -d_north)) + 360.0) % 360.0
    aspect = np.where(slope_deg < 0.05, -1.0, aspect)

    # Terrain Ruggedness Index (Riley et al. 1999: RMS elevation diff to 8 neighbors)
    padded = np.pad(filled, 1, mode="edge")
    center = filled
    sq_sum = np.zeros_like(filled)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            diff = padded[1 + dr:1 + dr + filled.shape[0], 1 + dc:1 + dc + filled.shape[1]] - center
            sq_sum += diff * diff
    roughness = np.sqrt(sq_sum / 8.0)

    return {
        "slope_deg": np.where(valid, slope_deg, np.nan),
        "slope_pct": np.where(valid, slope_pct, np.nan),
        "aspect_deg": np.where(valid, aspect, np.nan),
        "roughness_m": np.where(valid, roughness, np.nan),
        "valid_mask": valid,
    }


def compute_terrain_summary(tif_path: Path, max_dim: int = 512) -> dict:
    arr, transform, crs_str, _ = read_dem_grid(tif_path, max_dim=max_dim)
    res_x, res_y = _metric_resolution(transform, crs_str)
    deriv = compute_slope_aspect_roughness(arr, res_x, res_y)
    valid = deriv["valid_mask"]
    if not np.any(valid):
        raise ValueError("DEM contains no valid pixels.")

    elev = arr[valid]
    slp = deriv["slope_deg"][valid]
    rgh = deriv["roughness_m"][valid]
    return {
        "crs": crs_str,
        "bounds": _grid_bounds_wgs84(transform, crs_str),
        "width": int(arr.shape[1]),
        "height": int(arr.shape[0]),
        "pixel_size_m": [round(res_x, 3), round(res_y, 3)],
        "elevation_m": {
            "min": round(float(np.min(elev)), 3),
            "max": round(float(np.max(elev)), 3),
            "mean": round(float(np.mean(elev)), 3),
            "std": round(float(np.std(elev)), 3),
        },
        "slope_deg": {
            "min": round(float(np.min(slp)), 2),
            "max": round(float(np.max(slp)), 2),
            "mean": round(float(np.mean(slp)), 2),
            "p95": round(float(np.percentile(slp, 95)), 2),
        },
        "roughness_tri_m": {
            "mean": round(float(np.mean(rgh)), 3),
            "max": round(float(np.max(rgh)), 3),
        },
        "note": "DTM bare-earth estimates may retain errors in densely vegetated or occluded areas.",
    }


def render_terrain_overlay_png(
    tif_path: Path,
    product: str = "slope",
    max_dim: int = 800,
) -> tuple[bytes, dict]:
    """Render a real georeferenced RGBA PNG overlay (slope, aspect, hillshade, roughness, elevation_class)."""
    product = (product or "slope").strip().lower()
    if product not in ("slope", "aspect", "hillshade", "roughness", "elevation_class"):
        raise ValueError("Unsupported terrain product.")

    arr, transform, crs_str, _ = read_dem_grid(tif_path, max_dim=max_dim)
    res_x, res_y = _metric_resolution(transform, crs_str)
    valid = np.isfinite(arr)
    if not np.any(valid):
        raise ValueError("DEM contains no valid elevation pixels.")

    deriv = compute_slope_aspect_roughness(arr, res_x, res_y)
    bounds = _grid_bounds_wgs84(transform, crs_str)

    if product == "hillshade":
        filled = np.where(valid, arr, float(np.nanmedian(arr)))
        hs = compute_hillshade(filled, res_x=res_x, res_y=res_y)
        rgba = np.dstack([hs, hs, hs, np.where(valid, 220, 0).astype(np.uint8)])
        legend = {"label": "Hillshade (Az 315°, Alt 45°)", "min": 0, "max": 255, "unit": "shade"}
    elif product == "slope":
        s = deriv["slope_deg"]
        vmax = float(min(75.0, max(5.0, np.nanpercentile(s, 98))))
        rgba = colorize_elevation(s, valid, cmap_name="inferno", vmin=0.0, vmax=vmax)
        legend = {"label": "Slope", "min": 0.0, "max": round(vmax, 1), "unit": "deg"}
    elif product == "aspect":
        a = deriv["aspect_deg"]
        flat = valid & (a < 0)
        rgba = colorize_elevation(np.where(flat, 0.0, a), valid, cmap_name="viridis", vmin=0.0, vmax=360.0)
        rgba[flat, :3] = [140, 140, 140]
        legend = {"label": "Aspect (0°=N, 90°=E, 180°=S, 270°=W)", "min": 0, "max": 360, "unit": "deg"}
    elif product == "roughness":
        r = deriv["roughness_m"]
        vmax = float(max(0.1, np.nanpercentile(r, 98)))
        rgba = colorize_elevation(r, valid, cmap_name="inferno", vmin=0.0, vmax=vmax)
        legend = {"label": "Roughness (TRI)", "min": 0.0, "max": round(vmax, 3), "unit": "m"}
    else:  # elevation_class (5 equal-interval bands)
        lo, hi = float(np.nanmin(arr)), float(np.nanmax(arr))
        span = (hi - lo) if hi > lo else 1.0
        cls = np.floor(np.clip((np.where(valid, arr, lo) - lo) / span, 0, 0.9999) * 5.0)
        rgba = colorize_elevation(cls, valid, cmap_name="terrain", vmin=0.0, vmax=4.0)
        legend = {"label": "Elevation Classes (5 bands)", "min": round(lo, 2), "max": round(hi, 2), "unit": "m"}

    buf = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
    return buf.getvalue(), {"product": product, "bounds": bounds, "legend": legend, "crs": crs_str}


# ============================================================ Cut & Fill Volume
def compute_volume_cut_fill(
    tif_path: Path,
    polygon_latlon: Sequence,
    method: str = "best_fit_plane",
    ref_elevation: float | None = None,
) -> dict:
    """Compute stockpile (cut) and excavation (fill) volume inside a polygon in metric UTM CRS."""
    ring = validate_latlon_ring(polygon_latlon)
    method = (method or "best_fit_plane").strip().lower()
    if method not in ("plane", "lowest_point", "mean_boundary", "best_fit_plane"):
        raise ValueError("method must be plane, lowest_point, mean_boundary, or best_fit_plane.")
    if method == "plane" and ref_elevation is None:
        raise ValueError("ref_elevation is required when method='plane'.")

    arr, transform, crs_str, _ = read_dem_grid(tif_path, max_dim=1024)
    to_raster = Transformer.from_crs("EPSG:4326", crs_str, always_xy=True)

    ring_xy = [to_raster.transform(lon, lat) for lat, lon in ring]
    poly_raster = Polygon(ring_xy)
    if not poly_raster.is_valid or poly_raster.area <= 0:
        raise ValueError("Polygon geometry is invalid or has zero area.")

    # Pixel bounds overlapping polygon
    minx, miny, maxx, maxy = poly_raster.bounds
    h, w = arr.shape
    c_start = max(0, int(math.floor((minx - transform["x0"]) / transform["dx"])) - 1)
    c_end = min(w, int(math.ceil((maxx - transform["x0"]) / transform["dx"])) + 1)
    r_a = (maxy - transform["y0"]) / transform["dy"]
    r_b = (miny - transform["y0"]) / transform["dy"]
    r_start = max(0, int(math.floor(min(r_a, r_b))) - 1)
    r_end = min(h, int(math.ceil(max(r_a, r_b))) + 1)
    if c_end <= c_start or r_end <= r_start:
        raise ValueError("Polygon lies outside DEM extent.")

    # Downsample window if very large so volume remains fast
    sub_h, sub_w = r_end - r_start, c_end - c_start
    stride = max(1, int(math.ceil(max(sub_h, sub_w) / 300)))
    sub = arr[r_start:r_end:stride, c_start:c_end:stride]
    sh, sw = sub.shape
    cols = c_start + np.arange(sw) * stride + 0.5
    rows = r_start + np.arange(sh) * stride + 0.5
    xs = transform["x0"] + cols * transform["dx"]
    ys = transform["y0"] + rows * transform["dy"]
    xx, yy = np.meshgrid(xs, ys)

    # Vectorized polygon point-in-polygon check via shapely.contains_xy (fast in Shapely 2.x)
    try:
        from shapely import contains_xy
        inside = contains_xy(poly_raster, xx, yy)
    except Exception:
        inside = np.array([
            [poly_raster.contains(Point(float(xx[r, c]), float(yy[r, c]))) for c in range(sw)]
            for r in range(sh)
        ], dtype=bool)

    valid_mask = inside & np.isfinite(sub)
    if int(np.sum(valid_mask)) < 3:
        raise ValueError("Not enough valid DEM elevation cells inside polygon to compute volume.")

    # Sample boundary elevations for reference surface fitting
    boundary_pts = []
    n_b = max(24, len(ring) * 8)
    boundary = poly_raster.boundary
    for k in range(n_b):
        pt = boundary.interpolate(k / n_b, normalized=True)
        ez = _sample_bilinear(arr, transform, pt.x, pt.y)
        if ez is not None:
            boundary_pts.append((pt.x, pt.y, ez))

    if method == "plane":
        base_z = np.full_like(sub, float(ref_elevation), dtype=np.float64)
        ref_summary = round(float(ref_elevation), 3)
    elif method == "lowest_point":
        if not boundary_pts:
            raise ValueError("Could not sample boundary elevations for lowest_point reference.")
        low_z = min(p[2] for p in boundary_pts)
        base_z = np.full_like(sub, low_z, dtype=np.float64)
        ref_summary = round(low_z, 3)
    elif method == "mean_boundary":
        if not boundary_pts:
            raise ValueError("Could not sample boundary elevations for mean_boundary reference.")
        mean_z = sum(p[2] for p in boundary_pts) / len(boundary_pts)
        base_z = np.full_like(sub, mean_z, dtype=np.float64)
        ref_summary = round(mean_z, 3)
    else:  # best_fit_plane: z = a*x + b*y + c fitted to polygon boundary
        if len(boundary_pts) < 3:
            raise ValueError("Need at least 3 valid boundary points for best_fit_plane.")
        bx = np.array([p[0] for p in boundary_pts], dtype=np.float64)
        by = np.array([p[1] for p in boundary_pts], dtype=np.float64)
        bz = np.array([p[2] for p in boundary_pts], dtype=np.float64)
        mx, my = float(bx.mean()), float(by.mean())
        A = np.column_stack([bx - mx, by - my, np.ones_like(bx)])
        coeff, _, _, _ = np.linalg.lstsq(A, bz, rcond=None)
        base_z = coeff[0] * (xx - mx) + coeff[1] * (yy - my) + coeff[2]
        ref_summary = round(float(np.mean(base_z[valid_mask])), 3)

    res_x, res_y = _metric_resolution(transform, crs_str)
    cell_area_m2 = (res_x * stride) * (res_y * stride)
    dz = sub[valid_mask] - base_z[valid_mask]
    cut_m3 = float(np.sum(dz[dz > 0]) * cell_area_m2)
    fill_m3 = float(np.sum(-dz[dz < 0]) * cell_area_m2)
    net_m3 = cut_m3 - fill_m3

    # Also compute exact polygon area in UTM
    c_lat = sum(p[0] for p in ring) / len(ring)
    c_lon = sum(p[1] for p in ring) / len(ring)
    utm_epsg = estimate_utm_epsg(c_lat, c_lon)
    to_utm = Transformer.from_crs(crs_str, f"EPSG:{utm_epsg}", always_xy=True)
    area_utm_m2 = float(shapely_transform(to_utm.transform, poly_raster).area)

    return {
        "cut_m3": round(cut_m3, 3),
        "fill_m3": round(fill_m3, 3),
        "net_m3": round(net_m3, 3),
        "area_sqm": round(area_utm_m2, 2),
        "cell_size_m": round(math.sqrt(cell_area_m2), 3),
        "sampled_cells": int(np.sum(valid_mask)),
        "method": method,
        "reference_elevation_m": ref_summary,
        "elevation_min_m": round(float(np.min(sub[valid_mask])), 3),
        "elevation_max_m": round(float(np.max(sub[valid_mask])), 3),
        "crs": f"EPSG:{utm_epsg}",
        "accuracy_note": "Volume depends on DEM accuracy, GSD, and reference surface selection. Verify against ground survey where required.",
    }


# ============================================================ Contour Extraction
# Marching squares lookup table: bitmask (tl=8, tr=4, br=2, bl=1) -> list of edge pairs
# Edge indices: 0=top (tl-tr), 1=right (tr-br), 2=bottom (bl-br), 3=left (tl-bl)
_MS_TABLE = {
    0: [], 15: [],
    1: [(3, 2)], 14: [(3, 2)],
    2: [(2, 1)], 13: [(2, 1)],
    3: [(3, 1)], 12: [(3, 1)],
    4: [(0, 1)], 11: [(0, 1)],
    5: [(3, 0), (2, 1)],
    6: [(0, 2)], 9: [(0, 2)],
    7: [(3, 0)], 8: [(3, 0)],
    10: [(0, 1), (3, 2)],
}


def extract_contour_segments(arr: np.ndarray, level: float) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Pure-NumPy marching squares contour segments in (col, row) pixel center coordinates."""
    h, w = arr.shape
    if h < 2 or w < 2:
        return []
    tl = arr[:-1, :-1]
    tr = arr[:-1, 1:]
    br = arr[1:, 1:]
    bl = arr[1:, :-1]
    valid = np.isfinite(tl) & np.isfinite(tr) & np.isfinite(br) & np.isfinite(bl)
    mask = (
        ((tl >= level).astype(np.uint8) << 3)
        | ((tr >= level).astype(np.uint8) << 2)
        | ((br >= level).astype(np.uint8) << 1)
        | (bl >= level).astype(np.uint8)
    )
    mask = np.where(valid, mask, 0)

    rs, cs = np.nonzero((mask > 0) & (mask < 15))
    segments = []

    def interp_edge(r: int, c: int, edge: int) -> tuple[float, float]:
        v_tl, v_tr = float(arr[r, c]), float(arr[r, c + 1])
        v_bl, v_br = float(arr[r + 1, c]), float(arr[r + 1, c + 1])
        if edge == 0:
            denom = v_tr - v_tl
            t = (level - v_tl) / denom if denom != 0 else 0.5
            return c + 0.5 + max(0.0, min(1.0, t)), r + 0.5
        if edge == 1:
            denom = v_br - v_tr
            t = (level - v_tr) / denom if denom != 0 else 0.5
            return c + 1.5, r + 0.5 + max(0.0, min(1.0, t))
        if edge == 2:
            denom = v_br - v_bl
            t = (level - v_bl) / denom if denom != 0 else 0.5
            return c + 0.5 + max(0.0, min(1.0, t)), r + 1.5
        denom = v_bl - v_tl
        t = (level - v_tl) / denom if denom != 0 else 0.5
        return c + 0.5, r + 0.5 + max(0.0, min(1.0, t))

    for r_i, c_i in zip(rs.tolist(), cs.tolist()):
        code = int(mask[r_i, c_i])
        for e0, e1 in _MS_TABLE.get(code, []):
            segments.append((interp_edge(r_i, c_i, e0), interp_edge(r_i, c_i, e1)))
    return segments


def _chain_segments(segments: list[tuple[tuple[float, float], tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Chain adjacent marching-squares segments into longer polylines."""
    if not segments:
        return []
    key = lambda p: (round(p[0], 4), round(p[1], 4))
    adj: dict[tuple[float, float], list[int]] = {}
    for idx, (a, b) in enumerate(segments):
        adj.setdefault(key(a), []).append(idx)
        adj.setdefault(key(b), []).append(idx)
    used = [False] * len(segments)
    lines = []

    for start_idx in range(len(segments)):
        if used[start_idx]:
            continue
        used[start_idx] = True
        a, b = segments[start_idx]
        chain = [a, b]
        # Extend forward
        while True:
            cur = key(chain[-1])
            nxt = next((i for i in adj.get(cur, []) if not used[i]), None)
            if nxt is None:
                break
            used[nxt] = True
            sa, sb = segments[nxt]
            chain.append(sb if key(sa) == cur else sa)
        # Extend backward
        chain.reverse()
        while True:
            cur = key(chain[-1])
            nxt = next((i for i in adj.get(cur, []) if not used[i]), None)
            if nxt is None:
                break
            used[nxt] = True
            sa, sb = segments[nxt]
            chain.append(sb if key(sa) == cur else sa)
        if len(chain) >= 2:
            lines.append(chain)
    return lines


def generate_contours_geojson(
    tif_path: Path,
    interval_m: float = 1.0,
    major_every: int = 5,
    max_dim: int = 240,
    max_levels: int = 120,
) -> dict:
    """Generate real contour lines in EPSG:4326 GeoJSON from a DEM GeoTIFF."""
    interval_m = float(interval_m)
    if not math.isfinite(interval_m) or interval_m <= 0:
        raise ValueError("Contour interval must be a positive number (meters).")
    major_every = max(1, int(major_every))

    arr, transform, crs_str, _ = read_dem_grid(tif_path, max_dim=max_dim)
    valid = np.isfinite(arr)
    if not np.any(valid):
        raise ValueError("DEM contains no valid elevation values.")

    zmin = float(np.min(arr[valid]))
    zmax = float(np.max(arr[valid]))
    start_level = math.ceil(zmin / interval_m) * interval_m
    end_level = math.floor(zmax / interval_m) * interval_m

    levels = []
    lv = start_level
    while lv <= end_level + 1e-9 and len(levels) < max_levels:
        levels.append(round(lv, 4))
        lv += interval_m

    tr = Transformer.from_crs(crs_str, "EPSG:4326", always_xy=True)
    features = []
    for idx, level in enumerate(levels):
        is_major = (round(level / interval_m) % major_every) == 0
        segs = extract_contour_segments(arr, level)
        chains = _chain_segments(segs)
        for ch in chains:
            xs = [transform["x0"] + p[0] * transform["dx"] for p in ch]
            ys = [transform["y0"] + p[1] * transform["dy"] for p in ch]
            lons, lats = tr.transform(xs, ys)
            coords = [[round(float(lon), 7), round(float(lat), 7), round(level, 3)] for lon, lat in zip(lons, lats)]
            features.append({
                "type": "Feature",
                "properties": {
                    "elevation": round(level, 3),
                    "is_major": is_major,
                    "interval_m": interval_m,
                    "label": f"{level:g} m",
                },
                "geometry": {"type": "LineString", "coordinates": coords},
            })

    return {
        "type": "FeatureCollection",
        "properties": {
            "interval_m": interval_m,
            "major_every": major_every,
            "min_elevation_m": round(zmin, 3),
            "max_elevation_m": round(zmax, 3),
            "levels_count": len(levels),
            "feature_count": len(features),
            "source_crs": crs_str,
            "output_crs": "EPSG:4326",
        },
        "features": features,
    }

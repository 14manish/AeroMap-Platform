"""Geospatial measurement helpers using pyproj WGS84 geodesic math."""
import math
from typing import Iterable, Sequence

from pyproj import Geod

WGS84_GEOD = Geod(ellps="WGS84")


def validate_latlon_point(pt) -> tuple[float, float]:
    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
        raise ValueError("Each coordinate must be a [lat, lon] pair.")
    lat, lon = pt[0], pt[1]
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise ValueError("Coordinates must be numeric.")
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("Coordinates must be numeric.")
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        raise ValueError("Coordinates must be finite numbers.")
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
        raise ValueError("Coordinates out of WGS84 range.")
    return lat_f, lon_f


def validate_latlon_ring(coords: Sequence) -> list[tuple[float, float]]:
    if not isinstance(coords, (list, tuple)) or len(coords) < 3:
        raise ValueError("At least 3 vertices are required for a polygon.")
    pts = [validate_latlon_point(p) for p in coords]
    # Remove trailing duplicate closing point for clean counting
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        raise ValueError("At least 3 distinct polygon vertices are required.")
    return pts


def compute_geodesic_area_and_perimeter(coords_latlon: Sequence) -> dict:
    """Compute ellipsoidal WGS84 polygon area (m²) and perimeter (m).

    Input coordinates are [lat, lon] pairs.
    """
    pts = validate_latlon_ring(coords_latlon)
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    area_signed, perimeter_m = WGS84_GEOD.polygon_area_perimeter(lons, lats)
    area_sqm = abs(float(area_signed))
    perimeter_m = abs(float(perimeter_m))
    if area_sqm <= 0 or not math.isfinite(area_sqm):
        raise ValueError("Polygon area must be greater than zero.")
    return {
        "area_sqm": area_sqm,
        "area_hectares": area_sqm / 10_000.0,
        "area_acres": area_sqm / 4_046.8564224,
        "area_sqkm": area_sqm / 1_000_000.0,
        "perimeter_m": perimeter_m,
        "crs": "EPSG:4326 (WGS84 geodesic)",
    }


def compute_polyline_distance(coords_latlon: Sequence) -> dict:
    """Compute ellipsoidal WGS84 distance along a polyline of [lat, lon] points."""
    if not isinstance(coords_latlon, (list, tuple)) or len(coords_latlon) < 2:
        raise ValueError("At least 2 points are required for distance measurement.")
    pts = [validate_latlon_point(p) for p in coords_latlon]
    segments = []
    total = 0.0
    for (lat1, lon1), (lat2, lon2) in zip(pts[:-1], pts[1:]):
        _, _, dist = WGS84_GEOD.inv(lon1, lat1, lon2, lat2)
        seg = abs(float(dist))
        segments.append(round(seg, 3))
        total += seg
    return {
        "total_distance_m": total,
        "total_distance_km": total / 1000.0,
        "segments_m": segments,
        "crs": "EPSG:4326 (WGS84 geodesic)",
    }


def estimate_utm_epsg(lat: float, lon: float) -> int:
    """Return the WGS84 UTM EPSG code containing (lat, lon)."""
    lat_f, lon_f = validate_latlon_point((lat, lon))
    zone = int((lon_f + 180.0) // 6.0) + 1
    zone = max(1, min(60, zone))
    return (32600 + zone) if lat_f >= 0 else (32700 + zone)


def compute_points_bounds(points_latlon: Iterable[tuple[float, float]]) -> list[list[float]] | None:
    """Return [[south, west], [north, east]] bounds for a collection of (lat, lon) points."""
    valid = []
    for lat, lon in points_latlon:
        if lat is None or lon is None:
            continue
        try:
            valid.append(validate_latlon_point((lat, lon)))
        except ValueError:
            continue
    if not valid:
        return None
    lats = [p[0] for p in valid]
    lons = [p[1] for p in valid]
    return [[min(lats), min(lons)], [max(lats), max(lons)]]

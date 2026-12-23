"""Ground Control Points (GCP), checkpoints, ODM gcp_list.txt I/O, and RMSE/NSSDA accuracy math.

Strict honesty rules:
- Distinguishes estimated image GPS positioning from GCP residuals and independently
  verified checkpoint accuracy.
- Never claims centimetre-level accuracy without independent checkpoint validation data.
"""
import csv
import io
import json
import math
from typing import Sequence

from pyproj import CRS, Transformer


def project_to_wgs84(x: float, y: float, crs_str: str = "EPSG:4326") -> tuple[float, float]:
    """Convert (x, y) in source CRS to (lat, lon) in EPSG:4326."""
    crs = CRS.from_user_input(crs_str or "EPSG:4326")
    if crs.is_geographic:
        # Assume x=lon, y=lat
        lat, lon = float(y), float(x)
    else:
        tr = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        lon, lat = tr.transform(float(x), float(y))
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"Projected coordinates ({x}, {y}) in {crs_str} produce out-of-range WGS84 ({lat}, {lon}).")
    return round(float(lat), 8), round(float(lon), 8)


def _stats_from_points(points: Sequence[dict]) -> dict:
    """Compute horizontal, vertical, and 3D RMSE + ASPRS NSSDA 95% confidence metrics."""
    rxs, rys, rzs, rh_list = [], [], [], []
    for p in points:
        rx = p.get("residual_x")
        ry = p.get("residual_y")
        rz = p.get("residual_z")
        if rx is not None and ry is not None:
            rxf, ryf = float(rx), float(ry)
            rxs.append(rxf)
            rys.append(ryf)
            rh_list.append(math.hypot(rxf, ryf))
        if rz is not None:
            rzs.append(float(rz))

    out = {
        "total_points": len(points),
        "horizontal_count": len(rh_list),
        "vertical_count": len(rzs),
        "rmse_x_m": None,
        "rmse_y_m": None,
        "rmse_xy_m": None,
        "rmse_z_m": None,
        "rmse_3d_m": None,
        "mean_error_z_m": None,
        "std_error_z_m": None,
        "max_error_xy_m": None,
        "max_error_z_m": None,
        "nssda_horizontal_95_m": None,
        "nssda_vertical_95_m": None,
    }
    if rxs and rys:
        rmse_x = math.sqrt(sum(v * v for v in rxs) / len(rxs))
        rmse_y = math.sqrt(sum(v * v for v in rys) / len(rys))
        rmse_xy = math.sqrt(rmse_x * rmse_x + rmse_y * rmse_y)
        out.update({
            "rmse_x_m": round(rmse_x, 4),
            "rmse_y_m": round(rmse_y, 4),
            "rmse_xy_m": round(rmse_xy, 4),
            "max_error_xy_m": round(max(rh_list), 4),
            # NSSDA circular 95% confidence factor for isotropic XY error (1.7308 * RMSE_r)
            "nssda_horizontal_95_m": round(1.7308 * rmse_xy, 4),
        })
    if rzs:
        n = len(rzs)
        mean_z = sum(rzs) / n
        rmse_z = math.sqrt(sum(v * v for v in rzs) / n)
        std_z = math.sqrt(sum((v - mean_z) ** 2 for v in rzs) / n)
        out.update({
            "rmse_z_m": round(rmse_z, 4),
            "mean_error_z_m": round(mean_z, 4),
            "std_error_z_m": round(std_z, 4),
            "max_error_z_m": round(max(abs(v) for v in rzs), 4),
            # NSSDA linear 95% confidence factor (1.9600 * RMSE_z)
            "nssda_vertical_95_m": round(1.9600 * rmse_z, 4),
        })
    if out["rmse_xy_m"] is not None and out["rmse_z_m"] is not None:
        out["rmse_3d_m"] = round(math.hypot(out["rmse_xy_m"], out["rmse_z_m"]), 4)
    return out


def compute_accuracy_report(rows: Sequence[dict]) -> dict:
    """Assess survey accuracy clearly separating GCP fit residuals from independent checkpoints."""
    gcps = [r for r in rows if (r.get("point_type") or "gcp") == "gcp"]
    checkpoints = [r for r in rows if (r.get("point_type") or "gcp") == "checkpoint"]

    gcp_stats = _stats_from_points(gcps)
    cp_stats = _stats_from_points(checkpoints)

    if cp_stats["vertical_count"] > 0 or cp_stats["horizontal_count"] > 0:
        tier = "independently_verified_checkpoints"
        summary = "Independent checkpoint residuals are available for accuracy assessment."
        if (
            (cp_stats["rmse_xy_m"] is not None and cp_stats["rmse_xy_m"] <= 0.05)
            and (cp_stats["rmse_z_m"] is not None and cp_stats["rmse_z_m"] <= 0.05)
        ):
            summary += " Measured checkpoint RMSE meets sub-5 cm tolerance."
        elif cp_stats["rmse_z_m"] is not None and cp_stats["rmse_z_m"] <= 0.05 and cp_stats["rmse_xy_m"] is None:
            summary += " Vertical checkpoint RMSE meets sub-5 cm tolerance (horizontal not yet verified)."
    elif gcp_stats["vertical_count"] > 0 or gcp_stats["horizontal_count"] > 0:
        tier = "gcp_fit_only"
        summary = (
            "Only GCP fit residuals exist. GCP fit does not prove independent absolute accuracy — "
            "add measured independent checkpoints before claiming survey-grade accuracy."
        )
    else:
        tier = "unverified_estimated"
        summary = (
            "No measured GCP or checkpoint residuals recorded. Any map accuracy is estimated from "
            "unverified camera GPS metadata only (typically meters-level without RTK/PPK)."
        )

    return {
        "verification_tier": tier,
        "summary": summary,
        "gcp_stats": gcp_stats,
        "checkpoint_stats": cp_stats,
        "rtk_ppk_count": sum(1 for r in rows if (r.get("rtk_ppk_flag") or "none").lower() in ("rtk", "ppk")),
        "disclaimer": (
            "Accuracy figures reflect only the supplied measured residuals relative to reference "
            "coordinates. Do not claim centimetre-level accuracy without independent checkpoint validation."
        ),
    }


def parse_gcp_file(filename: str, text: str, default_crs: str = "EPSG:4326") -> list[dict]:
    """Parse either ODM `gcp_list.txt` or flexible CSV/TXT GCP files.

    ODM format:
      Line 1: EPSG:32645 (or +proj=...)
      Data:   geo_x geo_y geo_z im_x im_y image_name [gcp_label]

    CSV format (with header):
      label,point_type,crs,x,y,z,h_accuracy_m,v_accuracy_m,rtk_ppk_flag,survey_method,notes
    """
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        raise ValueError("GCP file is empty.")

    # Detect CSV header
    first_low = lines[0].lower()
    if "," in lines[0] and any(k in first_low for k in ("label", "name", "lat", "easting", "x")):
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        results = []
        for idx, row in enumerate(reader, 1):
            norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            label = norm.get("label") or norm.get("name") or norm.get("id") or f"GCP-{idx}"
            crs = norm.get("crs") or default_crs
            x_val = norm.get("x") or norm.get("easting") or norm.get("lon") or norm.get("longitude")
            y_val = norm.get("y") or norm.get("northing") or norm.get("lat") or norm.get("latitude")
            z_val = norm.get("z") or norm.get("elev") or norm.get("elevation") or norm.get("height")
            if x_val is None or y_val is None or z_val is None:
                raise ValueError(f"Row {idx} is missing coordinate columns (x/lon/easting, y/lat/northing, z/elevation).")
            x, y, z = float(x_val), float(y_val), float(z_val)
            lat, lon = project_to_wgs84(x, y, crs)
            ptype = (norm.get("point_type") or norm.get("type") or "gcp").lower()
            if ptype not in ("gcp", "checkpoint"):
                ptype = "checkpoint" if "check" in ptype else "gcp"

            def _opt_float(val):
                try:
                    return float(val) if val not in (None, "") else None
                except ValueError:
                    return None

            results.append({
                "label": label[:80],
                "point_type": ptype,
                "crs": crs,
                "x": x, "y": y, "z": z,
                "lat": lat, "lon": lon,
                "h_accuracy_m": _opt_float(norm.get("h_accuracy_m")),
                "v_accuracy_m": _opt_float(norm.get("v_accuracy_m")),
                "rtk_ppk_flag": (norm.get("rtk_ppk_flag") or "none").lower()[:16],
                "survey_method": (norm.get("survey_method") or "")[:80],
                "notes": (norm.get("notes") or "")[:500],
                "image_marks": [],
            })
        return results

    # Otherwise parse ODM gcp_list.txt (whitespace-separated)
    crs = default_crs
    start_idx = 0
    if lines[0].upper().startswith("EPSG:") or lines[0].startswith("+proj="):
        crs = lines[0]
        start_idx = 1

    grouped: dict[str, dict] = {}
    for idx, line in enumerate(lines[start_idx:], 1):
        parts = line.replace(",", " ").split()
        if len(parts) < 3:
            continue
        x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
        lat, lon = project_to_wgs84(x, y, crs)
        mark = None
        label = f"GCP-{idx}"
        if len(parts) >= 6:
            im_x, im_y, im_name = float(parts[3]), float(parts[4]), parts[5]
            mark = {"image_name": im_name, "px": im_x, "py": im_y}
            if len(parts) >= 7:
                label = parts[6]
        elif len(parts) >= 4:
            label = parts[3]

        key = f"{label}:{round(x, 4)}:{round(y, 4)}:{round(z, 4)}"
        if key not in grouped:
            grouped[key] = {
                "label": label[:80],
                "point_type": "gcp",
                "crs": crs,
                "x": x, "y": y, "z": z,
                "lat": lat, "lon": lon,
                "h_accuracy_m": None,
                "v_accuracy_m": None,
                "rtk_ppk_flag": "none",
                "survey_method": "Imported gcp_list.txt",
                "notes": "",
                "image_marks": [],
            }
        if mark:
            grouped[key]["image_marks"].append(mark)

    if not grouped:
        raise ValueError("No valid GCP records found in file.")
    return list(grouped.values())


def export_odm_gcp_list(rows: Sequence[dict], crs_override: str | None = None) -> str:
    """Export GCPs (excluding checkpoints) in OpenDroneMap `gcp_list.txt` format."""
    gcps = [r for r in rows if (r.get("point_type") or "gcp") == "gcp"]
    crs = crs_override or (gcps[0]["crs"] if gcps else "EPSG:4326")
    out = [crs]
    for r in gcps:
        marks = json.loads(r["image_marks_json"] or "[]") if isinstance(r.get("image_marks_json"), str) else (r.get("image_marks") or [])
        if marks:
            for mk in marks:
                out.append(f"{r['x']} {r['y']} {r['z']} {mk['px']} {mk['py']} {mk['image_name']} {r['label']}")
        else:
            out.append(f"{r['x']} {r['y']} {r['z']} 0 0 UNMARKED {r['label']}")
    return "\n".join(out) + "\n"


def export_gcp_csv(rows: Sequence[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "label", "point_type", "crs", "x", "y", "z", "lat", "lon",
        "h_accuracy_m", "v_accuracy_m", "rtk_ppk_flag", "survey_method",
        "measured_x", "measured_y", "measured_z", "residual_x", "residual_y", "residual_z", "notes",
    ])
    for r in rows:
        w.writerow([
            r.get("label"), r.get("point_type"), r.get("crs"), r.get("x"), r.get("y"), r.get("z"),
            r.get("lat"), r.get("lon"), r.get("h_accuracy_m"), r.get("v_accuracy_m"),
            r.get("rtk_ppk_flag"), r.get("survey_method"),
            r.get("measured_x"), r.get("measured_y"), r.get("measured_z"),
            r.get("residual_x"), r.get("residual_y"), r.get("residual_z"), r.get("notes") or "",
        ])
    return buf.getvalue()


def export_gcp_geojson(rows: Sequence[dict]) -> dict:
    features = []
    for r in rows:
        if r.get("lat") is None or r.get("lon") is None:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"], r["z"]]},
            "properties": {
                "id": r.get("id"),
                "label": r.get("label"),
                "point_type": r.get("point_type"),
                "crs": r.get("crs"),
                "elevation_m": r.get("z"),
                "residual_x": r.get("residual_x"),
                "residual_y": r.get("residual_y"),
                "residual_z": r.get("residual_z"),
                "rtk_ppk_flag": r.get("rtk_ppk_flag"),
            },
        })
    return {"type": "FeatureCollection", "features": features}

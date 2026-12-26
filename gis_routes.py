"""Phase 2 Blueprint: Advanced GIS, Survey Measurements, Terrain Analysis, Contours, Annotations & Exports."""
import json
import uuid
from io import BytesIO
from pathlib import Path

from flask import (
    Blueprint, Response, jsonify, render_template, request, send_file, session,
)
from werkzeug.utils import secure_filename

import config
from db import db
from geo_utils import compute_geodesic_area_and_perimeter, compute_polyline_distance, estimate_utm_epsg
from gis_io import export_feature_collection, parse_gis_upload, supported_formats
from security import client_ip, log_audit
from terrain_analysis import (
    compute_elevation_profile,
    compute_height_difference,
    compute_terrain_summary,
    compute_volume_cut_fill,
    generate_contours_geojson,
    profile_to_csv,
    read_dem_grid,
    render_terrain_overlay_png,
    sample_point_elevation,
)

gis_bp = Blueprint("gis", __name__)


def _require_user():
    return session.get("user_id")


def _check_owned_project(conn, project_id: int) -> bool:
    uid = _require_user()
    if uid is None:
        return False
    return conn.execute(
        "SELECT 1 FROM projects WHERE id=? AND owner_id=?",
        (project_id, uid),
    ).fetchone() is not None


def _get_project_dem_asset(conn, project_id: int, asset_id: int | None = None, preferred_kind: str = "dsm"):
    """Fetch a verified DSM/DTM asset belonging to an owned project."""
    if not _check_owned_project(conn, project_id):
        return None, "Project not found."
    if asset_id:
        row = conn.execute(
            """
            SELECT * FROM project_assets
            WHERE id=? AND project_id=? AND asset_type IN ('dsm', 'dtm')
            """,
            (asset_id, project_id),
        ).fetchone()
    else:
        row = conn.execute(
            """
            SELECT * FROM project_assets
            WHERE project_id=? AND asset_type=?
            ORDER BY id DESC LIMIT 1
            """,
            (project_id, preferred_kind),
        ).fetchone()
        if row is None:
            row = conn.execute(
                """
                SELECT * FROM project_assets
                WHERE project_id=? AND asset_type IN ('dsm', 'dtm')
                ORDER BY id DESC LIMIT 1
                """,
                (project_id,),
            ).fetchone()
    if row is None:
        return None, "No DSM or DTM elevation model is available for this project yet."
    p = Path(row["file_path"])
    if not p.is_file():
        return None, "DEM file is missing from storage."
    return dict(row), ""


def _measurements_to_fc(rows) -> dict:
    features = []
    for r in rows:
        coords = json.loads(r["coordinates"] or "[]")
        mtype = r["measurement_type"] or "area"
        if not coords:
            continue
        if mtype == "distance" or mtype == "height":
            geom = {"type": "LineString", "coordinates": [[float(p[1]), float(p[0])] for p in coords]}
        elif mtype == "point":
            p = coords[0]
            geom = {"type": "Point", "coordinates": [float(p[1]), float(p[0])]}
        else:
            ring = [[float(p[1]), float(p[0])] for p in coords]
            if ring and ring[0] != ring[-1]:
                ring.append(ring[0])
            geom = {"type": "Polygon", "coordinates": [ring]}
        features.append({
            "type": "Feature",
            "properties": {
                "id": r["id"],
                "name": r["plot_name"],
                "measurement_type": mtype,
                "area_sqm": r["area_sqm"],
                "area_hectares": r["area_hectares"],
                "area_acres": r["area_acres"],
                "perimeter_m": r["perimeter_m"],
                "distance_m": r["distance_m"],
                "volume_cut_m3": r["volume_cut_m3"],
                "volume_fill_m3": r["volume_fill_m3"],
                "volume_net_m3": r["volume_net_m3"],
                "elevation_min": r["elevation_min"],
                "elevation_max": r["elevation_max"],
                "elevation_diff_m": r["elevation_diff_m"],
                "reference_plane": r["reference_plane"],
                "notes": r["notes"] or "",
                "server_verified": bool(r["server_verified"]),
                "created_at": str(r["created_at"]) if r["created_at"] is not None else None,
            },
            "geometry": geom,
        })
    return {"type": "FeatureCollection", "features": features}


# ============================================================ Format Catalog
@gis_bp.route("/api/formats")
def api_formats():
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return jsonify({"ok": True, "formats": supported_formats()})


# ============================================================ Terrain Page
@gis_bp.route("/terrain")
@gis_bp.route("/terrain/<int:project_id>")
def terrain_page(project_id=None):
    uid = _require_user()
    if uid is None:
        from flask import redirect, url_for
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC",
            (uid,),
        ).fetchall()
        selected = None
        dems = []
        contours = []
        if project_id is not None:
            selected = conn.execute(
                "SELECT id, project_name, location, crs FROM projects WHERE id=? AND owner_id=?",
                (project_id, uid),
            ).fetchone()
            if selected is None:
                return "Project Not Found", 404
            dems = conn.execute(
                """
                SELECT id, asset_type, name, crs, width, height, gsd_cm, stats_json, created_at
                FROM project_assets
                WHERE project_id=? AND asset_type IN ('dsm', 'dtm')
                ORDER BY id DESC
                """,
                (project_id,),
            ).fetchall()
            contours = conn.execute(
                """
                SELECT id, source_asset_id, interval_m, major_every, min_elev, max_elev, feature_count, created_at
                FROM contour_sets
                WHERE project_id=?
                ORDER BY id DESC
                """,
                (project_id,),
            ).fetchall()
    return render_template(
        "terrain.html",
        projects=projects,
        selected_project=selected,
        dems=dems,
        contours=contours,
    )


# ============================================================ UTM helper API
@gis_bp.route("/api/geo/utm")
def api_geo_utm():
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    lat = request.args.get("lat", type=float)
    lon = request.args.get("lon", type=float)
    if lat is None or lon is None:
        return jsonify({"ok": False, "message": "lat and lon are required."}), 400
    try:
        from pyproj import Transformer
        epsg = estimate_utm_epsg(lat, lon)
        tr = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        easting, northing = tr.transform(lon, lat)
        return jsonify({"ok": True, "epsg": f"EPSG:{epsg}", "easting": round(easting, 2), "northing": round(northing, 2)})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ============================================================ DEM Listing & Stats
@gis_bp.route("/api/projects/<int:project_id>/dems")
def api_project_dems(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            """
            SELECT id, asset_type, name, crs, bounds_json, width, height, gsd_cm, stats_json, created_at
            FROM project_assets
            WHERE project_id=? AND asset_type IN ('dsm', 'dtm')
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()
    dems = []
    for r in rows:
        dems.append({
            "id": r["id"],
            "asset_type": r["asset_type"],
            "name": r["name"],
            "crs": r["crs"],
            "bounds": json.loads(r["bounds_json"]) if r["bounds_json"] else None,
            "width": r["width"],
            "height": r["height"],
            "gsd_cm": r["gsd_cm"],
            "stats": json.loads(r["stats_json"]) if r["stats_json"] else None,
            "created_at": r["created_at"],
        })
    return jsonify({"ok": True, "dems": dems})


@gis_bp.route("/api/projects/<int:project_id>/terrain/summary/<int:asset_id>")
def api_terrain_summary(project_id, asset_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, asset_id)
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        summary = compute_terrain_summary(Path(asset["file_path"]))
        return jsonify({"ok": True, "asset_id": asset_id, "asset_type": asset["asset_type"], "summary": summary})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@gis_bp.route("/api/projects/<int:project_id>/terrain/overlay/<int:asset_id>/<product>")
def api_terrain_overlay(project_id, asset_id, product):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, asset_id)
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        png_bytes, meta = render_terrain_overlay_png(Path(asset["file_path"]), product=product)
        if request.args.get("meta") == "1":
            return jsonify({"ok": True, **meta})
        resp = Response(png_bytes, mimetype="image/png")
        resp.headers["X-Raster-Bounds"] = json.dumps(meta["bounds"])
        resp.headers["X-Raster-Legend"] = json.dumps(meta["legend"])
        return resp
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ============================================================ Elevation, Height, Profile, Volume
@gis_bp.route("/api/projects/<int:project_id>/terrain/elevation", methods=["POST"])
def api_terrain_elevation(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        res = sample_point_elevation(Path(asset["file_path"]), data.get("lat"), data.get("lon"))
        res["asset_id"] = asset["id"]
        res["source"] = asset["asset_type"]
        return jsonify({"ok": True, **res})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@gis_bp.route("/api/projects/<int:project_id>/terrain/height", methods=["POST"])
def api_terrain_height(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        res = compute_height_difference(Path(asset["file_path"]), data.get("p1"), data.get("p2"))
        return jsonify({"ok": True, "asset_id": asset["id"], "source": asset["asset_type"], **res})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@gis_bp.route("/api/projects/<int:project_id>/terrain/profile", methods=["POST"])
def api_terrain_profile(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        prof = compute_elevation_profile(
            Path(asset["file_path"]),
            data.get("coordinates"),
            num_samples=data.get("num_samples", 120),
        )
        if request.args.get("format") == "csv" or data.get("format") == "csv":
            csv_text = profile_to_csv(prof)
            return Response(
                csv_text,
                mimetype="text/csv",
                headers={"Content-Disposition": f"attachment; filename=project_{project_id}_elevation_profile.csv"},
            )
        return jsonify({"ok": True, "asset_id": asset["id"], "source": asset["asset_type"], **prof})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@gis_bp.route("/api/projects/<int:project_id>/terrain/volume", methods=["POST"])
def api_terrain_volume(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        res = compute_volume_cut_fill(
            Path(asset["file_path"]),
            data.get("coordinates"),
            method=data.get("method", "best_fit_plane"),
            ref_elevation=data.get("ref_elevation"),
        )
        return jsonify({"ok": True, "asset_id": asset["id"], "source": asset["asset_type"], **res})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ============================================================ Contours
@gis_bp.route("/api/projects/<int:project_id>/terrain/contours", methods=["GET", "POST"])
def api_terrain_contours(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                """
                SELECT id, source_asset_id, interval_m, major_every, min_elev, max_elev, feature_count, crs, created_at
                FROM contour_sets
                WHERE project_id=?
                ORDER BY id DESC
                """,
                (project_id,),
            ).fetchall()
            return jsonify({"ok": True, "contours": [dict(r) for r in rows]})

    data = request.get_json(silent=True) or {}
    interval_m = float(data.get("interval_m", 1.0))
    major_every = int(data.get("major_every", 5))
    with db() as conn:
        asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
    if not asset:
        return jsonify({"ok": False, "message": err}), 404

    try:
        fc = generate_contours_geojson(Path(asset["file_path"]), interval_m=interval_m, major_every=major_every)
        out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "contours"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"contours_{interval_m:g}m_{uuid.uuid4().hex[:8]}.geojson"
        out_path.write_text(json.dumps(fc), encoding="utf-8")
        props = fc["properties"]
        with db() as conn:
            cur = conn.execute(
                """
                INSERT INTO contour_sets
                (project_id, source_asset_id, interval_m, major_every, min_elev, max_elev, feature_count, geojson_path, crs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'EPSG:4326')
                """,
                (
                    project_id, asset["id"], interval_m, major_every,
                    props["min_elevation_m"], props["max_elevation_m"],
                    props["feature_count"], str(out_path),
                ),
            )
            cid = int(cur.lastrowid)
        log_audit(_require_user(), "terrain.contours", "contour_set", cid, {"interval_m": interval_m}, client_ip())
        return jsonify({"ok": True, "contour_id": cid, "geojson": fc}), 201
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@gis_bp.route("/api/projects/<int:project_id>/terrain/contours/<int:contour_id>/export/<fmt>")
def api_export_contours(project_id, contour_id, fmt):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT * FROM contour_sets WHERE id=? AND project_id=?",
            (contour_id, project_id),
        ).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Contour set not found."}), 404
    p = Path(row["geojson_path"])
    if not p.is_file():
        return jsonify({"ok": False, "message": "Contour file missing."}), 404
    fc = json.loads(p.read_text(encoding="utf-8"))
    try:
        payload, mime, fname = export_feature_collection(fc, fmt, name=f"project_{project_id}_contours_{row['interval_m']:g}m")
        return send_file(BytesIO(payload), as_attachment=True, download_name=fname, mimetype=mime)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400





# ============================================================ Extended Measurements CRUD & Export
@gis_bp.route("/api/projects/<int:project_id>/measurements", methods=["POST"])
def api_save_typed_measurement(project_id):
    """Save server-verified distance, area, height, or volume measurements."""
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    name = str(data.get("plot_name") or data.get("name") or "").strip()
    mtype = str(data.get("measurement_type", "area")).strip().lower()
    coords = data.get("coordinates")
    notes = str(data.get("notes", "")).strip()[:500]
    if not name or not isinstance(coords, list):
        return jsonify({"ok": False, "message": "name and coordinates are required."}), 400
    if mtype not in ("area", "distance", "height", "volume"):
        return jsonify({"ok": False, "message": "measurement_type must be area, distance, height, or volume."}), 400

    record = {
        "area_sqm": None, "area_hectares": None, "area_acres": None, "perimeter_m": None,
        "distance_m": None, "volume_cut_m3": None, "volume_fill_m3": None, "volume_net_m3": None,
        "elevation_min": None, "elevation_max": None, "elevation_diff_m": None,
        "reference_plane": None, "source_asset_id": None, "crs": "EPSG:4326",
    }

    try:
        if mtype == "area":
            g = compute_geodesic_area_and_perimeter(coords)
            record.update({
                "area_sqm": g["area_sqm"], "area_hectares": g["area_hectares"],
                "area_acres": g["area_acres"], "perimeter_m": g["perimeter_m"], "crs": g["crs"],
            })
        elif mtype == "distance":
            d = compute_polyline_distance(coords)
            record.update({"distance_m": d["total_distance_m"], "crs": d["crs"]})
        elif mtype == "height":
            if len(coords) < 2:
                raise ValueError("Height measurement requires 2 points.")
            with db() as conn:
                asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
            if not asset:
                return jsonify({"ok": False, "message": err}), 404
            h = compute_height_difference(Path(asset["file_path"]), coords[0], coords[1])
            record.update({
                "distance_m": h["horizontal_distance_m"],
                "elevation_min": min(h["p1"]["elevation_m"], h["p2"]["elevation_m"]),
                "elevation_max": max(h["p1"]["elevation_m"], h["p2"]["elevation_m"]),
                "elevation_diff_m": h["elevation_diff_m"],
                "source_asset_id": asset["id"], "crs": h["crs"],
            })
        elif mtype == "volume":
            with db() as conn:
                asset, err = _get_project_dem_asset(conn, project_id, data.get("asset_id"), data.get("source", "dsm"))
            if not asset:
                return jsonify({"ok": False, "message": err}), 404
            v = compute_volume_cut_fill(
                Path(asset["file_path"]), coords,
                method=data.get("method", "best_fit_plane"),
                ref_elevation=data.get("ref_elevation"),
            )
            record.update({
                "area_sqm": v["area_sqm"], "area_hectares": v["area_sqm"] / 10000.0,
                "area_acres": v["area_sqm"] / 4046.8564224,
                "volume_cut_m3": v["cut_m3"], "volume_fill_m3": v["fill_m3"], "volume_net_m3": v["net_m3"],
                "elevation_min": v["elevation_min_m"], "elevation_max": v["elevation_max_m"],
                "reference_plane": f"{v['method']} ({v['reference_elevation_m']} m)",
                "source_asset_id": asset["id"], "crs": v["crs"],
            })
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400

    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        cur = conn.execute(
            """
            INSERT INTO measurements (
                project_id, plot_name, measurement_type, area_sqm, area_hectares, area_acres,
                perimeter_m, distance_m, volume_cut_m3, volume_fill_m3, volume_net_m3,
                elevation_min, elevation_max, elevation_diff_m, reference_plane, source_asset_id,
                notes, crs, server_verified, coordinates
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                project_id, name[:120], mtype, record["area_sqm"], record["area_hectares"], record["area_acres"],
                record["perimeter_m"], record["distance_m"], record["volume_cut_m3"], record["volume_fill_m3"],
                record["volume_net_m3"], record["elevation_min"], record["elevation_max"], record["elevation_diff_m"],
                record["reference_plane"], record["source_asset_id"], notes, record["crs"], json.dumps(coords),
            ),
        )
        mid = int(cur.lastrowid)
    return jsonify({"ok": True, "id": mid, "measurement_type": mtype, **record, "server_verified": True}), 201


@gis_bp.route("/api/measurements/<int:project_id>/<int:measurement_id>", methods=["PUT", "PATCH", "DELETE"])
def api_measurement_modify(project_id, measurement_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT * FROM measurements WHERE id=? AND project_id=?",
            (measurement_id, project_id),
        ).fetchone()
        if row is None:
            return jsonify({"ok": False, "message": "Measurement not found."}), 404
        if request.method == "DELETE":
            conn.execute("DELETE FROM measurements WHERE id=? AND project_id=?", (measurement_id, project_id))
            return jsonify({"ok": True})

        data = request.get_json(silent=True) or {}
        new_name = str(data.get("plot_name", row["plot_name"])).strip()[:120] or row["plot_name"]
        new_notes = str(data.get("notes", row["notes"] or "")).strip()[:500]
        coords_json = row["coordinates"]
        area_sqm = row["area_sqm"]
        area_ha = row["area_hectares"]
        area_ac = row["area_acres"]
        perim = row["perimeter_m"]
        dist = row["distance_m"]
        if isinstance(data.get("coordinates"), list) and data["coordinates"]:
            mtype = row["measurement_type"] or "area"
            try:
                if mtype == "area":
                    g = compute_geodesic_area_and_perimeter(data["coordinates"])
                    area_sqm, area_ha, area_ac, perim = g["area_sqm"], g["area_hectares"], g["area_acres"], g["perimeter_m"]
                elif mtype == "distance":
                    dist = compute_polyline_distance(data["coordinates"])["total_distance_m"]
                coords_json = json.dumps(data["coordinates"])
            except ValueError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 400
        conn.execute(
            """
            UPDATE measurements
            SET plot_name=?, notes=?, coordinates=?, area_sqm=?, area_hectares=?, area_acres=?,
                perimeter_m=?, distance_m=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=? AND project_id=?
            """,
            (new_name, new_notes, coords_json, area_sqm, area_ha, area_ac, perim, dist, measurement_id, project_id),
        )
    return jsonify({"ok": True, "id": measurement_id, "plot_name": new_name, "notes": new_notes})


@gis_bp.route("/api/projects/<int:project_id>/measurements/export/<fmt>")
def api_export_measurements(project_id, fmt):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    fmt = fmt.lower()
    if fmt == "pdf":
        from flask import redirect, url_for
        return redirect(url_for("export_measurements_pdf", project_id=project_id))
    if fmt in ("xlsx", "excel"):
        from flask import redirect, url_for
        return redirect(url_for("export_measurements_excel", project_id=project_id))
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute("SELECT * FROM measurements WHERE project_id=? ORDER BY id ASC", (project_id,)).fetchall()
    fc = _measurements_to_fc(rows)
    try:
        payload, mime, fname = export_feature_collection(fc, fmt, name=f"project_{project_id}_measurements")
        return send_file(BytesIO(payload), as_attachment=True, download_name=fname, mimetype=mime)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400





# ============================================================ Annotations CRUD
@gis_bp.route("/api/projects/<int:project_id>/annotations", methods=["GET", "POST"])
def api_annotations(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT * FROM annotations WHERE project_id=? ORDER BY id DESC", (project_id,)
            ).fetchall()
            return jsonify({
                "ok": True,
                "annotations": [
                    {**dict(r), "geojson": json.loads(r["geojson"])} for r in rows
                ],
            })
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()[:120]
        geojson = data.get("geojson")
        if not name or not isinstance(geojson, dict):
            return jsonify({"ok": False, "message": "name and geojson are required."}), 400
        ftype = str(data.get("feature_type", "marker")).strip()[:30]
        color = str(data.get("color", "#0ea5e9")).strip()[:20]
        notes = str(data.get("notes", "")).strip()[:500]
        cur = conn.execute(
            """
            INSERT INTO annotations (project_id, user_id, name, feature_type, geojson, color, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (project_id, _require_user(), name, ftype, json.dumps(geojson), color, notes),
        )
        aid = int(cur.lastrowid)
    return jsonify({"ok": True, "id": aid}), 201


@gis_bp.route("/api/projects/<int:project_id>/annotations/<int:annotation_id>", methods=["DELETE"])
def api_annotation_delete(project_id, annotation_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        conn.execute("DELETE FROM annotations WHERE id=? AND project_id=?", (annotation_id, project_id))
    return jsonify({"ok": True})


# ============================================================ Imported GIS Layers
@gis_bp.route("/api/projects/<int:project_id>/gis-layers", methods=["GET", "POST"])
def api_gis_layers(project_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT * FROM gis_layers WHERE project_id=? ORDER BY id DESC", (project_id,)
            ).fetchall()
            return jsonify({
                "ok": True,
                "layers": [
                    {
                        "id": r["id"], "name": r["name"], "layer_type": r["layer_type"],
                        "source_filename": r["source_filename"], "visible": bool(r["visible"]),
                        "style": json.loads(r["style_json"] or "{}"),
                        "geojson": json.loads(r["geojson"]),
                        "created_at": str(r["created_at"]) if r["created_at"] is not None else None,
                    }
                    for r in rows
                ],
            })

    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a .geojson, .json, .kml, or .kmz file."}), 400
    raw = f.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        return jsonify({"ok": False, "message": "GIS layer exceeds 16 MB limit."}), 413
    try:
        ltype, fc = parse_gis_upload(f.filename, raw)
    except Exception as exc:
        return jsonify({"ok": False, "message": f"Invalid GIS file: {exc}"}), 400

    layer_name = (request.form.get("name") or Path(secure_filename(f.filename)).stem or "Imported Layer").strip()[:120]
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO gis_layers (project_id, user_id, name, layer_type, geojson, source_filename)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (project_id, _require_user(), layer_name, ltype, json.dumps(fc), secure_filename(f.filename)[:200]),
        )
        lid = int(cur.lastrowid)
    return jsonify({"ok": True, "id": lid, "name": layer_name, "layer_type": ltype, "feature_count": len(fc["features"])}), 201


@gis_bp.route("/api/projects/<int:project_id>/gis-layers/<int:layer_id>", methods=["DELETE"])
def api_gis_layer_delete(project_id, layer_id):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        conn.execute("DELETE FROM gis_layers WHERE id=? AND project_id=?", (layer_id, project_id))
    return jsonify({"ok": True})


@gis_bp.route("/api/projects/<int:project_id>/gis-layers/<int:layer_id>/export/<fmt>")
def api_gis_layer_export(project_id, layer_id, fmt):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _check_owned_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute("SELECT * FROM gis_layers WHERE id=? AND project_id=?", (layer_id, project_id)).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Layer not found."}), 404
    fc = json.loads(row["geojson"])
    try:
        payload, mime, fname = export_feature_collection(fc, fmt, name=secure_filename(row["name"]) or f"layer_{layer_id}")
        return send_file(BytesIO(payload), as_attachment=True, download_name=fname, mimetype=mime)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ============================================================ Offline MBTiles Basemaps
@gis_bp.route("/api/basemaps")
def api_basemaps_list():
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    from mbtiles_manager import list_mbtiles
    return jsonify({"ok": True, "basemaps": list_mbtiles()})


@gis_bp.route("/api/basemaps/import", methods=["POST"])
def api_basemaps_import():
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    from mbtiles_manager import basemaps_dir, inspect_mbtiles
    f = request.files.get("mbtiles")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a .mbtiles SQLite basemap file."}), 400
    clean = secure_filename(f.filename)
    if not clean.lower().endswith(".mbtiles"):
        return jsonify({"ok": False, "message": "Only .mbtiles files are supported."}), 400
    dest_dir = basemaps_dir()
    tmp = dest_dir / f".upload_{uuid.uuid4().hex}.mbtiles"
    f.save(tmp)
    try:
        info = inspect_mbtiles(tmp)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"Invalid MBTiles file: {exc}"}), 400
    dest = dest_dir / clean
    tmp.replace(dest)
    info["filename"] = dest.name
    log_audit(_require_user(), "basemap.import", "mbtiles", dest.name, {"tiles": info["tile_count"]}, client_ip())
    return jsonify({"ok": True, "basemap": info}), 201


@gis_bp.route("/api/basemaps/<filename>", methods=["DELETE"])
def api_basemaps_delete(filename):
    if _require_user() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    from mbtiles_manager import delete_mbtiles
    if not delete_mbtiles(filename):
        return jsonify({"ok": False, "message": "Basemap not found."}), 404
    log_audit(_require_user(), "basemap.delete", "mbtiles", filename, {}, client_ip())
    return jsonify({"ok": True})


@gis_bp.route("/media/basemaps/<filename>/<int:z>/<int:x>/<int:y>.<ext>")
def media_mbtiles_tile(filename, z, x, y, ext):
    if _require_user() is None:
        return Response(status=401)
    from mbtiles_manager import read_mbtiles_tile
    res = read_mbtiles_tile(filename, z, x, y)
    if res is None:
        # 1x1 transparent PNG prevents console 404s outside MBTiles coverage
        tp = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
            b"\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        return send_file(BytesIO(tp), mimetype="image/png", max_age=3600)
    data, mime = res
    return send_file(BytesIO(data), mimetype=mime, max_age=3600)

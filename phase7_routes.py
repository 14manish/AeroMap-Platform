"""Phase 7 Blueprint: Multispectral, Thermal, Persistent Flight Logs, Revocable Tokens & Read-Only GCS API."""
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.utils import secure_filename

import config
from db import db
from drone_live import get_hub
from security import client_ip, log_audit
from spectral_thermal import analyze_thermal_raster, compute_vegetation_index

phase7_bp = Blueprint("phase7_bp", __name__)


def _uid():
    return session.get("user_id")


def _owns(conn, project_id: int) -> bool:
    uid = _uid()
    if uid is None:
        return False
    return conn.execute("SELECT 1 FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone() is not None


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def lookup_user_by_api_token(raw_token: str) -> int | None:
    if not raw_token:
        return None
    h = _hash_token(raw_token)
    with db() as conn:
        row = conn.execute(
            "SELECT user_id FROM drone_api_tokens WHERE token_hash=? AND is_active=1", (h,)
        ).fetchone()
    return int(row["user_id"]) if row else None


# ============================================================ HTML PAGES
@phase7_bp.route("/multispectral")
@phase7_bp.route("/multispectral/<int:project_id>")
def multispectral_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        items = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            items = [
                {**dict(r), "stats": json.loads(r["stats_json"] or "{}")}
                for r in conn.execute(
                    "SELECT * FROM spectral_analyses WHERE project_id=? AND analysis_kind='multispectral' ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
    return render_template("multispectral.html", projects=projects, selected_project=selected, analyses=items)


@phase7_bp.route("/thermal")
@phase7_bp.route("/thermal/<int:project_id>")
def thermal_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        items = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            items = [
                {**dict(r), "stats": json.loads(r["stats_json"] or "{}")}
                for r in conn.execute(
                    "SELECT * FROM spectral_analyses WHERE project_id=? AND analysis_kind='thermal' ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
    return render_template("thermal.html", projects=projects, selected_project=selected, analyses=items)


# ============================================================ MULTISPECTRAL APIs
@phase7_bp.route("/api/projects/<int:project_id>/spectral", methods=["GET", "POST"])
def api_spectral(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT * FROM spectral_analyses WHERE project_id=? AND analysis_kind='multispectral' ORDER BY id DESC",
                (project_id,),
            ).fetchall()
            return jsonify({"ok": True, "analyses": [{**dict(r), "stats": json.loads(r["stats_json"] or "{}")} for r in rows]})

    f = request.files.get("raster")
    if not f or not f.filename.lower().endswith((".tif", ".tiff")):
        return jsonify({"ok": False, "message": "Upload a georeferenced .tif / .tiff raster."}), 400
    index_name = (request.form.get("index_name") or "ndvi").strip().lower()

    def _opt_int(key):
        val = request.form.get(key)
        return int(val) if val not in (None, "") else None

    bands = {
        "red": _opt_int("band_red"),
        "green": _opt_int("band_green"),
        "blue": _opt_int("band_blue"),
        "red_edge": _opt_int("band_red_edge"),
        "nir": _opt_int("band_nir"),
    }
    savi_l = float(request.form.get("savi_l") or 0.5)

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "spectral"
    out_dir.mkdir(parents=True, exist_ok=True)
    uid_hex = uuid.uuid4().hex[:8]
    src_path = out_dir / f"src_{uid_hex}.tif"
    out_tif = out_dir / f"{index_name}_{uid_hex}.tif"
    out_png = out_dir / f"{index_name}_{uid_hex}.png"
    f.save(src_path)

    try:
        stats, png_bytes = compute_vegetation_index(src_path, index_name, bands, out_tif, savi_l=savi_l)
    except Exception as exc:
        src_path.unlink(missing_ok=True)
        out_tif.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": str(exc)}), 400
    src_path.unlink(missing_ok=True)
    out_png.write_bytes(png_bytes)

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO spectral_analyses (
                project_id, analysis_kind, index_name, is_calibrated, stats_json,
                output_tif_path, overlay_png_path, bounds_json, crs, notes, created_by
            )
            VALUES (?, 'multispectral', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, index_name, 1 if stats["is_calibrated_nir"] else 0,
                json.dumps(stats), str(out_tif), str(out_png),
                json.dumps(stats["bounds"]), stats["crs"], stats["note"], _uid(),
            ),
        )
        sid = int(cur.lastrowid)
    log_audit(_uid(), "spectral.compute", "spectral_analysis", sid, {"index": index_name}, client_ip())
    return jsonify({"ok": True, "id": sid, "stats": stats}), 201


@phase7_bp.route("/api/projects/<int:project_id>/spectral/<int:sid>/overlay")
def api_spectral_overlay(project_id, sid):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT overlay_png_path FROM spectral_analyses WHERE id=? AND project_id=?", (sid, project_id)
        ).fetchone()
    if row is None or not row["overlay_png_path"] or not Path(row["overlay_png_path"]).is_file():
        return jsonify({"ok": False, "message": "Overlay not found."}), 404
    return send_file(Path(row["overlay_png_path"]), mimetype="image/png")


@phase7_bp.route("/api/projects/<int:project_id>/spectral/<int:sid>/geotiff")
def api_spectral_geotiff(project_id, sid):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT index_name, output_tif_path FROM spectral_analyses WHERE id=? AND project_id=?", (sid, project_id)
        ).fetchone()
    if row is None or not row["output_tif_path"] or not Path(row["output_tif_path"]).is_file():
        return jsonify({"ok": False, "message": "GeoTIFF not found."}), 404
    return send_file(Path(row["output_tif_path"]), as_attachment=True, download_name=f"project_{project_id}_{row['index_name']}.tif", mimetype="image/tiff")


# ============================================================ THERMAL APIs
@phase7_bp.route("/api/projects/<int:project_id>/thermal", methods=["GET", "POST"])
def api_thermal(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT * FROM spectral_analyses WHERE project_id=? AND analysis_kind='thermal' ORDER BY id DESC",
                (project_id,),
            ).fetchall()
            return jsonify({"ok": True, "analyses": [{**dict(r), "stats": json.loads(r["stats_json"] or "{}")} for r in rows]})

    f = request.files.get("raster")
    if not f or not f.filename.lower().endswith((".tif", ".tiff")):
        return jsonify({"ok": False, "message": "Upload a georeferenced single-band thermal .tif / .tiff raster."}), 400
    is_rad = request.form.get("is_radiometric", "false").lower() in ("true", "1", "yes", "on")
    scale = float(request.form.get("scale") or 1.0)
    offset = float(request.form.get("offset") or 0.0)
    unit = (request.form.get("input_unit") or "celsius").strip().lower()

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "thermal"
    out_dir.mkdir(parents=True, exist_ok=True)
    uid_hex = uuid.uuid4().hex[:8]
    src_path = out_dir / f"src_{uid_hex}.tif"
    out_tif = out_dir / f"thermal_{uid_hex}.tif"
    out_png = out_dir / f"thermal_{uid_hex}.png"
    f.save(src_path)

    try:
        stats, png_bytes = analyze_thermal_raster(
            src_path, out_tif, is_radiometric=is_rad, scale=scale, offset=offset, input_unit=unit
        )
    except Exception as exc:
        src_path.unlink(missing_ok=True)
        out_tif.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": str(exc)}), 400
    src_path.unlink(missing_ok=True)
    out_png.write_bytes(png_bytes)

    idx_label = "thermal_radiometric" if is_rad else "thermal_relative"
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO spectral_analyses (
                project_id, analysis_kind, index_name, is_calibrated, stats_json,
                output_tif_path, overlay_png_path, bounds_json, crs, notes, created_by
            )
            VALUES (?, 'thermal', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, idx_label, 1 if is_rad else 0,
                json.dumps(stats), str(out_tif), str(out_png),
                json.dumps(stats["bounds"]), stats["crs"], stats["note"], _uid(),
            ),
        )
        tid = int(cur.lastrowid)
    return jsonify({"ok": True, "id": tid, "stats": stats}), 201


@phase7_bp.route("/api/projects/<int:project_id>/thermal/<int:tid>/overlay")
def api_thermal_overlay(project_id, tid):
    return api_spectral_overlay(project_id, tid)


@phase7_bp.route("/api/projects/<int:project_id>/thermal/<int:tid>/geotiff")
def api_thermal_geotiff(project_id, tid):
    return api_spectral_geotiff(project_id, tid)


# ============================================================ LIVE DRONE ENHANCEMENTS
@phase7_bp.route("/api/gcs/v1/status")
def api_gcs_readonly_status():
    """Read-only GCS telemetry API (never issues flight-critical commands)."""
    uid = _uid()
    if uid is None:
        header = request.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else request.headers.get("X-Drone-Token", "")
        uid = lookup_user_by_api_token(token)
        if uid is None:
            from app import user_from_drone_token
            uid = user_from_drone_token(token)
    if uid is None:
        return jsonify({"ok": False, "error": "Invalid or missing authentication."}), 401
    snap = get_hub(uid).snapshot()
    return jsonify({"ok": True, "read_only": True, "telemetry": snap})


@phase7_bp.route("/api/drone/flights", methods=["GET"])
def api_drone_flights_list():
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            """
            SELECT id, project_id, source, started_at, ended_at, point_count, distance_m, max_alt_m, min_battery_pct, created_at
            FROM flight_logs WHERE user_id=? ORDER BY id DESC LIMIT 100
            """,
            (uid,),
        ).fetchall()]
    return jsonify({"ok": True, "flights": rows})


@phase7_bp.route("/api/drone/flights/save", methods=["POST"])
def api_drone_flight_save():
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    pid = data.get("project_id")
    summary = get_hub(uid).track_summary()
    if summary["point_count"] == 0:
        return jsonify({"ok": False, "message": "No telemetry points recorded in current session yet."}), 400
    started_iso = (
        datetime.fromtimestamp(summary["started_at"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if summary["started_at"] else None
    )
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO flight_logs (
                project_id, user_id, source, started_at, point_count,
                distance_m, max_alt_m, min_battery_pct, geojson_track
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid, uid, summary["source"], started_iso, summary["point_count"],
                summary["distance_m"], summary["max_alt_m"], summary["min_battery_pct"],
                json.dumps(summary["geojson"]),
            ),
        )
        fid = int(cur.lastrowid)
    return jsonify({"ok": True, "flight_id": fid, "point_count": summary["point_count"], "distance_m": summary["distance_m"]}), 201


@phase7_bp.route("/api/drone/flights/<int:fid>/geojson")
def api_drone_flight_geojson(fid):
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        row = conn.execute(
            "SELECT geojson_track FROM flight_logs WHERE id=? AND user_id=?", (fid, uid)
        ).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Flight log not found."}), 404
    return Response(
        row["geojson_track"], mimetype="application/geo+json",
        headers={"Content-Disposition": f"attachment; filename=flight_{fid}.geojson"},
    )


@phase7_bp.route("/api/drone/tokens", methods=["GET", "POST"])
def api_drone_tokens():
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if request.method == "GET":
            rows = [dict(r) for r in conn.execute(
                "SELECT id, label, is_active, created_at, revoked_at FROM drone_api_tokens WHERE user_id=? ORDER BY id DESC",
                (uid,),
            ).fetchall()]
            return jsonify({"ok": True, "tokens": rows})
        data = request.get_json(silent=True) or {}
        label = str(data.get("label") or "Telemetry Device").strip()[:80]
        raw_token = f"am_{secrets.token_urlsafe(24)}"
        cur = conn.execute(
            "INSERT INTO drone_api_tokens (user_id, label, token_hash, is_active) VALUES (?, ?, ?, 1)",
            (uid, label, _hash_token(raw_token)),
        )
        tid = int(cur.lastrowid)
    # Plain token shown ONCE upon creation!
    return jsonify({"ok": True, "id": tid, "label": label, "token": raw_token}), 201


@phase7_bp.route("/api/drone/tokens/<int:tid>", methods=["DELETE"])
def api_drone_token_revoke(tid):
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        conn.execute(
            "UPDATE drone_api_tokens SET is_active=0, revoked_at=CURRENT_TIMESTAMP WHERE id=? AND user_id=?",
            (tid, uid),
        )
    return jsonify({"ok": True})

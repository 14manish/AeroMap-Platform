"""Phase 4 Blueprint: GCP & Accuracy Assessment, Multi-Date Survey Comparison, Branded Reports."""
import json
import uuid
from io import BytesIO
from pathlib import Path

from flask import (
    Blueprint, Response, jsonify, redirect, render_template, request, send_file, session, url_for,
)
from werkzeug.utils import secure_filename

import config
from db import db
from report_generator import build_report_html, build_report_pdf_bytes
from security import client_ip, log_audit
from survey_accuracy import (
    compute_accuracy_report,
    export_gcp_csv,
    export_gcp_geojson,
    export_odm_gcp_list,
    parse_gcp_file,
    project_to_wgs84,
)
from survey_comparison import compare_dems
from terrain_analysis import sample_point_elevation

survey_bp = Blueprint("survey_bp", __name__)


def _uid():
    return session.get("user_id")


def _owns(conn, project_id: int) -> bool:
    uid = _uid()
    if uid is None:
        return False
    return conn.execute("SELECT 1 FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone() is not None


def _opt_float(val):
    if val in (None, ""):
        return None
    return float(val)


def _load_report_context(conn, project_id: int, report_row: dict) -> dict:
    proj = dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
    img_rows = conn.execute(
        "SELECT lat, lon, is_duplicate, exposure_status FROM project_images WHERE project_id=?", (project_id,)
    ).fetchall()
    images_meta = {
        "total": len(img_rows),
        "geotagged": sum(1 for r in img_rows if r["lat"] is not None and r["lon"] is not None),
        "duplicates": sum(1 for r in img_rows if r["is_duplicate"]),
        "warnings": sum(1 for r in img_rows if r["exposure_status"] in ("blurry", "overexposed", "underexposed", "low_contrast")),
    }
    tasks = [dict(r) for r in conn.execute("SELECT * FROM processing_tasks WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()]
    assets = [dict(r) for r in conn.execute("SELECT * FROM project_assets WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()]
    measurements = [dict(r) for r in conn.execute("SELECT * FROM measurements WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()]
    gcps = [dict(r) for r in conn.execute("SELECT * FROM ground_control_points WHERE project_id=? ORDER BY id ASC", (project_id,)).fetchall()]
    comparisons = [dict(r) for r in conn.execute("SELECT * FROM survey_comparisons WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()]
    return {
        "project": proj,
        "report": report_row,
        "images_meta": images_meta,
        "tasks": tasks,
        "assets": assets,
        "measurements": measurements,
        "gcps": gcps,
        "accuracy": compute_accuracy_report(gcps),
        "comparisons": comparisons,
    }


# ============================================================ HTML PAGES
@survey_bp.route("/gcp")
@survey_bp.route("/gcp/<int:project_id>")
def gcp_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        gcps = []
        accuracy = None
        dems = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            gcps = [dict(r) for r in conn.execute(
                "SELECT * FROM ground_control_points WHERE project_id=? ORDER BY id ASC", (project_id,)
            ).fetchall()]
            accuracy = compute_accuracy_report(gcps)
            dems = [dict(r) for r in conn.execute(
                "SELECT id, asset_type, name FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC",
                (project_id,),
            ).fetchall()]
    return render_template("gcp.html", projects=projects, selected_project=selected, gcps=gcps, accuracy=accuracy, dems=dems)


@survey_bp.route("/compare")
@survey_bp.route("/compare/<int:project_id>")
def compare_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        dems = []
        comparisons = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            dems = [dict(r) for r in conn.execute(
                "SELECT id, asset_type, name, crs, created_at FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC",
                (project_id,),
            ).fetchall()]
            comparisons = [
                {**dict(r), "stats": json.loads(r["stats_json"])}
                for r in conn.execute(
                    "SELECT * FROM survey_comparisons WHERE project_id=? ORDER BY id DESC", (project_id,)
                ).fetchall()
            ]
    return render_template("compare.html", projects=projects, selected_project=selected, dems=dems, comparisons=comparisons)


@survey_bp.route("/reports")
@survey_bp.route("/reports/<int:project_id>")
def reports_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        reports = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            reports = [dict(r) for r in conn.execute(
                "SELECT * FROM survey_reports WHERE project_id=? ORDER BY id DESC", (project_id,)
            ).fetchall()]
    return render_template("reports.html", projects=projects, selected_project=selected, reports=reports)


# ============================================================ GCP APIs
@survey_bp.route("/api/projects/<int:project_id>/gcp", methods=["GET", "POST"])
def api_gcp(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM ground_control_points WHERE project_id=? ORDER BY id ASC", (project_id,)
            ).fetchall()]
            return jsonify({"ok": True, "gcps": rows, "accuracy": compute_accuracy_report(rows)})

        data = request.get_json(silent=True) or {}
        label = str(data.get("label", "")).strip()[:80]
        if not label:
            return jsonify({"ok": False, "message": "GCP label is required."}), 400
        ptype = str(data.get("point_type", "gcp")).strip().lower()
        if ptype not in ("gcp", "checkpoint"):
            return jsonify({"ok": False, "message": "point_type must be 'gcp' or 'checkpoint'."}), 400
        crs = str(data.get("crs", "EPSG:4326")).strip() or "EPSG:4326"
        try:
            x, y, z = float(data["x"]), float(data["y"]), float(data["z"])
            lat, lon = project_to_wgs84(x, y, crs)
            mx, my, mz = _opt_float(data.get("measured_x")), _opt_float(data.get("measured_y")), _opt_float(data.get("measured_z"))
            rx = (mx - x) if mx is not None else _opt_float(data.get("residual_x"))
            ry = (my - y) if my is not None else _opt_float(data.get("residual_y"))
            rz = (mz - z) if mz is not None else _opt_float(data.get("residual_z"))
            h_acc = _opt_float(data.get("h_accuracy_m"))
            v_acc = _opt_float(data.get("v_accuracy_m"))
        except Exception as exc:
            return jsonify({"ok": False, "message": f"Invalid GCP coordinates: {exc}"}), 400

        marks = data.get("image_marks") if isinstance(data.get("image_marks"), list) else []
        cur = conn.execute(
            """
            INSERT INTO ground_control_points (
                project_id, label, point_type, crs, x, y, z, lat, lon,
                h_accuracy_m, v_accuracy_m, rtk_ppk_flag, survey_method,
                measured_x, measured_y, measured_z, residual_x, residual_y, residual_z,
                notes, image_marks_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, label, ptype, crs, x, y, z, lat, lon,
                h_acc, v_acc, str(data.get("rtk_ppk_flag", "none")).lower()[:16],
                str(data.get("survey_method", ""))[:80],
                mx, my, mz, rx, ry, rz,
                str(data.get("notes", ""))[:500], json.dumps(marks),
            ),
        )
        gid = int(cur.lastrowid)
    return jsonify({"ok": True, "id": gid, "lat": lat, "lon": lon}), 201


@survey_bp.route("/api/projects/<int:project_id>/gcp/<int:gcp_id>", methods=["PATCH", "DELETE"])
def api_gcp_modify(project_id, gcp_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT * FROM ground_control_points WHERE id=? AND project_id=?", (gcp_id, project_id)
        ).fetchone()
        if row is None:
            return jsonify({"ok": False, "message": "GCP not found."}), 404
        if request.method == "DELETE":
            conn.execute("DELETE FROM ground_control_points WHERE id=? AND project_id=?", (gcp_id, project_id))
            return jsonify({"ok": True})

        data = request.get_json(silent=True) or {}
        try:
            crs = str(data.get("crs", row["crs"])).strip()
            x = float(data.get("x", row["x"]))
            y = float(data.get("y", row["y"]))
            z = float(data.get("z", row["z"]))
            lat, lon = project_to_wgs84(x, y, crs)
            mx = _opt_float(data.get("measured_x", row["measured_x"]))
            my = _opt_float(data.get("measured_y", row["measured_y"]))
            mz = _opt_float(data.get("measured_z", row["measured_z"]))
            rx = (mx - x) if mx is not None else _opt_float(data.get("residual_x", row["residual_x"]))
            ry = (my - y) if my is not None else _opt_float(data.get("residual_y", row["residual_y"]))
            rz = (mz - z) if mz is not None else _opt_float(data.get("residual_z", row["residual_z"]))
        except Exception as exc:
            return jsonify({"ok": False, "message": str(exc)}), 400

        marks_json = row["image_marks_json"]
        if isinstance(data.get("image_marks"), list):
            marks_json = json.dumps(data["image_marks"])
        conn.execute(
            """
            UPDATE ground_control_points
            SET label=?, point_type=?, crs=?, x=?, y=?, z=?, lat=?, lon=?,
                measured_x=?, measured_y=?, measured_z=?, residual_x=?, residual_y=?, residual_z=?,
                rtk_ppk_flag=?, notes=?, image_marks_json=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=? AND project_id=?
            """,
            (
                str(data.get("label", row["label"])).strip()[:80],
                str(data.get("point_type", row["point_type"])).strip().lower(),
                crs, x, y, z, lat, lon, mx, my, mz, rx, ry, rz,
                str(data.get("rtk_ppk_flag", row["rtk_ppk_flag"])).lower()[:16],
                str(data.get("notes", row["notes"] or ""))[:500],
                marks_json, gcp_id, project_id,
            ),
        )
    return jsonify({"ok": True, "id": gcp_id})


@survey_bp.route("/api/projects/<int:project_id>/gcp/import", methods=["POST"])
def api_gcp_import(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a CSV or ODM gcp_list.txt file."}), 400
    default_crs = (request.form.get("default_crs") or "EPSG:4326").strip()
    try:
        items = parse_gcp_file(f.filename, f.read(4 * 1024 * 1024).decode("utf-8", errors="replace"), default_crs=default_crs)
    except Exception as exc:
        return jsonify({"ok": False, "message": f"Invalid GCP file: {exc}"}), 400

    with db() as conn:
        for it in items:
            conn.execute(
                """
                INSERT INTO ground_control_points (
                    project_id, label, point_type, crs, x, y, z, lat, lon,
                    h_accuracy_m, v_accuracy_m, rtk_ppk_flag, survey_method, notes, image_marks_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id, it["label"], it["point_type"], it["crs"],
                    it["x"], it["y"], it["z"], it["lat"], it["lon"],
                    it["h_accuracy_m"], it["v_accuracy_m"], it["rtk_ppk_flag"],
                    it["survey_method"], it["notes"], json.dumps(it["image_marks"]),
                ),
            )
    return jsonify({"ok": True, "imported_count": len(items)}), 201


@survey_bp.route("/api/projects/<int:project_id>/gcp/check-dem", methods=["POST"])
def api_gcp_check_dem(project_id):
    """Sample real DEM elevation at each GCP/checkpoint WGS84 location to compute Z residuals."""
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    asset_id = data.get("asset_id")
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if asset_id:
            dem = conn.execute(
                "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')",
                (asset_id, project_id),
            ).fetchone()
        else:
            dem = conn.execute(
                "SELECT * FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        if dem is None or not Path(dem["file_path"]).is_file():
            return jsonify({"ok": False, "message": "No DSM/DTM DEM available to check GCP elevations."}), 404
        gcps = conn.execute(
            "SELECT * FROM ground_control_points WHERE project_id=?", (project_id,)
        ).fetchall()

        checked = 0
        dem_path = Path(dem["file_path"])
        for g in gcps:
            if g["lat"] is None or g["lon"] is None:
                continue
            sample = sample_point_elevation(dem_path, g["lat"], g["lon"])
            if sample["found"]:
                mz = sample["elevation_m"]
                rz = round(mz - float(g["z"]), 4)
                conn.execute(
                    "UPDATE ground_control_points SET measured_z=?, residual_z=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (mz, rz, g["id"]),
                )
                checked += 1
        updated_rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ground_control_points WHERE project_id=?", (project_id,)
        ).fetchall()]
    return jsonify({"ok": True, "checked_count": checked, "accuracy": compute_accuracy_report(updated_rows)})


@survey_bp.route("/api/projects/<int:project_id>/gcp/accuracy")
def api_gcp_accuracy(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ground_control_points WHERE project_id=?", (project_id,)
        ).fetchall()]
    return jsonify({"ok": True, "accuracy": compute_accuracy_report(rows)})


@survey_bp.route("/api/projects/<int:project_id>/gcp/export/<fmt>")
def api_gcp_export(project_id, fmt):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ground_control_points WHERE project_id=? ORDER BY id ASC", (project_id,)
        ).fetchall()]
    fmt = fmt.lower()
    if fmt == "odm_txt":
        return Response(
            export_odm_gcp_list(rows), mimetype="text/plain",
            headers={"Content-Disposition": f"attachment; filename=project_{project_id}_gcp_list.txt"},
        )
    if fmt == "csv":
        return Response(
            export_gcp_csv(rows), mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=project_{project_id}_gcps.csv"},
        )
    if fmt == "geojson":
        return Response(
            json.dumps(export_gcp_geojson(rows), indent=2), mimetype="application/geo+json",
            headers={"Content-Disposition": f"attachment; filename=project_{project_id}_gcps.geojson"},
        )
    return jsonify({"ok": False, "message": "Supported formats: odm_txt, csv, geojson."}), 400


# ============================================================ Survey Comparison APIs
@survey_bp.route("/api/projects/<int:project_id>/comparisons", methods=["GET", "POST"])
def api_comparisons(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT * FROM survey_comparisons WHERE project_id=? ORDER BY id DESC", (project_id,)
            ).fetchall()
            return jsonify({
                "ok": True,
                "comparisons": [{**dict(r), "stats": json.loads(r["stats_json"])} for r in rows],
            })

    data = request.get_json(silent=True) or {}
    base_id = data.get("base_asset_id")
    cmp_id = data.get("compare_asset_id")
    thr = float(data.get("change_threshold_m", 0.25))
    name = str(data.get("name") or f"Comparison #{base_id} vs #{cmp_id}").strip()[:120]
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        base_a = conn.execute(
            "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')", (base_id, project_id)
        ).fetchone()
        cmp_a = conn.execute(
            "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')", (cmp_id, project_id)
        ).fetchone()
    if not base_a or not cmp_a:
        return jsonify({"ok": False, "message": "Both base and compare DEM assets must belong to this project."}), 404

    try:
        stats, png_bytes = compare_dems(Path(base_a["file_path"]), Path(cmp_a["file_path"]), change_threshold_m=thr)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "comparisons"
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / f"diff_{uuid.uuid4().hex[:8]}.png"
    png_path.write_bytes(png_bytes)

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO survey_comparisons (
                project_id, name, base_asset_id, compare_asset_id, change_threshold_m,
                stats_json, diff_png_path, bounds_json, crs, created_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, name, base_id, cmp_id, thr,
                json.dumps(stats), str(png_path), json.dumps(stats["bounds"]), stats["base_crs"], _uid(),
            ),
        )
        cid = int(cur.lastrowid)
    log_audit(_uid(), "survey.compare", "comparison", cid, {"base": base_id, "compare": cmp_id}, client_ip())
    return jsonify({"ok": True, "id": cid, "stats": stats}), 201


@survey_bp.route("/api/projects/<int:project_id>/comparisons/<int:cid>/overlay")
def api_comparison_overlay(project_id, cid):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT diff_png_path FROM survey_comparisons WHERE id=? AND project_id=?", (cid, project_id)
        ).fetchone()
    if row is None or not row["diff_png_path"] or not Path(row["diff_png_path"]).is_file():
        return jsonify({"ok": False, "message": "Comparison overlay not found."}), 404
    return send_file(Path(row["diff_png_path"]), mimetype="image/png")


@survey_bp.route("/api/projects/<int:project_id>/comparisons/<int:cid>", methods=["DELETE"])
def api_comparison_delete(project_id, cid):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT diff_png_path FROM survey_comparisons WHERE id=? AND project_id=?", (cid, project_id)
        ).fetchone()
        conn.execute("DELETE FROM survey_comparisons WHERE id=? AND project_id=?", (cid, project_id))
    if row and row["diff_png_path"]:
        Path(row["diff_png_path"]).unlink(missing_ok=True)
    return jsonify({"ok": True})


# ============================================================ Branded Survey Reports APIs
@survey_bp.route("/api/projects/<int:project_id>/reports", methods=["GET", "POST"])
def api_reports(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM survey_reports WHERE project_id=? ORDER BY id DESC", (project_id,)
            ).fetchall()]
            return jsonify({"ok": True, "reports": rows})

    is_form = not request.is_json
    src = request.form if is_form else (request.get_json(silent=True) or {})
    title = str(src.get("title") or "Survey Report").strip()[:160]
    company_name = str(src.get("company_name") or "AeroMap AI Survey").strip()[:160]
    company_info = str(src.get("company_info") or "").strip()[:300]
    remarks = str(src.get("remarks") or "").strip()[:2000]
    limitations = str(src.get("limitations") or "").strip()[:2000]
    prepared_by = str(src.get("prepared_by") or "").strip()[:120]
    reviewed_by = str(src.get("reviewed_by") or "").strip()[:120]

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    logo_path = None
    if is_form and "logo" in request.files and request.files["logo"].filename:
        lf = request.files["logo"]
        ext = Path(secure_filename(lf.filename)).suffix.lower()
        if ext in (".png", ".jpg", ".jpeg"):
            lp = out_dir / f"logo_{uuid.uuid4().hex[:8]}{ext}"
            lf.save(lp)
            logo_path = str(lp)

    meta = {
        "title": title, "company_name": company_name, "company_info": company_info,
        "logo_path": logo_path, "remarks": remarks, "limitations": limitations,
        "prepared_by": prepared_by, "reviewed_by": reviewed_by,
    }
    with db() as conn:
        ctx = _load_report_context(conn, project_id, meta)
        html_doc = build_report_html(ctx)
        html_path = out_dir / f"report_{uuid.uuid4().hex[:8]}.html"
        html_path.write_text(html_doc, encoding="utf-8")
        cur = conn.execute(
            """
            INSERT INTO survey_reports (
                project_id, title, company_name, company_info, logo_path,
                remarks, limitations, prepared_by, reviewed_by, config_json, html_path, created_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, title, company_name, company_info, logo_path,
                remarks, limitations, prepared_by, reviewed_by, "{}", str(html_path), _uid(),
            ),
        )
        rid = int(cur.lastrowid)
    log_audit(_uid(), "report.generate", "report", rid, {"project_id": project_id}, client_ip())
    return jsonify({"ok": True, "id": rid, "preview_url": url_for("survey_bp.api_report_preview", project_id=project_id, report_id=rid)}), 201


@survey_bp.route("/api/projects/<int:project_id>/reports/<int:report_id>/preview")
def api_report_preview(project_id, report_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return "Project Not Found", 404
        row = conn.execute(
            "SELECT html_path FROM survey_reports WHERE id=? AND project_id=?", (report_id, project_id)
        ).fetchone()
    if row is None or not Path(row["html_path"]).is_file():
        return "Report Not Found", 404
    return Response(Path(row["html_path"]).read_text(encoding="utf-8"), mimetype="text/html")


@survey_bp.route("/api/projects/<int:project_id>/reports/<int:report_id>/pdf")
def api_report_pdf(project_id, report_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return "Project Not Found", 404
        row = conn.execute(
            "SELECT * FROM survey_reports WHERE id=? AND project_id=?", (report_id, project_id)
        ).fetchone()
        if row is None:
            return "Report Not Found", 404
        ctx = _load_report_context(conn, project_id, dict(row))
    try:
        pdf_bytes = build_report_pdf_bytes(ctx)
    except ImportError:
        return "Native PDF export requires 'reportlab'. Install with: pip install reportlab (or use HTML Print-to-PDF preview).", 503
    return send_file(BytesIO(pdf_bytes), as_attachment=True, download_name=f"project_{project_id}_report_{report_id}.pdf", mimetype="application/pdf")


@survey_bp.route("/api/projects/<int:project_id>/reports/<int:report_id>", methods=["DELETE"])
def api_report_delete(project_id, report_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT html_path FROM survey_reports WHERE id=? AND project_id=?", (report_id, project_id)
        ).fetchone()
        conn.execute("DELETE FROM survey_reports WHERE id=? AND project_id=?", (report_id, project_id))
    if row and row["html_path"]:
        Path(row["html_path"]).unlink(missing_ok=True)
    return jsonify({"ok": True})

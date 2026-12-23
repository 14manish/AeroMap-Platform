"""Phase 6 Blueprint: AI Intelligence (Quality/Coverage Audit, Stockpile & Change Detectors, Grounded Assistant)."""
import json
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from ai_intelligence import (
    ai_capabilities,
    analyze_project_images_and_coverage,
    answer_project_question,
    detect_dem_change_clusters,
    detect_stockpiles_from_dem,
)
from db import db
from security import client_ip, log_audit

ai_bp = Blueprint("ai_bp", __name__)


def _uid():
    return session.get("user_id")


def _owns(conn, project_id: int) -> bool:
    uid = _uid()
    if uid is None:
        return False
    return conn.execute("SELECT 1 FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone() is not None


@ai_bp.route("/ai")
@ai_bp.route("/ai/<int:project_id>")
def ai_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC", (uid,)
        ).fetchall()
        selected = None
        analyses = []
        messages = []
        dems = []
        if project_id is not None:
            selected = conn.execute("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, uid)).fetchone()
            if selected is None:
                return "Project Not Found", 404
            analyses = [
                {**dict(r), "results": json.loads(r["results_json"] or "{}")}
                for r in conn.execute("SELECT * FROM ai_analyses WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()
            ]
            messages = [
                {**dict(r), "sources": json.loads(r["sources_json"] or "[]")}
                for r in conn.execute("SELECT * FROM ai_assistant_messages WHERE project_id=? ORDER BY id ASC LIMIT 60", (project_id,)).fetchall()
            ]
            dems = [dict(r) for r in conn.execute(
                "SELECT id, asset_type, name FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC",
                (project_id,),
            ).fetchall()]
    return render_template(
        "ai.html",
        projects=projects,
        selected_project=selected,
        analyses=analyses,
        messages=messages,
        dems=dems,
        ai_caps=ai_capabilities(),
    )


@ai_bp.route("/api/ai/capabilities")
def api_ai_caps():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return jsonify({"ok": True, "capabilities": ai_capabilities()})


@ai_bp.route("/api/projects/<int:project_id>/ai/analyses")
def api_ai_analyses(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute("SELECT * FROM ai_analyses WHERE project_id=? ORDER BY id DESC", (project_id,)).fetchall()
    return jsonify({
        "ok": True,
        "analyses": [
            {
                **dict(r),
                "results": json.loads(r["results_json"] or "{}"),
                "geojson": json.loads(r["geojson_output"]) if r["geojson_output"] else None,
            }
            for r in rows
        ],
    })


@ai_bp.route("/api/projects/<int:project_id>/ai/analyses/<int:analysis_id>/review", methods=["PATCH", "POST"])
def api_ai_review(project_id, analysis_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    decision = str(data.get("reviewed_status", "")).strip().lower()
    if decision not in ("pending", "approved", "rejected"):
        return jsonify({"ok": False, "message": "reviewed_status must be pending, approved, or rejected."}), 400
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        conn.execute(
            "UPDATE ai_analyses SET reviewed_status=?, reviewed_by=? WHERE id=? AND project_id=?",
            (decision, _uid(), analysis_id, project_id),
        )
    return jsonify({"ok": True, "reviewed_status": decision})


@ai_bp.route("/api/projects/<int:project_id>/ai/image-audit", methods=["POST"])
def api_ai_image_audit(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        imgs = [dict(r) for r in conn.execute("SELECT * FROM project_images WHERE project_id=?", (project_id,)).fetchall()]
        res = analyze_project_images_and_coverage(imgs)
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, status, model_name, confidence_note,
                limitations, results_json, created_by
            )
            VALUES (?, 'image_quality', 'completed', 'CV+EXIF Heuristic Auditor',
                    'Deterministic image sharpness, exposure & GPS spacing metrics',
                    ?, ?, ?)
            """,
            (project_id, res["limitations"], json.dumps(res), _uid()),
        )
        aid = int(cur.lastrowid)
    log_audit(_uid(), "ai.image_audit", "analysis", aid, {"project_id": project_id}, client_ip())
    return jsonify({"ok": True, "analysis_id": aid, "results": res}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/detect-stockpiles", methods=["POST"])
def api_ai_detect_stockpiles(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    asset_id = data.get("asset_id")
    min_h = float(data.get("min_height_m", 1.0))
    min_a = float(data.get("min_area_sqm", 10.0))
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if asset_id:
            dem = conn.execute(
                "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')", (asset_id, project_id)
            ).fetchone()
        else:
            dem = conn.execute(
                "SELECT * FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC LIMIT 1", (project_id,)
            ).fetchone()
    if dem is None or not Path(dem["file_path"]).is_file():
        return jsonify({"ok": False, "message": "No DSM/DTM elevation model available for stockpile detection."}), 404
    try:
        summary, fc = detect_stockpiles_from_dem(Path(dem["file_path"]), min_height_m=min_h, min_area_sqm=min_a)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, source_asset_id, status, model_name,
                confidence_note, limitations, results_json, geojson_output, created_by
            )
            VALUES (?, 'stockpile', ?, 'completed', 'DEM Morphological Detector',
                    'Heuristic prominence confidence — manual verification required',
                    ?, ?, ?, ?)
            """,
            (project_id, dem["id"], summary["limitations"], json.dumps(summary), json.dumps(fc), _uid()),
        )
        aid = int(cur.lastrowid)
    return jsonify({"ok": True, "analysis_id": aid, "results": summary, "geojson": fc}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/detect-changes", methods=["POST"])
def api_ai_detect_changes(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    base_id = data.get("base_asset_id")
    cmp_id = data.get("compare_asset_id")
    thr = float(data.get("threshold_m", 0.5))
    min_a = float(data.get("min_area_sqm", 5.0))
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        b = conn.execute("SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')", (base_id, project_id)).fetchone()
        c = conn.execute("SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type IN ('dsm','dtm')", (cmp_id, project_id)).fetchone()
    if not b or not c:
        return jsonify({"ok": False, "message": "Both base and compare DEM assets must belong to this project."}), 404
    try:
        summary, fc = detect_dem_change_clusters(Path(b["file_path"]), Path(c["file_path"]), threshold_m=thr, min_area_sqm=min_a)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, source_asset_id, status, model_name,
                confidence_note, limitations, results_json, geojson_output, created_by
            )
            VALUES (?, 'change_detection', ?, 'completed', 'Aligned DEM Change Cluster Detector',
                    'Connected elevation delta polygons — manual review required',
                    ?, ?, ?, ?)
            """,
            (project_id, c["id"], summary["limitations"], json.dumps(summary), json.dumps(fc), _uid()),
        )
        aid = int(cur.lastrowid)
    return jsonify({"ok": True, "analysis_id": aid, "results": summary, "geojson": fc}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/detect-ml", methods=["POST"])
def api_ai_detect_ml(project_id):
    """Honest ML object-detection endpoint (buildings/roads) — requires local ONNX/PyTorch weights."""
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    caps = ai_capabilities()
    if not caps["available_analyzers"]["ml_object_detection"]:
        return jsonify({
            "ok": False,
            "status": "model_unavailable",
            "message": (
                "No local ONNX/PyTorch object-detection weights or runtime found. "
                "Install `onnxruntime` (or `torch`) and place trained `.onnx`/`.pt` weights in "
                f"'{caps['models_dir']}' to run building footprint or road extraction."
            ),
            "capabilities": caps,
        }), 503
    return jsonify({"ok": False, "status": "not_configured", "message": "Select a specific trained model weight to invoke."}), 400


@ai_bp.route("/api/projects/<int:project_id>/ai/assistant", methods=["GET", "POST"])
def api_ai_assistant(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                "SELECT id, role, content, sources_json, created_at FROM ai_assistant_messages WHERE project_id=? ORDER BY id ASC LIMIT 100",
                (project_id,),
            ).fetchall()
            return jsonify({
                "ok": True,
                "messages": [{**dict(r), "sources": json.loads(r["sources_json"] or "[]")} for r in rows],
            })

        data = request.get_json(silent=True) or {}
        question = str(data.get("question", "")).strip()[:1000]
        if not question:
            return jsonify({"ok": False, "message": "Question is required."}), 400
        conn.execute(
            "INSERT INTO ai_assistant_messages (project_id, user_id, role, content, sources_json) VALUES (?, ?, 'user', ?, '[]')",
            (project_id, _uid(), question),
        )
        resp = answer_project_question(conn, project_id, question)
        conn.execute(
            "INSERT INTO ai_assistant_messages (project_id, user_id, role, content, sources_json) VALUES (?, ?, 'assistant', ?, ?)",
            (project_id, _uid(), resp["answer"], json.dumps(resp["sources"])),
        )
    return jsonify({"ok": True, "answer": resp["answer"], "sources": resp["sources"]})

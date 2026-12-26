"""Phase 6 Blueprint: AI Intelligence (Quality/Coverage Audit, Stockpile & Change Detectors, Grounded Assistant)."""
import json
import uuid
from io import BytesIO
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.utils import secure_filename

import config
from ai_intelligence import (
    _models_dir,
    ai_capabilities,
    analyze_project_images_and_coverage,
    answer_project_question,
    detect_dem_change_clusters,
    detect_stockpiles_from_dem,
    detect_vegetation_rgb_exg,
    inspect_onnx_model,
    list_installed_models,
    run_onnx_inference,
    run_onnx_tiled_geotiff_inference,
)
from db import db
from gis_io import export_feature_collection
from security import client_ip, log_audit, safe_child_path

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
        orthos = []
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
            orthos = [dict(r) for r in conn.execute(
                "SELECT id, name, width, height, gsd_cm, crs, tiles_url, bounds_json FROM project_assets WHERE project_id=? AND asset_type='orthomosaic' ORDER BY id DESC",
                (project_id,),
            ).fetchall()]
            for o in orthos:
                o["bounds"] = json.loads(o["bounds_json"]) if o.get("bounds_json") else None
            images = [dict(r) for r in conn.execute(
                "SELECT id, image_name, original_name, storage_backend FROM project_images WHERE project_id=? ORDER BY id DESC LIMIT 50",
                (project_id,),
            ).fetchall()]
    overlay_layers = []
    seen_cats = set()
    for a in analyses:
        t = a.get("analysis_type")
        b = (a.get("results") or {}).get("bounds_wgs84")
        if t in ("ai_building", "ai_road", "ai_vegetation") and b and t not in seen_cats:
            seen_cats.add(t)
            overlay_layers.append({
                "id": int(a["id"]),
                "analysis_type": t,
                "bounds_wgs84": b,
                "model_name": a.get("model_name") or "",
            })
    return render_template(
        "ai.html",
        projects=projects,
        selected_project=selected,
        analyses=analyses,
        overlay_layers=overlay_layers,
        messages=messages,
        dems=dems,
        orthos=orthos,
        images=images if selected else [],
        models=list_installed_models(),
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


@ai_bp.route("/api/ai/models", methods=["GET"])
def api_ai_models():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return jsonify({"ok": True, "models": list_installed_models(), "models_dir": str(_models_dir())})


@ai_bp.route("/api/ai/models/upload", methods=["POST"])
def api_ai_model_upload():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    f = request.files.get("model")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a trained .onnx model file."}), 400
    clean = secure_filename(f.filename)
    if not clean.lower().endswith(".onnx"):
        return jsonify({"ok": False, "message": "Only .onnx model files can be validated & uploaded here."}), 400
    models_dir = _models_dir()
    tmp_path = models_dir / f".upload_{uuid.uuid4().hex}.onnx"
    f.save(tmp_path)
    try:
        info = inspect_onnx_model(tmp_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"Invalid ONNX model: {exc}"}), 400
    dest = models_dir / clean
    tmp_path.replace(dest)
    log_audit(_uid(), "ai.model_upload", "model", clean, {"inputs": info["inputs"]}, client_ip())
    return jsonify({"ok": True, "name": clean, "info": info}), 201


@ai_bp.route("/api/ai/models/<filename>", methods=["DELETE"])
def api_ai_model_delete(filename):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    clean = secure_filename(filename)
    target = safe_child_path(_models_dir(), clean)
    if not target or not target.is_file():
        return jsonify({"ok": False, "message": "Model not found."}), 404
    target.unlink()
    return jsonify({"ok": True})


@ai_bp.route("/api/projects/<int:project_id>/ai/detect-ml", methods=["POST"])
def api_ai_detect_ml(project_id):
    """Run real local ONNX Runtime inference on an uploaded project image."""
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
                "No trained ONNX/PyTorch model weights installed yet. "
                f"Upload a `.onnx` model via the Model Registry (stored in '{caps['models_dir']}') to run real inference."
            ),
            "capabilities": caps,
        }), 503

    data = request.get_json(silent=True) or {}
    model_name = secure_filename(str(data.get("model_name") or ""))
    image_id = data.get("image_id")
    if not model_name:
        onnx_models = [m["name"] for m in list_installed_models() if m["format"] == "onnx" and m["loadable"]]
        if not onnx_models:
            return jsonify({"ok": False, "status": "model_unavailable", "message": "No loadable .onnx model found."}), 503
        model_name = onnx_models[0]

    model_path = safe_child_path(_models_dir(), model_name)
    if not model_path or not model_path.is_file():
        return jsonify({"ok": False, "message": f"Model '{model_name}' not found."}), 404

    with db() as conn:
        if image_id:
            img_row = conn.execute(
                "SELECT * FROM project_images WHERE id=? AND project_id=?", (image_id, project_id)
            ).fetchone()
        else:
            img_row = conn.execute(
                "SELECT * FROM project_images WHERE project_id=? ORDER BY id DESC LIMIT 1", (project_id,)
            ).fetchone()
    if img_row is None:
        return jsonify({"ok": False, "message": "Upload at least one image before running ML inference."}), 400
    img_base = (
        config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}"
        if img_row["storage_backend"] in ("private", "s3")
        else config.UPLOAD_FOLDER / f"project_{project_id}"
    )
    img_path = img_base / img_row["image_name"]
    if not img_path.is_file() and img_row["storage_backend"] == "s3":
        try:
            from storage_backend import _project_key, get_storage_backend
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(get_storage_backend().get_bytes(_project_key(project_id, "uploads", img_row["image_name"])))
        except Exception:
            pass
    try:
        res = run_onnx_inference(model_path, img_path)
    except Exception as exc:
        return jsonify({"ok": False, "message": f"ONNX inference failed: {exc}"}), 400

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, status, model_name, confidence_note,
                limitations, results_json, created_by
            )
            VALUES (?, 'ml_inference', 'completed', ?, 'Real ONNX Runtime CPU inference output', ?, ?, ?)
            """,
            (project_id, model_name, res["limitations"], json.dumps(res), _uid()),
        )
        aid = int(cur.lastrowid)
    return jsonify({"ok": True, "analysis_id": aid, "results": res}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/detect-ml-ortho", methods=["POST"])
def api_ai_detect_ml_ortho(project_id):
    """Run real tile-based ONNX inference across a project's georeferenced orthomosaic GeoTIFF."""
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
                "No trained ONNX segmentation model weights installed in storage/models/. "
                "Upload a license-cleared .onnx model via /ai to run tiled orthomosaic detection."
            ),
            "capabilities": caps,
        }), 503

    data = request.get_json(silent=True) or {}
    model_name = secure_filename(str(data.get("model_name") or ""))
    if not model_name:
        onnx_models = [m["name"] for m in list_installed_models() if m["format"] == "onnx" and m["loadable"]]
        if not onnx_models:
            return jsonify({"ok": False, "status": "model_unavailable", "message": "No loadable .onnx model found."}), 503
        model_name = onnx_models[0]
    model_path = safe_child_path(_models_dir(), model_name)
    if not model_path or not model_path.is_file():
        return jsonify({"ok": False, "message": f"Model '{model_name}' not found."}), 404

    with db() as conn:
        ortho = conn.execute(
            "SELECT * FROM project_assets WHERE project_id=? AND asset_type='orthomosaic' ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    if ortho is None or not Path(ortho["file_path"]).is_file():
        return jsonify({"ok": False, "message": "No georeferenced orthomosaic GeoTIFF available for this project."}), 404

    from ai_intelligence import run_onnx_tiled_geotiff_inference
    try:
        summary, fc = run_onnx_tiled_geotiff_inference(
            model_path,
            Path(ortho["file_path"]),
            threshold=float(data.get("threshold", 0.5)),
            min_area_sqm=float(data.get("min_area_sqm", 4.0)),
            max_tiles=min(256, max(1, int(data.get("max_tiles", 64)))),
        )
    except Exception as exc:
        return jsonify({"ok": False, "message": f"Tiled ONNX inference failed: {exc}"}), 400

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, source_asset_id, status, model_name,
                confidence_note, limitations, results_json, geojson_output, created_by
            )
            VALUES (?, 'ml_ortho_segmentation', ?, 'completed', ?,
                    'Real tiled ONNX Runtime inference — human review required',
                    ?, ?, ?, ?)
            """,
            (project_id, ortho["id"], model_name, summary["limitations"], json.dumps(summary), json.dumps(fc), _uid()),
        )
        aid = int(cur.lastrowid)
    return jsonify({"ok": True, "analysis_id": aid, "results": summary, "geojson": fc}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/detect/<category>", methods=["POST"])
def api_ai_detect_category(project_id, category):
    """Run real category-specific orthomosaic detection: building, road, or vegetation."""
    category = (category or "").strip().lower()
    if category not in ("building", "road", "vegetation"):
        return jsonify({"ok": False, "message": "Category must be building, road, or vegetation."}), 400
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401

    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        # Guard against heavy simultaneous inference while photogrammetry runs on 16 GB host
        active_row = conn.execute(
            "SELECT COUNT(*) FROM processing_tasks WHERE status IN ('Preparing','Running','Post-Processing')"
        ).fetchone()
        active_cnt = int(active_row[0]) if active_row else 0

    data = request.get_json(silent=True) or {}
    if active_cnt > 0 and not bool(data.get("force")):
        return jsonify({
            "ok": False,
            "status": "busy",
            "message": f"{active_cnt} photogrammetry task(s) are currently running. Wait for completion before running heavy AI detection on a 16 GB host.",
        }), 409

    asset_id = data.get("asset_id")
    with db() as conn:
        if asset_id:
            ortho = conn.execute(
                "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type='orthomosaic'",
                (int(asset_id), project_id),
            ).fetchone()
        else:
            ortho = conn.execute(
                "SELECT * FROM project_assets WHERE project_id=? AND asset_type='orthomosaic' ORDER BY id DESC LIMIT 1",
                (project_id,),
            ).fetchone()
    if ortho is None or not Path(ortho["file_path"]).is_file():
        return jsonify({"ok": False, "message": "No georeferenced orthomosaic GeoTIFF available for this project."}), 404

    model_name = str(data.get("model_name") or "").strip()
    threshold = float(data.get("threshold", 0.12 if (category == "vegetation" and model_name == "builtin_exg") else 0.5))
    min_area = float(data.get("min_area_sqm", 6.0))
    max_dim = min(3072, max(512, int(data.get("max_dim", 1536))))
    overlap_px = min(256, max(16, int(data.get("overlap_px", 64))))
    max_tiles = min(128, max(1, int(data.get("max_tiles", 64))))

    ov_dir = config.ASSETS_ROOT / f"project_{project_id}" / "ai_overlays"
    ov_dir.mkdir(parents=True, exist_ok=True)
    ov_tmp = ov_dir / f".ov_{uuid.uuid4().hex}.png"

    try:
        if category == "vegetation" and model_name == "builtin_exg":
            summary, fc = detect_vegetation_rgb_exg(
                Path(ortho["file_path"]),
                threshold=threshold,
                min_area_sqm=min_area,
                max_dim=max_dim,
                overlay_path=ov_tmp,
            )
        else:
            clean_m = secure_filename(model_name)
            if not clean_m:
                # Pick first loadable model matching category
                cands = [m["name"] for m in list_installed_models() if m["loadable"] and m.get("category") == category]
                if not cands:
                    return jsonify({
                        "ok": False,
                        "status": "model_unavailable",
                        "message": f"No loadable ONNX model installed for '{category}'. Upload a license-cleared .onnx model in the Model Registry.",
                    }), 503
                clean_m = cands[0]
            model_path = safe_child_path(_models_dir(), clean_m)
            if not model_path or not model_path.is_file():
                return jsonify({"ok": False, "message": f"Model '{clean_m}' not found."}), 404
            summary, fc = run_onnx_tiled_geotiff_inference(
                model_path,
                Path(ortho["file_path"]),
                category=category,
                threshold=threshold,
                min_area_sqm=min_area,
                max_tiles=max_tiles,
                overlap_px=overlap_px,
                max_dim=max_dim,
                overlay_path=ov_tmp,
            )
    except Exception as exc:
        ov_tmp.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"{category.title()} detection failed: {exc}"}), 400

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_analyses (
                project_id, analysis_type, source_asset_id, status, model_name,
                confidence_note, limitations, results_json, geojson_output, created_by
            )
            VALUES (?, ?, ?, 'completed', ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                f"ai_{category}",
                ortho["id"],
                summary["model_name"],
                f"Mean confidence {summary.get('mean_confidence', 0)} — human review required",
                summary["limitations"],
                json.dumps(summary),
                json.dumps(fc),
                _uid(),
            ),
        )
        aid = int(cur.lastrowid)

    final_ov = ov_dir / f"analysis_{aid}.png"
    if ov_tmp.is_file():
        ov_tmp.replace(final_ov)
    log_audit(_uid(), f"ai.detect_{category}", "analysis", aid, {"model": summary["model_name"], "count": summary["detection_count"]}, client_ip())
    return jsonify({"ok": True, "analysis_id": aid, "results": summary, "geojson": fc}), 201


@ai_bp.route("/api/projects/<int:project_id>/ai/analyses/<int:analysis_id>/overlay.png")
def api_ai_analysis_overlay(project_id, analysis_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    p = config.ASSETS_ROOT / f"project_{project_id}" / "ai_overlays" / f"analysis_{analysis_id}.png"
    if not p.is_file():
        return jsonify({"ok": False, "message": "Overlay image not found."}), 404
    return send_file(p, mimetype="image/png", max_age=3600)


@ai_bp.route("/api/projects/<int:project_id>/ai/analyses/<int:analysis_id>/export/<fmt>")
def api_ai_analysis_export(project_id, analysis_id, fmt):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        row = conn.execute(
            "SELECT analysis_type, geojson_output FROM ai_analyses WHERE id=? AND project_id=?",
            (analysis_id, project_id),
        ).fetchone()
    if row is None or not row["geojson_output"]:
        return jsonify({"ok": False, "message": "No GeoJSON detections available for this analysis."}), 404
    fc = json.loads(row["geojson_output"])
    try:
        payload, mime, fname = export_feature_collection(fc, fmt, name=f"project_{project_id}_{row['analysis_type']}_{analysis_id}")
        return send_file(BytesIO(payload), as_attachment=True, download_name=fname, mimetype=mime)
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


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

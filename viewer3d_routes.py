"""Phase 3 Blueprint: Photogrammetric 3D Textured Mesh & Dense Point Cloud Viewers + APIs."""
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
from mesh_processor import (
    SUPPORTED_MESH_EXTS,
    arrays_to_glb_bytes,
    convert_mesh_file,
    inspect_mesh_file,
    load_mesh_arrays,
)
from pointcloud_processor import (
    SUPPORTED_PC_EXTS,
    convert_pointcloud_file,
    inspect_pointcloud,
    pack_point_stream_binary,
    read_point_sample,
)
from security import client_ip, log_audit

viewer3d_bp = Blueprint("viewer3d_bp", __name__)


def _uid():
    return session.get("user_id")


def _owns_project(conn, project_id: int) -> bool:
    uid = _uid()
    if uid is None:
        return False
    return conn.execute(
        "SELECT 1 FROM projects WHERE id=? AND owner_id=?", (project_id, uid)
    ).fetchone() is not None


def _get_asset(conn, project_id: int, asset_id: int, asset_type: str):
    if not _owns_project(conn, project_id):
        return None, "Project not found."
    row = conn.execute(
        "SELECT * FROM project_assets WHERE id=? AND project_id=? AND asset_type=?",
        (asset_id, project_id, asset_type),
    ).fetchone()
    if row is None:
        return None, f"{asset_type} asset not found."
    p = Path(row["file_path"])
    if not p.is_file():
        return None, "Asset file missing from storage."
    return dict(row), ""


# ============================================================ HTML PAGES
@viewer3d_bp.route("/3d-models")
@viewer3d_bp.route("/3d-models/<int:project_id>")
def models_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC",
            (uid,),
        ).fetchall()
        selected = None
        meshes = []
        if project_id is not None:
            selected = conn.execute(
                "SELECT id, project_name, location FROM projects WHERE id=? AND owner_id=?",
                (project_id, uid),
            ).fetchone()
            if selected is None:
                return "Project Not Found", 404
            meshes = [
                {**dict(r), "stats": json.loads(r["stats_json"]) if r["stats_json"] else None}
                for r in conn.execute(
                    "SELECT * FROM project_assets WHERE project_id=? AND asset_type='mesh' ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
    return render_template("mesh_viewer.html", projects=projects, selected_project=selected, meshes=meshes)


@viewer3d_bp.route("/point-clouds")
@viewer3d_bp.route("/point-clouds/<int:project_id>")
def pointclouds_page(project_id=None):
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC",
            (uid,),
        ).fetchall()
        selected = None
        pcs = []
        if project_id is not None:
            selected = conn.execute(
                "SELECT id, project_name, location FROM projects WHERE id=? AND owner_id=?",
                (project_id, uid),
            ).fetchone()
            if selected is None:
                return "Project Not Found", 404
            pcs = [
                {**dict(r), "stats": json.loads(r["stats_json"]) if r["stats_json"] else None}
                for r in conn.execute(
                    "SELECT * FROM project_assets WHERE project_id=? AND asset_type='point_cloud' ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
    return render_template("pointcloud_viewer.html", projects=projects, selected_project=selected, pointclouds=pcs)


# ============================================================ 3D MESH APIs
@viewer3d_bp.route("/api/projects/<int:project_id>/meshes")
def api_meshes_list(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            "SELECT * FROM project_assets WHERE project_id=? AND asset_type='mesh' ORDER BY id DESC",
            (project_id,),
        ).fetchall()
    return jsonify({
        "ok": True,
        "meshes": [
            {
                "id": r["id"], "name": r["name"], "file_size": r["file_size"],
                "mime_type": r["mime_type"], "ext": Path(r["file_path"]).suffix.lower().lstrip("."),
                "stats": json.loads(r["stats_json"]) if r["stats_json"] else None,
                "created_at": r["created_at"],
            }
            for r in rows
        ],
    })


@viewer3d_bp.route("/api/projects/<int:project_id>/meshes/import", methods=["POST"])
def api_meshes_import(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    f = request.files.get("mesh")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a .obj, .ply, .glb, or .gltf mesh file."}), 400
    clean = secure_filename(f.filename)
    ext = Path(clean).suffix.lower()
    if ext not in SUPPORTED_MESH_EXTS:
        return jsonify({"ok": False, "message": f"Unsupported mesh format '{ext}'."}), 400

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "meshes"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = out_dir / f".mesh_{uuid.uuid4().hex}{ext}"
    f.save(tmp_path)
    try:
        stats = inspect_mesh_file(tmp_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"Invalid mesh file: {exc}"}), 400

    dest = out_dir / f"{Path(clean).stem[:60]}_{uuid.uuid4().hex[:6]}{ext}"
    tmp_path.replace(dest)
    mime_map = {".obj": "text/plain", ".ply": "application/octet-stream", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json"}
    name = (request.form.get("name") or Path(clean).stem or "3D Mesh").strip()[:120]
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO project_assets (project_id, task_id, asset_type, name, file_path, file_size, mime_type, stats_json)
            VALUES (?, NULL, 'mesh', ?, ?, ?, ?, ?)
            """,
            (project_id, name, str(dest), int(dest.stat().st_size), mime_map.get(ext, "application/octet-stream"), json.dumps(stats)),
        )
        aid = int(cur.lastrowid)
    log_audit(_uid(), "mesh.import", "asset", aid, {"ext": ext}, client_ip())
    return jsonify({"ok": True, "asset_id": aid, "stats": stats}), 201


@viewer3d_bp.route("/api/projects/<int:project_id>/meshes/<int:asset_id>/stats")
def api_mesh_stats(project_id, asset_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "mesh")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        return jsonify({"ok": True, "asset_id": asset_id, "name": asset["name"], "stats": inspect_mesh_file(Path(asset["file_path"]))})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@viewer3d_bp.route("/api/projects/<int:project_id>/meshes/<int:asset_id>/data")
def api_mesh_data(project_id, asset_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "mesh")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    p = Path(asset["file_path"])
    return send_file(p, mimetype=asset["mime_type"] or "application/octet-stream")


@viewer3d_bp.route("/api/projects/<int:project_id>/meshes/<int:asset_id>/preview")
def api_mesh_preview(project_id, asset_id):
    """Stream compact centered Float32 vertex/normal/index arrays for fast offline WebGL rendering."""
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "mesh")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    p = Path(asset["file_path"])
    try:
        ext = p.suffix.lower()
        if ext in (".obj", ".ply"):
            v, f, n = load_mesh_arrays(p)
            glb = arrays_to_glb_bytes(v, f, n, name=asset["name"])
            return Response(glb, mimetype="model/gltf-binary")
        if ext == ".glb":
            return send_file(p, mimetype="model/gltf-binary")
        return jsonify({"ok": False, "message": f"GLTF preview requires direct asset download for '{p.name}'."}), 400
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@viewer3d_bp.route("/api/projects/<int:project_id>/meshes/<int:asset_id>/export/<fmt>")
def api_mesh_export(project_id, asset_id, fmt):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "mesh")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        data, mime, fname = convert_mesh_file(Path(asset["file_path"]), fmt)
        return send_file(BytesIO(data), as_attachment=True, download_name=fname, mimetype=mime)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


# ============================================================ POINT CLOUD APIs
@viewer3d_bp.route("/api/projects/<int:project_id>/pointclouds")
def api_pc_list(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            "SELECT * FROM project_assets WHERE project_id=? AND asset_type='point_cloud' ORDER BY id DESC",
            (project_id,),
        ).fetchall()
    return jsonify({
        "ok": True,
        "pointclouds": [
            {
                "id": r["id"], "name": r["name"], "file_size": r["file_size"],
                "ext": Path(r["file_path"]).suffix.lower().lstrip("."),
                "crs": r["crs"],
                "stats": json.loads(r["stats_json"]) if r["stats_json"] else None,
                "created_at": r["created_at"],
            }
            for r in rows
        ],
    })


@viewer3d_bp.route("/api/projects/<int:project_id>/pointclouds/import", methods=["POST"])
def api_pc_import(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if not _owns_project(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    f = request.files.get("pointcloud")
    if not f or not f.filename:
        return jsonify({"ok": False, "message": "Choose a .las, .laz, .ply, or .xyz point cloud file."}), 400
    clean = secure_filename(f.filename)
    ext = Path(clean).suffix.lower()
    if ext not in SUPPORTED_PC_EXTS:
        return jsonify({"ok": False, "message": f"Unsupported point cloud format '{ext}'."}), 400

    out_dir = config.ASSETS_ROOT / f"project_{project_id}" / "pointclouds"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = out_dir / f".pc_{uuid.uuid4().hex}{ext}"
    f.save(tmp_path)
    try:
        stats = inspect_pointcloud(tmp_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"Invalid point cloud file: {exc}"}), 400

    dest = out_dir / f"{Path(clean).stem[:60]}_{uuid.uuid4().hex[:6]}{ext}"
    tmp_path.replace(dest)
    name = (request.form.get("name") or Path(clean).stem or "Point Cloud").strip()[:120]
    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO project_assets (project_id, task_id, asset_type, name, file_path, file_size, mime_type, crs, stats_json)
            VALUES (?, NULL, 'point_cloud', ?, ?, ?, 'application/octet-stream', ?, ?)
            """,
            (project_id, name, str(dest), int(dest.stat().st_size), stats.get("crs"), json.dumps(stats)),
        )
        aid = int(cur.lastrowid)
    log_audit(_uid(), "pointcloud.import", "asset", aid, {"ext": ext, "points": stats.get("point_count")}, client_ip())
    return jsonify({"ok": True, "asset_id": aid, "stats": stats}), 201


@viewer3d_bp.route("/api/projects/<int:project_id>/pointclouds/<int:asset_id>/stats")
def api_pc_stats(project_id, asset_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "point_cloud")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        return jsonify({"ok": True, "asset_id": asset_id, "name": asset["name"], "stats": inspect_pointcloud(Path(asset["file_path"]))})
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@viewer3d_bp.route("/api/projects/<int:project_id>/pointclouds/<int:asset_id>/stream")
def api_pc_stream(project_id, asset_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "point_cloud")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404

    max_points = request.args.get("max_points", 50000, type=int)
    fmt = request.args.get("format", "bin").strip().lower()
    bbox_keys = ("minx", "miny", "minz", "maxx", "maxy", "maxz")
    bbox_clip = None
    if all(request.args.get(k) is not None for k in bbox_keys):
        try:
            bbox_clip = tuple(float(request.args.get(k)) for k in bbox_keys)
        except ValueError:
            return jsonify({"ok": False, "message": "Invalid clipping box values."}), 400

    try:
        hdr, sample = read_point_sample(Path(asset["file_path"]), max_points=max_points, bbox_clip=bbox_clip)
        if fmt == "json":
            return jsonify({
                "ok": True,
                "count": int(len(sample["positions"])),
                "total_points": int(hdr["point_count"]),
                "stride": int(sample["stride"]),
                "has_rgb": bool(sample["has_rgb"]),
                "crs": hdr.get("crs"),
                "bounds": hdr["bounds"],
                "points": sample["positions"].round(4).tolist(),
                "colors": sample["colors"].tolist(),
                "classifications": sample["classifications"].tolist(),
            })
        blob = pack_point_stream_binary(hdr, sample)
        return Response(blob, mimetype="application/octet-stream")
    except RuntimeError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 503
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400


@viewer3d_bp.route("/api/projects/<int:project_id>/pointclouds/<int:asset_id>/export/<fmt>")
def api_pc_export(project_id, asset_id, fmt):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        asset, err = _get_asset(conn, project_id, asset_id, "point_cloud")
    if not asset:
        return jsonify({"ok": False, "message": err}), 404
    try:
        data, mime, fname = convert_pointcloud_file(Path(asset["file_path"]), fmt)
        return send_file(BytesIO(data), as_attachment=True, download_name=fname, mimetype=mime)
    except Exception as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400

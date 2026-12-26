"""AeroMap AI — Flask application (Phase 1 upgraded core photogrammetry & GIS foundation)."""
import hashlib
import hmac
import json
import mimetypes
import os
import shutil
import sqlite3
import time
import uuid
from functools import wraps
from io import BytesIO
from pathlib import Path

from flask import (
    Flask, Response, abort, jsonify, redirect, render_template, request,
    send_file, send_from_directory, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import config
from db import db, init_db
from drone_live import get_hub
from geo_utils import compute_geodesic_area_and_perimeter, compute_points_bounds
from image_metadata import inspect_image_full
from nodeodm_client import NodeODMClient, NodeODMError, validate_nodeodm_url
from odm_processor import check_docker_odm_status, dataset_dir
from pipeline import is_running, start_processing, start_tiles_only
from processing_config import PRESETS, public_catalog
from rbac import has_permission
from storage_backend import _project_key, get_storage_backend
from raster_processor import capabilities, generate_dem_tiles, inspect_geotiff
from security import (
    apply_security_headers,
    client_ip,
    csrf_error_response,
    get_csrf_token,
    log_audit,
    rate_limiter,
    safe_child_path,
    validate_csrf,
)
from task_queue import register_raster_asset, task_queue
from gis_routes import gis_bp
from terrain_analysis import compute_terrain_summary, read_dem_grid
from viewer3d_routes import viewer3d_bp
from survey_routes import survey_bp
from admin_routes import admin_bp
from ai_routes import ai_bp
from phase7_routes import lookup_user_by_api_token, phase7_bp

# ==========================================
# FLASK CONFIGURATION
# ==========================================
app = Flask(__name__)
app.config["SECRET_KEY"] = config.SECRET_KEY
app.config["UPLOAD_FOLDER"] = str(config.UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = config.COOKIE_SECURE

config.ensure_runtime_dirs()
init_db()
if os.environ.get("STORAGE_BACKEND", "local").strip().lower() in ("s3", "minio"):
    get_storage_backend().ensure_bucket()

app.jinja_env.globals["csrf_token"] = get_csrf_token
app.jinja_env.globals["app_caps"] = capabilities
app.register_blueprint(gis_bp)
app.register_blueprint(viewer3d_bp)
app.register_blueprint(survey_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(ai_bp)
app.register_blueprint(phase7_bp)


_MUTATING_ENDPOINT_PERMS = {
    "projects": "projects.create",
    "duplicate_project": "projects.create",
    "edit_project": "projects.edit",
    "archive_project": "projects.edit",
    "delete_project": "projects.delete",
    "upload": "images.upload",
    "api_upload_init": "images.upload",
    "api_upload_chunk": "images.upload",
    "api_upload_complete": "images.upload",
    "delete_project_image": "images.upload",
    "generate_orthomosaic": "tasks.manage",
    "api_project_tasks": "tasks.manage",
    "api_task_cancel": "tasks.manage",
    "api_task_retry": "tasks.manage",
    "api_tasks_recover": "tasks.manage",
    "api_nodes": "nodes.manage",
    "api_node_check": "nodes.manage",
    "api_node_delete": "nodes.manage",
    "save_measurement": "gis.edit",
    "gis.api_measurements_create": "gis.edit",
    "gis.api_measurement_item": "gis.edit",
    "gis.api_annotations": "gis.edit",
    "gis.api_annotation_delete": "gis.edit",
    "gis.api_gis_layers": "gis.edit",
    "gis.api_gis_layer_delete": "gis.edit",
    "gis.api_terrain_contours": "gis.edit",
    "gis.api_basemaps_import": "nodes.manage",
    "gis.api_basemaps_delete": "nodes.manage",
    "survey_bp.api_gcp": "gcp.manage",
    "survey_bp.api_gcp_item": "gcp.manage",
    "survey_bp.api_gcp_import": "gcp.manage",
    "survey_bp.api_gcp_check_dem": "gcp.manage",
    "survey_bp.api_comparisons": "gis.edit",
    "survey_bp.api_comparison_delete": "gis.edit",
    "survey_bp.api_reports": "reports.generate",
    "survey_bp.api_report_delete": "reports.generate",
    "ai_bp.api_ai_image_audit": "gis.edit",
    "ai_bp.api_ai_detect_stockpiles": "gis.edit",
    "ai_bp.api_ai_detect_changes": "gis.edit",
    "ai_bp.api_ai_detect_ml": "gis.edit",
    "ai_bp.api_ai_detect_ml_ortho": "gis.edit",
    "ai_bp.api_ai_detect_category": "gis.edit",
    "ai_bp.api_ai_models_upload": "nodes.manage",
    "ai_bp.api_ai_models_delete": "nodes.manage",
    "phase7_bp.api_spectral": "gis.edit",
    "phase7_bp.api_thermal": "gis.edit",
    "phase7_bp.api_drone_flights_save": "drone.live",
    "drone_connect": "drone.live",
    "drone_disconnect": "drone.live",
}


@app.before_request
def _csrf_guard():
    if not validate_csrf():
        return csrf_error_response()
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and "user_id" in session:
        req_perm = _MUTATING_ENDPOINT_PERMS.get(request.endpoint)
        if req_perm and not has_permission(session.get("role"), req_perm):
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({"ok": False, "error": f"Insufficient permissions (requires '{req_perm}')."}), 403
            return f"Forbidden: requires '{req_perm}' permission.", 403


@app.after_request
def _security_headers(response):
    return apply_security_headers(response)


# ==========================================
# AUTHENTICATION & OWNERSHIP HELPERS
# ==========================================
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Authentication required."}), 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def owned_project_exists(conn, project_id: int) -> bool:
    uid = session["user_id"]
    org_id = session.get("organization_id")
    role = (session.get("role") or "").lower()
    if role == "super_admin":
        return conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is not None
    if org_id is not None:
        return conn.execute(
            """
            SELECT 1 FROM projects
            WHERE id=? AND (owner_id=? OR (COALESCE(shared_with_org,0)=1 AND organization_id=?))
            """,
            (project_id, uid, org_id),
        ).fetchone() is not None
    return conn.execute(
        "SELECT 1 FROM projects WHERE id=? AND owner_id=?",
        (project_id, uid),
    ).fetchone() is not None


def get_owned_project(conn, project_id: int):
    uid = session["user_id"]
    org_id = session.get("organization_id")
    role = (session.get("role") or "").lower()
    if role == "super_admin":
        return conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if org_id is not None:
        return conn.execute(
            """
            SELECT * FROM projects
            WHERE id=? AND (owner_id=? OR (COALESCE(shared_with_org,0)=1 AND organization_id=?))
            """,
            (project_id, uid, org_id),
        ).fetchone()
    return conn.execute(
        "SELECT * FROM projects WHERE id=? AND owner_id=?",
        (project_id, uid),
    ).fetchone()


def safe_upload_name(original_name: str) -> str | None:
    cleaned = secure_filename(original_name or "")
    suffix = os.path.splitext(cleaned)[1].lower()
    if not cleaned or suffix not in config.ALLOWED_IMAGE_EXTENSIONS:
        return None
    if suffix == ".jfif":
        suffix = ".jpg"
    stem = os.path.splitext(cleaned)[0][:80] or "image"
    return f"{stem}_{uuid.uuid4().hex[:10]}{suffix}"


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def _project_storage_bytes(project_id: int) -> int:
    return (
        _dir_size_bytes(config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}")
        + _dir_size_bytes(config.UPLOAD_FOLDER / f"project_{project_id}")
        + _dir_size_bytes(config.ORTHO_ROOT / f"project_{project_id}")
        + _dir_size_bytes(config.ASSETS_ROOT / f"project_{project_id}")
        + _dir_size_bytes(config.TILES_ROOT / f"project_{project_id}")
    )


def _store_and_index_image(conn, project_id: int, src_path: Path, original_name: str) -> dict:
    """Validate, inspect EXIF/quality, deduplicate by SHA-256, and save DB row for an image."""
    ok, err, info = inspect_image_full(src_path)
    if not ok:
        return {"ok": False, "original_name": original_name, "error": err}

    dup_row = conn.execute(
        """
        SELECT id FROM project_images
        WHERE project_id=? AND file_hash=?
        ORDER BY id ASC LIMIT 1
        """,
        (project_id, info["file_hash"]),
    ).fetchone()
    is_dup = 1 if dup_row else 0
    dup_of = int(dup_row["id"]) if dup_row else None

    backend_label = "private"
    storage = get_storage_backend()
    if storage.name == "s3":
        storage.put_file(
            _project_key(project_id, "uploads", src_path.name),
            src_path,
            content_type=info["mime_type"] or "application/octet-stream",
        )
        backend_label = "s3"

    cur = conn.execute(
        """
        INSERT INTO project_images (
            project_id, image_name, original_name, file_hash, file_size,
            width, height, mime_type, lat, lon, alt,
            camera_make, camera_model, focal_length, captured_at, exif_json,
            quality_score, blur_score, overexposed_pct, underexposed_pct,
            exposure_status, is_duplicate, duplicate_of_id, storage_backend
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id, src_path.name, (original_name or src_path.name)[:200],
            info["file_hash"], info["file_size"], info["width"], info["height"],
            info["mime_type"], info["lat"], info["lon"], info["alt"],
            info["camera_make"], info["camera_model"], info["focal_length"],
            info["captured_at"], info["exif_json"], info["quality_score"],
            info["blur_score"], info["overexposed_pct"], info["underexposed_pct"],
            info["exposure_status"], is_dup, dup_of, backend_label,
        ),
    )
    return {
        "ok": True,
        "id": int(cur.lastrowid),
        "image_name": src_path.name,
        "original_name": original_name,
        "file_size": info["file_size"],
        "width": info["width"],
        "height": info["height"],
        "has_gps": info["has_gps"],
        "lat": info["lat"],
        "lon": info["lon"],
        "quality_score": info["quality_score"],
        "exposure_status": info["exposure_status"],
        "is_duplicate": bool(is_dup),
    }


def load_ortho_info(project_id: int) -> dict | None:
    """Return primary orthomosaic tile metadata, preferring authenticated task assets."""
    with db() as conn:
        asset = conn.execute(
            """
            SELECT * FROM project_assets
            WHERE project_id=? AND asset_type='orthomosaic' AND tiles_url IS NOT NULL
            ORDER BY id DESC LIMIT 1
            """,
            (project_id,),
        ).fetchone()
    if asset and asset["bounds_json"]:
        return {
            "bounds": json.loads(asset["bounds_json"]),
            "min_zoom": asset["min_zoom"] or config.MIN_ZOOM,
            "max_zoom": asset["max_zoom"] or config.MAX_ZOOM,
            "tiles_url": asset["tiles_url"],
            "crs": asset["crs"],
            "gsd_cm": asset["gsd_cm"],
            "asset_id": asset["id"],
        }

    # Legacy fallback (served via authenticated /media/ortho-tiles/)
    info_path = config.ORTHO_ROOT / f"project_{project_id}" / "tiles" / "bounds.json"
    if not info_path.exists():
        return None
    info = json.loads(info_path.read_text(encoding="utf-8"))
    info["tiles_url"] = f"/media/ortho-tiles/{project_id}/{{z}}/{{x}}/{{y}}.png"
    return info


def load_project_layers(project_id: int) -> list[dict]:
    """Return all tiled raster layers (orthomosaic, DSM, DTM, hillshades) for a project."""
    layers = []
    with db() as conn:
        rows = conn.execute(
            """
            SELECT id, task_id, asset_type, name, crs, bounds_json, gsd_cm,
                   stats_json, tiles_url, min_zoom, max_zoom, created_at
            FROM project_assets
            WHERE project_id=? AND tiles_url IS NOT NULL
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()
    for r in rows:
        layers.append({
            "id": r["id"],
            "task_id": r["task_id"],
            "asset_type": r["asset_type"],
            "name": r["name"],
            "crs": r["crs"],
            "bounds": json.loads(r["bounds_json"]) if r["bounds_json"] else None,
            "gsd_cm": r["gsd_cm"],
            "stats": json.loads(r["stats_json"]) if r["stats_json"] else None,
            "tiles_url": r["tiles_url"],
            "min_zoom": r["min_zoom"] or config.MIN_ZOOM,
            "max_zoom": r["max_zoom"] or config.MAX_ZOOM,
            "created_at": r["created_at"],
        })
    if not any(l["asset_type"] == "orthomosaic" for l in layers):
        legacy = load_ortho_info(project_id)
        if legacy:
            layers.append({
                "id": None, "task_id": None, "asset_type": "orthomosaic",
                "name": "Orthomosaic", "crs": legacy.get("crs"),
                "bounds": legacy.get("bounds"), "gsd_cm": legacy.get("gsd_cm"),
                "stats": None, "tiles_url": legacy["tiles_url"],
                "min_zoom": legacy["min_zoom"], "max_zoom": legacy["max_zoom"],
                "created_at": None,
            })
    return layers


# ==========================================
# AUTHENTICATED PRIVATE MEDIA & TILES
# ==========================================
_FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    b'<rect width="32" height="32" rx="7" fill="#0ea5e9"/>'
    b'<text x="16" y="21" text-anchor="middle" font-family="sans-serif" '
    b'font-weight="700" font-size="14" fill="#ffffff">AM</text></svg>'
)


@app.route("/favicon.ico")
def favicon():
    return Response(_FAVICON_SVG, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


_TRANSPARENT_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
)


@app.route("/media/uploads/<int:project_id>/<filename>")
@login_required
def media_upload(project_id, filename):
    clean = secure_filename(filename)
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            abort(404)
        row = conn.execute(
            "SELECT storage_backend FROM project_images WHERE project_id=? AND image_name=?",
            (project_id, clean),
        ).fetchone()
    if row is None:
        abort(404)
    if row["storage_backend"] == "s3":
        try:
            data = get_storage_backend().get_bytes(_project_key(project_id, "uploads", clean))
        except Exception:
            abort(404)
        mime = mimetypes.guess_type(clean)[0] or "application/octet-stream"
        return send_file(BytesIO(data), mimetype=mime, max_age=3600)
    base = (
        config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}"
        if row["storage_backend"] == "private"
        else config.UPLOAD_FOLDER / f"project_{project_id}"
    )
    target = safe_child_path(base, clean)
    if not target or not target.is_file():
        abort(404)
    return send_from_directory(base, clean)


@app.route("/media/ortho-tiles/<int:project_id>/<int:z>/<int:x>/<int:y>.png")
@login_required
def media_ortho_tile(project_id, z, x, y):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            abort(404)
    base = config.ORTHO_ROOT / f"project_{project_id}" / "tiles"
    target = safe_child_path(base, str(z), str(x), f"{y}.png")
    if not target or not target.is_file():
        return send_file(BytesIO(_TRANSPARENT_PNG), mimetype="image/png", max_age=3600)
    return send_file(target, mimetype="image/png", max_age=3600)


@app.route("/media/tiles/<int:project_id>/<int:task_id>/<layer>/<int:z>/<int:x>/<int:y>.png")
@login_required
def media_task_tile(project_id, task_id, layer, z, x, y):
    if layer not in ("orthomosaic", "dsm", "dtm", "dsm_hillshade", "dtm_hillshade"):
        abort(404)
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            abort(404)
    base = config.TILES_ROOT / f"project_{project_id}" / f"task_{task_id}" / layer
    target = safe_child_path(base, str(z), str(x), f"{y}.png")
    if not target or not target.is_file():
        return send_file(BytesIO(_TRANSPARENT_PNG), mimetype="image/png", max_age=3600)
    return send_file(target, mimetype="image/png", max_age=3600)


@app.route("/api/assets/<int:asset_id>/download")
@login_required
def download_asset(asset_id):
    with db() as conn:
        row = conn.execute(
            """
            SELECT a.* FROM project_assets a
            JOIN projects p ON p.id=a.project_id
            WHERE a.id=? AND p.owner_id=?
            """,
            (asset_id, session["user_id"]),
        ).fetchone()
    if row is None:
        abort(404)
    path = Path(row["file_path"])
    if not path.is_file():
        return jsonify({"ok": False, "message": "Asset file missing on disk."}), 404
    return send_file(path, as_attachment=True, download_name=path.name, mimetype=row["mime_type"] or "application/octet-stream")


# ==========================================
# HOME & AUTH ROUTES
# ==========================================
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if not rate_limiter.allow(f"auth:{client_ip()}", config.AUTH_RATE_LIMIT_MAX, config.AUTH_RATE_LIMIT_WINDOW_S):
            return render_template("login.html", error="Too many attempts. Please wait a few minutes."), 429
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with db() as conn:
            user = conn.execute(
                "SELECT id, username, password, role, organization_id, is_active FROM users WHERE email=?",
                (email,),
            ).fetchone()
        if user and (user["is_active"] is None or int(user["is_active"]) == 1) and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"] or "user"
            session["organization_id"] = user["organization_id"]
            get_csrf_token()
            log_audit(user["id"], "auth.login", "user", user["id"], ip_address=client_ip())
            return redirect(url_for("dashboard"))
        log_audit(None, "auth.login_failed", "user", email, ip_address=client_ip())
        return render_template("login.html", error="Invalid email or password."), 401
    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        if not rate_limiter.allow(f"auth:{client_ip()}", config.AUTH_RATE_LIMIT_MAX, config.AUTH_RATE_LIMIT_WINDOW_S):
            return render_template("signup.html", error="Too many attempts. Please wait a few minutes."), 429
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not username or len(username) > 80:
            return render_template("signup.html", error="Enter a username (max 80 characters)."), 400
        if not email or "@" not in email or len(email) > 254:
            return render_template("signup.html", error="Enter a valid email address."), 400
        if len(password) < 8:
            return render_template("signup.html", error="Password must contain at least 8 characters."), 400
        try:
            with db() as conn:
                user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                assigned_role = "super_admin" if user_count == 0 else "survey_engineer"
                cur = conn.execute(
                    "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), assigned_role),
                )
                uid = int(cur.lastrowid)
        except sqlite3.IntegrityError:
            return render_template("signup.html", error="This email is already registered."), 409
        log_audit(uid, "auth.signup", "user", uid, ip_address=client_ip())
        return redirect(url_for("login"))
    return render_template("signup.html")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    uid = session.get("user_id")
    if uid:
        log_audit(uid, "auth.logout", "user", uid, ip_address=client_ip())
    session.clear()
    return redirect(url_for("home"))


# ==========================================
# DASHBOARD
# ==========================================
@app.route("/dashboard")
@login_required
def dashboard():
    user_id = session["user_id"]
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    sort_by = request.args.get("sort", "newest").strip()

    with db() as conn:
        user_project_ids = [
            r["id"]
            for r in conn.execute("SELECT id FROM projects WHERE owner_id=?", (user_id,)).fetchall()
        ]
        stats = {
            "projects": len(user_project_ids),
            "completed": conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status='Completed' AND owner_id=?", (user_id,)
            ).fetchone()[0],
            "processing": conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status='Processing' AND owner_id=?", (user_id,)
            ).fetchone()[0],
            "failed": conn.execute(
                "SELECT COUNT(*) FROM projects WHERE status='Failed' AND owner_id=?", (user_id,)
            ).fetchone()[0],
            "images": conn.execute(
                """
                SELECT COUNT(*) FROM project_images i
                JOIN projects p ON p.id=i.project_id WHERE p.owner_id=?
                """,
                (user_id,),
            ).fetchone()[0],
            "measurements": conn.execute(
                """
                SELECT COUNT(*) FROM measurements m
                JOIN projects p ON p.id=m.project_id WHERE p.owner_id=?
                """,
                (user_id,),
            ).fetchone()[0],
            "surveyed_area_ha": round(
                (
                    conn.execute(
                        """
                        SELECT COALESCE(SUM(m.area_hectares), 0) FROM measurements m
                        JOIN projects p ON p.id=m.project_id WHERE p.owner_id=?
                        """,
                        (user_id,),
                    ).fetchone()[0]
                    or 0.0
                ),
                2,
            ),
            "storage_mb": round(
                sum(_project_storage_bytes(pid) for pid in user_project_ids) / (1024 * 1024),
                2,
            ),
            "cpu_count": os.cpu_count() or 1,
        }

        where = ["owner_id=?"]
        params = [user_id]
        if search:
            where.append("(project_name LIKE ? OR COALESCE(location,'') LIKE ? OR COALESCE(client_name,'') LIKE ?)")
            like = f"%{search}%"
            params.extend([like, like, like])
        if status_filter in ("Pending", "Processing", "Completed", "Failed"):
            where.append("status=?")
            params.append(status_filter)
        where.append("COALESCE(archived, 0)=0")

        order_sql = {
            "newest": "id DESC",
            "oldest": "id ASC",
            "name": "project_name COLLATE NOCASE ASC",
        }.get(sort_by, "id DESC")

        recent = conn.execute(
            f"""
            SELECT p.id, p.project_name, p.location, p.client_name, p.status,
                   p.progress, p.created_at,
                   (SELECT COUNT(*) FROM project_images i WHERE i.project_id=p.id) AS image_count
            FROM projects p
            WHERE {' AND '.join(where)}
            ORDER BY {order_sql}
            LIMIT 12
            """,
            params,
        ).fetchall()

        recent_tasks = conn.execute(
            """
            SELECT t.id, t.project_id, p.project_name, t.task_name, t.preset,
                   t.backend, t.status, t.stage, t.progress_pct, t.updated_at
            FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            WHERE p.owner_id=?
            ORDER BY t.id DESC
            LIMIT 8
            """,
            (user_id,),
        ).fetchall()

        nodes = conn.execute(
            "SELECT id, name, node_type, status, url, last_checked_at FROM processing_nodes ORDER BY is_default DESC, id ASC"
        ).fetchall()

    drone_snap = get_hub(user_id).snapshot()
    return render_template(
        "dashboard.html",
        stats=stats,
        recent=recent,
        recent_tasks=recent_tasks,
        nodes=nodes,
        drone=drone_snap,
        queue_info=task_queue.snapshot(),
        caps=capabilities(),
        search=search,
        status_filter=status_filter,
        sort_by=sort_by,
    )


# ==========================================
# PROJECT MANAGEMENT
# ==========================================
@app.route("/projects", methods=["GET", "POST"])
@login_required
def projects():
    user_id = session["user_id"]
    show_archived = request.args.get("archived") == "1"
    search = request.args.get("q", "").strip()

    with db() as conn:
        if request.method == "POST":
            project_name = request.form.get("project_name", "").strip()
            if not project_name:
                return "Project name is required.", 400
            cur = conn.execute(
                """
                INSERT INTO projects (
                    project_name, location, description, client_name,
                    survey_date, drone_model, camera_info, crs, owner_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_name[:160],
                    request.form.get("location", "").strip()[:200],
                    request.form.get("description", "").strip()[:2000],
                    request.form.get("client_name", "").strip()[:160],
                    request.form.get("survey_date", "").strip()[:30],
                    request.form.get("drone_model", "").strip()[:120],
                    request.form.get("camera_info", "").strip()[:160],
                    (request.form.get("crs", "EPSG:4326").strip() or "EPSG:4326")[:40],
                    user_id,
                ),
            )
            pid = int(cur.lastrowid)
            log_audit(user_id, "project.create", "project", pid, {"name": project_name}, client_ip())
            return redirect(url_for("project_details", project_id=pid))

        where = ["p.owner_id=?", "COALESCE(p.archived, 0)=?"]
        params = [user_id, 1 if show_archived else 0]
        if search:
            where.append("(p.project_name LIKE ? OR COALESCE(p.location,'') LIKE ? OR COALESCE(p.client_name,'') LIKE ?)")
            like = f"%{search}%"
            params.extend([like, like, like])
        rows = conn.execute(
            f"""
            SELECT p.*,
                   (SELECT COUNT(*) FROM project_images i WHERE i.project_id=p.id) AS image_count,
                   (SELECT COUNT(*) FROM processing_tasks t WHERE t.project_id=p.id) AS task_count
            FROM projects p
            WHERE {' AND '.join(where)}
            ORDER BY p.id DESC
            """,
            params,
        ).fetchall()

    return render_template("projects.html", projects=rows, show_archived=show_archived, search=search)


@app.route("/project/<int:project_id>/edit", methods=["POST"])
@login_required
def edit_project(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
        name = request.form.get("project_name", "").strip()
        if not name:
            return "Project name is required.", 400
        conn.execute(
            """
            UPDATE projects
            SET project_name=?, location=?, description=?, client_name=?,
                survey_date=?, drone_model=?, camera_info=?, crs=?,
                updated_at=CURRENT_TIMESTAMP
            WHERE id=? AND owner_id=?
            """,
            (
                name[:160],
                request.form.get("location", "").strip()[:200],
                request.form.get("description", "").strip()[:2000],
                request.form.get("client_name", "").strip()[:160],
                request.form.get("survey_date", "").strip()[:30],
                request.form.get("drone_model", "").strip()[:120],
                request.form.get("camera_info", "").strip()[:160],
                (request.form.get("crs", "EPSG:4326").strip() or "EPSG:4326")[:40],
                project_id,
                session["user_id"],
            ),
        )
    log_audit(session["user_id"], "project.edit", "project", project_id, ip_address=client_ip())
    return redirect(url_for("project_details", project_id=project_id))


@app.route("/project/<int:project_id>/archive", methods=["POST"])
@login_required
def archive_project(project_id):
    with db() as conn:
        row = get_owned_project(conn, project_id)
        if row is None:
            return "Project Not Found", 404
        new_val = 0 if row["archived"] else 1
        conn.execute(
            "UPDATE projects SET archived=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (new_val, project_id),
        )
    log_audit(session["user_id"], "project.archive", "project", project_id, {"archived": bool(new_val)}, client_ip())
    return redirect(url_for("projects", archived=1 if new_val else 0))


@app.route("/project/<int:project_id>/duplicate", methods=["POST"])
@login_required
def duplicate_project(project_id):
    with db() as conn:
        row = get_owned_project(conn, project_id)
        if row is None:
            return "Project Not Found", 404
        cur = conn.execute(
            """
            INSERT INTO projects (
                project_name, location, description, client_name,
                survey_date, drone_model, camera_info, crs, owner_id, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending')
            """,
            (
                f"{row['project_name']} (Copy)"[:160],
                row["location"], row["description"], row["client_name"],
                row["survey_date"], row["drone_model"], row["camera_info"],
                row["crs"] or "EPSG:4326", session["user_id"],
            ),
        )
        new_id = int(cur.lastrowid)
    log_audit(session["user_id"], "project.duplicate", "project", new_id, {"source_id": project_id}, client_ip())
    return redirect(url_for("project_details", project_id=new_id))


@app.route("/delete_project/<int:id>", methods=["POST"])
@login_required
def delete_project(id):
    with db() as conn:
        if not owned_project_exists(conn, id):
            return "Project Not Found", 404
    # Cancel active processing tasks before removing files
    task_queue.cancel_project_tasks(id)
    with db() as conn:
        conn.execute("DELETE FROM projects WHERE id=? AND owner_id=?", (id, session["user_id"]))
    for folder in (
        config.UPLOAD_FOLDER / f"project_{id}",
        config.PRIVATE_UPLOAD_ROOT / f"project_{id}",
        config.ORTHO_ROOT / f"project_{id}",
        config.ASSETS_ROOT / f"project_{id}",
        config.TILES_ROOT / f"project_{id}",
        dataset_dir(id),
    ):
        shutil.rmtree(folder, ignore_errors=True)
    log_audit(session["user_id"], "project.delete", "project", id, ip_address=client_ip())
    return redirect(url_for("projects"))


@app.route("/project/<int:project_id>", methods=["GET", "POST"])
@login_required
def project_details(project_id):
    with db() as conn:
        project = get_owned_project(conn, project_id)
        if project is None:
            return "Project Not Found", 404

        if request.method == "POST":
            upload_dir = config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}"
            upload_dir.mkdir(parents=True, exist_ok=True)
            for file in request.files.getlist("images"):
                if not file.filename:
                    continue
                filename = safe_upload_name(file.filename)
                if not filename:
                    continue
                file_path = upload_dir / filename
                file.save(file_path)
                res = _store_and_index_image(conn, project_id, file_path, file.filename)
                if not res["ok"]:
                    file_path.unlink(missing_ok=True)
            log_audit(session["user_id"], "image.upload_form", "project", project_id, ip_address=client_ip())
            return redirect(url_for("project_details", project_id=project_id))

        images = conn.execute(
            """
            SELECT id, image_name, original_name, file_size, width, height,
                   lat, lon, alt, camera_make, camera_model, captured_at,
                   quality_score, blur_score, exposure_status, is_duplicate,
                   storage_backend, uploaded_at
            FROM project_images
            WHERE project_id=?
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()

        tasks = conn.execute(
            """
            SELECT t.*, n.name AS node_name
            FROM processing_tasks t
            LEFT JOIN processing_nodes n ON n.id=t.node_id
            WHERE t.project_id=?
            ORDER BY t.id DESC
            """,
            (project_id,),
        ).fetchall()

        assets = conn.execute(
            """
            SELECT * FROM project_assets
            WHERE project_id=?
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()

        nodes = conn.execute(
            "SELECT id, name, node_type, status, is_default FROM processing_nodes ORDER BY is_default DESC, id ASC"
        ).fetchall()

    total_size = _project_storage_bytes(project_id)
    gps_count = sum(1 for i in images if i["lat"] is not None and i["lon"] is not None)
    dup_count = sum(1 for i in images if i["is_duplicate"])
    warn_count = sum(1 for i in images if i["exposure_status"] in ("blurry", "overexposed", "underexposed", "low_contrast"))

    return render_template(
        "project.html",
        project=project,
        images=images,
        image_count=len(images),
        gps_count=gps_count,
        dup_count=dup_count,
        warn_count=warn_count,
        total_size=round(total_size / (1024 * 1024), 2),
        has_map=load_ortho_info(project_id) is not None,
        tasks=tasks,
        assets=assets,
        nodes=nodes,
        presets=PRESETS,
        catalog=public_catalog(),
        caps=capabilities(),
    )


# ==========================================
# RESUMABLE CHUNKED UPLOAD & IMAGE API
# ==========================================
@app.route("/api/uploads/init", methods=["POST"])
@login_required
def api_upload_init():
    data = request.get_json(silent=True) or {}
    project_id = data.get("project_id")
    filename = str(data.get("filename", "")).strip()
    total_size = data.get("total_size", 0)
    total_chunks = data.get("total_chunks", 0)

    if not project_id or not safe_upload_name(filename):
        return jsonify({"ok": False, "message": "Invalid project ID or unsupported file extension."}), 400
    try:
        project_id = int(project_id)
        total_size = int(total_size)
        total_chunks = int(total_chunks)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Invalid upload parameters."}), 400
    if total_size <= 0 or total_chunks <= 0 or total_chunks > 10000:
        return jsonify({"ok": False, "message": "Invalid file size or chunk count."}), 400

    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        session_id = uuid.uuid4().hex
        conn.execute(
            """
            INSERT INTO upload_sessions
            (id, project_id, user_id, filename, total_size, total_chunks, received_chunks_json, status)
            VALUES (?, ?, ?, ?, ?, ?, '[]', 'active')
            """,
            (session_id, project_id, session["user_id"], filename[:200], total_size, total_chunks),
        )
    (config.CHUNK_UPLOAD_ROOT / session_id).mkdir(parents=True, exist_ok=True)
    return jsonify({"ok": True, "session_id": session_id, "max_chunk_bytes": config.MAX_UPLOAD_CHUNK_BYTES})


@app.route("/api/uploads/status/<session_id>")
@login_required
def api_upload_status(session_id):
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM upload_sessions WHERE id=? AND user_id=?",
            (session_id, session["user_id"]),
        ).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Upload session not found."}), 404
    return jsonify({
        "ok": True,
        "session_id": row["id"],
        "status": row["status"],
        "total_chunks": row["total_chunks"],
        "received_chunks": json.loads(row["received_chunks_json"] or "[]"),
    })


@app.route("/api/uploads/chunk", methods=["POST"])
@login_required
def api_upload_chunk():
    session_id = (request.form.get("session_id") or "").strip()
    chunk_index = request.form.get("chunk_index")
    chunk_file = request.files.get("chunk")
    if not session_id or chunk_index is None or chunk_file is None:
        return jsonify({"ok": False, "message": "session_id, chunk_index, and chunk are required."}), 400
    try:
        idx = int(chunk_index)
    except ValueError:
        return jsonify({"ok": False, "message": "chunk_index must be an integer."}), 400

    with db() as conn:
        row = conn.execute(
            "SELECT * FROM upload_sessions WHERE id=? AND user_id=?",
            (session_id, session["user_id"]),
        ).fetchone()
        if row is None or row["status"] != "active":
            return jsonify({"ok": False, "message": "Active upload session not found."}), 404
        if not (0 <= idx < row["total_chunks"]):
            return jsonify({"ok": False, "message": "chunk_index out of range."}), 400

        chunk_dir = safe_child_path(config.CHUNK_UPLOAD_ROOT, session_id)
        if not chunk_dir:
            return jsonify({"ok": False, "message": "Invalid session."}), 400
        chunk_dir.mkdir(parents=True, exist_ok=True)
        chunk_path = chunk_dir / f"chunk_{idx:06d}"
        data = chunk_file.read(config.MAX_UPLOAD_CHUNK_BYTES + 1)
        if len(data) > config.MAX_UPLOAD_CHUNK_BYTES:
            return jsonify({"ok": False, "message": "Chunk exceeds maximum allowed size."}), 413
        chunk_path.write_bytes(data)

        received = set(json.loads(row["received_chunks_json"] or "[]"))
        received.add(idx)
        conn.execute(
            """
            UPDATE upload_sessions
            SET received_chunks_json=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=?
            """,
            (json.dumps(sorted(received)), session_id),
        )
    return jsonify({"ok": True, "chunk_index": idx, "received_count": len(received), "total_chunks": row["total_chunks"]})


@app.route("/api/uploads/complete", methods=["POST"])
@login_required
def api_upload_complete():
    data = request.get_json(silent=True) or {}
    session_id = str(data.get("session_id", "")).strip()
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM upload_sessions WHERE id=? AND user_id=?",
            (session_id, session["user_id"]),
        ).fetchone()
        if row is None:
            return jsonify({"ok": False, "message": "Upload session not found."}), 404
        if row["status"] == "completed":
            return jsonify({"ok": True, "already_completed": True})
        received = sorted(set(json.loads(row["received_chunks_json"] or "[]")))
        expected = list(range(row["total_chunks"]))
        if received != expected:
            missing = sorted(set(expected) - set(received))
            return jsonify({"ok": False, "message": "Missing upload chunks.", "missing_chunks": missing[:50]}), 400

        safe_name = safe_upload_name(row["filename"])
        if not safe_name:
            return jsonify({"ok": False, "message": "Unsupported filename."}), 400
        dest_dir = config.PRIVATE_UPLOAD_ROOT / f"project_{row['project_id']}"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / safe_name
        chunk_dir = safe_child_path(config.CHUNK_UPLOAD_ROOT, session_id)
        try:
            with open(dest_path, "wb") as out:
                for idx in expected:
                    cp = chunk_dir / f"chunk_{idx:06d}"
                    out.write(cp.read_bytes())
        except OSError as exc:
            dest_path.unlink(missing_ok=True)
            return jsonify({"ok": False, "message": f"Failed assembling chunks: {exc}"}), 500
        finally:
            if chunk_dir:
                shutil.rmtree(chunk_dir, ignore_errors=True)

        result = _store_and_index_image(conn, row["project_id"], dest_path, row["filename"])
        if not result["ok"]:
            dest_path.unlink(missing_ok=True)
            conn.execute("UPDATE upload_sessions SET status='failed', updated_at=CURRENT_TIMESTAMP WHERE id=?", (session_id,))
            return jsonify(result), 400
        conn.execute("UPDATE upload_sessions SET status='completed', updated_at=CURRENT_TIMESTAMP WHERE id=?", (session_id,))

    log_audit(session["user_id"], "image.upload_chunked", "project", row["project_id"], {"filename": row["filename"]}, client_ip())
    return jsonify(result)


@app.route("/api/projects/<int:project_id>/images")
@login_required
def api_project_images(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            """
            SELECT id, image_name, original_name, file_size, width, height,
                   lat, lon, alt, camera_make, camera_model, focal_length,
                   captured_at, quality_score, blur_score, overexposed_pct,
                   underexposed_pct, exposure_status, is_duplicate, uploaded_at
            FROM project_images
            WHERE project_id=?
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()
    return jsonify({"ok": True, "images": [dict(r) for r in rows]})


@app.route("/api/projects/<int:project_id>/images/geojson")
@login_required
def api_project_images_geojson(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            """
            SELECT id, image_name, original_name, lat, lon, alt, camera_model,
                   quality_score, exposure_status, is_duplicate, captured_at
            FROM project_images
            WHERE project_id=? AND lat IS NOT NULL AND lon IS NOT NULL
            ORDER BY id ASC
            """,
            (project_id,),
        ).fetchall()
    features = []
    pts = []
    for r in rows:
        pts.append((r["lat"], r["lon"]))
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
            "properties": {
                "id": r["id"],
                "name": r["original_name"] or r["image_name"],
                "alt": r["alt"],
                "camera_model": r["camera_model"],
                "quality_score": r["quality_score"],
                "exposure_status": r["exposure_status"],
                "is_duplicate": bool(r["is_duplicate"]),
                "captured_at": r["captured_at"],
                "url": url_for("media_upload", project_id=project_id, filename=r["image_name"]),
            },
        })
    return jsonify({
        "type": "FeatureCollection",
        "features": features,
        "bounds": compute_points_bounds(pts),
    })


# Legacy quick upload preserved
@app.route("/upload", methods=["GET", "POST"])
@login_required
def upload():
    user_upload_folder = config.UPLOAD_FOLDER / f"user_{session['user_id']}"
    user_upload_folder.mkdir(parents=True, exist_ok=True)
    if request.method == "POST":
        for file in request.files.getlist("images"):
            if not file.filename:
                continue
            filename = safe_upload_name(file.filename)
            if filename:
                file.save(user_upload_folder / filename)
        return redirect(url_for("upload"))
    images = [f.name for f in user_upload_folder.iterdir() if f.is_file()]
    return render_template("upload.html", images=images)


@app.route("/delete/<filename>", methods=["POST"])
@login_required
def delete_image(filename):
    user_upload_folder = config.UPLOAD_FOLDER / f"user_{session['user_id']}"
    safe_name = secure_filename(filename)
    file_path = safe_child_path(user_upload_folder, safe_name)
    if file_path and file_path.is_file():
        file_path.unlink()
    return redirect(url_for("upload"))


@app.route("/delete_image/<int:project_id>/<filename>", methods=["POST"])
@login_required
def delete_project_image(project_id, filename):
    clean = secure_filename(filename)
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
        row = conn.execute(
            "SELECT storage_backend FROM project_images WHERE project_id=? AND image_name=?",
            (project_id, clean),
        ).fetchone()
        conn.execute(
            "DELETE FROM project_images WHERE project_id=? AND image_name=?",
            (project_id, clean),
        )
    if row:
        if row["storage_backend"] == "s3":
            try:
                get_storage_backend().delete(_project_key(project_id, "uploads", clean))
            except Exception:
                pass
        base = (
            config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}"
            if row["storage_backend"] in ("private", "s3")
            else config.UPLOAD_FOLDER / f"project_{project_id}"
        )
        p = safe_child_path(base, clean)
        if p and p.is_file():
            p.unlink()
    return redirect(url_for("project_details", project_id=project_id))


# ==========================================
# PROCESSING TASKS, PRESETS & NODES
# ==========================================
@app.route("/processing")
@login_required
def processing_page():
    with db() as conn:
        tasks = conn.execute(
            """
            SELECT t.*, p.project_name, n.name AS node_name
            FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            LEFT JOIN processing_nodes n ON n.id=t.node_id
            WHERE p.owner_id=?
            ORDER BY t.id DESC
            LIMIT 100
            """,
            (session["user_id"],),
        ).fetchall()
        nodes = conn.execute(
            "SELECT * FROM processing_nodes ORDER BY is_default DESC, id ASC"
        ).fetchall()
        projects = conn.execute(
            "SELECT id, project_name FROM projects WHERE owner_id=? AND COALESCE(archived,0)=0 ORDER BY id DESC",
            (session["user_id"],),
        ).fetchall()
    return render_template(
        "processing.html",
        tasks=tasks,
        nodes=nodes,
        projects=projects,
        queue_info=task_queue.snapshot(),
        caps=capabilities(),
        catalog=public_catalog(),
    )


@app.route("/generate/<int:project_id>", methods=["POST"])
@login_required
def generate_orthomosaic(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
    preset = request.form.get("preset", "standard").strip()
    task_name = request.form.get("task_name", "").strip() or None
    node_id = request.form.get("node_id", type=int)
    custom_raw = request.form.get("options_json", "").strip()
    custom_opts = None
    if custom_raw:
        try:
            custom_opts = json.loads(custom_raw)
        except ValueError:
            return "Invalid JSON in processing options.", 400
    try:
        start_processing(
            project_id,
            user_id=session["user_id"],
            preset=preset,
            options=custom_opts,
            task_name=task_name,
            node_id=node_id,
        )
    except ValueError as exc:
        return str(exc), 400
    log_audit(session["user_id"], "task.create_form", "project", project_id, {"preset": preset}, client_ip())
    return redirect(url_for("project_details", project_id=project_id))


@app.route("/status/<int:project_id>")
@login_required
def project_status(project_id):
    with db() as conn:
        row = conn.execute(
            "SELECT status, progress FROM projects WHERE id=? AND owner_id=?",
            (project_id, session["user_id"]),
        ).fetchone()
        if row is None:
            return jsonify({"error": "not found"}), 404
        latest_task = conn.execute(
            """
            SELECT id, status, stage, progress_pct, error_message
            FROM processing_tasks
            WHERE project_id=?
            ORDER BY id DESC LIMIT 1
            """,
            (project_id,),
        ).fetchone()
    return jsonify({
        "status": row["status"],
        "progress": row["progress"],
        "running": is_running(project_id),
        "latest_task": dict(latest_task) if latest_task else None,
    })


@app.route("/api/processing/presets")
@login_required
def api_processing_presets():
    return jsonify(public_catalog())


@app.route("/api/processing/capabilities")
@login_required
def api_processing_capabilities():
    return jsonify({
        "libraries": capabilities(),
        "docker_odm": check_docker_odm_status(),
        "queue": task_queue.snapshot(),
    })


@app.route("/api/projects/<int:project_id>/tasks", methods=["GET", "POST"])
@login_required
def api_project_tasks(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        if request.method == "GET":
            rows = conn.execute(
                """
                SELECT t.*, n.name AS node_name
                FROM processing_tasks t
                LEFT JOIN processing_nodes n ON n.id=t.node_id
                WHERE t.project_id=?
                ORDER BY t.id DESC
                """,
                (project_id,),
            ).fetchall()
            return jsonify({"ok": True, "tasks": [dict(r) for r in rows]})

    data = request.get_json(silent=True) or {}
    try:
        tid = task_queue.enqueue_odm_task(
            project_id=project_id,
            user_id=session["user_id"],
            task_name=data.get("task_name"),
            preset=data.get("preset", "standard"),
            custom_options=data.get("options"),
            node_id=data.get("node_id"),
        )
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    log_audit(session["user_id"], "task.create", "task", tid, {"project_id": project_id, "preset": data.get("preset", "standard")}, client_ip())
    return jsonify({"ok": True, "task_id": tid}), 201


@app.route("/api/tasks/<int:task_id>")
@login_required
def api_task_detail(task_id):
    with db() as conn:
        row = conn.execute(
            """
            SELECT t.*, p.project_name, n.name AS node_name
            FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            LEFT JOIN processing_nodes n ON n.id=t.node_id
            WHERE t.id=? AND p.owner_id=?
            """,
            (task_id, session["user_id"]),
        ).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Task not found."}), 404
    return jsonify({"ok": True, "task": dict(row), "active": task_queue.is_task_running(task_id)})


@app.route("/api/tasks/<int:task_id>/logs")
@login_required
def api_task_logs(task_id):
    after_id = request.args.get("after_id", 0, type=int)
    limit = min(500, max(1, request.args.get("limit", 200, type=int)))
    with db() as conn:
        own = conn.execute(
            """
            SELECT 1 FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            WHERE t.id=? AND p.owner_id=?
            """,
            (task_id, session["user_id"]),
        ).fetchone()
        if not own:
            return jsonify({"ok": False, "message": "Task not found."}), 404
        rows = conn.execute(
            """
            SELECT id, level, message, created_at
            FROM task_logs
            WHERE task_id=? AND id>?
            ORDER BY id ASC
            LIMIT ?
            """,
            (task_id, after_id, limit),
        ).fetchall()
    return jsonify({"ok": True, "logs": [dict(r) for r in rows]})


@app.route("/api/tasks/<int:task_id>/cancel", methods=["POST"])
@login_required
def api_task_cancel(task_id):
    with db() as conn:
        own = conn.execute(
            """
            SELECT 1 FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            WHERE t.id=? AND p.owner_id=?
            """,
            (task_id, session["user_id"]),
        ).fetchone()
    if not own:
        return jsonify({"ok": False, "message": "Task not found."}), 404
    ok, msg = task_queue.cancel_task(task_id)
    log_audit(session["user_id"], "task.cancel", "task", task_id, {"ok": ok}, client_ip())
    return jsonify({"ok": ok, "message": msg}), (200 if ok else 400)


@app.route("/api/tasks/<int:task_id>/retry", methods=["POST"])
@login_required
def api_task_retry(task_id):
    with db() as conn:
        own = conn.execute(
            """
            SELECT 1 FROM processing_tasks t
            JOIN projects p ON p.id=t.project_id
            WHERE t.id=? AND p.owner_id=?
            """,
            (task_id, session["user_id"]),
        ).fetchone()
    if not own:
        return jsonify({"ok": False, "message": "Task not found."}), 404
    try:
        new_id = task_queue.retry_task(task_id, session["user_id"])
    except ValueError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 400
    log_audit(session["user_id"], "task.retry", "task", new_id, {"source_task_id": task_id}, client_ip())
    return jsonify({"ok": True, "task_id": new_id}), 201


# ---- Processing Nodes API
@app.route("/api/nodes", methods=["GET", "POST"])
@login_required
def api_nodes():
    with db() as conn:
        if request.method == "GET":
            rows = conn.execute(
                "SELECT id, name, node_type, url, status, max_concurrency, is_default, last_checked_at, last_info_json FROM processing_nodes ORDER BY is_default DESC, id ASC"
            ).fetchall()
            return jsonify({"ok": True, "nodes": [dict(r) for r in rows]})

        if not has_permission(session.get("role"), "nodes.manage"):
            return jsonify({"ok": False, "message": "Administrator privileges required to manage processing nodes."}), 403
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        node_type = str(data.get("node_type", "nodeodm")).strip()
        url = str(data.get("url", "")).strip()
        token = str(data.get("token", "")).strip()
        max_c = int(data.get("max_concurrency", 1) or 1)
        if not name:
            return jsonify({"ok": False, "message": "Node name is required."}), 400
        if node_type == "nodeodm":
            try:
                url = validate_nodeodm_url(url)
            except ValueError as exc:
                return jsonify({"ok": False, "message": str(exc)}), 400
        elif node_type != "docker_odm":
            return jsonify({"ok": False, "message": "node_type must be 'docker_odm' or 'nodeodm'."}), 400
        cur = conn.execute(
            """
            INSERT INTO processing_nodes (name, node_type, url, token, status, max_concurrency, is_default)
            VALUES (?, ?, ?, ?, 'unknown', ?, 0)
            """,
            (name[:100], node_type, url, token, max(1, min(16, max_c))),
        )
        nid = int(cur.lastrowid)
    return jsonify({"ok": True, "node_id": nid}), 201


@app.route("/api/nodes/<int:node_id>/check", methods=["POST"])
@login_required
def api_node_check(node_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM processing_nodes WHERE id=?", (node_id,)).fetchone()
    if row is None:
        return jsonify({"ok": False, "message": "Node not found."}), 404
    if row["node_type"] == "docker_odm":
        info = check_docker_odm_status()
        status = "online" if (info["docker_daemon"] and info["odm_image_present"]) else "offline"
    else:
        try:
            info = NodeODMClient(row["url"], row["token"], timeout=10.0).info()
            status = "online"
        except (NodeODMError, ValueError) as exc:
            info = {"error": str(exc)}
            status = "offline"
    with db() as conn:
        conn.execute(
            """
            UPDATE processing_nodes
            SET status=?, last_checked_at=CURRENT_TIMESTAMP, last_info_json=?
            WHERE id=?
            """,
            (status, json.dumps(info), node_id),
        )
    return jsonify({"ok": True, "status": status, "info": info})


@app.route("/api/nodes/<int:node_id>", methods=["DELETE"])
@login_required
def api_node_delete(node_id):
    if not has_permission(session.get("role"), "nodes.manage"):
        return jsonify({"ok": False, "message": "Administrator privileges required to delete processing nodes."}), 403
    with db() as conn:
        row = conn.execute("SELECT is_default, node_type FROM processing_nodes WHERE id=?", (node_id,)).fetchone()
        if row is None:
            return jsonify({"ok": False, "message": "Node not found."}), 404
        if row["node_type"] == "docker_odm" and row["is_default"]:
            return jsonify({"ok": False, "message": "Cannot delete the default Local Docker ODM node."}), 400
        conn.execute("DELETE FROM processing_nodes WHERE id=?", (node_id,))
    return jsonify({"ok": True})


@app.route("/api/tasks/recover", methods=["POST"])
@login_required
def api_tasks_recover():
    if not has_permission(session.get("role"), "tasks.manage"):
        return jsonify({"ok": False, "message": "Insufficient permissions."}), 403
    summary = task_queue.recover_interrupted_tasks()
    log_audit(session["user_id"], "tasks.recover", "processing_tasks", None, summary, client_ip())
    return jsonify({"ok": True, **summary})


@app.route("/api/projects/<int:project_id>/assets")
@login_required
def api_project_assets(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
        rows = conn.execute(
            "SELECT * FROM project_assets WHERE project_id=? ORDER BY id DESC", (project_id,)
        ).fetchall()
    return jsonify({"ok": True, "assets": [dict(r) for r in rows]})


# ==========================================
# ORTHOMOSAIC, DSM/DTM IMPORT & VIEWERS
# ==========================================
@app.route("/orthomosaic/<int:project_id>")
@login_required
def orthomosaic(project_id):
    with db() as conn:
        project = get_owned_project(conn, project_id)
        if project is None:
            return "Project Not Found", 404
        image_count = conn.execute(
            "SELECT COUNT(*) FROM project_images WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        assets = conn.execute(
            "SELECT * FROM project_assets WHERE project_id=? ORDER BY id DESC", (project_id,)
        ).fetchall()
    return render_template("orthomosaic.html", project=project, image_count=image_count, assets=assets, info=load_ortho_info(project_id))


@app.route("/orthomosaic-file/<int:project_id>")
@login_required
def orthomosaic_file(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
    folder = config.ORTHO_ROOT / f"project_{project_id}"
    file_path = folder / "orthomosaic.tif"
    if not file_path.exists():
        return "Orthomosaic not generated yet", 404
    return send_from_directory(folder, "orthomosaic.tif", as_attachment=True)


@app.route("/upload-ortho/<int:project_id>", methods=["POST"])
@login_required
def upload_ortho(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
    file = request.files.get("ortho")
    if not file or not file.filename.lower().endswith((".tif", ".tiff")):
        return "Please choose a .tif / .tiff GeoTIFF file.", 400
    if is_running(project_id):
        return "Processing is already running.", 409

    folder = config.ORTHO_ROOT / f"project_{project_id}"
    folder.mkdir(parents=True, exist_ok=True)
    tmp_path = folder / f".upload_{uuid.uuid4().hex}.tif"
    file.save(tmp_path)

    # Validate before replacing any existing orthomosaic
    if capabilities()["rasterio"]:
        try:
            inspect_geotiff(tmp_path, compute_stats=False)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            return f"Invalid GeoTIFF file: {exc}", 400

    final_path = folder / "orthomosaic.tif"
    tmp_path.replace(final_path)
    asset_id = register_raster_asset(
        project_id, None, "orthomosaic", f"Imported Orthomosaic ({secure_filename(file.filename)})", final_path
    )
    if capabilities()["rasterio"] and capabilities()["mercantile"]:
        start_tiles_only(project_id, user_id=session["user_id"], ortho_path=final_path, asset_id=asset_id)
    log_audit(session["user_id"], "asset.import_ortho", "project", project_id, {"asset_id": asset_id}, client_ip())
    return redirect(url_for("project_details", project_id=project_id))


@app.route("/api/projects/<int:project_id>/import-dem", methods=["POST"])
@login_required
def api_import_dem(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"ok": False, "message": "Project not found."}), 404
    dem_kind = (request.form.get("kind") or "dsm").strip().lower()
    if dem_kind not in ("dsm", "dtm"):
        return jsonify({"ok": False, "message": "kind must be 'dsm' or 'dtm'."}), 400
    file = request.files.get("dem")
    if not file or not file.filename.lower().endswith((".tif", ".tiff")):
        return jsonify({"ok": False, "message": "Choose a .tif / .tiff elevation GeoTIFF."}), 400

    asset_dir = config.ASSETS_ROOT / f"project_{project_id}" / "imported"
    asset_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = asset_dir / f".dem_{uuid.uuid4().hex}.tif"
    file.save(tmp_path)

    if not (capabilities()["rasterio"] and capabilities()["mercantile"]):
        try:
            arr, _tr, crs_str, _nd = read_dem_grid(tmp_path)
            summary = compute_terrain_summary(tmp_path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            return jsonify({"ok": False, "message": f"Invalid DEM GeoTIFF: {exc}"}), 400
        dest = asset_dir / f"{dem_kind}_{uuid.uuid4().hex[:6]}.tif"
        tmp_path.replace(dest)
        stats = {
            "min": summary["elevation_m"]["min"],
            "max": summary["elevation_m"]["max"],
            "mean": summary["elevation_m"]["mean"],
            "std": summary["elevation_m"]["std"],
        }
        with db() as conn:
            cur = conn.execute(
                """
                INSERT INTO project_assets (
                    project_id, task_id, asset_type, name, file_path, file_size, mime_type,
                    crs, bounds_json, width, height, stats_json
                )
                VALUES (?, NULL, ?, ?, ?, ?, 'image/tiff', ?, ?, ?, ?, ?)
                """,
                (
                    project_id, dem_kind, f"Imported {dem_kind.upper()}", str(dest),
                    int(dest.stat().st_size), crs_str, json.dumps(summary["bounds"]),
                    int(arr.shape[1]), int(arr.shape[0]), json.dumps(stats),
                ),
            )
            aid = int(cur.lastrowid)
        return jsonify({
            "ok": True,
            "asset_id": aid,
            "info": {"crs": crs_str, "bounds": summary["bounds"], "stats": stats},
            "warning": "GeoTIFF validated and ready for Terrain Analysis, profiles, contours & volume (install rasterio/mercantile to also build XYZ tiles).",
        }), 201

    try:
        info = inspect_geotiff(tmp_path, compute_stats=True)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return jsonify({"ok": False, "message": f"Invalid DEM GeoTIFF: {exc}"}), 400

    dest = asset_dir / f"{dem_kind}_{uuid.uuid4().hex[:6]}.tif"
    tmp_path.replace(dest)
    tile_dir = config.TILES_ROOT / f"project_{project_id}" / "task_0" / dem_kind
    hs_dir = config.TILES_ROOT / f"project_{project_id}" / "task_0" / f"{dem_kind}_hillshade"
    meta = generate_dem_tiles(dest, tile_dir, hillshade_dir=hs_dir, min_zoom=config.MIN_ZOOM, max_zoom=config.DEM_MAX_ZOOM)
    aid = register_raster_asset(
        project_id, None, dem_kind, f"Imported {dem_kind.upper()}", dest,
        tiles_dir=tile_dir,
        tiles_url=f"/media/tiles/{project_id}/0/{dem_kind}/{{z}}/{{x}}/{{y}}.png",
        min_zoom=config.MIN_ZOOM, max_zoom=config.DEM_MAX_ZOOM,
        stats=meta.get("stats"),
    )
    register_raster_asset(
        project_id, None, f"hillshade_{dem_kind}", f"{dem_kind.upper()} Hillshade", dest,
        tiles_dir=hs_dir,
        tiles_url=f"/media/tiles/{project_id}/0/{dem_kind}_hillshade/{{z}}/{{x}}/{{y}}.png",
        min_zoom=config.MIN_ZOOM, max_zoom=config.DEM_MAX_ZOOM,
        stats=meta.get("stats"),
    )
    return jsonify({"ok": True, "asset_id": aid, "info": info}), 201


@app.route("/map-viewer")
@app.route("/map-viewer/<int:project_id>")
@login_required
def map_viewer(project_id=None):
    with db() as conn:
        all_projects = conn.execute(
            "SELECT id, project_name, location FROM projects WHERE owner_id=? ORDER BY id DESC",
            (session["user_id"],),
        ).fetchall()
        selected_project = None
        if project_id is not None:
            selected_project = conn.execute(
                "SELECT id, project_name, location FROM projects WHERE id=? AND owner_id=?",
                (project_id, session["user_id"]),
            ).fetchone()
    if project_id is not None and selected_project is None:
        return "Project Not Found", 404
    info = load_ortho_info(project_id) if selected_project else None
    layers = load_project_layers(project_id) if selected_project else []
    dems = []
    contours = []
    if selected_project:
        with db() as conn:
            dems = [
                dict(r) for r in conn.execute(
                    "SELECT id, asset_type, name, crs, bounds_json FROM project_assets WHERE project_id=? AND asset_type IN ('dsm','dtm') ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
            contours = [
                dict(r) for r in conn.execute(
                    "SELECT id, interval_m, feature_count, min_elev, max_elev, created_at FROM contour_sets WHERE project_id=? ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
            ]
    return render_template(
        "map_viewer.html",
        projects=all_projects,
        selected_project=selected_project,
        orthomosaic_bounds=info["bounds"] if info else None,
        tiles_url=info["tiles_url"] if info else None,
        min_zoom=info["min_zoom"] if info else None,
        max_zoom=info["max_zoom"] if info else None,
        layers=layers,
        dems=dems,
        contours=contours,
    )


@app.route("/3d-viewer")
@login_required
def viewer_3d():
    return render_template("3d_viewer.html")


# ==========================================
# MEASUREMENTS (SERVER-VERIFIED GEODESIC)
# ==========================================
@app.route("/api/measurements/<int:project_id>")
@login_required
def api_measurements(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"error": "not found"}), 404
        rows = conn.execute(
            """
            SELECT id, plot_name, measurement_type, area_sqm, area_hectares,
                   area_acres, perimeter_m, distance_m, volume_cut_m3, volume_fill_m3,
                   volume_net_m3, elevation_min, elevation_max, elevation_diff_m,
                   reference_plane, notes, server_verified, coordinates
            FROM measurements
            WHERE project_id=?
            ORDER BY id
            """,
            (project_id,),
        ).fetchall()
    return jsonify([
        {
            "id": r["id"],
            "plot_name": r["plot_name"],
            "measurement_type": r["measurement_type"] or "area",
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
            "coordinates": json.loads(r["coordinates"] or "[]"),
        }
        for r in rows
    ])


@app.route("/measurements/<int:project_id>")
@login_required
def view_measurements(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
        rows = conn.execute(
            """
            SELECT id, plot_name, measurement_type, area_sqm, area_hectares, area_acres,
                   perimeter_m, distance_m, volume_cut_m3, volume_fill_m3, volume_net_m3,
                   elevation_diff_m, reference_plane, notes, server_verified, created_at
            FROM measurements
            WHERE project_id=?
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()
    return render_template("measurements.html", project_id=project_id, measurements=rows, caps=capabilities())


@app.route("/save-measurement/<int:project_id>", methods=["POST"])
@login_required
def save_measurement(project_id):
    data = request.get_json(silent=True) or {}
    plot_name = str(data.get("plot_name", "")).strip()
    coordinates = data.get("coordinates")
    notes = str(data.get("notes", "")).strip()[:500]
    if not plot_name or not isinstance(coordinates, list) or len(coordinates) < 3:
        return jsonify({"success": False, "message": "Plot name and at least 3 polygon coordinates are required."}), 400
    try:
        # Always compute authoritative geodesic area & perimeter server-side (never trust client area!)
        geom = compute_geodesic_area_and_perimeter(coordinates)
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400

    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return jsonify({"success": False, "message": "Project not found."}), 404
        cur = conn.execute(
            """
            INSERT INTO measurements (
                project_id, plot_name, measurement_type, area_sqm, area_hectares,
                area_acres, perimeter_m, notes, crs, server_verified, coordinates
            )
            VALUES (?, ?, 'area', ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                project_id, plot_name[:120], geom["area_sqm"], geom["area_hectares"],
                geom["area_acres"], geom["perimeter_m"], notes, geom["crs"],
                json.dumps(coordinates),
            ),
        )
        mid = int(cur.lastrowid)
    return jsonify({
        "success": True,
        "id": mid,
        "message": "Measurement verified and saved.",
        "area_sqm": round(geom["area_sqm"], 2),
        "area_hectares": round(geom["area_hectares"], 4),
        "area_acres": round(geom["area_acres"], 4),
        "perimeter_m": round(geom["perimeter_m"], 2),
        "server_verified": True,
    })


@app.route("/delete-measurement/<int:project_id>/<int:measurement_id>", methods=["POST"])
@login_required
def delete_measurement(project_id, measurement_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return "Project Not Found", 404
        conn.execute("DELETE FROM measurements WHERE id=? AND project_id=?", (measurement_id, project_id))
    return redirect(url_for("view_measurements", project_id=project_id))


def _fmt(value, digits):
    return "" if value is None else f"{value:,.{digits}f}"


def _fetch_measurements(project_id):
    with db() as conn:
        if not owned_project_exists(conn, project_id):
            return None
        return conn.execute(
            """
            SELECT plot_name, area_sqm, area_hectares, area_acres, perimeter_m, created_at
            FROM measurements
            WHERE project_id=?
            ORDER BY id DESC
            """,
            (project_id,),
        ).fetchall()


@app.route("/export-measurements/<int:project_id>/pdf")
@login_required
def export_measurements_pdf(project_id):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        return "PDF export requires 'reportlab'. Install with: pip install reportlab", 503

    measurements = _fetch_measurements(project_id)
    if measurements is None:
        return "Project Not Found", 404
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), title="AeroMap AI - Measurement Report", author="AeroMap AI")
    styles = getSampleStyleSheet()
    elements = [Paragraph("AeroMap AI - Measurement Report (WGS84 Geodesic)", styles["Title"]), Spacer(1, 20)]
    data = [["Plot Name", "Area (sqm)", "Hectares", "Acres", "Perimeter (m)", "Created At"]]
    for m in measurements:
        data.append([m[0], _fmt(m[1], 2), _fmt(m[2], 4), _fmt(m[3], 4), _fmt(m[4], 2), str(m[5])])
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f5c38")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(table)
    doc.build(elements)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f"project_{project_id}_measurements.pdf", mimetype="application/pdf")


@app.route("/export-measurements/<int:project_id>/excel")
@login_required
def export_measurements_excel(project_id):
    try:
        from openpyxl import Workbook
    except ImportError:
        return "Excel export requires 'openpyxl'. Install with: pip install openpyxl", 503

    measurements = _fetch_measurements(project_id)
    if measurements is None:
        return "Project Not Found", 404
    wb = Workbook()
    ws = wb.active
    ws.title = "Measurements"
    ws.append(["Plot Name", "Area (sqm)", "Hectares", "Acres", "Perimeter (m)", "Created At"])
    for m in measurements:
        ws.append([m[0], round(m[1] or 0, 2), round(m[2] or 0, 4), round(m[3] or 0, 4), round(m[4] or 0, 2), m[5]])
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output, as_attachment=True,
        download_name=f"project_{project_id}_measurements.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ==========================================
# LIVE DRONE TRACKING (PRESERVED)
# ==========================================
def make_drone_token(user_id):
    sig = hmac.new(config.SECRET_KEY.encode(), f"drone:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{user_id}.{sig}"


def user_from_drone_token(token):
    if not config.ALLOW_LEGACY_DRONE_TOKEN:
        return None
    try:
        user_id, _ = token.split(".", 1)
        user_id = int(user_id)
    except (ValueError, AttributeError):
        return None
    return user_id if hmac.compare_digest(make_drone_token(user_id), token) else None


@app.route("/live")
@login_required
def live_view():
    project_id = request.args.get("project", type=int)
    with db() as conn:
        all_projects = conn.execute(
            "SELECT id, project_name FROM projects WHERE owner_id=? ORDER BY id DESC",
            (session["user_id"],),
        ).fetchall()
    selected = next((p for p in all_projects if p["id"] == project_id), None)
    info = load_ortho_info(project_id) if selected else None
    cfg = {
        "bounds": info["bounds"] if info else None,
        "tiles_url": info["tiles_url"] if info else None,
        "min_zoom": info["min_zoom"] if info else None,
        "max_zoom": info["max_zoom"] if info else None,
    }
    return render_template(
        "live.html",
        projects=all_projects,
        selected_project=selected,
        cfg=cfg,
        token=make_drone_token(session["user_id"]),
        base_url=request.host_url.rstrip("/"),
    )


@app.route("/api/drone/connect", methods=["POST"])
@login_required
def drone_connect():
    data = request.get_json(silent=True) or {}
    try:
        get_hub(session["user_id"]).connect(
            data.get("source"),
            connection=data.get("connection", ""),
            lat=data.get("lat"),
            lon=data.get("lon"),
        )
    except ValueError as error:
        return jsonify({"ok": False, "message": str(error)}), 400
    return jsonify({"ok": True})


@app.route("/api/drone/disconnect", methods=["POST"])
@login_required
def drone_disconnect():
    get_hub(session["user_id"]).disconnect()
    return jsonify({"ok": True})


@app.route("/api/drone/telemetry")
@login_required
def drone_telemetry():
    since = request.args.get("since", 0, type=int)
    return jsonify(get_hub(session["user_id"]).snapshot(since))


@app.route("/api/drone/push", methods=["POST"])
def drone_push():
    if not rate_limiter.allow(f"drone_push:{client_ip()}", config.DRONE_PUSH_RATE_LIMIT_MAX, config.DRONE_PUSH_RATE_LIMIT_WINDOW_S):
        return jsonify({"ok": False, "message": "Rate limit exceeded."}), 429
    user_id = session.get("user_id")
    if user_id is None:
        header = request.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else request.headers.get("X-Drone-Token", "")
        user_id = lookup_user_by_api_token(token) or user_from_drone_token(token)
    if user_id is None:
        return jsonify({"ok": False, "message": "Invalid or missing token."}), 401
    try:
        get_hub(user_id).push(request.get_json(silent=True))
    except ValueError as error:
        return jsonify({"ok": False, "message": str(error)}), 400
    return jsonify({"ok": True})


@app.route("/api/drone/track.geojson")
@login_required
def drone_track_geojson():
    return Response(
        json.dumps(get_hub(session["user_id"]).geojson()),
        mimetype="application/geo+json",
        headers={"Content-Disposition": "attachment; filename=drone_track.geojson"},
    )


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(
        host=host,
        port=port,
        debug=host in ("127.0.0.1", "localhost"),
        use_reloader=False,
        threaded=True,
    )

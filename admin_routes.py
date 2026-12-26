"""Phase 5 Blueprint: Administration (RBAC, Orgs, Audit Logs), System Settings, Notifications & Health."""
import json
import os
import re
from pathlib import Path

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

import config
from db import LATEST_SCHEMA_VERSION, db, db_backend
from raster_processor import capabilities
from rbac import ROLES, ROLE_LABELS, ROLE_PERMISSIONS, require_admin_role
from resource_manager import analyze_project_dataset, estimate_workload, get_system_resources
from security import client_ip, log_audit
from storage_backend import get_storage_backend
from task_queue import task_queue

admin_bp = Blueprint("admin_bp", __name__)


def _uid():
    return session.get("user_id")


def _is_admin() -> bool:
    return (session.get("role") or "").lower() in ("super_admin", "admin")


# ============================================================ Health (public, no secrets)
@admin_bp.route("/api/health")
def api_health():
    db_ok = False
    schema_ver = None
    try:
        with db() as conn:
            row = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
            schema_ver = int(row[0]) if row else None
            db_ok = True
    except Exception:
        db_ok = False
    storage = get_storage_backend()
    sh = storage.health()
    ok = db_ok and sh.get("ok", False)
    return jsonify({
        "status": "ok" if ok else "degraded",
        "database": {"backend": db_backend(), "ok": db_ok, "schema_version": schema_ver},
        "storage": {"backend": storage.name, "ok": sh.get("ok", False)},
        "queue": task_queue.snapshot(),
    }), (200 if ok else 503)


@admin_bp.route("/api/system/status")
def api_system_status():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    storage = get_storage_backend()
    return jsonify({
        "ok": True,
        "schema_version": LATEST_SCHEMA_VERSION,
        "cpu_count": os.cpu_count() or 1,
        "storage": storage.health(),
        "libraries": capabilities(),
        "queue": task_queue.snapshot(),
        "roles": list(ROLES),
        "resources": get_system_resources(),
    })


@admin_bp.route("/api/system/resources")
def api_system_resources():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    return jsonify({"ok": True, "resources": get_system_resources()})


@admin_bp.route("/api/projects/<int:project_id>/estimate-resources", methods=["GET", "POST"])
def api_estimate_resources(project_id):
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        proj = conn.execute("SELECT id, owner_id, organization_id, shared_with_org FROM projects WHERE id=?", (project_id,)).fetchone()
    if proj is None:
        return jsonify({"ok": False, "message": "Project not found."}), 404
    role = (session.get("role") or "").lower()
    if role != "super_admin" and proj["owner_id"] != _uid():
        if not (proj["shared_with_org"] and session.get("organization_id") is not None and proj["organization_id"] == session.get("organization_id")):
            return jsonify({"ok": False, "message": "Project not found."}), 404

    payload = request.get_json(silent=True) or {}
    preset = str(payload.get("preset") or request.args.get("preset") or "standard")
    dataset = analyze_project_dataset(project_id)
    node_total = node_avail = node_cpus = None
    node_id = payload.get("node_id") or request.args.get("node_id", type=int)
    if node_id:
        with db() as conn:
            nr = conn.execute("SELECT last_info_json FROM processing_nodes WHERE id=?", (node_id,)).fetchone()
        if nr and nr["last_info_json"]:
            try:
                ni = json.loads(nr["last_info_json"])
                if ni.get("totalMemory"):
                    node_total = float(ni["totalMemory"]) / (1024 ** 3)
                if ni.get("availableMemory"):
                    node_avail = float(ni["availableMemory"]) / (1024 ** 3)
                if ni.get("cpuCores"):
                    node_cpus = int(ni["cpuCores"])
            except Exception:
                pass
    est = estimate_workload(dataset, node_total, node_avail, node_cpus, requested_preset=preset)
    return jsonify({"ok": True, "dataset": dataset, "estimate": est, "resources": get_system_resources()})


# ============================================================ HTML PAGES
@admin_bp.route("/admin")
def admin_page():
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    if not _is_admin():
        return "Administrator privileges required.", 403
    with db() as conn:
        users = [dict(r) for r in conn.execute(
            """
            SELECT u.id, u.username, u.email, u.role, u.is_active, u.organization_id,
                   u.created_at, o.name AS org_name
            FROM users u
            LEFT JOIN organizations o ON o.id=u.organization_id
            ORDER BY u.id ASC
            """
        ).fetchall()]
        orgs = [dict(r) for r in conn.execute(
            """
            SELECT o.*, (SELECT COUNT(*) FROM users u WHERE u.organization_id=o.id) AS user_count,
                   (SELECT COUNT(*) FROM projects p WHERE p.organization_id=o.id) AS project_count
            FROM organizations o ORDER BY o.id ASC
            """
        ).fetchall()]
        audits = [dict(r) for r in conn.execute(
            """
            SELECT a.*, u.username FROM audit_logs a
            LEFT JOIN users u ON u.id=a.user_id
            ORDER BY a.id DESC LIMIT 60
            """
        ).fetchall()]
    storage = get_storage_backend()
    return render_template(
        "admin.html",
        users=users,
        orgs=orgs,
        audits=audits,
        roles=ROLES,
        role_labels=ROLE_LABELS,
        role_permissions=ROLE_PERMISSIONS,
        storage_health=storage.health(),
        storage_mb=round(storage.usage_bytes() / (1024 * 1024), 2),
        queue_info=task_queue.snapshot(),
        schema_version=LATEST_SCHEMA_VERSION,
    )


@admin_bp.route("/settings")
def settings_page():
    uid = _uid()
    if uid is None:
        return redirect(url_for("login"))
    with db() as conn:
        rows = conn.execute("SELECT key, value, updated_at FROM system_settings ORDER BY key").fetchall()
        settings = {r["key"]: r["value"] for r in rows}
        notifs = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,)
        ).fetchall()]
    return render_template(
        "settings.html",
        settings=settings,
        notifications=notifs,
        caps=capabilities(),
        storage_backend=get_storage_backend().name,
        is_admin=_is_admin(),
    )


# ============================================================ ADMIN REST APIs
@admin_bp.route("/api/admin/users", methods=["GET", "POST"])
@require_admin_role
def api_admin_users():
    with db() as conn:
        if request.method == "GET":
            rows = [dict(r) for r in conn.execute(
                "SELECT id, username, email, role, is_active, organization_id, created_at FROM users ORDER BY id ASC"
            ).fetchall()]
            return jsonify({"ok": True, "users": rows})

        data = request.get_json(silent=True) or {}
        username = str(data.get("username", "")).strip()[:80]
        email = str(data.get("email", "")).strip().lower()[:254]
        password = str(data.get("password", ""))
        role = str(data.get("role", "survey_engineer")).strip().lower()
        org_id = data.get("organization_id")
        if not username or "@" not in email or len(password) < 8:
            return jsonify({"ok": False, "message": "Valid username, email, and 8+ char password required."}), 400
        if role not in ROLES:
            return jsonify({"ok": False, "message": f"Invalid role. Allowed: {', '.join(ROLES)}."}), 400
        try:
            cur = conn.execute(
                "INSERT INTO users (username, email, password, role, organization_id, is_active) VALUES (?, ?, ?, ?, ?, 1)",
                (username, email, generate_password_hash(password), role, org_id),
            )
            new_uid = int(cur.lastrowid)
        except Exception as exc:
            return jsonify({"ok": False, "message": f"Could not create user: {exc}"}), 409
    log_audit(_uid(), "admin.user_create", "user", new_uid, {"role": role}, client_ip())
    return jsonify({"ok": True, "id": new_uid}), 201


@admin_bp.route("/api/admin/users/<int:target_id>", methods=["PATCH"])
@require_admin_role
def api_admin_user_update(target_id):
    data = request.get_json(silent=True) or {}
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (target_id,)).fetchone()
        if row is None:
            return jsonify({"ok": False, "message": "User not found."}), 404
        role = str(data.get("role", row["role"])).strip().lower()
        if role not in ROLES and role != "user":
            return jsonify({"ok": False, "message": "Invalid role."}), 400
        is_active = int(bool(data.get("is_active", row["is_active"] if row["is_active"] is not None else 1)))
        org_id = data.get("organization_id", row["organization_id"])
        conn.execute(
            "UPDATE users SET role=?, is_active=?, organization_id=? WHERE id=?",
            (role, is_active, org_id, target_id),
        )
    log_audit(_uid(), "admin.user_update", "user", target_id, {"role": role, "is_active": is_active}, client_ip())
    return jsonify({"ok": True})


@admin_bp.route("/api/admin/organizations", methods=["GET", "POST"])
@require_admin_role
def api_admin_orgs():
    with db() as conn:
        if request.method == "GET":
            rows = [dict(r) for r in conn.execute("SELECT * FROM organizations ORDER BY id ASC").fetchall()]
            return jsonify({"ok": True, "organizations": rows})
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()[:160]
        if not name:
            return jsonify({"ok": False, "message": "Organization name is required."}), 400
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80] or "org"
        quota = max(100, int(data.get("storage_quota_mb", 51200) or 51200))
        try:
            cur = conn.execute(
                "INSERT INTO organizations (name, slug, storage_quota_mb) VALUES (?, ?, ?)",
                (name, slug, quota),
            )
            oid = int(cur.lastrowid)
        except Exception as exc:
            return jsonify({"ok": False, "message": f"Organization already exists or invalid: {exc}"}), 409
    log_audit(_uid(), "admin.org_create", "organization", oid, {"name": name}, client_ip())
    return jsonify({"ok": True, "id": oid, "slug": slug}), 201


@admin_bp.route("/api/admin/audit-logs")
@require_admin_role
def api_admin_audit_logs():
    limit = min(500, max(1, request.args.get("limit", 100, type=int)))
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            """
            SELECT a.*, u.username FROM audit_logs a
            LEFT JOIN users u ON u.id=a.user_id
            ORDER BY a.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()]
    return jsonify({"ok": True, "logs": rows})


# ============================================================ SETTINGS & NOTIFICATIONS
ALLOWED_SETTING_KEYS = {
    "default_company_name",
    "default_crs",
    "max_concurrent_tasks",
    "default_report_disclaimer",
}


@admin_bp.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if _uid() is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        if request.method == "GET":
            rows = conn.execute("SELECT key, value FROM system_settings").fetchall()
            return jsonify({"ok": True, "settings": {r["key"]: r["value"] for r in rows}})
        if not _is_admin():
            return jsonify({"ok": False, "error": "Administrator privileges required to modify system settings."}), 403
        data = request.get_json(silent=True) or {}
        for k, v in data.items():
            if k not in ALLOWED_SETTING_KEYS:
                continue
            conn.execute(
                """
                INSERT INTO system_settings (key, value, updated_by, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=CURRENT_TIMESTAMP
                """,
                (k, str(v)[:1000], _uid()),
            )
    log_audit(_uid(), "settings.update", "settings", None, {"keys": [k for k in data if k in ALLOWED_SETTING_KEYS]}, client_ip())
    return jsonify({"ok": True})


@admin_bp.route("/api/notifications")
def api_notifications():
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,)
        ).fetchall()]
    return jsonify({"ok": True, "notifications": rows})


@admin_bp.route("/api/notifications/<int:nid>/read", methods=["POST"])
def api_notification_read(nid):
    uid = _uid()
    if uid is None:
        return jsonify({"ok": False, "error": "Authentication required."}), 401
    with db() as conn:
        conn.execute("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?", (nid, uid))
    return jsonify({"ok": True})

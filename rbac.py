"""Enterprise Role-Based Access Control (RBAC) & organization isolation helpers."""
from functools import wraps

from flask import jsonify, session

ROLES = (
    "super_admin",
    "admin",
    "survey_engineer",
    "drone_pilot",
    "gis_analyst",
    "viewer",
    "client",
)

ROLE_LABELS = {
    "super_admin": "Super Administrator",
    "admin": "Administrator",
    "survey_engineer": "Survey Engineer",
    "drone_pilot": "Drone Pilot",
    "gis_analyst": "GIS Analyst",
    "viewer": "Viewer",
    "client": "Client",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "super_admin": {"*"},
    "admin": {
        "admin.view", "users.manage", "orgs.view", "settings.manage", "nodes.manage",
        "audit.view", "projects.create", "projects.edit", "projects.delete", "projects.view",
        "images.upload", "tasks.manage", "gis.edit", "gcp.manage", "reports.generate", "drone.live",
    },
    "survey_engineer": {
        "projects.create", "projects.edit", "projects.delete", "projects.view",
        "images.upload", "tasks.manage", "gis.edit", "gcp.manage", "reports.generate", "drone.live",
    },
    "drone_pilot": {
        "projects.view", "images.upload", "drone.live",
    },
    "gis_analyst": {
        "projects.view", "gis.edit", "gcp.manage", "reports.generate",
    },
    "viewer": {"projects.view"},
    "client": {"projects.view"},
    # Backward compatibility for legacy accounts created before Phase 5
    "user": {
        "projects.create", "projects.edit", "projects.delete", "projects.view",
        "images.upload", "tasks.manage", "gis.edit", "gcp.manage", "reports.generate", "drone.live",
    },
}


def normalize_role(role: str | None) -> str:
    r = (role or "survey_engineer").strip().lower()
    if r == "user":
        return "survey_engineer"
    return r if r in ROLES else "viewer"


def has_permission(role: str | None, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get((role or "viewer").strip().lower(), set())
    return "*" in perms or permission in perms


def current_role() -> str:
    return (session.get("role") or "viewer").strip().lower()


def require_permission(permission: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                return jsonify({"ok": False, "error": "Authentication required."}), 401
            if not has_permission(current_role(), permission):
                return jsonify({"ok": False, "error": f"Insufficient permissions (requires '{permission}')."}), 403
            return view(*args, **kwargs)
        return wrapped
    return decorator


def require_admin_role(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "Authentication required."}), 401
        if current_role() not in ("super_admin", "admin"):
            return jsonify({"ok": False, "error": "Administrator privileges required."}), 403
        return view(*args, **kwargs)
    return wrapped

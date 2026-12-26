"""Security utilities: CSRF protection, headers, safe paths, rate limiting, audit logs."""
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from flask import jsonify, request, session

import config
from db import db

CSRF_SESSION_KEY = "_csrf_token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
CSRF_EXEMPT_ENDPOINTS = {"drone_push"}


# ------------------------------------------------------------------ CSRF
def get_csrf_token() -> str:
    """Return the active session CSRF token, creating one if absent."""
    token = session.get(CSRF_SESSION_KEY)
    if not token or not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def validate_csrf() -> bool:
    """Validate CSRF token for mutating requests. Returns True if valid."""
    if not config.CSRF_ENABLED:
        return True
    if request.method in SAFE_METHODS:
        return True
    if request.endpoint in CSRF_EXEMPT_ENDPOINTS:
        return True

    expected = session.get(CSRF_SESSION_KEY)
    if not expected:
        return False

    provided = (
        request.headers.get("X-CSRF-Token")
        or request.headers.get("X-CSRFToken")
        or request.form.get("csrf_token")
    )
    if not provided and request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            provided = payload.get("csrf_token")

    if not provided or not isinstance(provided, str):
        return False
    return hmac.compare_digest(expected, provided)


def csrf_error_response():
    """Return JSON or HTML 400 response depending on client Accept/path."""
    if request.path.startswith("/api/") or request.is_json or request.accept_mimetypes.best == "application/json":
        return jsonify({"ok": False, "success": False, "message": "Invalid or missing CSRF token."}), 400
    return "Invalid or missing CSRF token. Please reload the page and try again.", 400


# ------------------------------------------------------- Security Headers
def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self' https: http:; "
        "font-src 'self' data:; "
        "frame-ancestors 'self';",
    )
    return response


# ------------------------------------------------------- Path Safety
def safe_child_path(base_dir: Path, *parts: str) -> Path | None:
    """Resolve parts inside base_dir and reject any path traversal outside base_dir."""
    base_resolved = Path(base_dir).resolve()
    try:
        target = base_resolved.joinpath(*parts).resolve()
    except (ValueError, OSError):
        return None
    if target == base_resolved or base_resolved in target.parents:
        return target
    return None


# ------------------------------------------------------- Rate Limiting
class SlidingWindowRateLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._events = defaultdict(deque)

    def allow(self, key: str, max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._events[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_requests:
                return False
            q.append(now)
            return True

    def reset(self):
        with self._lock:
            self._events.clear()


rate_limiter = SlidingWindowRateLimiter()


def client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or (request.remote_addr or "unknown")


# ------------------------------------------------------- Audit Logging
def log_audit(
    user_id,
    action: str,
    resource_type: str = "",
    resource_id=None,
    details: dict | None = None,
    ip_address: str | None = None,
):
    """Best-effort audit record writer (never crashes primary request)."""
    try:
        with db() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (user_id, action, resource_type, resource_id, details_json, ip_address)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    str(action)[:80],
                    str(resource_type)[:60],
                    str(resource_id)[:60] if resource_id is not None else None,
                    json.dumps(details or {}),
                    (ip_address or "")[:64],
                ),
            )
    except Exception:
        pass

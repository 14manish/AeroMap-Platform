"""Comprehensive Phase 5 test suite: RBAC, Orgs, Admin/Settings, Storage, ORM, Migration CLI & Docker Compose."""
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from rbac import ROLES, has_permission, normalize_role
from scripts.migrate_sqlite_to_pg import migrate
from security import rate_limiter
from storage_backend import LocalStorageBackend


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    if not m:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m
    return m.group(1)


@pytest.fixture()
def isolated_app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "db" / "users.db")
    monkeypatch.setattr(config, "DATABASE_BACKUP_DIR", tmp_path / "db" / "backups")
    monkeypatch.setattr(config, "UPLOAD_FOLDER", tmp_path / "static_uploads")
    monkeypatch.setattr(config, "ODM_ROOT", tmp_path / "odm_datasets")
    monkeypatch.setattr(config, "ORTHO_ROOT", tmp_path / "ortho")
    monkeypatch.setattr(config, "STORAGE_ROOT", tmp_path / "storage")
    monkeypatch.setattr(config, "PRIVATE_UPLOAD_ROOT", tmp_path / "storage" / "uploads")
    monkeypatch.setattr(config, "CHUNK_UPLOAD_ROOT", tmp_path / "storage" / "chunks")
    monkeypatch.setattr(config, "ASSETS_ROOT", tmp_path / "storage" / "assets")
    monkeypatch.setattr(config, "TILES_ROOT", tmp_path / "storage" / "tiles")
    rate_limiter.reset()
    config.ensure_runtime_dirs()
    db_mod.init_db()
    import app as app_mod
    app_mod.app.config["TESTING"] = True
    return app_mod, app_mod.app.test_client()


def _signup_login(client, username, email, password="password123"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": password})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": password})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


def test_rbac_matrix_and_storage_backend(tmp_path):
    assert len(ROLES) == 7
    assert has_permission("super_admin", "anything.at.all")
    assert has_permission("admin", "users.manage")
    assert not has_permission("survey_engineer", "users.manage")
    assert has_permission("drone_pilot", "drone.live")
    assert not has_permission("drone_pilot", "tasks.manage")
    assert has_permission("gis_analyst", "gis.edit")
    assert has_permission("viewer", "projects.view")
    assert not has_permission("viewer", "projects.create")
    assert normalize_role("user") == "survey_engineer"

    st = LocalStorageBackend(tmp_path / "store")
    st.put_bytes("projects/1/raw/a.bin", b"hello-aeromap")
    assert st.exists("projects/1/raw/a.bin")
    assert st.get_bytes("projects/1/raw/a.bin") == b"hello-aeromap"
    assert st.usage_bytes("projects/1") == len(b"hello-aeromap")
    assert st.health()["ok"] is True
    st.delete("projects/1/raw/a.bin")
    assert not st.exists("projects/1/raw/a.bin")
    with pytest.raises(ValueError, match="path traversal"):
        st.put_bytes("../../evil.txt", b"no")


def test_pg_models_docker_compose_and_migration_dry_run(tmp_path):
    # SQLAlchemy + GeoAlchemy2 ORM schema validity
    from models_pg import Base
    expected = {"organizations", "users", "projects", "project_images", "processing_nodes",
                "processing_tasks", "project_assets", "measurements", "ground_control_points", "audit_logs"}
    assert expected.issubset(set(Base.metadata.tables.keys()))

    # docker-compose.yml valid YAML with required services
    dc = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for svc in ("web", "worker", "db", "redis", "minio", "nodeodm", "nginx"):
        assert svc in dc["services"]

    # Migration CLI dry-run on temp SQLite DB
    db_path = tmp_path / "dry.db"
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    conn.execute("INSERT INTO users (username) VALUES ('alice')")
    conn.commit()
    conn.close()
    res = migrate(db_path, "", dry_run=True)
    assert res["mode"] == "dry_run" and res["tables"]["users"] == 1


def test_phase5_http_rbac_admin_settings_health(isolated_app):
    app_mod, admin_client = isolated_app
    # Public health endpoint
    h = admin_client.get("/api/health").get_json()
    assert h["status"] == "ok" and h["database"]["schema_version"] == db_mod.LATEST_SCHEMA_VERSION

    # First registered user becomes super_admin
    csrf_admin = _signup_login(admin_client, "rootadmin", "root@example.com")
    hdrs = {"X-CSRF-Token": csrf_admin}
    assert admin_client.get("/admin").status_code == 200
    assert admin_client.get("/settings").status_code == 200
    assert admin_client.get("/api/system/status").get_json()["ok"] is True

    # Create org & user & update role & settings
    org = admin_client.post("/api/admin/organizations", headers=hdrs, json={"name": "SkySurvey Ltd", "storage_quota_mb": 20480}).get_json()
    assert org["ok"]
    u2 = admin_client.post("/api/admin/users", headers=hdrs, json={
        "username": "pilot1", "email": "pilot@example.com", "password": "password123",
        "role": "drone_pilot", "organization_id": org["id"],
    }).get_json()
    assert u2["ok"]
    assert admin_client.patch(f"/api/admin/users/{u2['id']}", headers=hdrs, json={"role": "gis_analyst"}).get_json()["ok"]
    assert admin_client.get("/api/admin/audit-logs").get_json()["ok"]
    assert admin_client.post("/api/settings", headers=hdrs, json={"default_company_name": "SkySurvey"}).get_json()["ok"]
    assert admin_client.get("/api/settings").get_json()["settings"]["default_company_name"] == "SkySurvey"

    # Non-admin user MUST get 403 on admin endpoints & settings modification
    user_client = app_mod.app.test_client()
    csrf_u = _signup_login(user_client, "eng1", "eng@example.com")
    assert user_client.get("/admin").status_code == 403
    assert user_client.get("/api/admin/users").status_code == 403
    assert user_client.get("/api/admin/audit-logs").status_code == 403
    assert user_client.post("/api/settings", headers={"X-CSRF-Token": csrf_u}, json={"default_company_name": "Hack"}).status_code == 403
    assert user_client.get("/settings").status_code == 200  # read-only allowed

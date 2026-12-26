"""Phase 9 full hardening tests: PG SQL translator, per-route RBAC, org isolation, offline Leaflet, split-merge, CSP."""
import re
from pathlib import Path

from werkzeug.security import generate_password_hash

import app as aeromap_app
import db as db_mod
from processing_config import OPTION_SPECS, PRESETS, validate_and_build_options


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m
    return m.group(1)


def _login(client, email: str, password: str) -> str:
    r = client.get("/login")
    client.post("/login", data={"email": email, "password": password, "csrf_token": _csrf(r.get_data(as_text=True))})
    return _csrf(client.get("/dashboard").get_data(as_text=True))


def test_pg_sql_translator_and_ddl_conversion():
    sql, ret = db_mod._translate_sql_to_pg("INSERT INTO projects (project_name, notes) VALUES (?, 'what?')")
    assert sql == "INSERT INTO projects (project_name, notes) VALUES (%s, 'what?') RETURNING id"
    assert ret is True

    sql2, ret2 = db_mod._translate_sql_to_pg("INSERT OR IGNORE INTO organizations (name, slug) VALUES (?, ?)")
    assert "ON CONFLICT DO NOTHING" in sql2 and "RETURNING id" in sql2 and ret2 is True

    sql3, ret3 = db_mod._translate_sql_to_pg("INSERT INTO schema_meta (key, value) VALUES (?, ?)")
    assert "RETURNING id" not in sql3 and ret3 is False

    stmts = db_mod._sqlite_ddl_to_pg("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v REAL);")
    assert "SERIAL PRIMARY KEY" in stmts[0] and "DOUBLE PRECISION" in stmts[0]


def test_offline_leaflet_and_csp_no_cdn_scripts():
    repo = Path(aeromap_app.__file__).resolve().parent
    for fname in ("leaflet/leaflet.js", "leaflet/leaflet.css", "leaflet-draw/leaflet.draw.js", "leaflet-draw/leaflet.draw.css"):
        assert (repo / "static" / "vendor" / fname).is_file(), f"Missing vendored {fname}"

    for tpl in ("gcp.html", "live.html", "map_viewer.html", "project.html"):
        txt = (repo / "templates" / tpl).read_text(encoding="utf-8")
        assert "unpkg.com" not in txt, f"CDN unpkg.com still referenced in {tpl}"

    client = aeromap_app.app.test_client()
    resp = client.get("/login")
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp and "unpkg.com" not in csp


def test_odm_split_merge_options_and_preset():
    for opt in ("split", "split-overlap", "sfm-algorithm", "auto-boundary-distance", "orthophoto-kmz", "tiles", "3d-tiles"):
        assert opt in OPTION_SPECS
    assert "large_dataset" in PRESETS
    key, opts = validate_and_build_options("large_dataset")
    assert key == "large_dataset" and opts["split"] == 200 and opts["split-overlap"] == 150.0


def test_per_route_rbac_org_sharing_and_legacy_drone_token(tmp_path, monkeypatch):
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "p9full.db")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()

    pw = generate_password_hash("Password123!")
    with db_mod.db() as conn:
        org1 = conn.execute("INSERT INTO organizations (name, slug) VALUES ('Org One', 'org-one')").lastrowid
        org2 = conn.execute("INSERT INTO organizations (name, slug) VALUES ('Org Two', 'org-two')").lastrowid
        u_eng = conn.execute("INSERT INTO users (username, email, password, role, organization_id, is_active) VALUES ('eng', 'eng@t.local', ?, 'survey_engineer', ?, 1)", (pw, org1)).lastrowid
        u_view = conn.execute("INSERT INTO users (username, email, password, role, organization_id, is_active) VALUES ('vw', 'vw@t.local', ?, 'viewer', ?, 1)", (pw, org1)).lastrowid
        u_other = conn.execute("INSERT INTO users (username, email, password, role, organization_id, is_active) VALUES ('oth', 'oth@t.local', ?, 'survey_engineer', ?, 1)", (pw, org2)).lastrowid
        pid = conn.execute("INSERT INTO projects (project_name, owner_id, organization_id, shared_with_org) VALUES ('Shared Survey', ?, ?, 1)", (u_eng, org1)).lastrowid

    # Same-org viewer can VIEW shared project, but gets 403 on ALL mutating endpoints
    cv = aeromap_app.app.test_client()
    tv = _login(cv, "vw@t.local", "Password123!")
    assert cv.get(f"/project/{pid}").status_code == 200
    assert cv.post("/projects", data={"project_name": "Nope", "csrf_token": tv}).status_code == 403
    assert cv.post(f"/api/projects/{pid}/tasks", json={"preset": "fast"}, headers={"X-CSRF-Token": tv}).status_code == 403
    assert cv.post(f"/api/projects/{pid}/gcp", json={"label": "G1", "x": 1, "y": 1, "z": 1}, headers={"X-CSRF-Token": tv}).status_code == 403
    assert cv.post(f"/api/projects/{pid}/reports", json={"title": "R"}, headers={"X-CSRF-Token": tv}).status_code == 403
    assert cv.post(f"/api/projects/{pid}/ai/image-audit", json={}, headers={"X-CSRF-Token": tv}).status_code == 403
    assert cv.post(f"/delete_project/{pid}", data={"csrf_token": tv}).status_code == 403

    # Different-org engineer strictly gets 404 (isolated!)
    co = aeromap_app.app.test_client()
    _login(co, "oth@t.local", "Password123!")
    assert co.get(f"/project/{pid}").status_code == 404

    # Disabling legacy static drone token rejects HMAC tokens cleanly
    ce = aeromap_app.app.test_client()
    te = _login(ce, "eng@t.local", "Password123!")
    assert ce.post("/api/drone/connect", json={"source": "http"}, headers={"X-CSRF-Token": te}).status_code == 200
    legacy = aeromap_app.make_drone_token(u_eng)
    monkeypatch.setattr(aeromap_app.config, "ALLOW_LEGACY_DRONE_TOKEN", False)
    anon = aeromap_app.app.test_client()
    assert anon.post("/api/drone/push", headers={"X-Drone-Token": legacy}, json={"lat": 23.35, "lon": 85.33}).status_code == 401
    monkeypatch.setattr(aeromap_app.config, "ALLOW_LEGACY_DRONE_TOKEN", True)
    assert anon.post("/api/drone/push", headers={"X-Drone-Token": legacy}, json={"lat": 23.35, "lon": 85.33, "rel_alt": 40.0}).status_code == 200
    ce.post("/api/drone/disconnect", headers={"X-CSRF-Token": te})

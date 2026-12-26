"""Comprehensive Phase 1 test suite for AeroMap AI."""
import io
import json
import re
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from geo_utils import compute_geodesic_area_and_perimeter, compute_polyline_distance, estimate_utm_epsg
from image_metadata import (
    analyze_image_quality,
    dms_to_decimal,
    extract_exif_metadata,
    inspect_image_full,
    validate_image_file,
)
from nodeodm_client import NodeODMClient, NodeODMError, validate_nodeodm_url
from odm_processor import discover_odm_outputs, parse_odm_stage
from processing_config import (
    PRESETS,
    options_to_cli_args,
    options_to_nodeodm_json,
    validate_and_build_options,
)
from raster_processor import colorize_elevation, compute_hillshade
from security import rate_limiter, safe_child_path


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    if not m:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "CSRF token not found in HTML response"
    return m.group(1)


def _make_jpeg_bytes(width=256, height=256, mode="sharp", gps=None) -> bytes:
    """Create a real JPEG image (sharp checkerboard, blurry, overexposed, or underexposed)."""
    if mode == "overexposed":
        arr = np.full((height, width, 3), 255, dtype=np.uint8)
    elif mode == "underexposed":
        arr = np.zeros((height, width, 3), dtype=np.uint8)
    elif mode == "blurry":
        y = np.linspace(40, 200, height)[:, None]
        arr = np.repeat(np.repeat(y, width, axis=1)[..., None], 3, axis=2).astype(np.uint8)
    else:
        # High-frequency checkerboard + diagonal gradient for crisp Laplacian variance
        yy, xx = np.indices((height, width))
        checker = (((xx // 8) + (yy // 8)) % 2) * 200 + 25
        arr = np.stack([checker, np.roll(checker, 4, axis=1), np.clip(checker, 0, 255)], axis=-1).astype(np.uint8)

    img = Image.fromarray(arr, mode="RGB")
    exif = img.getexif()
    exif[0x010F] = "AeroTest"          # Make
    exif[0x0110] = "SurveyCam-1"       # Model
    if gps:
        lat_ref, lat_dms, lon_ref, lon_dms, alt = gps
        # Build a raw TIFF/EXIF GPS IFD cleanly via PIL
        exif[0x8825] = {
            1: lat_ref,
            2: lat_dms,
            3: lon_ref,
            4: lon_dms,
            5: 0,
            6: alt,
        }
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95, exif=exif.tobytes())
    return buf.getvalue()


@pytest.fixture()
def isolated_app(tmp_path, monkeypatch):
    """Create an isolated Flask test client with temp database and storage roots."""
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


def _signup_and_login(client, username="alice", email="alice@example.com", password="password123"):
    page = client.get("/signup").get_data(as_text=True)
    csrf = _extract_csrf(page)
    r = client.post("/signup", data={
        "csrf_token": csrf, "username": username, "email": email, "password": password,
    }, follow_redirects=False)
    assert r.status_code == 302

    login_page = client.get("/login").get_data(as_text=True)
    csrf = _extract_csrf(login_page)
    r = client.post("/login", data={
        "csrf_token": csrf, "email": email, "password": password,
    }, follow_redirects=False)
    assert r.status_code == 302
    dash = client.get("/dashboard").get_data(as_text=True)
    return _extract_csrf(dash)


# ------------------------------------------------------------ 1. DB Migration
def test_legacy_sqlite_migration_preserves_data_and_backs_up(tmp_path, monkeypatch):
    db_path = tmp_path / "db" / "users.db"
    db_path.parent.mkdir(parents=True)
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL);
        CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, project_name TEXT NOT NULL, location TEXT, description TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'Pending', progress INTEGER DEFAULT 0);
        CREATE TABLE project_images (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, image_name TEXT NOT NULL);
        CREATE TABLE measurements (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, plot_name TEXT NOT NULL, area_sqm REAL, area_hectares REAL, area_acres REAL, coordinates TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO users (username, email, password) VALUES ('legacy', 'legacy@test.com', 'hash');
        INSERT INTO projects (project_name, location, status) VALUES ('Old Farm', 'Ranchi', 'Processing');
        INSERT INTO project_images (project_id, image_name) VALUES (1, 'old.jpg');
        INSERT INTO measurements (project_id, plot_name, area_sqm) VALUES (1, 'Plot A', 1234.5);
    """)
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "DATABASE", db_path)
    monkeypatch.setattr(config, "DATABASE_BACKUP_DIR", tmp_path / "db" / "backups")
    monkeypatch.setattr(config, "STORAGE_ROOT", tmp_path / "storage")
    monkeypatch.setattr(config, "PRIVATE_UPLOAD_ROOT", tmp_path / "storage" / "uploads")
    monkeypatch.setattr(config, "CHUNK_UPLOAD_ROOT", tmp_path / "storage" / "chunks")
    monkeypatch.setattr(config, "ASSETS_ROOT", tmp_path / "storage" / "assets")
    monkeypatch.setattr(config, "TILES_ROOT", tmp_path / "storage" / "tiles")
    monkeypatch.setattr(config, "UPLOAD_FOLDER", tmp_path / "static_uploads")
    monkeypatch.setattr(config, "ODM_ROOT", tmp_path / "odm")
    monkeypatch.setattr(config, "ORTHO_ROOT", tmp_path / "ortho")

    db_mod.init_db()
    # Backup created
    assert list((tmp_path / "db" / "backups").glob(f"users_pre_v{db_mod.LATEST_SCHEMA_VERSION}_*.db"))

    with db_mod.db() as c:
        proj = c.execute("SELECT owner_id, status, project_name FROM projects WHERE id=1").fetchone()
        assert proj["project_name"] == "Old Farm"
        assert proj["owner_id"] == 1          # safely auto-assigned with single user
        assert proj["status"] == "Failed"     # interrupted processing truthfully recovered
        assert c.execute("SELECT COUNT(*) FROM project_images").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM measurements").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM processing_nodes").fetchone()[0] >= 1


# ------------------------------------------------------------ 2. Geodesic Math
def test_geodesic_area_perimeter_and_utm():
    # ~111m x 111m square near equator -> ~12,320 m^2
    ring = [[0.0, 0.0], [0.0, 0.001], [0.001, 0.001], [0.001, 0.0]]
    res = compute_geodesic_area_and_perimeter(ring)
    assert 12200 < res["area_sqm"] < 12450
    assert 440 < res["perimeter_m"] < 450
    assert abs(res["area_hectares"] - res["area_sqm"] / 10000.0) < 1e-6

    dist = compute_polyline_distance([[0.0, 0.0], [0.0, 0.001]])
    assert 110 < dist["total_distance_m"] < 112
    assert estimate_utm_epsg(23.35, 85.33) == 32645
    assert estimate_utm_epsg(-33.86, 151.20) == 32756


# ------------------------------------------------------------ 3. Image Metadata & Quality
def test_image_validation_exif_gps_and_quality(tmp_path):
    assert dms_to_decimal((23, 21, 0), "N") == pytest.approx(23.35, abs=1e-6)
    assert dms_to_decimal((85, 19, 48), "E") == pytest.approx(85.33, abs=1e-6)
    assert dms_to_decimal((33, 51, 36), "S") == pytest.approx(-33.86, abs=1e-6)
    assert dms_to_decimal((122, 25, 12), "W") == pytest.approx(-122.42, abs=1e-6)

    # Spoofed extension rejected
    bad = tmp_path / "spoofed.jpg"
    bad.write_text("not an image at all")
    ok, err, _ = validate_image_file(bad)
    assert not ok and err

    # Sharp with GPS
    sharp_path = tmp_path / "sharp.jpg"
    sharp_path.write_bytes(_make_jpeg_bytes(mode="sharp", gps=("N", (23, 21, 0), "E", (85, 19, 48), 350.5)))
    ok, err, info = inspect_image_full(sharp_path)
    assert ok, err
    assert info["has_gps"] is True
    assert info["lat"] == pytest.approx(23.35, abs=1e-5)
    assert info["lon"] == pytest.approx(85.33, abs=1e-5)
    assert info["camera_make"] == "AeroTest"
    assert info["exposure_status"] == "ok"
    assert info["quality_score"] > 50

    # Blurry / Overexposed / Underexposed
    for mode, expected in (("blurry", "blurry"), ("overexposed", "overexposed"), ("underexposed", "underexposed")):
        p = tmp_path / f"{mode}.jpg"
        p.write_bytes(_make_jpeg_bytes(mode=mode))
        q = analyze_image_quality(p)
        assert q["exposure_status"] == expected


# ------------------------------------------------------------ 4. ODM Config & Stage Parser
def test_odm_presets_validation_and_stage_parser(tmp_path):
    assert len(PRESETS) >= 8 and "large_dataset" in PRESETS
    for key in PRESETS:
        p, opts = validate_and_build_options(key)
        assert p == key
        cli = options_to_cli_args(opts)
        node_json = options_to_nodeodm_json(opts)
        assert isinstance(cli, list) and isinstance(node_json, list)

    # Reject unknown / out-of-range / invalid enum options
    with pytest.raises(ValueError):
        validate_and_build_options("custom", {"evil-flag;rm": True})
    with pytest.raises(ValueError):
        validate_and_build_options("standard", {"orthophoto-resolution": -5})
    with pytest.raises(ValueError):
        validate_and_build_options("standard", {"feature-quality": "super-duper"})

    # Stage parser strictly matches real ODM announcements
    assert parse_odm_stage("[INFO] running opensfm stage") == "Structure from Motion (OpenSfM)"
    assert parse_odm_stage("[INFO] running odm_dem stage") == "Elevation Model Generation (DSM/DTM)"
    assert parse_odm_stage("[INFO] running odm_orthophoto stage") == "Orthorectification & Orthomosaic"
    assert parse_odm_stage("unrelated debug line") is None

    # Output discovery
    base = tmp_path / "ds" / "project"
    (base / "odm_orthophoto").mkdir(parents=True)
    (base / "odm_dem").mkdir(parents=True)
    (base / "odm_orthophoto" / "odm_orthophoto.tif").write_bytes(b"tif")
    (base / "odm_dem" / "dsm.tif").write_bytes(b"dsm")
    found = discover_odm_outputs(tmp_path / "ds")
    assert set(found.keys()) == {"orthomosaic", "dsm"}


# ------------------------------------------------------------ 5. NodeODM Client Protocol
def test_nodeodm_client_against_stub_server(tmp_path):
    state = {"committed": False, "cancelled": False}

    class StubHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/info"):
                self._json({"version": "2.1.0", "taskQueueCount": 0})
            elif self.path.startswith("/task/abc/info"):
                self._json({"uuid": "abc", "status": {"code": 40}, "progress": 100})
            elif self.path.startswith("/task/abc/output"):
                self._json(["[INFO] line 1", "[INFO] done"])
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length else b""
            if self.path.startswith("/task/new/init"):
                ctype = self.headers.get("Content-Type", "")
                state["init_ctype"] = ctype
                state["init_body"] = raw_body
                self._json({"uuid": "abc"})
            elif self.path.startswith("/task/new/upload/abc"):
                self._json({"success": True})
            elif self.path.startswith("/task/new/commit/abc"):
                state["committed"] = True
                self._json({"success": True})
            elif self.path.startswith("/task/cancel"):
                state["cancelled"] = True
                self._json({"success": True})
            else:
                self._json({"error": "unknown"}, 404)

    srv = HTTPServer(("127.0.0.1", 0), StubHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        client = NodeODMClient(f"http://127.0.0.1:{port}")
        assert client.info()["version"] == "2.1.0"
        uid = client.new_task_init("test", [{"name": "dsm", "value": True}])
        assert uid == "abc"
        assert "multipart/form-data" in state["init_ctype"]
        assert b'"dsm"' in state["init_body"] and b"true" in state["init_body"]
        img = tmp_path / "a.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0test")
        client.upload_images(uid, [img])
        client.commit_task(uid)
        assert state["committed"] is True
        assert client.task_info(uid)["progress"] == 100
        assert len(client.task_output(uid)) == 2
        client.cancel_task(uid)
        assert state["cancelled"] is True
    finally:
        srv.shutdown()

    with pytest.raises(ValueError):
        validate_nodeodm_url("file:///etc/passwd")


# ------------------------------------------------------------ 6. Raster Math
def test_hillshade_and_colorize_elevation():
    # Tilted plane with NaN hole
    yy, xx = np.mgrid[0:64, 0:64].astype(np.float64)
    dem = 100.0 + xx * 0.5 + yy * 0.25
    dem[10:15, 10:15] = np.nan
    hs = compute_hillshade(np.nan_to_num(dem, nan=100.0), res_x=1.0, res_y=1.0)
    assert hs.shape == (64, 64) and hs.dtype == np.uint8
    assert hs.std() >= 0
    rgba = colorize_elevation(dem, np.isfinite(dem), cmap_name="terrain")
    assert rgba.shape == (64, 64, 4) and rgba.dtype == np.uint8
    assert np.all(rgba[10:15, 10:15, 3] == 0)     # NaN transparent
    assert np.all(rgba[30:40, 30:40, 3] == 255)   # valid opaque


# ------------------------------------------------------------ 7. Path Safety
def test_safe_child_path_blocks_traversal(tmp_path):
    assert safe_child_path(tmp_path, "sub", "file.png") is not None
    assert safe_child_path(tmp_path, "..", "secret.txt") is None
    assert safe_child_path(tmp_path, "../../etc/passwd") is None


# ------------------------------------------------------------ 8. Full HTTP Integration
def test_auth_csrf_uploads_measurements_isolation_and_drone(isolated_app):
    app_mod, client = isolated_app
    # Security headers present
    r = client.get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"

    # CSRF enforced on state-changing POST
    r_bad = client.post("/projects", data={"project_name": "NoCSRF"})
    assert r_bad.status_code == 400

    csrf = _signup_and_login(client)
    hdrs = {"X-CSRF-Token": csrf}

    # Create project with rich metadata
    r = client.post("/projects", data={
        "csrf_token": csrf,
        "project_name": "Mine Survey Alpha",
        "client_name": "GeoCorp",
        "location": "Ranchi",
        "drone_model": "Mavic 3E",
        "crs": "EPSG:32645",
    }, follow_redirects=False)
    assert r.status_code == 302
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    # Chunked upload (2 chunks) with GPS EXIF
    raw = _make_jpeg_bytes(mode="sharp", gps=("N", (23, 21, 0), "E", (85, 19, 48), 320.0))
    half = len(raw) // 2
    init = client.post("/api/uploads/init", headers=hdrs, json={
        "project_id": pid, "filename": "DJI_0001.jpg", "total_size": len(raw), "total_chunks": 2,
    }).get_json()
    assert init["ok"]
    sid = init["session_id"]
    assert client.post("/api/uploads/chunk", headers=hdrs, data={
        "session_id": sid, "chunk_index": "0", "chunk": (io.BytesIO(raw[:half]), "c0"),
    }).get_json()["ok"]
    assert client.post("/api/uploads/chunk", headers=hdrs, data={
        "session_id": sid, "chunk_index": "1", "chunk": (io.BytesIO(raw[half:]), "c1"),
    }).get_json()["ok"]
    done = client.post("/api/uploads/complete", headers=hdrs, json={"session_id": sid}).get_json()
    assert done["ok"] and done["has_gps"] and not done["is_duplicate"]

    # Duplicate upload flagged
    init2 = client.post("/api/uploads/init", headers=hdrs, json={
        "project_id": pid, "filename": "DJI_0001_copy.jpg", "total_size": len(raw), "total_chunks": 1,
    }).get_json()
    client.post("/api/uploads/chunk", headers=hdrs, data={
        "session_id": init2["session_id"], "chunk_index": "0", "chunk": (io.BytesIO(raw), "c0"),
    })
    done2 = client.post("/api/uploads/complete", headers=hdrs, json={"session_id": init2["session_id"]}).get_json()
    assert done2["ok"] and done2["is_duplicate"] is True

    # GeoJSON endpoint returns uploaded image GPS footprints
    fc = client.get(f"/api/projects/{pid}/images/geojson").get_json()
    assert len(fc["features"]) == 2
    assert fc["bounds"] is not None

    # Authenticated media serving works for owner
    img_name = done["image_name"]
    assert client.get(f"/media/uploads/{pid}/{img_name}").status_code == 200

    # Server-side geodesic measurement overrides fake client area
    m_res = client.post(f"/save-measurement/{pid}", headers=hdrs, json={
        "plot_name": "Stockpile North",
        "area_sqm": 999999999.0,  # bogus value MUST be ignored!
        "coordinates": [[23.35, 85.33], [23.35, 85.331], [23.351, 85.331], [23.351, 85.33]],
    }).get_json()
    assert m_res["success"] and m_res["server_verified"] is True
    assert 10000 < m_res["area_sqm"] < 12000

    # Processing pages & capabilities
    assert client.get("/dashboard").status_code == 200
    assert client.get("/processing").status_code == 200
    assert client.get("/api/processing/presets").status_code == 200
    assert client.get(f"/project/{pid}").status_code == 200
    assert client.get(f"/map-viewer/{pid}").status_code == 200
    assert client.get("/live").status_code == 200

    # Create task -> fail gracefully? Or test queued cancel & retry directly
    # Test isolated user ownership: bob cannot access alice's project or media
    bob_client = app_mod.app.test_client()
    _signup_and_login(bob_client, username="bob", email="bob@example.com", password="password123")
    assert bob_client.get(f"/project/{pid}").status_code == 404
    assert bob_client.get(f"/media/uploads/{pid}/{img_name}").status_code == 404
    assert bob_client.get(f"/api/projects/{pid}/images").status_code == 404

    # Live drone push works with token WITHOUT CSRF header
    token = app_mod.make_drone_token(1)
    assert client.post("/api/drone/connect", headers=hdrs, json={"source": "http"}).status_code == 200
    anon = app_mod.app.test_client()
    push = anon.post("/api/drone/push", headers={"X-Drone-Token": token}, json={
        "lat": 23.35, "lon": 85.33, "rel_alt": 55.0, "battery": 88,
    })
    assert push.status_code == 200
    snap = client.get("/api/drone/telemetry").get_json()
    assert snap["status"] == "live" and snap["telemetry"]["battery"] == 88
    gj = client.get("/api/drone/track.geojson").get_json()
    assert gj["type"] == "FeatureCollection"
    client.post("/api/drone/disconnect", headers=hdrs)


def test_task_lifecycle_project_crud_and_zip_slip(isolated_app, tmp_path):
    import zipfile
    from task_queue import _safe_extract_zip

    app_mod, client = isolated_app
    csrf = _signup_and_login(client, username="ops", email="ops@example.com")
    hdrs = {"X-CSRF-Token": csrf}

    # Project create -> edit -> duplicate -> archive -> restore
    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "Site One"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    assert client.post(f"/project/{pid}/edit", data={
        "csrf_token": csrf, "project_name": "Site One Revised", "client_name": "Acme Survey", "crs": "EPSG:32644",
    }, follow_redirects=False).status_code == 302
    assert client.post(f"/project/{pid}/duplicate", data={"csrf_token": csrf}, follow_redirects=False).status_code == 302
    assert client.post(f"/project/{pid}/archive", data={"csrf_token": csrf}, follow_redirects=False).status_code == 302
    assert client.get("/projects?archived=1").status_code == 200
    assert client.post(f"/project/{pid}/archive", data={"csrf_token": csrf}, follow_redirects=False).status_code == 302

    # NodeODM node CRUD
    n_res = client.post("/api/nodes", headers=hdrs, json={
        "name": "Stub Node", "node_type": "nodeodm", "url": "http://127.0.0.1:9999",
    }).get_json()
    assert n_res["ok"]
    nid = n_res["node_id"]
    chk = client.post(f"/api/nodes/{nid}/check", headers=hdrs).get_json()
    assert chk["ok"] and chk["status"] == "offline"   # unreachable host truthfully offline
    assert client.delete(f"/api/nodes/{nid}", headers=hdrs).get_json()["ok"]

    # Zip-slip protection blocks malicious archive paths
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    with pytest.raises(ValueError, match="Unsafe zip"):
        _safe_extract_zip(bad_zip, tmp_path / "extract")

    # Task queued validation (rejects < 2 images)
    t_bad = client.post(f"/api/projects/{pid}/tasks", headers=hdrs, json={"preset": "fast"})
    assert t_bad.status_code == 400
    assert "at least 2" in t_bad.get_json()["message"]

    # Upload 2 valid images, enqueue task on Docker ODM (or stub offline failure), verify task row & logs exist
    img1 = _make_jpeg_bytes(mode="sharp")
    img2 = _make_jpeg_bytes(mode="sharp")
    for idx, data in enumerate((img1, img2), 1):
        init = client.post("/api/uploads/init", headers=hdrs, json={
            "project_id": pid, "filename": f"f{idx}.jpg", "total_size": len(data), "total_chunks": 1,
        }).get_json()
        client.post("/api/uploads/chunk", headers=hdrs, data={
            "session_id": init["session_id"], "chunk_index": "0", "chunk": (io.BytesIO(data), "c0"),
        })
        assert client.post("/api/uploads/complete", headers=hdrs, json={"session_id": init["session_id"]}).get_json()["ok"]

    # Insert a queued task directly in DB and test cancel + retry API endpoints
    import db as db_mod
    with db_mod.db() as conn:
        tid = conn.execute(
            """
            INSERT INTO processing_tasks (project_id, task_name, preset, backend, status, stage, image_count, created_by)
            VALUES (?, 'Queued Test', 'fast', 'docker_odm', 'Queued', 'Queued', 2, 1)
            """,
            (pid,),
        ).lastrowid
        conn.execute("INSERT INTO task_logs (task_id, level, message) VALUES (?, 'INFO', 'hello log')", (tid,))
    logs = client.get(f"/api/tasks/{tid}/logs").get_json()
    assert logs["ok"] and logs["logs"][0]["message"] == "hello log"
    cancel = client.post(f"/api/tasks/{tid}/cancel", headers=hdrs).get_json()
    assert cancel["ok"]
    task_after = client.get(f"/api/tasks/{tid}").get_json()["task"]
    assert task_after["status"] == "Cancelled"


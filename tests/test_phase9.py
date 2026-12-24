"""Phase 9 regression tests: SSRF guard, Node RBAC, XSS sink removal, task recovery, GIS accuracy."""
import re
from pathlib import Path

import numpy as np
import pytest
import rasterio
from pyproj import Geod, Transformer
from rasterio.transform import from_origin

import app as aeromap_app
import db as db_mod
from geo_utils import compute_geodesic_area_and_perimeter, estimate_utm_epsg
from nodeodm_client import validate_nodeodm_url
from task_queue import task_queue
from terrain_analysis import compute_volume_cut_fill


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "CSRF token not found"
    return m.group(1)


def test_nodeodm_ssrf_guard():
    # Valid local/LAN/remote NodeODM URLs remain permitted
    assert validate_nodeodm_url("http://127.0.0.1:3001/") == "http://127.0.0.1:3001"
    assert validate_nodeodm_url("http://nodeodm:3000") == "http://nodeodm:3000"
    assert validate_nodeodm_url("https://odm.example.org") == "https://odm.example.org"

    # Unsafe metadata / link-local / credential-embedded / non-http URLs blocked
    for bad in (
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal",
        "http://user:pass@127.0.0.1:3001",
        "file:///etc/passwd",
        "http://0.0.0.0:3000",
    ):
        with pytest.raises(ValueError):
            validate_nodeodm_url(bad)


def test_xss_sinks_removed_from_js():
    repo = Path(aeromap_app.__file__).resolve().parent
    live_js = (repo / "static" / "js" / "live.js").read_text(encoding="utf-8")
    map_js = (repo / "static" / "js" / "map_workspace.js").read_text(encoding="utf-8")
    assert "alertBox.innerHTML" not in live_js
    assert "${lyr.name}" not in map_js


def test_node_management_rbac_and_task_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "p9.db")
    db_mod.init_db()
    client = aeromap_app.app.test_client()

    # First user becomes super_admin
    r = client.get("/signup")
    client.post("/signup", data={"username": "admin1", "email": "admin1@test.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    r = client.get("/login")
    client.post("/login", data={"email": "admin1@test.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})

    # Admin can create a NodeODM node
    tok = _csrf(client.get("/dashboard").get_data(as_text=True))
    res = client.post("/api/nodes", json={"name": "TestNode", "node_type": "nodeodm", "url": "http://127.0.0.1:3001"}, headers={"X-CSRF-Token": tok})
    assert res.status_code == 201
    nid = res.get_json()["node_id"]

    # Admin can trigger recovery on an orphaned Running docker_odm task
    with db_mod.db() as conn:
        cur = conn.execute("INSERT INTO projects (project_name, owner_id) VALUES ('P9', 1)")
        pid = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO processing_tasks (project_id, task_name, backend, status, stage) VALUES (?, 'Orphan', 'docker_odm', 'Running', 'ODM')",
            (pid,),
        )
        tid = cur.lastrowid
    rec = client.post("/api/tasks/recover", headers={"X-CSRF-Token": tok})
    assert rec.status_code == 200
    assert tid in rec.get_json()["marked_failed"]
    with db_mod.db() as conn:
        st = conn.execute("SELECT status, stage FROM processing_tasks WHERE id=?", (tid,)).fetchone()
        assert st["status"] == "Failed" and st["stage"] == "Interrupted"

    # Create viewer account and verify 403 on node add/delete and recover
    with db_mod.db() as conn:
        from werkzeug.security import generate_password_hash
        conn.execute("INSERT INTO users (username, email, password, role, is_active) VALUES ('view1', 'view1@test.local', ?, 'viewer', 1)", (generate_password_hash("Password123!"),))
    client.post("/logout", data={"csrf_token": tok})
    r = client.get("/login")
    client.post("/login", data={"email": "view1@test.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    vtok = _csrf(client.get("/dashboard").get_data(as_text=True))

    assert client.post("/api/nodes", json={"name": "Evil", "node_type": "nodeodm", "url": "http://127.0.0.1:9999"}, headers={"X-CSRF-Token": vtok}).status_code == 403
    assert client.delete(f"/api/nodes/{nid}", headers={"X-CSRF-Token": vtok}).status_code == 403
    assert client.post("/api/tasks/recover", headers={"X-CSRF-Token": vtok}).status_code == 403


def test_gis_geodesic_utm_and_volume_reference_accuracy(tmp_path):
    geod = Geod(ellps="WGS84")
    ring = [[23.3500, 85.3300], [23.3500, 85.3310], [23.3510, 85.3310], [23.3510, 85.3300]]
    ours = compute_geodesic_area_and_perimeter(ring)
    ref_a, ref_p = geod.polygon_area_perimeter([p[1] for p in ring], [p[0] for p in ring])
    assert abs(ours["area_sqm"] - abs(ref_a)) / abs(ref_a) < 1e-6
    assert abs(ours["perimeter_m"] - ref_p) / ref_p < 1e-6

    epsg = estimate_utm_epsg(23.35, 85.33)
    fwd = Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
    inv = Transformer.from_crs(epsg, "EPSG:4326", always_xy=True)
    lon2, lat2 = inv.transform(*fwd.transform(85.33, 23.35))
    assert geod.inv(85.33, 23.35, lon2, lat2)[2] < 1e-6

    dem_path = tmp_path / "prism.tif"
    arr = np.full((80, 80), 100.0, dtype=np.float32)
    arr[30:50, 30:50] = 105.0  # exact 20x20x5 = 2000 m3
    transform = from_origin(300000.0, 2600000.0, 1.0, 1.0)
    with rasterio.open(dem_path, "w", driver="GTiff", height=80, width=80, count=1, dtype="float32", crs="EPSG:32645", transform=transform) as dst:
        dst.write(arr, 1)
    to_wgs = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)
    def px(c, r):
        x, y = transform @ (c, r)
        lon, lat = to_wgs.transform(x, y)
        return [lat, lon]
    res = compute_volume_cut_fill(dem_path, [px(29, 29), px(51, 29), px(51, 51), px(29, 51)], method="plane", ref_elevation=100.0)
    assert abs(res["cut_m3"] - 2000.0) < 1e-2
    assert abs(res["fill_m3"]) < 1e-2
    assert abs(res["net_m3"] - 2000.0) < 1e-2

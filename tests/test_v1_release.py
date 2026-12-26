"""V1.0 Internal Release regression tests: Hardware Resource Manager, Low Memory preset, & estimator."""
import re

import app as aeromap_app
import db as db_mod
from processing_config import PRESETS, validate_and_build_options
from resource_manager import estimate_workload, get_system_resources


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m
    return m.group(1)


def test_low_memory_preset_keeps_dsm_dtm_and_3d_without_resizing():
    assert "low_memory" in PRESETS
    key, opts = validate_and_build_options("low_memory")
    assert key == "low_memory"
    assert opts["dsm"] is True and opts["dtm"] is True and opts["skip-3dmodel"] is False
    assert opts["max-concurrency"] == 4
    assert opts["texturing-skip-global-seam-leveling"] is True


def test_resource_manager_and_benchmark_calibrated_estimator():
    res = get_system_resources()
    assert res["cpu_logical"] >= 1
    assert res["disk_free_gib"] > 0
    assert "available" in res["gpu"]

    # 50 x 18MP on 8 GiB free RAM should warn honestly & recommend low_memory
    est = estimate_workload(
        {"image_count": 50, "unique_count": 50, "avg_megapixels": 18.0, "gps_count": 50},
        node_total_ram_gib=9.7, node_avail_ram_gib=8.0, node_cpu_cores=12,
    )
    assert est["is_estimate"] is True
    assert est["recommended_preset"] == "low_memory"
    assert est["estimated_peak_virtual_gib"] > 15.0
    assert any("swap" in w.lower() or "oom" in w.lower() for w in est["warnings"])

    # 600 images should recommend large_dataset split-merge
    est_big = estimate_workload(
        {"image_count": 600, "unique_count": 600, "avg_megapixels": 18.0, "gps_count": 600},
        node_total_ram_gib=64.0, node_avail_ram_gib=56.0, node_cpu_cores=16,
    )
    assert est_big["recommended_preset"] == "large_dataset"


def test_system_resources_and_estimate_api_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "v1res.db")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()
    c = aeromap_app.app.test_client()

    # Requires auth
    assert c.get("/api/system/resources").status_code == 401

    r = c.get("/signup")
    c.post("/signup", data={"username": "adm", "email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    r = c.get("/login")
    c.post("/login", data={"email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})

    tok = _csrf(c.get("/dashboard").get_data(as_text=True))
    rr = c.get("/api/system/resources")
    assert rr.status_code == 200 and rr.get_json()["resources"]["cpu_logical"] >= 1

    c.post("/projects", data={"project_name": "ResProj", "csrf_token": tok})
    with db_mod.db() as conn:
        pid = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]
    er = c.get(f"/api/projects/{pid}/estimate-resources")
    assert er.status_code == 200
    assert er.get_json()["estimate"]["is_estimate"] is True

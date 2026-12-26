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


def test_discover_odm_outputs_prefers_uncompressed_obj_over_glb(tmp_path):
    from odm_processor import discover_odm_outputs

    tex = tmp_path / "odm_texturing"
    tex.mkdir(parents=True)
    obj = tex / "odm_textured_model_geo.obj"
    glb = tex / "odm_textured_model_geo.glb"
    obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    glb.write_bytes(b"glTF" + b"\x00" * 20)
    found = discover_odm_outputs(tmp_path)
    assert found["mesh"] == obj


def test_pointcloud_las_preserves_8bit_rgb_without_zeroing(tmp_path):
    import struct
    import numpy as np
    from pointcloud_processor import read_point_sample

    # Build a minimal valid uncompressed LAS 1.2 format 2 file with 8-bit RGB stored in uint16 fields
    las_path = tmp_path / "rgb8.las"
    hdr = bytearray(227)
    hdr[0:4] = b"LASF"
    hdr[24], hdr[25] = 1, 2
    struct.pack_into("<H", hdr, 94, 227)   # header_size
    struct.pack_into("<I", hdr, 96, 227)   # offset_to_points
    hdr[104] = 2                           # point format 2 (with RGB)
    struct.pack_into("<H", hdr, 105, 26)   # record_length
    struct.pack_into("<I", hdr, 107, 2)    # point_count
    struct.pack_into("<ddd", hdr, 131, 0.01, 0.01, 0.01)
    struct.pack_into("<ddd", hdr, 155, 0.0, 0.0, 0.0)
    struct.pack_into("<dddddd", hdr, 179, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0)

    def pt(x, y, z, r, g, b):
        rec = bytearray(26)
        struct.pack_into("<iii", rec, 0, x, y, z)
        struct.pack_into("<HHH", rec, 20, r, g, b)
        return bytes(rec)

    las_path.write_bytes(bytes(hdr) + pt(0, 0, 0, 120, 180, 90) + pt(100, 100, 100, 200, 150, 255))
    _, sample = read_point_sample(las_path, max_points=10)
    assert sample["has_rgb"] is True
    assert np.array_equal(sample["colors"], np.array([[120, 180, 90], [200, 150, 255]], dtype=np.uint8))

    # True 16-bit RGB should still be shifted down to 8-bit
    las16_path = tmp_path / "rgb16.las"
    las16_path.write_bytes(bytes(hdr) + pt(0, 0, 0, 120 << 8, 180 << 8, 90 << 8) + pt(100, 100, 100, 200 << 8, 150 << 8, 255 << 8))
    _, sample16 = read_point_sample(las16_path, max_points=10)
    assert np.array_equal(sample16["colors"], np.array([[120, 180, 90], [200, 150, 255]], dtype=np.uint8))


def test_out_of_bounds_tiles_return_transparent_png_200(tmp_path, monkeypatch):
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "tiles.db")
    monkeypatch.setattr(aeromap_app.config, "ORTHO_ROOT", tmp_path / "ortho")
    monkeypatch.setattr(aeromap_app.config, "TILES_ROOT", tmp_path / "tiles")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()
    c = aeromap_app.app.test_client()

    r = c.get("/signup")
    c.post("/signup", data={"username": "adm", "email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    r = c.get("/login")
    c.post("/login", data={"email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    tok = _csrf(c.get("/dashboard").get_data(as_text=True))
    c.post("/projects", data={"project_name": "TileProj", "csrf_token": tok})
    with db_mod.db() as conn:
        pid = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]

    r1 = c.get(f"/media/ortho-tiles/{pid}/18/99999/99999.png")
    r2 = c.get(f"/media/tiles/{pid}/1/orthomosaic/18/99999/99999.png")
    assert r1.status_code == 200 and r1.mimetype == "image/png" and r1.data.startswith(b"\x89PNG")
    assert r2.status_code == 200 and r2.mimetype == "image/png" and r2.data.startswith(b"\x89PNG")

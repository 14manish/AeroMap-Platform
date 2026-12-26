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


def test_mbtiles_import_tms_xyz_translation_and_api(tmp_path, monkeypatch):
    import sqlite3
    from io import BytesIO
    from mbtiles_manager import inspect_mbtiles, read_mbtiles_tile

    bm_dir = tmp_path / "basemaps"
    bm_dir.mkdir()
    monkeypatch.setattr(aeromap_app.config, "BASEMAPS_ROOT", bm_dir)
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "bm.db")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()

    # Valid 1x1 PNG tile at z=2, x=1, xyz_y=1 -> tms_row = (4 - 1 - 1) = 2
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
    mb_path = tmp_path / "sample_offline.mbtiles"
    conn = sqlite3.connect(str(mb_path))
    conn.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    conn.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    conn.executemany("INSERT INTO metadata VALUES (?, ?)", [("name", "Test Offline"), ("format", "png"), ("minzoom", "2"), ("maxzoom", "2"), ("bounds", "-180,-85,180,85")])
    conn.execute("INSERT INTO tiles VALUES (?, ?, ?, ?)", (2, 1, 2, png))
    conn.commit()
    conn.close()

    info = inspect_mbtiles(mb_path)
    assert info["name"] == "Test Offline" and info["tile_count"] == 1

    c = aeromap_app.app.test_client()
    r = c.get("/signup")
    c.post("/signup", data={"username": "adm", "email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    r = c.get("/login")
    c.post("/login", data={"email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    tok = _csrf(c.get("/dashboard").get_data(as_text=True))

    up = c.post(
        "/api/basemaps/import",
        data={"mbtiles": (BytesIO(mb_path.read_bytes()), "sample_offline.mbtiles")},
        headers={"X-CSRF-Token": tok},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201 and up.get_json()["ok"] is True
    assert read_mbtiles_tile("sample_offline.mbtiles", 2, 1, 1) == (png, "image/png")

    tr = c.get("/media/basemaps/sample_offline.mbtiles/2/1/1.png")
    assert tr.status_code == 200 and tr.data == png
    miss = c.get("/media/basemaps/sample_offline.mbtiles/2/0/0.png")
    assert miss.status_code == 200 and miss.data.startswith(b"\x89PNG")

    dl = c.delete("/api/basemaps/sample_offline.mbtiles", headers={"X-CSRF-Token": tok})
    assert dl.status_code == 200


def test_s3_resolve_image_paths_oom_msg_and_las_intensity(tmp_path, monkeypatch):
    import struct
    import json
    import numpy as np
    from task_queue import _format_processing_error, resolve_project_image_paths
    from pointcloud_processor import pack_point_stream_binary, read_point_sample

    # OOM formatting guidance
    msg = _format_processing_error("Process exited with code 137 (Killed)")
    assert "Out-of-memory" in msg and "Low Memory" in msg

    # S3 path resolution finds local PRIVATE_UPLOAD_ROOT cache for storage_backend='s3'
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "s3res.db")
    monkeypatch.setattr(aeromap_app.config, "PRIVATE_UPLOAD_ROOT", tmp_path / "priv")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()
    with db_mod.db() as conn:
        cur = conn.execute("INSERT INTO users (username, email, password) VALUES ('u','u@w.local','pw')")
        uid = int(cur.lastrowid)
        pcur = conn.execute("INSERT INTO projects (project_name, owner_id) VALUES ('S3P', ?)", (uid,))
        pid = int(pcur.lastrowid)
        conn.execute(
            "INSERT INTO project_images (project_id, image_name, storage_backend) VALUES (?, 'a.jpg', 's3')",
            (pid,),
        )
    pdir = tmp_path / "priv" / f"project_{pid}"
    pdir.mkdir(parents=True)
    imgf = pdir / "a.jpg"
    imgf.write_bytes(b"\xff\xd8\xff\xe0test")
    found = resolve_project_image_paths(pid)
    assert found == [imgf]

    # LAS intensity packed cleanly into AMPC trailing uint8 buffer
    las_path = tmp_path / "int.las"
    hdr = bytearray(227)
    hdr[0:4] = b"LASF"
    hdr[24], hdr[25] = 1, 2
    struct.pack_into("<H", hdr, 94, 227)
    struct.pack_into("<I", hdr, 96, 227)
    hdr[104] = 2
    struct.pack_into("<H", hdr, 105, 26)
    struct.pack_into("<I", hdr, 107, 2)
    struct.pack_into("<ddd", hdr, 131, 0.01, 0.01, 0.01)
    struct.pack_into("<ddd", hdr, 155, 0.0, 0.0, 0.0)
    struct.pack_into("<dddddd", hdr, 179, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0)

    def pt(x, y, z, inten):
        rec = bytearray(26)
        struct.pack_into("<iiiH", rec, 0, x, y, z, inten)
        return bytes(rec)

    las_path.write_bytes(bytes(hdr) + pt(0, 0, 0, 100) + pt(100, 100, 100, 200))
    h, smp = read_point_sample(las_path, max_points=10)
    assert smp["has_intensity"] is True
    assert smp["intensity"].tolist() == [127, 255]
    buf = pack_point_stream_binary(h, smp)
    mlen = struct.unpack_from("<I", buf, 4)[0]
    meta = json.loads(buf[8:8 + mlen].decode("utf-8"))
    assert meta["has_intensity"] is True
    # Total bytes = 8 + mlen + 2*(12 + 3 + 1 + 1)
    assert len(buf) == 8 + mlen + 2 * 17

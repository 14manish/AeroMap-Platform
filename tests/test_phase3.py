"""Comprehensive Phase 3 test suite: 3D Mesh (OBJ/PLY/GLB) & Point Cloud (LAS/LAZ/PLY/XYZ) viewers."""
import io
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from mesh_processor import convert_mesh_file, inspect_mesh_file, parse_glb, parse_obj, parse_ply
from pointcloud_processor import (
    convert_pointcloud_file,
    inspect_pointcloud,
    pack_point_stream_binary,
    read_las_header,
    read_point_sample,
)
from security import rate_limiter


def _write_unit_cube_obj(path: Path) -> Path:
    text = """# Unit cube (2x2x2)
v 0 0 0
v 2 0 0
v 2 2 0
v 0 2 0
v 0 0 2
v 2 0 2
v 2 2 2
v 0 2 2
f 1 3 2
f 1 4 3
f 5 6 7
f 5 7 8
f 1 2 6
f 1 6 5
f 2 3 7
f 2 7 6
f 3 4 8
f 3 8 7
f 4 1 5
f 4 5 8
"""
    path.write_text(text, encoding="utf-8")
    return path


def _write_binary_las12(path: Path, points_xyz: np.ndarray, rgb_u16: np.ndarray, cls: np.ndarray, epsg: int = 32645, compressed_flag: bool = False) -> Path:
    """Synthesize a genuine LAS 1.2 Point Data Format 2 binary file with GeoKey VLR."""
    n = len(points_xyz)
    sx = sy = sz = 0.001
    ox = oy = oz = 0.0
    header_size = 227
    # Build GeoKey VLR (EPSG:32645)
    geokey_payload = struct.pack(
        "<HHHH" + "HHHH" * 2,
        1, 1, 0, 2,
        1024, 0, 1, 1,
        3072, 0, 1, epsg,
    )
    vlr_hdr = struct.pack("<H16sHH32s", 0, b"LASF_Projection\x00", 34735, len(geokey_payload), b"CRS\x00")
    offset_to_points = header_size + len(vlr_hdr) + len(geokey_payload)

    point_fmt = 2 | (0x80 if compressed_flag else 0x00)
    rec_len = 26  # Format 2: 20 bytes + 6 bytes RGB

    hdr = bytearray(header_size)
    hdr[0:4] = b"LASF"
    hdr[24] = 1
    hdr[25] = 2
    struct.pack_into("<H", hdr, 94, header_size)
    struct.pack_into("<I", hdr, 96, offset_to_points)
    struct.pack_into("<I", hdr, 100, 1)  # 1 VLR
    hdr[104] = point_fmt
    struct.pack_into("<H", hdr, 105, rec_len)
    struct.pack_into("<I", hdr, 107, n)
    struct.pack_into("<ddd", hdr, 131, sx, sy, sz)
    struct.pack_into("<ddd", hdr, 155, ox, oy, oz)
    min_x, min_y, min_z = points_xyz.min(axis=0)
    max_x, max_y, max_z = points_xyz.max(axis=0)
    struct.pack_into("<dddddd", hdr, 179, max_x, min_x, max_y, min_y, max_z, min_z)

    pts_buf = bytearray()
    for i in range(n):
        xi = int(round((points_xyz[i, 0] - ox) / sx))
        yi = int(round((points_xyz[i, 1] - oy) / sy))
        zi = int(round((points_xyz[i, 2] - oz) / sz))
        r, g, b = int(rgb_u16[i, 0]), int(rgb_u16[i, 1]), int(rgb_u16[i, 2])
        pts_buf += struct.pack("<iiiHBBBbbH", xi, yi, zi, 100, 0, int(cls[i]), 0, 0, 0, 0)
        # Keep exact 26 bytes -> pack directly:
    pts_buf = bytearray()
    for i in range(n):
        xi = int(round((points_xyz[i, 0] - ox) / sx))
        yi = int(round((points_xyz[i, 1] - oy) / sy))
        zi = int(round((points_xyz[i, 2] - oz) / sz))
        r, g, b = int(rgb_u16[i, 0]), int(rgb_u16[i, 1]), int(rgb_u16[i, 2])
        # Format 2 layout: X(4) Y(4) Z(4) Int(2) Flags(1) Class(1) ScanAngle(1) UserData(1) PtSrc(2) R(2) G(2) B(2) = 26
        pts_buf += struct.pack("<iiiHBBbBHHHH", xi, yi, zi, 100, 0, int(cls[i]), 0, 0, 1, r, g, b)

    path.write_bytes(bytes(hdr) + vlr_hdr + geokey_payload + bytes(pts_buf))
    return path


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


def _login(client, username="m3d", email="m3d@example.com"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


# ------------------------------------------------------------ 1. Mesh Parsing & Conversion
def test_mesh_obj_ply_glb_roundtrip_and_stats(tmp_path):
    obj_path = _write_unit_cube_obj(tmp_path / "cube.obj")
    info = inspect_mesh_file(obj_path)
    assert info["vertex_count"] == 8
    assert info["face_count"] == 12
    assert info["surface_area"] == pytest.approx(24.0, abs=0.01)  # 6 faces * 2x2 = 24
    assert info["bounds"]["size"] == [2.0, 2.0, 2.0]

    # OBJ -> GLB binary validation
    glb_bytes, mime, fname = convert_mesh_file(obj_path, "glb")
    assert mime == "model/gltf-binary" and fname == "cube.glb"
    glb_path = tmp_path / "cube.glb"
    glb_path.write_bytes(glb_bytes)
    magic, version, total_len = struct.unpack("<III", glb_bytes[:12])
    assert magic == 0x46546C67 and version == 2 and total_len == len(glb_bytes)
    glb_info = parse_glb(glb_path)
    assert glb_info["vertex_count"] == 8 and glb_info["face_count"] == 12
    assert glb_info["bounds"]["max"] == [2.0, 2.0, 2.0]

    # OBJ -> PLY -> re-parse -> OBJ
    ply_bytes, _, _ = convert_mesh_file(obj_path, "ply")
    ply_path = tmp_path / "cube.ply"
    ply_path.write_bytes(ply_bytes)
    ply_info = parse_ply(ply_path, load_geometry=False)
    assert ply_info["vertex_count"] == 8 and ply_info["face_count"] == 12

    obj2_bytes, _, _ = convert_mesh_file(ply_path, "obj")
    obj2_path = tmp_path / "cube2.obj"
    obj2_path.write_bytes(obj2_bytes)
    assert parse_obj(obj2_path, load_geometry=False)["face_count"] == 12

    # Corrupt mesh rejected
    bad = tmp_path / "bad.obj"
    bad.write_text("not a mesh")
    with pytest.raises(ValueError, match="no vertices"):
        inspect_mesh_file(bad)


# ------------------------------------------------------------ 2. LAS/LAZ Point Clouds
def test_las_header_stream_clip_class_and_laz_notice(tmp_path):
    pts = np.array([
        [10.0, 20.0, 100.0],
        [12.0, 22.0, 101.0],
        [15.0, 25.0, 105.0],
        [18.0, 28.0, 110.0],
        [20.0, 30.0, 115.0],
    ], dtype=np.float64)
    rgb = np.array([
        [65000, 0, 0],
        [0, 65000, 0],
        [0, 0, 65000],
        [32000, 32000, 32000],
        [60000, 60000, 0],
    ], dtype=np.uint16)
    cls = np.array([2, 2, 5, 6, 6], dtype=np.uint8)  # Ground, Veg, Building

    las_path = _write_binary_las12(tmp_path / "site.las", pts, rgb, cls, epsg=32645)
    hdr = inspect_pointcloud(las_path)
    assert hdr["format"] == "las" and hdr["point_count"] == 5
    assert hdr["has_rgb"] is True and hdr["crs"] == "EPSG:32645"
    assert hdr["bounds"]["min"] == [10.0, 20.0, 100.0]
    assert hdr["bounds"]["max"] == [20.0, 30.0, 115.0]
    class_map = {c["code"]: c["sample_count"] for c in hdr["classification_counts"]}
    assert class_map[2] == 2 and class_map[5] == 1 and class_map[6] == 2

    # Clipping box keeps only Z in [104, 111]
    h2, sample = read_point_sample(las_path, max_points=100, bbox_clip=(0, 0, 104, 100, 100, 111))
    assert len(sample["positions"]) == 2
    assert np.all((sample["positions"][:, 2] >= 104) & (sample["positions"][:, 2] <= 111))

    # Binary AMPC stream format
    blob = pack_point_stream_binary(h2, sample)
    assert blob[:4] == b"AMPC"
    meta_len = struct.unpack("<I", blob[4:8])[0]
    meta = json.loads(blob[8:8 + meta_len].decode("utf-8"))
    assert meta["count"] == 2 and meta["has_rgb"] is True

    # LAS -> PLY & XYZ conversions
    ply_b, _, _ = convert_pointcloud_file(las_path, "ply")
    assert b"element vertex 5" in ply_b
    xyz_b, _, _ = convert_pointcloud_file(las_path, "xyz")
    assert len(xyz_b.decode().strip().splitlines()) == 5

    # Compressed LAZ header readable, streaming honestly warns when laspy absent
    laz_path = _write_binary_las12(tmp_path / "site.laz", pts, rgb, cls, epsg=32645, compressed_flag=True)
    lh = read_las_header(laz_path)
    assert lh["compressed"] is True and lh["point_count"] == 5
    if not lh["decompressor_available"]:
        with pytest.raises(RuntimeError, match="laspy"):
            read_point_sample(laz_path)


# ------------------------------------------------------------ 3. Full HTTP Phase 3 Integration
def test_phase3_http_mesh_and_pointcloud_endpoints_and_isolation(isolated_app, tmp_path):
    app_mod, client = isolated_app
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "3D Site"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    # Pages render cleanly
    assert client.get("/3d-models").status_code == 200
    assert client.get(f"/3d-models/{pid}").status_code == 200
    assert client.get("/point-clouds").status_code == 200
    assert client.get(f"/point-clouds/{pid}").status_code == 200
    assert client.get("/3d-viewer").status_code == 200  # preserved flight-path viewer

    # Import OBJ mesh -> preview GLB -> stats -> export PLY/GLB
    obj_path = _write_unit_cube_obj(tmp_path / "cube.obj")
    imp_m = client.post(
        f"/api/projects/{pid}/meshes/import",
        headers=hdrs,
        data={"mesh": (io.BytesIO(obj_path.read_bytes()), "cube.obj")},
    ).get_json()
    assert imp_m["ok"] and imp_m["stats"]["face_count"] == 12
    mid = imp_m["asset_id"]
    assert client.get(f"/api/projects/{pid}/meshes").get_json()["meshes"][0]["id"] == mid
    prev = client.get(f"/api/projects/{pid}/meshes/{mid}/preview")
    assert prev.status_code == 200 and prev.data[:4] == b"glTF"
    assert client.get(f"/api/projects/{pid}/meshes/{mid}/export/ply").status_code == 200

    # Import LAS point cloud -> stats -> binary stream -> json stream -> export XYZ
    pts = np.array([[0, 0, 10], [5, 0, 11], [5, 5, 14], [0, 5, 12]], dtype=np.float64)
    rgb = np.full((4, 3), 40000, dtype=np.uint16)
    cls = np.array([2, 2, 6, 5], dtype=np.uint8)
    las_path = _write_binary_las12(tmp_path / "cloud.las", pts, rgb, cls)
    imp_pc = client.post(
        f"/api/projects/{pid}/pointclouds/import",
        headers=hdrs,
        data={"pointcloud": (io.BytesIO(las_path.read_bytes()), "cloud.las")},
    ).get_json()
    assert imp_pc["ok"] and imp_pc["stats"]["point_count"] == 4
    pcid = imp_pc["asset_id"]

    stream_bin = client.get(f"/api/projects/{pid}/pointclouds/{pcid}/stream?max_points=1000")
    assert stream_bin.status_code == 200 and stream_bin.data[:4] == b"AMPC"
    stream_json = client.get(f"/api/projects/{pid}/pointclouds/{pcid}/stream?format=json").get_json()
    assert stream_json["ok"] and stream_json["count"] == 4
    assert client.get(f"/api/projects/{pid}/pointclouds/{pcid}/export/xyz").status_code == 200

    # Cross-user ownership isolation
    other = app_mod.app.test_client()
    _login(other, username="mallory", email="mallory@example.com")
    assert other.get(f"/3d-models/{pid}").status_code == 404
    assert other.get(f"/point-clouds/{pid}").status_code == 404
    assert other.get(f"/api/projects/{pid}/meshes/{mid}/preview").status_code == 404
    assert other.get(f"/api/projects/{pid}/pointclouds/{pcid}/stream").status_code == 404

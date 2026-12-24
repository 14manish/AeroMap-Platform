"""End-to-end tests verifying all unlocked GIS, export, LAZ, MAVLink, and ONNX packages."""
import io
import re
import sys
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from ai_intelligence import ai_capabilities, run_onnx_inference
from generate_tiles import generate_tiles
from pointcloud_processor import read_point_sample
from raster_processor import capabilities, convert_to_cog_if_supported, generate_dem_tiles, inspect_geotiff
from security import rate_limiter


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    if not m:
        m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m
    return m.group(1)


def _login(client):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": "full", "email": "full@example.com", "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": "full@example.com", "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


def test_rasterio_tiles_dem_tiles_and_cog(tmp_path):
    caps = capabilities()
    assert caps["rasterio"] and caps["mercantile"]

    # Create a real georeferenced RGB GeoTIFF over Ranchi (EPSG:4326)
    rgb_tif = tmp_path / "ortho.tif"
    rgb = np.zeros((3, 64, 64), dtype=np.uint8)
    rgb[0, :, :] = 120
    rgb[1, :, :] = 180
    rgb[2, :, :] = 90
    tr = from_bounds(85.33, 23.35, 85.335, 23.355, 64, 64)
    with rasterio.open(rgb_tif, "w", driver="GTiff", height=64, width=64, count=3, dtype="uint8", crs="EPSG:4326", transform=tr) as dst:
        dst.write(rgb)

    info = inspect_geotiff(rgb_tif)
    assert info["crs"] == "EPSG:4326" and info["gsd_cm"] > 0

    tile_dir = tmp_path / "ortho_tiles"
    generate_tiles(rgb_tif, tile_dir, min_zoom=14, max_zoom=15)
    assert (tile_dir / "bounds.json").is_file()
    assert list(tile_dir.rglob("*.png"))

    # Create real single-band DEM GeoTIFF & build colorized + hillshade XYZ tiles
    dem_tif = tmp_path / "dem.tif"
    yy, xx = np.mgrid[0:64, 0:64].astype(np.float32)
    dem = 300.0 + xx * 0.4 + yy * 0.2
    with rasterio.open(dem_tif, "w", driver="GTiff", height=64, width=64, count=1, dtype="float32", crs="EPSG:4326", transform=tr) as dst:
        dst.write(dem, 1)

    meta = generate_dem_tiles(dem_tif, tmp_path / "dsm_tiles", hillshade_dir=tmp_path / "hs_tiles", min_zoom=14, max_zoom=15)
    assert meta["stats"]["min"] < meta["stats"]["max"]
    assert list((tmp_path / "dsm_tiles").rglob("*.png"))
    assert list((tmp_path / "hs_tiles").rglob("*.png"))

    # COG export support check
    ok_cog, _ = convert_to_cog_if_supported(rgb_tif, tmp_path / "ortho_cog.tif")
    assert ok_cog and (tmp_path / "ortho_cog.tif").is_file()


def test_laspy_laz_compressed_roundtrip(tmp_path):
    import laspy

    laz_path = tmp_path / "compressed.laz"
    hdr = laspy.LasHeader(point_format=2, version="1.2")
    hdr.offsets = np.array([0.0, 0.0, 0.0])
    hdr.scales = np.array([0.001, 0.001, 0.001])
    las = laspy.LasData(hdr)
    las.x = np.array([1.0, 2.0, 3.0, 4.0])
    las.y = np.array([5.0, 6.0, 7.0, 8.0])
    las.z = np.array([100.0, 102.0, 104.0, 106.0])
    las.red = np.array([60000, 10000, 10000, 60000], dtype=np.uint16)
    las.green = np.array([10000, 60000, 10000, 60000], dtype=np.uint16)
    las.blue = np.array([10000, 10000, 60000, 10000], dtype=np.uint16)
    las.classification = np.array([2, 5, 6, 2], dtype=np.uint8)
    las.write(str(laz_path))

    out_hdr, sample = read_point_sample(laz_path, max_points=100)
    assert out_hdr["compressed"] is True and out_hdr["decompressor_available"] is True
    assert len(sample["positions"]) == 4
    assert sample["has_rgb"] is True


def test_reportlab_openpyxl_pymavlink_and_onnx(tmp_path, monkeypatch):
    # MAVLink import check
    from pymavlink import mavutil
    assert hasattr(mavutil, "mavlink_connection")

    # Isolated app for real PDF, XLSX & ONNX model registry checks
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
    monkeypatch.setattr(config, "MODELS_ROOT", tmp_path / "storage" / "models")
    rate_limiter.reset()
    config.ensure_runtime_dirs()
    db_mod.init_db()

    import app as app_mod
    app_mod.app.config["TESTING"] = True
    client = app_mod.app.test_client()
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "Full Stack"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    client.post(f"/save-measurement/{pid}", headers=hdrs, json={
        "plot_name": "Block 1", "coordinates": [[23.35, 85.33], [23.35, 85.331], [23.351, 85.331], [23.351, 85.33]],
    })

    # Real ReportLab PDF export
    pdf_resp = client.get(f"/export-measurements/{pid}/pdf")
    assert pdf_resp.status_code == 200 and pdf_resp.data.startswith(b"%PDF-")

    # Real OpenPyXL Excel export
    xlsx_resp = client.get(f"/export-measurements/{pid}/excel")
    assert xlsx_resp.status_code == 200 and xlsx_resp.data[:2] == b"PK"

    # Real ReportLab Survey Report PDF
    rep_id = client.post(f"/api/projects/{pid}/reports", headers=hdrs, data={"title": "Full PDF Test"}).get_json()["id"]
    rep_pdf = client.get(f"/api/projects/{pid}/reports/{rep_id}/pdf")
    assert rep_pdf.status_code == 200 and rep_pdf.data.startswith(b"%PDF-")

    # ONNX runtime ready + invalid model rejected cleanly
    assert ai_capabilities()["onnxruntime"] is True
    bad_m = client.post("/api/ai/models/upload", headers=hdrs, data={"model": (io.BytesIO(b"not-onnx"), "fake.onnx")})
    assert bad_m.status_code == 400

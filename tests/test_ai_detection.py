"""AI Feature Detection regression tests: metadata registry, ExG vegetation, tiled ONNX, exports & isolation."""
import re
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

import app as aeromap_app
import db as db_mod
from ai_intelligence import detect_vegetation_rgb_exg, get_model_metadata, list_installed_models


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf-token" content="([^"]+)"', html) or re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m
    return m.group(1)


def _make_rgb_ortho(path: Path) -> Path:
    """Create a small georeferenced EPSG:32617 RGB GeoTIFF with a green vegetation patch & gray road."""
    w, h = 128, 128
    arr = np.full((3, h, w), 140, dtype=np.uint8)
    # Left half: green vegetation patch (high ExG)
    arr[0, 10:118, 10:64] = 40
    arr[1, 10:118, 10:64] = 175
    arr[2, 10:118, 10:64] = 35
    # Right strip: neutral gray paved surface
    arr[0, 10:118, 70:110] = 120
    arr[1, 10:118, 70:110] = 120
    arr[2, 10:118, 70:110] = 120
    transform = from_bounds(437000, 4572000, 437128, 4572128, w, h)
    with rasterio.open(
        path, "w", driver="GTiff", height=h, width=w, count=3,
        dtype="uint8", crs="EPSG:32617", transform=transform,
    ) as ds:
        ds.write(arr)
    return path


def test_model_metadata_registry_covers_all_three_categories():
    b = get_model_metadata("building_segformer_b0_spacenet.onnx")
    r = get_model_metadata("road_unet_massachusetts_256.onnx")
    v = get_model_metadata("vegetation_openearthmap_unet.onnx")
    assert b["category"] == "building" and b["license"] == "MIT"
    assert r["category"] == "road" and r["license"] == "MIT"
    assert set(v["categories"]) == {"building", "road", "vegetation"}
    assert v["class_map"]["building"] == [8]
    assert v["class_map"]["road"] == [4]
    assert v["class_map"]["vegetation"] == [2, 5, 7]


def test_deterministic_exg_vegetation_and_not_ndvi_guard(tmp_path):
    tif = _make_rgb_ortho(tmp_path / "ortho.tif")
    ov = tmp_path / "ov.png"
    summary, fc = detect_vegetation_rgb_exg(tif, threshold=0.12, min_area_sqm=20.0, overlay_path=ov)
    assert summary["category"] == "vegetation"
    assert summary["detection_count"] >= 1
    assert 30.0 <= summary["vegetation_coverage_pct"] <= 55.0
    assert "NOT equivalent" in summary["limitations"]
    assert ov.is_file() and ov.stat().st_size > 0
    assert fc["type"] == "FeatureCollection" and len(fc["features"]) >= 1


def test_ai_category_endpoints_overlay_and_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(aeromap_app.config, "DATABASE", tmp_path / "aidet.db")
    monkeypatch.setattr(aeromap_app.config, "ASSETS_ROOT", tmp_path / "assets")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(aeromap_app.config, "DATABASE_URL", "")
    db_mod.init_db()

    tif = _make_rgb_ortho(tmp_path / "ortho.tif")
    c = aeromap_app.app.test_client()
    r = c.get("/signup")
    c.post("/signup", data={"username": "adm", "email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    r = c.get("/login")
    c.post("/login", data={"email": "adm@ws.local", "password": "Password123!", "csrf_token": _csrf(r.get_data(as_text=True))})
    tok = _csrf(c.get("/dashboard").get_data(as_text=True))

    c.post("/projects", data={"project_name": "AIDetProj", "csrf_token": tok})
    with db_mod.db() as conn:
        pid = int(conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0])
        conn.execute(
            "INSERT INTO project_assets (project_id, task_id, asset_type, name, file_path, file_size, crs, width, height) VALUES (?, NULL, 'orthomosaic', 'Test Ortho', ?, ?, 'EPSG:32617', 128, 128)",
            (pid, str(tif), tif.stat().st_size),
        )

    # AI page renders cleanly with 3 detection tools
    page = c.get(f"/ai/{pid}")
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "1. Building Detection" in body and "2. Road Detection" in body and "3. Vegetation Detection" in body

    # Run deterministic ExG vegetation detection via category API
    vr = c.post(
        f"/api/projects/{pid}/ai/detect/vegetation",
        json={"model_name": "builtin_exg", "threshold": 0.12, "min_area_sqm": 20.0},
        headers={"X-CSRF-Token": tok},
    )
    assert vr.status_code == 201
    aid = vr.get_json()["analysis_id"]

    # Overlay PNG & GeoJSON/SHP exports
    ov = c.get(f"/api/projects/{pid}/ai/analyses/{aid}/overlay.png")
    assert ov.status_code == 200 and ov.mimetype == "image/png"
    gj = c.get(f"/api/projects/{pid}/ai/analyses/{aid}/export/geojson")
    assert gj.status_code == 200 and len(gj.get_json()["features"]) >= 1
    shp = c.get(f"/api/projects/{pid}/ai/analyses/{aid}/export/shp")
    assert shp.status_code == 200 and len(shp.data) > 100

    # Invalid category rejected cleanly
    bad = c.post(f"/api/projects/{pid}/ai/detect/alien", json={}, headers={"X-CSRF-Token": tok})
    assert bad.status_code == 400

"""Comprehensive Phase 6 test suite: AI Quality/Coverage, Stockpile/Change Clusters, Grounded Assistant & ML Gate."""
import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from ai_intelligence import (
    ai_capabilities,
    analyze_project_images_and_coverage,
    detect_dem_change_clusters,
    detect_stockpiles_from_dem,
)
from security import rate_limiter


def _write_geotiff_float32(path: Path, arr: np.ndarray, x0: float, y0: float, dx: float, dy: float, epsg: int = 32645):
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    img = Image.fromarray(arr.astype(np.float32), mode="F")
    ifd = ImageFileDirectory_v2()
    ifd[33550] = (float(dx), float(dy), 0.0)
    ifd[33922] = (0.0, 0.0, 0.0, float(x0), float(y0), 0.0)
    ifd[34735] = (1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, int(epsg))
    img.save(path, format="TIFF", tiffinfo=ifd)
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


def _login(client, username="aiu", email="aiu@example.com"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


def test_image_quality_and_spatial_coverage_audit():
    rows = [
        {"id": 1, "original_name": "a.jpg", "lat": 23.3500, "lon": 85.3300, "quality_score": 85, "exposure_status": "ok", "is_duplicate": 0},
        {"id": 2, "original_name": "b.jpg", "lat": 23.3501, "lon": 85.3300, "quality_score": 82, "exposure_status": "ok", "is_duplicate": 0},
        {"id": 3, "original_name": "c.jpg", "lat": 23.3500, "lon": 85.3301, "quality_score": 30, "exposure_status": "blurry", "is_duplicate": 0},
        {"id": 4, "original_name": "d.jpg", "lat": 23.3500, "lon": 85.3301, "quality_score": 80, "exposure_status": "ok", "is_duplicate": 1},
        {"id": 5, "original_name": "nogps.jpg", "lat": None, "lon": None, "quality_score": 70, "exposure_status": "ok", "is_duplicate": 0},
    ]
    res = analyze_project_images_and_coverage(rows)
    assert res["total_images"] == 5
    assert res["readiness"] == "review_recommended"
    assert res["quality_summary"]["blurry_count"] == 1
    assert res["quality_summary"]["duplicate_count"] == 1
    assert res["quality_summary"]["missing_gps_count"] == 1
    assert res["coverage"]["hull_area_sqm"] > 0


def test_stockpile_and_change_cluster_detectors(tmp_path):
    x0, y0, res = 329000.0, 2584000.0, 1.0
    dem = np.full((80, 80), 100.0, dtype=np.float64)
    dem[10:20, 10:20] = 104.0   # mound 1: 100 m^2, +4m -> 400 m^3
    dem[50:62, 50:62] = 106.0   # mound 2: 144 m^2, +6m -> 864 m^3
    tif = _write_geotiff_float32(tmp_path / "mounds.tif", dem, x0, y0, res, res)

    summary, fc = detect_stockpiles_from_dem(tif, min_height_m=1.0, min_area_sqm=20.0)
    assert summary["detection_count"] == 2
    assert len(fc["features"]) == 2
    assert summary["total_estimated_volume_m3"] == pytest.approx(1264.0, rel=0.05)

    # Change clusters between flat 100m and mound DEM
    base_tif = _write_geotiff_float32(tmp_path / "base.tif", np.full((80, 80), 100.0), x0, y0, res, res)
    cs, cfc = detect_dem_change_clusters(base_tif, tif, threshold_m=0.5, min_area_sqm=20.0)
    assert cs["cluster_count"] == 2
    assert all(f["properties"]["category"] == "fill_raised" for f in cfc["features"])


def test_phase6_http_ai_workflow_grounded_assistant_and_isolation(isolated_app, tmp_path):
    app_mod, client = isolated_app
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "AI Quarry"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    assert client.get("/ai").status_code == 200
    assert client.get(f"/ai/{pid}").status_code == 200
    assert client.get("/api/ai/capabilities").get_json()["ok"] is True

    # Honest ML model unavailable gate
    ml = client.post(f"/api/projects/{pid}/ai/detect-ml", headers=hdrs, json={"task": "building"})
    if not ai_capabilities()["available_analyzers"]["ml_object_detection"]:
        assert ml.status_code == 503
        assert ml.get_json()["status"] == "model_unavailable"

    # Seed real DEM, measurement, and image audit
    x0, y0, res = 329000.0, 2584000.0, 1.0
    dem = np.full((60, 60), 100.0)
    dem[20:30, 20:30] = 105.0
    tif = _write_geotiff_float32(tmp_path / "d.tif", dem, x0, y0, res, res)
    aid = client.post(f"/api/projects/{pid}/import-dem", headers=hdrs, data={"kind": "dsm", "dem": (io.BytesIO(tif.read_bytes()), "d.tif")}).get_json()["asset_id"]

    # Area measurement
    client.post(f"/save-measurement/{pid}", headers=hdrs, json={
        "plot_name": "Yard A", "coordinates": [[23.35, 85.33], [23.35, 85.331], [23.351, 85.331], [23.351, 85.33]],
    })

    # Run image audit & stockpile detector + human review
    ia = client.post(f"/api/projects/{pid}/ai/image-audit", headers=hdrs).get_json()
    assert ia["ok"]
    sp = client.post(f"/api/projects/{pid}/ai/detect-stockpiles", headers=hdrs, json={"asset_id": aid, "min_height_m": 1.0}).get_json()
    assert sp["ok"] and sp["results"]["detection_count"] == 1
    assert client.patch(f"/api/projects/{pid}/ai/analyses/{sp['analysis_id']}/review", headers=hdrs, json={"reviewed_status": "approved"}).get_json()["ok"]

    # Grounded AI Survey Assistant returns strictly real DB data + sources
    a1 = client.post(f"/api/projects/{pid}/ai/assistant", headers=hdrs, json={"question": "What is the total surveyed area?"}).get_json()
    assert a1["ok"] and "m²" in a1["answer"] and "measurements" in a1["sources"][0]

    a2 = client.post(f"/api/projects/{pid}/ai/assistant", headers=hdrs, json={"question": "What is the maximum terrain elevation?"}).get_json()
    assert a2["ok"] and "105" in a2["answer"]

    a3 = client.post(f"/api/projects/{pid}/ai/assistant", headers=hdrs, json={"question": "Tell me a joke about aliens"}).get_json()
    assert a3["ok"] and "only report verified project data" in a3["answer"] and a3["sources"] == []

    # History persisted
    hist = client.get(f"/api/projects/{pid}/ai/assistant").get_json()
    assert len(hist["messages"]) == 6

    # Cross-user isolation
    other = app_mod.app.test_client()
    _login(other, username="outsider", email="out@example.com")
    assert other.get(f"/ai/{pid}").status_code == 404
    assert other.get(f"/api/projects/{pid}/ai/analyses").status_code == 404
    assert other.get(f"/api/projects/{pid}/ai/assistant").status_code == 404

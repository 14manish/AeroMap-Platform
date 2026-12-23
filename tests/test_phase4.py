"""Comprehensive Phase 4 test suite: GCP/RMSE, Survey Comparison, and Branded Reports."""
import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from pyproj import Transformer

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config
import db as db_mod
from security import rate_limiter
from survey_accuracy import (
    compute_accuracy_report,
    export_gcp_csv,
    export_gcp_geojson,
    export_odm_gcp_list,
    parse_gcp_file,
)
from survey_comparison import compare_dems


def _write_geotiff_float32(path: Path, arr: np.ndarray, x0: float, y0: float, dx: float, dy: float, epsg: int = 32645):
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    img = Image.fromarray(arr.astype(np.float32), mode="F")
    ifd = ImageFileDirectory_v2()
    ifd[33550] = (float(dx), float(dy), 0.0)
    ifd[33922] = (0.0, 0.0, 0.0, float(x0), float(y0), 0.0)
    key_id = 2048 if epsg == 4326 else 3072
    ifd[34735] = (1, 1, 0, 2, 1024, 0, 1, (2 if epsg == 4326 else 1), key_id, 0, 1, int(epsg))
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


def _login(client, username="srv", email="srv@example.com"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


# ------------------------------------------------------------ 1. GCP Parsing & RMSE Math
def test_gcp_import_export_and_rmse_nssda():
    # Analytical residuals on checkpoints: (dx, dy, dz) = (0.03, 0.04, 0.02) and (-0.03, -0.04, -0.02)
    # Expected RMSE_x=0.03, RMSE_y=0.04, RMSE_xy=0.05, RMSE_z=0.02
    rows = [
        {"label": "GCP-1", "point_type": "gcp", "crs": "EPSG:32645", "x": 329010, "y": 2583990, "z": 100.0,
         "lat": 23.35, "lon": 85.33, "residual_x": 0.01, "residual_y": 0.01, "residual_z": 0.01, "rtk_ppk_flag": "rtk"},
        {"label": "CP-1", "point_type": "checkpoint", "crs": "EPSG:32645", "x": 329020, "y": 2583980, "z": 101.0,
         "lat": 23.351, "lon": 85.331, "residual_x": 0.03, "residual_y": 0.04, "residual_z": 0.02, "rtk_ppk_flag": "rtk"},
        {"label": "CP-2", "point_type": "checkpoint", "crs": "EPSG:32645", "x": 329030, "y": 2583970, "z": 102.0,
         "lat": 23.352, "lon": 85.332, "residual_x": -0.03, "residual_y": -0.04, "residual_z": -0.02, "rtk_ppk_flag": "ppk"},
    ]
    acc = compute_accuracy_report(rows)
    assert acc["verification_tier"] == "independently_verified_checkpoints"
    assert acc["rtk_ppk_count"] == 3
    cp = acc["checkpoint_stats"]
    assert cp["rmse_xy_m"] == pytest.approx(0.05, abs=1e-4)
    assert cp["rmse_z_m"] == pytest.approx(0.02, abs=1e-4)
    assert cp["rmse_3d_m"] == pytest.approx(math.hypot(0.05, 0.02), abs=1e-4)
    assert cp["nssda_horizontal_95_m"] == pytest.approx(1.7308 * 0.05, abs=1e-4)
    assert cp["nssda_vertical_95_m"] == pytest.approx(1.96 * 0.02, abs=1e-4)

    # Without checkpoints -> MUST NOT claim independently verified accuracy
    gcp_only = compute_accuracy_report([rows[0]])
    assert gcp_only["verification_tier"] == "gcp_fit_only"
    unverified = compute_accuracy_report([{"point_type": "gcp", "label": "G0"}])
    assert unverified["verification_tier"] == "unverified_estimated"

    # ODM gcp_list.txt parse & export
    odm_txt = "EPSG:32645\n329010 2583990 100.5 1200 800 DJI_0001.JPG GCP-1\n329010 2583990 100.5 900 750 DJI_0002.JPG GCP-1\n"
    parsed = parse_gcp_file("gcp_list.txt", odm_txt)
    assert len(parsed) == 1 and len(parsed[0]["image_marks"]) == 2
    assert parsed[0]["crs"] == "EPSG:32645"
    exported = export_odm_gcp_list(parsed)
    assert "DJI_0001.JPG" in exported and "GCP-1" in exported

    # CSV parse + GeoJSON export
    csv_text = "label,point_type,crs,x,y,z,rtk_ppk_flag\nCP-A,checkpoint,EPSG:4326,85.33,23.35,350.2,rtk\n"
    cparsed = parse_gcp_file("gcps.csv", csv_text)
    assert cparsed[0]["point_type"] == "checkpoint" and cparsed[0]["lat"] == pytest.approx(23.35, abs=1e-5)
    assert export_gcp_geojson(rows)["type"] == "FeatureCollection"
    assert "CP-1" in export_gcp_csv(rows)


# ------------------------------------------------------------ 2. Survey Comparison Analytical Volume Diff
def test_survey_comparison_analytical_cut_fill_and_non_overlap(tmp_path):
    x0, y0, res = 329000.0, 2584000.0, 1.0
    base = np.full((40, 40), 100.0, dtype=np.float64)
    cmp_arr = np.full((40, 40), 100.0, dtype=np.float64)
    cmp_arr[5:15, 5:15] = 103.0   # raised 10x10x3 = +300 m^3 fill
    cmp_arr[25:35, 25:35] = 98.0  # lowered 10x10x2 = -200 m^3 cut

    base_tif = _write_geotiff_float32(tmp_path / "base.tif", base, x0, y0, res, res, epsg=32645)
    cmp_tif = _write_geotiff_float32(tmp_path / "cmp.tif", cmp_arr, x0, y0, res, res, epsg=32645)

    stats, png_bytes = compare_dems(base_tif, cmp_tif, change_threshold_m=0.25)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert stats["volume_fill_m3"] == pytest.approx(300.0, rel=0.05)
    assert stats["volume_cut_m3"] == pytest.approx(200.0, rel=0.05)
    assert stats["volume_net_m3"] == pytest.approx(100.0, rel=0.10)
    assert stats["raised_area_sqm"] == pytest.approx(100.0, rel=0.05)
    assert stats["lowered_area_sqm"] == pytest.approx(100.0, rel=0.05)

    # Non-overlapping raster MUST raise ValueError (never fabricate diff!)
    far_tif = _write_geotiff_float32(tmp_path / "far.tif", base, x0 + 50000.0, y0, res, res, epsg=32645)
    with pytest.raises(ValueError, match="zero spatial overlap"):
        compare_dems(base_tif, far_tif)


# ------------------------------------------------------------ 3. Full HTTP Phase 4 Integration
def test_phase4_http_gcp_compare_reports_and_isolation(isolated_app, tmp_path):
    app_mod, client = isolated_app
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    r = client.post("/projects", data={
        "csrf_token": csrf, "project_name": "Highway Corridor", "client_name": "InfraCo", "crs": "EPSG:32645",
    }, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    # Pages render cleanly
    assert client.get(f"/gcp/{pid}").status_code == 200
    assert client.get(f"/compare/{pid}").status_code == 200
    assert client.get(f"/reports/{pid}").status_code == 200

    # Import two aligned DEMs (base=100m, after=103m patch)
    x0, y0, res = 329000.0, 2584000.0, 1.0
    d1 = np.full((40, 40), 100.0, dtype=np.float64)
    d2 = np.full((40, 40), 100.0, dtype=np.float64)
    d2[10:20, 10:20] = 103.0
    p1 = _write_geotiff_float32(tmp_path / "t1.tif", d1, x0, y0, res, res, epsg=32645)
    p2 = _write_geotiff_float32(tmp_path / "t2.tif", d2, x0, y0, res, res, epsg=32645)
    aid1 = client.post(f"/api/projects/{pid}/import-dem", headers=hdrs, data={"kind": "dsm", "dem": (io.BytesIO(p1.read_bytes()), "t1.tif")}).get_json()["asset_id"]
    aid2 = client.post(f"/api/projects/{pid}/import-dem", headers=hdrs, data={"kind": "dsm", "dem": (io.BytesIO(p2.read_bytes()), "t2.tif")}).get_json()["asset_id"]

    # Add GCP + Checkpoint inside the DEM & run DEM Z residual check
    g_res = client.post(f"/api/projects/{pid}/gcp", headers=hdrs, json={
        "label": "CP-1", "point_type": "checkpoint", "crs": "EPSG:32645",
        "x": x0 + 15.5, "y": y0 - 15.5, "z": 100.0, "rtk_ppk_flag": "rtk",
    }).get_json()
    assert g_res["ok"]
    chk = client.post(f"/api/projects/{pid}/gcp/check-dem", headers=hdrs, json={"asset_id": aid2}).get_json()
    assert chk["ok"] and chk["checked_count"] == 1
    assert chk["accuracy"]["verification_tier"] == "independently_verified_checkpoints"
    assert chk["accuracy"]["checkpoint_stats"]["rmse_z_m"] == pytest.approx(3.0, abs=0.1)

    # Export GCP list
    assert client.get(f"/api/projects/{pid}/gcp/export/odm_txt").status_code == 200
    assert client.get(f"/api/projects/{pid}/gcp/export/csv").status_code == 200
    assert client.get(f"/api/projects/{pid}/gcp/export/geojson").status_code == 200

    # Run comparison & verify overlay PNG
    cmp_res = client.post(f"/api/projects/{pid}/comparisons", headers=hdrs, json={
        "name": "Phase 1 vs 2", "base_asset_id": aid1, "compare_asset_id": aid2, "change_threshold_m": 0.25,
    }).get_json()
    assert cmp_res["ok"] and cmp_res["stats"]["volume_fill_m3"] == pytest.approx(300.0, rel=0.05)
    cid = cmp_res["id"]
    ov = client.get(f"/api/projects/{pid}/comparisons/{cid}/overlay")
    assert ov.status_code == 200 and ov.mimetype == "image/png"

    # Generate branded HTML survey report with real DB data
    logo_buf = io.BytesIO()
    Image.new("RGB", (20, 20), (14, 116, 144)).save(logo_buf, format="PNG")
    rep_res = client.post(f"/api/projects/{pid}/reports", headers=hdrs, data={
        "title": "Q4 Corridor Verification Report",
        "company_name": "TerraMap Engineering",
        "prepared_by": "Lead Surveyor",
        "remarks": "Verified against DEM.",
        "logo": (io.BytesIO(logo_buf.getvalue()), "logo.png"),
    }).get_json()
    assert rep_res["ok"]
    rid = rep_res["id"]
    prev = client.get(f"/api/projects/{pid}/reports/{rid}/preview")
    assert prev.status_code == 200
    html = prev.get_data(as_text=True)
    assert "TerraMap Engineering" in html
    assert "Highway Corridor" in html
    assert "InfraCo" in html
    assert "CP-1" in html
    assert "Phase 1 vs 2" in html
    assert "data:image/png;base64," in html

    # Cross-user ownership isolation
    other = app_mod.app.test_client()
    _login(other, username="intruder", email="intruder@example.com")
    assert other.get(f"/gcp/{pid}").status_code == 404
    assert other.get(f"/compare/{pid}").status_code == 404
    assert other.get(f"/reports/{pid}").status_code == 404
    assert other.get(f"/api/projects/{pid}/reports/{rid}/preview").status_code == 404
    assert other.get(f"/api/projects/{pid}/comparisons/{cid}/overlay").status_code == 404

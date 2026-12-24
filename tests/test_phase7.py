"""Comprehensive Phase 7 test suite: Multispectral band guards, Thermal calibration guards, Flight logs, Tokens & GCS API."""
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
from drone_live import get_hub
from security import rate_limiter
from spectral_thermal import analyze_thermal_raster, compute_vegetation_index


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
    monkeypatch.setattr(config, "MODELS_ROOT", tmp_path / "storage" / "models")
    rate_limiter.reset()
    config.ensure_runtime_dirs()
    db_mod.init_db()
    import app as app_mod
    app_mod.app.config["TESTING"] = True
    return app_mod, app_mod.app.test_client()


def _login(client, username="p7u", email="p7u@example.com"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


def _write_5band_ms(path: Path):
    # Bands: 1=Red(0.1), 2=Green(0.2), 3=Blue(0.05), 4=RedEdge(0.3), 5=NIR(0.7)
    tr = from_bounds(85.33, 23.35, 85.335, 23.355, 32, 32)
    arr = np.zeros((5, 32, 32), dtype=np.float32)
    arr[0] = 0.1
    arr[1] = 0.2
    arr[2] = 0.05
    arr[3] = 0.3
    arr[4] = 0.7
    with rasterio.open(path, "w", driver="GTiff", height=32, width=32, count=5, dtype="float32", crs="EPSG:4326", transform=tr) as dst:
        dst.write(arr)
    return path


def _write_3band_rgb(path: Path):
    tr = from_bounds(85.33, 23.35, 85.335, 23.355, 32, 32)
    arr = np.full((3, 32, 32), 120, dtype=np.uint8)
    arr[1] = 180
    with rasterio.open(path, "w", driver="GTiff", height=32, width=32, count=3, dtype="uint8", crs="EPSG:4326", transform=tr) as dst:
        dst.write(arr)
    return path


def test_multispectral_exact_math_and_rgb_guard(tmp_path):
    ms = _write_5band_ms(tmp_path / "ms5.tif")
    bands = {"red": 1, "green": 2, "blue": 3, "red_edge": 4, "nir": 5}

    # Exact analytical NDVI = (0.7 - 0.1) / (0.7 + 0.1) = 0.75
    st, png = compute_vegetation_index(ms, "ndvi", bands, tmp_path / "ndvi.tif")
    assert st["mean"] == pytest.approx(0.75, abs=1e-4) and png.startswith(b"\x89PNG")
    assert st["zones"]["high_vigor_pct"] == 100.0

    # NDRE = (0.7 - 0.3) / (0.7 + 0.3) = 0.4
    st_re, _ = compute_vegetation_index(ms, "ndre", bands, tmp_path / "ndre.tif")
    assert st_re["mean"] == pytest.approx(0.4, abs=1e-4)

    # GNDVI = (0.7 - 0.2) / (0.7 + 0.2) = 0.5556
    st_g, _ = compute_vegetation_index(ms, "gndvi", bands, tmp_path / "gndvi.tif")
    assert st_g["mean"] == pytest.approx(5 / 9, abs=1e-3)

    # SAVI (L=0.5) = ((0.7 - 0.1)/(0.7 + 0.1 + 0.5)) * 1.5 = 0.6923
    st_s, _ = compute_vegetation_index(ms, "savi", bands, tmp_path / "savi.tif", savi_l=0.5)
    assert st_s["mean"] == pytest.approx((0.6 / 1.3) * 1.5, abs=1e-3)

    # STRICT GUARD: RGB-only raster MUST refuse NDVI, NDRE, GNDVI, SAVI!
    rgb = _write_3band_rgb(tmp_path / "rgb.tif")
    for forbidden in ("ndvi", "ndre", "gndvi", "savi"):
        with pytest.raises(ValueError, match=r"(NIR|requires|required|out of range)"):
            compute_vegetation_index(rgb, forbidden, {"red": 1, "green": 2, "blue": 3, "nir": 4 if forbidden != "ndre" else 5}, tmp_path / f"bad_{forbidden}.tif")

    # VARI IS allowed on RGB-only imagery and explicitly marked non-NIR
    st_v, _ = compute_vegetation_index(rgb, "vari", {"red": 1, "green": 2, "blue": 3}, tmp_path / "vari.tif")
    assert st_v["is_calibrated_nir"] is False
    assert "not equivalent to NIR" in st_v["note"]


def test_thermal_radiometric_guard_and_hotspot(tmp_path):
    tr = from_bounds(85.33, 23.35, 85.335, 23.355, 32, 32)
    arr = np.full((32, 32), 25.0, dtype=np.float32)
    arr[5:8, 5:8] = 55.0  # real hotspot
    th_tif = tmp_path / "thermal.tif"
    with rasterio.open(th_tif, "w", driver="GTiff", height=32, width=32, count=1, dtype="float32", crs="EPSG:4326", transform=tr) as dst:
        dst.write(arr, 1)

    # Non-radiometric -> relative only, NO fake °C
    rel_st, png = analyze_thermal_raster(th_tif, tmp_path / "t_rel.tif", is_radiometric=False)
    assert rel_st["is_radiometric"] is False and rel_st["unit"] == "relative (0–1)"
    assert png.startswith(b"\x89PNG")

    # Radiometric Kelvin -> exact Celsius stats + hotspot detected
    kelvin_tif = tmp_path / "thermal_k.tif"
    with rasterio.open(kelvin_tif, "w", driver="GTiff", height=32, width=32, count=1, dtype="float32", crs="EPSG:4326", transform=tr) as dst:
        dst.write(arr + 273.15, 1)
    rad_st, _ = analyze_thermal_raster(kelvin_tif, tmp_path / "t_rad.tif", is_radiometric=True, input_unit="kelvin")
    assert rad_st["is_radiometric"] is True and rad_st["unit"] == "°C"
    assert rad_st["min"] == pytest.approx(25.0, abs=0.1)
    assert rad_st["max"] == pytest.approx(55.0, abs=0.1)
    assert rad_st["hotspot_pct"] > 0.5


def test_phase7_http_spectral_thermal_tokens_flights_gcs(isolated_app, tmp_path):
    app_mod, client = isolated_app
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "Agri Drone Site"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    assert client.get(f"/multispectral/{pid}").status_code == 200
    assert client.get(f"/thermal/{pid}").status_code == 200

    # Spectral API: NDVI succeeds on 5-band, fails on 3-band RGB
    ms_tif = _write_5band_ms(tmp_path / "m.tif")
    res = client.post(f"/api/projects/{pid}/spectral", headers=hdrs, data={
        "index_name": "ndvi", "band_red": "1", "band_nir": "5",
        "raster": (io.BytesIO(ms_tif.read_bytes()), "m.tif"),
    }).get_json()
    assert res["ok"] and res["stats"]["mean"] == pytest.approx(0.75, abs=1e-3)
    sid = res["id"]
    assert client.get(f"/api/projects/{pid}/spectral/{sid}/overlay").status_code == 200
    assert client.get(f"/api/projects/{pid}/spectral/{sid}/geotiff").status_code == 200

    rgb_tif = _write_3band_rgb(tmp_path / "r.tif")
    bad = client.post(f"/api/projects/{pid}/spectral", headers=hdrs, data={
        "index_name": "ndvi", "band_red": "1", "band_nir": "5",
        "raster": (io.BytesIO(rgb_tif.read_bytes()), "r.tif"),
    })
    assert bad.status_code == 400

    # Revocable drone API token + low-battery alert + persistent flight log + read-only GCS API
    tok_res = client.post("/api/drone/tokens", headers=hdrs, json={"label": "Companion Pi"}).get_json()
    assert tok_res["ok"] and tok_res["token"].startswith("am_")
    raw_tok = tok_res["token"]

    client.post("/api/drone/connect", headers=hdrs, json={"source": "http"})
    anon = app_mod.app.test_client()
    assert anon.post("/api/drone/push", headers={"X-Drone-Token": raw_tok}, json={
        "lat": 23.35, "lon": 85.33, "rel_alt": 50.0, "battery": 15.0,
    }).status_code == 200

    gcs = anon.get("/api/gcs/v1/status", headers={"Authorization": f"Bearer {raw_tok}"}).get_json()
    assert gcs["ok"] and gcs["read_only"] is True
    assert any(a["code"] == "low_battery" for a in gcs["telemetry"]["alerts"])

    # Save persistent flight log
    fl = client.post("/api/drone/flights/save", headers=hdrs, json={"project_id": pid}).get_json()
    assert fl["ok"] and fl["point_count"] >= 1
    assert client.get("/api/drone/flights").get_json()["flights"][0]["id"] == fl["flight_id"]
    assert client.get(f"/api/drone/flights/{fl['flight_id']}/geojson").status_code == 200

    # Revoke token -> subsequent push MUST return 401
    assert client.delete(f"/api/drone/tokens/{tok_res['id']}", headers=hdrs).get_json()["ok"]
    assert anon.post("/api/drone/push", headers={"X-Drone-Token": raw_tok}, json={"lat": 23.35, "lon": 85.33}).status_code == 401
    client.post("/api/drone/disconnect", headers=hdrs)

"""Comprehensive Phase 2 test suite: GIS, Terrain, Contours, Volumes, Exports & 2D Workspace."""
import io
import json
import math
import re
import sqlite3
import struct
import sys
import zipfile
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
from gis_io import (
    export_feature_collection,
    parse_gis_upload,
    parse_kml_bytes,
    supported_formats,
)
from security import rate_limiter
from terrain_analysis import (
    compute_elevation_profile,
    compute_height_difference,
    compute_slope_aspect_roughness,
    compute_terrain_summary,
    compute_volume_cut_fill,
    generate_contours_geojson,
    profile_to_csv,
    read_dem_grid,
    render_terrain_overlay_png,
    sample_point_elevation,
)


def _write_geotiff_float32(path: Path, arr: np.ndarray, x0: float, y0: float, dx: float, dy: float, epsg: int = 32645):
    """Write a genuine uncompressed single-band float32 GeoTIFF using Pillow TIFF tags."""
    img = Image.fromarray(arr.astype(np.float32), mode="F")
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    ifd = ImageFileDirectory_v2()
    ifd[33550] = (float(dx), float(dy), 0.0)                          # ModelPixelScaleTag
    ifd[33922] = (0.0, 0.0, 0.0, float(x0), float(y0), 0.0)          # ModelTiepointTag
    # GeoKeyDirectoryTag: ProjectedCSTypeGeoKey (3072) or GeographicTypeGeoKey (2048)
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


def _login(client, username="gis", email="gis@example.com"):
    csrf = _extract_csrf(client.get("/signup").get_data(as_text=True))
    client.post("/signup", data={"csrf_token": csrf, "username": username, "email": email, "password": "password123"})
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": "password123"})
    return _extract_csrf(client.get("/dashboard").get_data(as_text=True))


# ------------------------------------------------------------ 1. Analytical Plane & GeoTIFF I/O
def test_analytical_dem_elevation_height_profile_slope(tmp_path):
    # UTM Zone 45N near Ranchi: x0=329000, y0=2584000, 1m resolution, 100x100m
    x0, y0, res = 329000.0, 2584000.0, 1.0
    yy, xx = np.mgrid[0:100, 0:100].astype(np.float64)
    # Plane: z = 100 + 0.1*east + 0.05*north (where north decreases with row)
    dem = 100.0 + 0.1 * xx + 0.05 * (99.0 - yy)
    tif = _write_geotiff_float32(tmp_path / "plane.tif", dem, x0, y0, res, res, epsg=32645)

    # Non-georeferenced TIFF MUST be rejected
    plain = tmp_path / "no_crs.tif"
    Image.fromarray(dem.astype(np.float32), mode="F").save(plain, format="TIFF")
    with pytest.raises(ValueError, match=r"(missing georeferencing|no coordinate reference system)"):
        read_dem_grid(plain)

    arr, tr, crs, _ = read_dem_grid(tif)
    assert crs == "EPSG:32645"
    assert arr.shape == (100, 100)

    to_wgs = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)
    lon1, lat1 = to_wgs.transform(x0 + 20.5, y0 - 79.5)   # col 20, row 79 -> z = 100 + 2.0 + 1.0 = 103
    lon2, lat2 = to_wgs.transform(x0 + 70.5, y0 - 79.5)   # col 70, row 79 -> z = 100 + 7.0 + 1.0 = 108

    pt = sample_point_elevation(tif, lat1, lon1)
    assert pt["found"] and pt["elevation_m"] == pytest.approx(103.0, abs=0.15)

    hd = compute_height_difference(tif, [lat1, lon1], [lat2, lon2])
    assert hd["elevation_diff_m"] == pytest.approx(5.0, abs=0.2)
    assert hd["horizontal_distance_m"] == pytest.approx(50.0, abs=0.5)
    assert hd["slope_pct"] == pytest.approx(10.0, abs=0.5)

    prof = compute_elevation_profile(tif, [[lat1, lon1], [lat2, lon2]], num_samples=50)
    assert prof["stats"]["elevation_gain_m"] == pytest.approx(5.0, abs=0.25)
    assert prof["stats"]["elevation_loss_m"] == pytest.approx(0.0, abs=0.05)
    assert prof["stats"]["terrain_distance_m"] == pytest.approx(math.hypot(50.0, 5.0), abs=0.5)
    csv_txt = profile_to_csv(prof)
    assert csv_txt.startswith("distance_m,lat,lon,elevation_m")

    # Slope magnitude on z = 100 + 0.1*x + 0.05*y -> atan(sqrt(0.1^2 + 0.05^2)) ≈ 6.379°
    deriv = compute_slope_aspect_roughness(dem, res_x=1.0, res_y=1.0)
    expected_slope = math.degrees(math.atan(math.hypot(0.1, 0.05)))
    assert float(np.nanmedian(deriv["slope_deg"])) == pytest.approx(expected_slope, abs=0.1)


# ------------------------------------------------------------ 2. Exact Volume Cut-and-Fill
def test_stockpile_volume_accuracy(tmp_path):
    # Flat 100 m base with a raised 20m x 20m x 5m box stockpile -> analytical volume = 2000 m^3
    x0, y0, res = 329000.0, 2584000.0, 1.0
    dem = np.full((60, 60), 100.0, dtype=np.float64)
    dem[20:40, 20:40] = 105.0
    tif = _write_geotiff_float32(tmp_path / "stockpile.tif", dem, x0, y0, res, res, epsg=32645)

    to_wgs = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)
    # Bounding polygon around the box on the flat base
    corners = [
        (x0 + 15.0, y0 - 15.0),
        (x0 + 45.0, y0 - 15.0),
        (x0 + 45.0, y0 - 45.0),
        (x0 + 15.0, y0 - 45.0),
    ]
    ring = [[lat, lon] for lon, lat in (to_wgs.transform(x, y) for x, y in corners)]

    vol = compute_volume_cut_fill(tif, ring, method="plane", ref_elevation=100.0)
    assert vol["cut_m3"] == pytest.approx(2000.0, rel=0.03)
    assert vol["fill_m3"] == pytest.approx(0.0, abs=0.5)
    assert vol["net_m3"] == pytest.approx(2000.0, rel=0.03)

    # Also test best_fit_plane fitted to flat 100m perimeter
    vol_fit = compute_volume_cut_fill(tif, ring, method="best_fit_plane")
    assert vol_fit["cut_m3"] == pytest.approx(2000.0, rel=0.03)


# ------------------------------------------------------------ 3. Contours & Overlays
def test_contours_and_terrain_overlays(tmp_path):
    x0, y0, res = 329000.0, 2584000.0, 1.0
    yy, xx = np.mgrid[0:50, 0:50].astype(np.float64)
    dem = 100.0 + 0.2 * xx   # rises linearly 100.0 -> 109.8 m
    tif = _write_geotiff_float32(tmp_path / "ramp.tif", dem, x0, y0, res, res, epsg=32645)

    fc = generate_contours_geojson(tif, interval_m=2.0, major_every=2)
    assert fc["type"] == "FeatureCollection"
    assert fc["properties"]["feature_count"] >= 4
    elevs = sorted({f["properties"]["elevation"] for f in fc["features"]})
    assert 102.0 in elevs and 104.0 in elevs and 106.0 in elevs

    summary = compute_terrain_summary(tif)
    assert summary["elevation_m"]["min"] == pytest.approx(100.0, abs=0.1)
    assert summary["elevation_m"]["max"] == pytest.approx(109.8, abs=0.2)

    for prod in ("slope", "aspect", "hillshade", "roughness", "elevation_class"):
        png, meta = render_terrain_overlay_png(tif, product=prod)
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(meta["bounds"]) == 2


# ------------------------------------------------------------ 4. GIS Exports & Imports
def test_gis_exports_and_imports_roundtrip():
    fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Contour 102m", "elevation": 102.0, "is_major": True},
                "geometry": {"type": "LineString", "coordinates": [[85.33, 23.35, 102.0], [85.331, 23.351, 102.0]]},
            },
            {
                "type": "Feature",
                "properties": {"name": "Contour 100m", "elevation": 100.0, "is_major": False},
                "geometry": {"type": "LineString", "coordinates": [[85.33, 23.349, 100.0], [85.331, 23.35, 100.0]]},
            },
        ],
    }

    # GeoJSON
    gj, mime, fname = export_feature_collection(fc, "geojson", "test")
    assert json.loads(gj)["type"] == "FeatureCollection" and fname.endswith(".geojson")

    # KML -> re-import round-trip
    kml, _, _ = export_feature_collection(fc, "kml", "test")
    assert b"<kml" in kml
    reparsed = parse_kml_bytes(kml)
    assert len(reparsed["features"]) == 2

    # KMZ -> re-import round-trip
    kmz, _, _ = export_feature_collection(fc, "kmz", "test")
    ltype, fc_kmz = parse_gis_upload("survey.kmz", kmz)
    assert ltype == "kml" and len(fc_kmz["features"]) == 2

    # XXE / DOCTYPE rejected in KML
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_kml_bytes(b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><kml></kml>')

    # DXF
    dxf, _, fname = export_feature_collection(fc, "dxf", "test")
    dxf_txt = dxf.decode("ascii")
    assert "SECTION" in dxf_txt and "POLYLINE" in dxf_txt and "CONTOUR_MAJOR" in dxf_txt and dxf_txt.strip().endswith("EOF")

    # ESRI Shapefile ZIP structure check
    shp_zip, _, fname = export_feature_collection(fc, "shp", "contours")
    with zipfile.ZipFile(io.BytesIO(shp_zip), "r") as zf:
        names = set(zf.namelist())
        assert {"contours.shp", "contours.shx", "contours.dbf", "contours.prj"} == names
        shp_bytes = zf.read("contours.shp")
        file_code = struct.unpack(">i", shp_bytes[:4])[0]
        shape_type = struct.unpack("<i", shp_bytes[32:36])[0]
        assert file_code == 9994
        assert shape_type == 3  # PolyLine
        assert b"WGS_1984" in zf.read("contours.prj")

    # CSV
    csv_b, _, _ = export_feature_collection(fc, "csv", "test")
    assert b"Contour 102m" in csv_b

    fmts = supported_formats()
    assert fmts["vector_export"]["dxf"]["status"] == "native"


# ------------------------------------------------------------ 5. Full HTTP Phase 2 Integration
def test_phase2_http_workspace_terrain_annotations_and_isolation(isolated_app, tmp_path):
    app_mod, client = isolated_app
    csrf = _login(client)
    hdrs = {"X-CSRF-Token": csrf}

    # Create project
    r = client.post("/projects", data={"csrf_token": csrf, "project_name": "Quarry Phase 2"}, follow_redirects=False)
    pid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    # Build real stockpile DEM GeoTIFF & import via /api/projects/<pid>/import-dem
    x0, y0, res = 329000.0, 2584000.0, 1.0
    dem = np.full((60, 60), 100.0, dtype=np.float64)
    dem[20:40, 20:40] = 105.0
    dem_path = tmp_path / "quarry_dsm.tif"
    _write_geotiff_float32(dem_path, dem, x0, y0, res, res, epsg=32645)

    imp = client.post(
        f"/api/projects/{pid}/import-dem",
        headers=hdrs,
        data={"kind": "dsm", "dem": (io.BytesIO(dem_path.read_bytes()), "quarry_dsm.tif")},
    ).get_json()
    assert imp["ok"] and imp["asset_id"]
    aid = imp["asset_id"]

    # Check pages render 200
    assert client.get("/terrain").status_code == 200
    assert client.get(f"/terrain/{pid}").status_code == 200
    assert client.get(f"/map-viewer/{pid}").status_code == 200
    assert client.get("/api/formats").status_code == 200
    assert client.get("/api/geo/utm?lat=23.35&lon=85.33").get_json()["epsg"] == "EPSG:32645"

    # DEM summary & overlay PNG
    summ = client.get(f"/api/projects/{pid}/terrain/summary/{aid}").get_json()
    assert summ["ok"] and summ["summary"]["elevation_m"]["max"] == pytest.approx(105.0, abs=0.1)
    ov = client.get(f"/api/projects/{pid}/terrain/overlay/{aid}/slope")
    assert ov.status_code == 200 and ov.mimetype == "image/png" and "X-Raster-Bounds" in ov.headers

    # Transform stockpile polygon to WGS84
    to_wgs = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)
    ring = [[lat, lon] for lon, lat in (to_wgs.transform(x, y) for x, y in [
        (x0 + 15.0, y0 - 15.0), (x0 + 45.0, y0 - 15.0),
        (x0 + 45.0, y0 - 45.0), (x0 + 15.0, y0 - 45.0),
    ])]
    p_low = to_wgs.transform(x0 + 10.0, y0 - 10.0)
    p_top = to_wgs.transform(x0 + 30.0, y0 - 30.0)

    # Save typed measurements: distance, height, volume + PATCH rename + export
    m_dist = client.post(f"/api/projects/{pid}/measurements", headers=hdrs, json={
        "plot_name": "Haul Road", "measurement_type": "distance",
        "coordinates": [[p_low[1], p_low[0]], [p_top[1], p_top[0]]],
    }).get_json()
    assert m_dist["ok"] and m_dist["distance_m"] > 20

    m_h = client.post(f"/api/projects/{pid}/measurements", headers=hdrs, json={
        "plot_name": "Pile Height", "measurement_type": "height", "asset_id": aid,
        "coordinates": [[p_low[1], p_low[0]], [p_top[1], p_top[0]]],
    }).get_json()
    assert m_h["ok"] and m_h["elevation_diff_m"] == pytest.approx(5.0, abs=0.2)

    m_vol = client.post(f"/api/projects/{pid}/measurements", headers=hdrs, json={
        "plot_name": "Main Stockpile", "measurement_type": "volume", "asset_id": aid,
        "method": "plane", "ref_elevation": 100.0, "coordinates": ring,
    }).get_json()
    assert m_vol["ok"] and m_vol["volume_cut_m3"] == pytest.approx(2000.0, rel=0.03)

    assert client.patch(f"/api/measurements/{pid}/{m_vol['id']}", headers=hdrs, json={
        "plot_name": "Main Stockpile (Verified)", "notes": "Survey check",
    }).get_json()["ok"]

    for fmt in ("geojson", "kml", "kmz", "dxf", "shp", "csv"):
        exp = client.get(f"/api/projects/{pid}/measurements/export/{fmt}")
        assert exp.status_code == 200 and len(exp.data) > 20

    # Contours generate & export
    cnt = client.post(f"/api/projects/{pid}/terrain/contours", headers=hdrs, json={
        "asset_id": aid, "interval_m": 1.0,
    }).get_json()
    assert cnt["ok"] and cnt["geojson"]["properties"]["feature_count"] > 0
    cid = cnt["contour_id"]
    assert client.get(f"/api/projects/{pid}/terrain/contours/{cid}/export/dxf").status_code == 200
    assert client.get(f"/api/projects/{pid}/terrain/contours/{cid}/export/shp").status_code == 200

    # Elevation profile CSV
    prof_csv = client.post(f"/api/projects/{pid}/terrain/profile?format=csv", headers=hdrs, json={
        "asset_id": aid, "coordinates": [[p_low[1], p_low[0]], [p_top[1], p_top[0]]],
    })
    assert prof_csv.status_code == 200 and b"distance_m,lat,lon,elevation_m" in prof_csv.data

    # Annotations & GIS Layer import/export
    ann = client.post(f"/api/projects/{pid}/annotations", headers=hdrs, json={
        "name": "Gate Marker", "feature_type": "marker",
        "geojson": {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [p_low[0], p_low[1]]}},
    }).get_json()
    assert ann["ok"]
    assert client.delete(f"/api/projects/{pid}/annotations/{ann['id']}", headers=hdrs).get_json()["ok"]

    gj_bytes = json.dumps({
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"name": "Boundary"}, "geometry": {"type": "Point", "coordinates": [85.33, 23.35]}}],
    }).encode()
    lyr = client.post(f"/api/projects/{pid}/gis-layers", headers=hdrs, data={
        "file": (io.BytesIO(gj_bytes), "boundary.geojson"),
    }).get_json()
    assert lyr["ok"] and lyr["feature_count"] == 1
    assert client.get(f"/api/projects/{pid}/gis-layers/{lyr['id']}/export/kml").status_code == 200
    assert client.delete(f"/api/projects/{pid}/gis-layers/{lyr['id']}", headers=hdrs).get_json()["ok"]

    # Cross-user isolation
    other = app_mod.app.test_client()
    _login(other, username="eve", email="eve@example.com")
    assert other.get(f"/terrain/{pid}").status_code == 404
    assert other.get(f"/api/projects/{pid}/dems").status_code == 404
    assert other.get(f"/api/projects/{pid}/terrain/contours/{cid}/export/geojson").status_code == 404
    assert other.get(f"/api/projects/{pid}/measurements/export/geojson").status_code == 404

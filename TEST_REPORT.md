# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 3 Combined Verification Run (`tests/test_phase1.py` + `tests/test_phase2.py` + `tests/test_phase3.py`)

**Command:** `python -m pytest -v tests/test_phase1.py tests/test_phase2.py tests/test_phase3.py`  
**Result:** **17 passed, 0 failed, 0 warnings** (138.55s)

### Phase 3 Test Cases (`tests/test_phase3.py`)

| Test | What It Verified | Result |
|---|---|---|
| `test_mesh_obj_ply_glb_roundtrip_and_stats` | OBJ unit-cube vertex/face/bounds/surface-area (`24.0`), OBJ→GLB binary glTF 2.0 validation (magic `0x46546C67`, version 2, accessors & bounds), OBJ→PLY→OBJ round-trip, corrupt mesh rejection | PASSED |
| `test_las_header_stream_clip_class_and_laz_notice` | Binary LAS 1.2 Format 2 (RGB + ASPRS classes + GeoKey EPSG:32645 VLR) header parse, class counts, 3D Z clipping box, compact `AMPC` binary stream packing, LAS→PLY/XYZ conversions, compressed LAZ header detection & honest `laspy` notice | PASSED |
| `test_phase3_http_mesh_and_pointcloud_endpoints_and_isolation` | `/3d-models`, `/point-clouds`, `/3d-viewer` render cleanly; mesh import/list/preview-GLB/export-PLY; LAS import/binary stream/JSON stream/export-XYZ; cross-user 404 ownership isolation | PASSED |

### Phase 1 & 2 Regression Cases
- All **9/9** Phase 1 tests passed.
- All **5/5** Phase 2 tests passed.

## Not Yet Runtime-Tested (Environment Constraints)
- **Compressed LAZ point decompression (`laspy[lazrs]`)** — Header inspection works natively; streaming compressed `.laz` points requires `pip install "laspy[lazrs]"`.
- **Live Docker ODM container execution** — Docker daemon inaccessible in sandbox.
- **Compressed/reprojected GeoTIFF & XYZ tiles (`rasterio` + `mercantile`)** — Not installed in Python 3.14.6 in this offline sandbox.
- **PDF & Excel exports (`reportlab`, `openpyxl`)** — Not installed here; routes return HTTP 503 with exact install command.
- **Real MAVLink hardware / ArduPilot SITL (`pymavlink`)** — Not installed here.

# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 6 Combined Verification Run (`tests/test_phase1.py` – `tests/test_phase6.py`)

- Full run: `python -m pytest -v tests/test_phase1.py ... tests/test_phase6.py` → 25 passed, 1 version-assertion mismatch (`schema_version == 5` vs bumped `6` in `tests/test_phase5.py`).
- Updated `tests/test_phase5.py` to assert `db_mod.LATEST_SCHEMA_VERSION` and re-ran → **1 passed (2.07s)**.
- Combined verified total: **26/26 tests passing, 0 warnings.**

### Phase 6 Test Cases (`tests/test_phase6.py`)

| Test | What It Verified | Result |
|---|---|---|
| `test_image_quality_and_spatial_coverage_audit` | Aggregates blurry, duplicate, missing-GPS counts, computes UTM convex hull coverage area, nearest-neighbor spacing, readiness status | PASSED |
| `test_stockpile_and_change_cluster_detectors` | Analytical 2-mound DEM (`400 + 864 = 1264 m³`) detected as 2 GeoJSON polygons; aligned change clusters labeled `fill_raised` | PASSED |
| `test_phase6_http_ai_workflow_grounded_assistant_and_isolation` | `/ai/<pid>`, honest HTTP 503 `model_unavailable` gate when ONNX/PyTorch weights absent, image audit, stockpile detect + approve review, grounded AI Survey Assistant answers with cited DB sources & refusal on unknown query, chat history persistence, cross-user 404 isolation | PASSED |

### Live Flask Boot Probe (`http://127.0.0.1:5067`)
- `GET /ai` (unauth) → `302`
- `GET /api/ai/capabilities` (unauth) → `401`
- `GET /api/health` → `200` (`{'ok': True, 'schema_version': 6}`)

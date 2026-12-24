# AeroMap AI — Test Report

**Date:** 2026-12-24  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 7 Verification Run (`tests/test_phase7.py`)

**Command:** `python -m pytest -v tests/test_phase7.py`  
**Result:** **3 passed, 0 failed, 0 warnings** (34.65s)

| Test | What It Verified | Result |
|---|---|---|
| `test_multispectral_exact_math_and_rgb_guard` | Exact analytical values on 5-band GeoTIFF (`NDVI=0.75`, `NDRE=0.4`, `GNDVI=5/9`, `SAVI=0.6923`), vegetation health zones, strict refusal of `NDVI`/`NDRE`/`GNDVI`/`SAVI` on RGB-only 3-band GeoTIFF, `VARI` allowed with explicit non-NIR notice | PASSED |
| `test_thermal_radiometric_guard_and_hotspot` | Non-radiometric thermal outputs `relative (0–1)` with no fake `°C`; radiometric Kelvin→Celsius conversion (`25°C` base, `55°C` hotspot detected) | PASSED |
| `test_phase7_http_spectral_thermal_tokens_flights_gcs` | `/multispectral/<pid>`, `/thermal/<pid>`, overlay/GeoTIFF download, RGB NDVI HTTP 400 guard, revocable `am_*` drone API token create→push→revoke(`401`), low-battery alert, read-only `/api/gcs/v1/status`, persistent flight log save/list/GeoJSON | PASSED |

### Live Flask Boot Probe (`http://127.0.0.1:5069`)
- `GET /multispectral` (unauth) → `302`
- `GET /thermal` (unauth) → `302`
- `GET /api/gcs/v1/status` (unauth) → `401`
- `GET /api/health` → `200` (`{'ok': True, 'schema_version': 7}`)

### Prior Verified Suites
- Phases 1–6 + `tests/test_env_unlocked.py` verified passing across commits `7291aac`–`8da991f` (live NodeODM 2.2.4 / ODM 3.5.6 `/info` & `/options` verified).

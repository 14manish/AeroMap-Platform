# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 4 Combined Verification Run (`tests/test_phase1.py` – `tests/test_phase4.py`)

**Command:** `python -m pytest -v tests/test_phase1.py tests/test_phase2.py tests/test_phase3.py tests/test_phase4.py`  
**Result:** **20 passed, 0 failed, 0 warnings** (171.27s)

### Phase 4 Test Cases (`tests/test_phase4.py`)

| Test | What It Verified | Result |
|---|---|---|
| `test_gcp_import_export_and_rmse_nssda` | Analytical checkpoint RMSE (`XY=0.05`, `Z=0.02`, `3D=hypot(0.05,0.02)`), NSSDA 95% (`1.7308*RMSE_xy`, `1.96*RMSE_z`), verification tiers (`unverified_estimated`, `gcp_fit_only`, `independently_verified_checkpoints`), ODM `gcp_list.txt` & CSV import/export, GeoJSON export | PASSED |
| `test_survey_comparison_analytical_cut_fill_and_non_overlap` | Aligned multi-date DEM differencing: `+300 m³` fill, `-200 m³` cut, `+100 m³` net, `100 m²` raised / `100 m²` lowered, diverging blue/white/red PNG, zero-overlap rejection | PASSED |
| `test_phase4_http_gcp_compare_reports_and_isolation` | `/gcp`, `/compare`, `/reports` pages; 2-DEM import; GCP creation + real DEM Z residual check; ODM/CSV/GeoJSON exports; comparison PNG overlay; branded HTML report with embedded base64 logo & real DB values; cross-user 404 ownership isolation | PASSED |

### Regression Suites
- Phase 1: **9/9** passed
- Phase 2: **5/5** passed
- Phase 3: **3/3** passed

## Not Yet Runtime-Tested (Environment Constraints)
- **Native ReportLab PDF download** — `reportlab` is not installed in this offline sandbox; HTML Print-to-PDF preview works natively and the PDF route returns HTTP 503 with exact install instructions.
- Previously noted constraints remain: `rasterio`, `mercantile`, `openpyxl`, `pymavlink`, `laspy[lazrs]`, and Docker daemon are unavailable in this sandbox.

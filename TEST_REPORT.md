# AeroMap AI — Test Report

**Date:** 2026-12-23  
**Branch:** `dev/platform-upgrade`  
**Environment:** Windows, Python 3.14.6, pytest 9.1.1, 16 CPUs

---

## Phase 5 Combined Verification Run (`tests/test_phase1.py` – `tests/test_phase5.py`)

**Command:** `python -m pytest -v tests/test_phase1.py tests/test_phase2.py tests/test_phase3.py tests/test_phase4.py tests/test_phase5.py`  
**Result:** **23 passed, 0 failed, 0 warnings** (173.90s)

### Phase 5 Test Cases (`tests/test_phase5.py`)

| Test | What It Verified | Result |
|---|---|---|
| `test_rbac_matrix_and_storage_backend` | All 7 enterprise roles & permission checks, legacy `user` normalization, `LocalStorageBackend` CRUD/usage/health & path traversal rejection | PASSED |
| `test_pg_models_docker_compose_and_migration_dry_run` | `models_pg.py` SQLAlchemy + GeoAlchemy2 metadata validity, `docker-compose.yml` YAML & 7 services (`web`, `worker`, `db`, `redis`, `minio`, `nodeodm`, `nginx`), `migrate_sqlite_to_pg.py --dry-run` | PASSED |
| `test_phase5_http_rbac_admin_settings_health` | Public `/api/health` (`schema_version=5`), first signup auto-promoted to `super_admin`, org CRUD, user creation & role change, audit logs, settings save/read, non-admin 403 enforcement | PASSED |

### Regression Suites
- Phase 1: **9/9** passed
- Phase 2: **5/5** passed
- Phase 3: **3/3** passed
- Phase 4: **3/3** passed

## Not Yet Runtime-Tested (Environment Constraints)
- **Live Docker Compose stack (`docker compose up`)** — Docker daemon inaccessible inside the sandbox; `docker-compose.yml` YAML and service definitions verified statically.
- **Live PostgreSQL/PostGIS & MinIO servers** — Tested ORM metadata, `--dry-run` migration CLI, and local storage adapter; live networked runs require Docker stack.
- **GitHub push** — `origin` points to `https://github.com/14manish/AeroMap-Platform.git`, but cached Windows GitHub credentials belong to `Wsgpl` (HTTP 403).
- Previously noted constraints remain: `rasterio`, `mercantile`, `reportlab`, `openpyxl`, `pymavlink`, `laspy[lazrs]`.

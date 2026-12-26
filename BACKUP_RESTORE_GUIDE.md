# AeroMap Platform V1.0 — Backup & Restore Guide (Wingspann Internal)

## 1. What Gets Backed Up
- **PostgreSQL 16 / PostGIS 3.4.3 (`aeromap-postgis`):** All 25 application tables (users, organizations, projects, image metadata, processing tasks/logs, assets, measurements, contours, GCPs, comparisons, AI results, reports, flight logs, tokens, audit logs).
- **MinIO S3 (`aeromap-minio`):** Raw uploaded drone images and mirrored assets in bucket `aeromap`.
- **Docker Volumes:** `postgis_data`, `minio_data`, `aeromap_data`, `aeromap_storage`, `aeromap_odm`.
- **Local Dev Fallback:** `database/users.db` and `storage/` (when running SQLite directly without Docker).

---

## 2. Creating a Backup
### Windows PowerShell
```powershell
cd C:\Users\manish\Downloads\aeromap-ai-main\aeromap-ai-main
.\scripts\backup.ps1 -BackupDir D:\AeroMapBackups\2026-12-26
```
### Ubuntu / Linux
```bash
cd /opt/aeromap-platform
./scripts/backup.sh /mnt/backups/aeromap-$(date +%F)
```

---

## 3. Restoring Safely (Isolated Verification First!)
> **Always test restoration against an isolated database/bucket before touching production.**

### PostgreSQL / PostGIS Restore (Isolated DB)
```bash
docker exec aeromap-postgis psql -U aeromap -d postgres -c "CREATE DATABASE aeromap_restore_test;"
docker exec aeromap-postgis psql -U aeromap -d aeromap_restore_test -c "CREATE EXTENSION IF NOT EXISTS postgis;"
docker exec -i aeromap-postgis psql -U aeromap -d aeromap_restore_test < aeromap_postgis.sql
# Verify row counts match source before switching or dropping test DB:
docker exec aeromap-postgis psql -U aeromap -d aeromap_restore_test -c "SELECT count(*) FROM projects;"
```

### MinIO S3 Restore Verification (Isolated Bucket)
Upload backed-up objects from `minio_export/` into a temporary bucket (`aeromap-restore-test`) and compare SHA-256 checksums against source objects before deleting the test bucket.

---

## 4. Verified Phase 9 Restore Drills (2026-12-26)
- **MinIO S3 isolated drill:** **`3/3` objects restored to `aeromap-restore-test`, SHA-256 matched 100%, test bucket cleaned up.**
- **PostgreSQL isolated drill:** See `PRODUCTION_READINESS.md` & `task-1018` output for exact `aeromap_restore_test` row-count verification (`users`, `projects`, `project_images`, `project_assets`, `contour_sets`, `processing_nodes`).

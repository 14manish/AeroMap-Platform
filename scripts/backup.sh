#!/usr/bin/env bash
# AeroMap Platform — Full Backup Script (PostgreSQL/PostGIS + MinIO S3 + SQLite fallback)
set -euo pipefail

BACKUP_DIR="${1:-./backups/$(date -u +%Y%m%d_%H%M%S)}"
mkdir -p "$BACKUP_DIR"

# 1. PostgreSQL/PostGIS dump (when running Docker Compose)
if docker ps --format '{{.Names}}' | grep -q '^aeromap-postgis$'; then
  PG_USER="${POSTGRES_USER:-aeromap}"
  PG_DB="${POSTGRES_DB:-aeromap}"
  docker exec aeromap-postgis pg_dump -U "$PG_USER" -d "$PG_DB" --schema=public -Fc > "$BACKUP_DIR/aeromap_postgis.dump"
  echo "Backed up PostgreSQL/PostGIS to $BACKUP_DIR/aeromap_postgis.dump"
fi

# 2. MinIO bucket snapshot via web container boto3 (no extra mc binary required)
if docker ps --format '{{.Names}}' | grep -q '^aeromap-web$'; then
  mkdir -p "$BACKUP_DIR/minio_export"
  docker exec aeromap-web python -c "
import pathlib, os
from storage_backend import get_storage_backend
s = get_storage_backend()
if s.name == 's3':
    out = pathlib.Path('/tmp/minio_bk')
    out.mkdir(parents=True, exist_ok=True)
    for page in s.client.get_paginator('list_objects_v2').paginate(Bucket=s.bucket):
        for obj in page.get('Contents') or []:
            dst = out / obj['Key']
            dst.parent.mkdir(parents=True, exist_ok=True)
            s.client.download_file(s.bucket, obj['Key'], str(dst))
    print('MinIO export ready')
" && docker cp aeromap-web:/tmp/minio_bk/. "$BACKUP_DIR/minio_export/" && docker exec aeromap-web rm -rf /tmp/minio_bk || true
  echo "Backed up MinIO bucket objects to $BACKUP_DIR/minio_export"
fi

# 3. Local SQLite & storage fallback
if [ -f "./database/users.db" ]; then
  cp "./database/users.db" "$BACKUP_DIR/users.db"
  echo "Backed up SQLite DB to $BACKUP_DIR/users.db"
fi
if [ -d "./storage" ]; then
  tar -czf "$BACKUP_DIR/storage.tar.gz" -C . storage
  echo "Backed up local storage to $BACKUP_DIR/storage.tar.gz"
fi

echo "Backup complete: $BACKUP_DIR"

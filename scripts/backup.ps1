param(
  [string]$BackupDir = ".\backups\$(Get-Date -Format 'yyyyMMdd_HHmmss')"
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

# 1. PostgreSQL/PostGIS dump (Docker Compose)
$pgRunning = docker ps --format "{{.Names}}" | Where-Object { $_ -eq "aeromap-postgis" }
if ($pgRunning) {
  $pgUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "aeromap" }
  $pgDb = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "aeromap" }
  docker exec aeromap-postgis pg_dump -U $pgUser -d $pgDb --schema=public --clean --if-exists | Out-File -Encoding utf8 "$BackupDir\aeromap_postgis.sql"
  Write-Host "Backed up PostgreSQL/PostGIS to $BackupDir\aeromap_postgis.sql"
}

# 2. MinIO S3 object export (Docker Compose)
$webRunning = docker ps --format "{{.Names}}" | Where-Object { $_ -eq "aeromap-web" }
if ($webRunning) {
  New-Item -ItemType Directory -Force -Path "$BackupDir\minio_export" | Out-Null
  docker exec aeromap-web python -c "import pathlib; from storage_backend import get_storage_backend; s=get_storage_backend(); out=pathlib.Path('/tmp/minio_bk'); out.mkdir(parents=True,exist_ok=True); [((out/o['Key']).parent.mkdir(parents=True,exist_ok=True), s.client.download_file(s.bucket,o['Key'],str(out/o['Key']))) for p in s.client.get_paginator('list_objects_v2').paginate(Bucket=s.bucket) for o in (p.get('Contents') or [])] if s.name=='s3' else None"
  docker cp aeromap-web:/tmp/minio_bk/. "$BackupDir\minio_export\" | Out-Null
  docker exec aeromap-web rm -rf /tmp/minio_bk | Out-Null
  Write-Host "Backed up MinIO S3 objects to $BackupDir\minio_export"
}

# 3. Local SQLite & storage fallback
if (Test-Path ".\database\users.db") {
  Copy-Item ".\database\users.db" "$BackupDir\users.db" -Force
  Write-Host "Backed up SQLite DB to $BackupDir\users.db"
}
if (Test-Path ".\storage") {
  Compress-Archive -Path ".\storage\*" -DestinationPath "$BackupDir\storage.zip" -Force
  Write-Host "Backed up local storage to $BackupDir\storage.zip"
}
Write-Host "Backup complete: $BackupDir"

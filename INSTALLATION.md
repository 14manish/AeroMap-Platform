# AeroMap AI — Installation & Deployment Guide

## 1. Local Development (Windows / Linux / macOS)
```bash
python -m venv venv
# Windows: venv\Scripts\activate.bat   |   Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000/signup`. The **first account registered** is automatically assigned the `super_admin` role.

## 2. Production Deployment (Docker Compose — Ubuntu / Windows 11 WSL2)
1. Copy environment template and set strong unique secrets:
   ```bash
   cp .env.example .env
   ```
2. Start the full stack (Nginx, Web, Celery Worker, PostGIS, Valkey/Redis, MinIO, NodeODM):
   ```bash
   docker compose up -d --build
   ```
3. Access the platform via `http://localhost:8080` (Nginx) and check health:
   ```bash
   curl http://localhost:8080/api/health
   ```
4. MinIO console: `http://localhost:9001` (create bucket `aeromap` on first boot).

## 3. Migrating Existing SQLite Data to PostgreSQL + PostGIS
```bash
# 1) Inspect row counts safely (read-only)
python scripts/migrate_sqlite_to_pg.py --dry-run

# 2) Run migration (source SQLite DB is never modified or deleted)
python scripts/migrate_sqlite_to_pg.py --pg-url postgresql+psycopg2://aeromap:PASSWORD@localhost:5432/aeromap
```

## 4. Backups
- Windows: `powershell -ExecutionPolicy Bypass -File scripts/backup.ps1`
- Linux/macOS: `bash scripts/backup.sh`

## 5. Optional Runtime Packages
- `rasterio` & `mercantile`: full compressed/reprojected GeoTIFF & XYZ tile generation.
- `laspy[lazrs]`: streaming compressed `.laz` point cloud points.
- `reportlab` & `openpyxl`: native PDF & Excel exports (HTML Print-to-PDF reports work with zero extras).
- `pymavlink`: real ArduPilot/PX4 telemetry and SITL connections.

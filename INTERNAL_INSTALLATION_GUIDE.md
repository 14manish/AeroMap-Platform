# AeroMap Platform V1.0 — Internal Installation & Maintenance Guide

**Target Audience:** Wingspann Global Private Limited IT & Survey Engineering Team  
**Deployment Model:** Local workstation (Windows 11 + WSL2) or internal company Linux server — **no paid cloud APIs or external subscriptions required for core mapping.**

---

## 1. Prerequisites
- **Docker Desktop (Windows 11 / WSL2)** or **Docker Engine + Compose v2 (Ubuntu Linux)**
- **RAM:** 16 GB minimum (with NVMe swap for 50 × 18 MP jobs); **32 GB+** preliminary recommendation for smooth zero-swap 50–100 image runs
- **Disk:** 100 GB+ free NVMe SSD recommended
- **Ports used by default** *(configurable in `.env` to avoid ERP/WGSP collisions)*:
  - `HTTP_PORT=8080` (Nginx → Flask Web UI)
  - `MINIO_CONSOLE_PORT=9011` (MinIO admin console)
  - `NODEODM_PORT=3002` (NodeODM processing API — keep internal/LAN only!)

---

## 2. First-Time Setup
```bash
git clone https://github.com/14manish/AeroMap-Platform.git
cd AeroMap-Platform
cp .env.example .env
```
Edit `.env` and replace **all placeholder values** with strong random secrets (`SECRET_KEY`, `POSTGRES_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`).

Start the stack:
```bash
docker compose up -d --build
```
Verify health:
```bash
curl http://127.0.0.1:8080/api/health
```
Expected:
```json
{"database":{"backend":"postgresql","ok":true,"schema_version":7},"queue":{"mode":"celery",...},"status":"ok","storage":{"backend":"s3","ok":true}}
```

Open **`http://<server-ip>:8080/signup`** — the **first account created automatically becomes `super_admin`**.

---

## 3. Enabling Internal LAN HTTPS (Recommended)
1. Provision an internal CA or company TLS certificate (`fullchain.pem`, `privkey.pem`).
2. Copy [nginx/nginx-tls.conf.example](nginx/nginx-tls.conf.example) to your active Nginx config and mount certs read-only into `aeromap-nginx`.
3. Set `COOKIE_SECURE=1` in `.env` and recreate `web`.
4. **Never commit `.env`, private keys, or certs to Git.**

---

## 4. Routine Maintenance
- **Check container health:** `docker ps --filter "name=aeromap-"`
- **View logs:** `docker logs --tail 100 aeromap-web` / `aeromap-worker` / `aeromap-nodeodm`
- **Backup:** `./scripts/backup.sh` (Linux) or `.\scripts\backup.ps1` (Windows) — see [BACKUP_RESTORE_GUIDE.md](BACKUP_RESTORE_GUIDE.md)
- **Restart safely:** `docker compose restart web worker nginx` (PostgreSQL & MinIO volumes persist)
- **Clean old NodeODM tasks:** Remove completed/failed tasks in **Processing** or via `POST http://127.0.0.1:3002/task/remove -d "uuid=<uuid>"`
- **Update:** `git pull && docker compose up -d --build web worker`

---

## 5. Offline / Air-Gapped Operation
- Leaflet `1.9.4`, Leaflet.draw `1.0.4`, WebGL 3D/Point Cloud viewers, CSS, and SVG charts are **100% locally vendored** (zero CDN script/style dependencies).
- Only optional satellite/street background tiles reference ArcGIS/OpenStreetMap when internet is available; orthomosaic, DSM, DTM, contours, 3D models, point clouds, measurements, reports, and AI analyzers all work **without internet**.

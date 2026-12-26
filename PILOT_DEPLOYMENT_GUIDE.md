# AeroMap Platform V1.0 — Internal Pilot Deployment Guide

**Organization:** Wingspann Global Private Limited  
**Target Environments:** Windows 11 (Docker Desktop / WSL2) & Ubuntu 22.04/24.04 LTS Internal Server  
**Network Policy:** Request IT approval before opening firewall ports, changing DNS, or deploying TLS certificates on production LAN infrastructure.

---

## 1. Minimum & Recommended Server Specs
- **Pilot / Small Surveys (`50` imgs @ `1600px–18MP`):** `12–16` CPU threads, **`16 GB` RAM + `16 GB` NVMe swap** *(verified; 18 MP hits ~17.6 GiB combined RAM+swap)*, `100+ GB` NVMe SSD.
- **Daily Internal Production (`50–200` imgs @ `18–24 MP`):** `16+` CPU threads, **`32–64 GB` RAM**, `500 GB–2 TB` NVMe SSD.
- **Large Surveys (`500–1,000+` imgs):** **`64 GB+` RAM** + `Large Dataset (Split-Merge)` preset (`--split`).

## 2. Clean Installation
```bash
git clone https://github.com/14manish/AeroMap-Platform.git
cd AeroMap-Platform
git checkout v1.0.0-internal-pilot
cp .env.example .env
# Edit .env: set strong unique SECRET_KEY, POSTGRES_PASSWORD, S3_ACCESS_KEY, S3_SECRET_KEY
docker compose up -d --build
# Verify health:
curl -fsS http://127.0.0.1:8080/api/health
```
*First visitor to `/signup` becomes `super_admin`.*

## 3. Internal LAN Access & HTTPS/TLS Setup
1. Assign a static internal IP and DNS entry (e.g., `aeromap.wingspann.local`).
2. Obtain a trusted internal CA TLS certificate (`fullchain.pem` + `privkey.pem`). **Never commit private keys to Git.**
3. Copy `nginx/nginx-tls.conf.example` to `nginx/nginx-tls.conf`, mount your cert directory read-only into `aeromap-nginx` at `/etc/nginx/certs:ro`, expose port `443:443` (keep `80:80` strictly for `301` redirect), and set `COOKIE_SECURE=1` in `.env`.
4. Reload Nginx and verify: `https://aeromap.wingspann.local/api/health` returns `200` with `Secure` session cookies. *(Validated in isolated test container `aeromap-tls-test`: `HTTPS 200`, `nosniff`, `HTTP->HTTPS 301`.)*
5. Firewall rule: permit internal LAN access **only** to `443/tcp` (and `80/tcp` redirect). Block external access to `3002`, `5432`, `6379`, and `9001`.

## 4. Offline Basemap & Air-Gapped Preparation
- Copy regional `.mbtiles` files into `storage/basemaps/` (or import via `/map-viewer/<pid>` → **Offline Basemaps**).
- Users can select `None (Orthomosaic Only)` or any installed MBTiles basemap with zero internet connectivity.
- Ensure `static/vendor/leaflet/` and `static/vendor/leaflet-draw/` are served locally (already vendored).

## 5. Pilot Onboarding Checklist
- [ ] `.env` populated with strong unique secrets (zero defaults).
- [ ] `super_admin` created; individual `survey_engineer`, `drone_pilot`, `gis_analyst`, and `viewer` accounts provisioned.
- [ ] `Configured NodeODM` verified `online` on `/processing`.
- [ ] Daily backup job scheduled (`scripts/backup.sh` or `scripts/backup.ps1`) + off-server copy configured.
- [ ] One test restore verified into an isolated database & bucket.
- [ ] Operator links shared: `USER_MANUAL.md`, `FIELD_VALIDATION_REPORT.md`, and `ADMIN_MANUAL.md`.
- [ ] *(Do NOT touch unrelated ERP or WGSP services sharing the host.)*

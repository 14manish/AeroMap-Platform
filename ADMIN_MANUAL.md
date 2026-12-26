# AeroMap Platform V1.0 — System Administrator Manual

**Audience:** Wingspann IT & Platform Administrators  
**Stack:** Nginx → Gunicorn (`1w×8t`) → PostgreSQL 16 / PostGIS 3.4.3 → MinIO S3 → Celery 5.7 / Valkey 8 → NodeODM 2.2.4 (ODM 3.5.6)

---

## 1. Roles & Account Provisioning (`/admin`)
AeroMap uses 7 RBAC roles enforced centrally on routes & APIs:
- **`super_admin`** — Full platform control (first signup auto-assigned).
- **`admin`** — Manage users, organizations, nodes, settings, and audits.
- **`survey_engineer`** — Full project, upload, processing, GIS, GCP, comparison, and report workflows.
- **`drone_pilot`** — Projects, uploads, live drone telemetry, flight logs.
- **`gis_analyst`** — GIS measurements, terrain, AI review, exports, comparisons.
- **`viewer`** — Read-only access to assigned/shared projects.
- **`client`** — Restricted read-only access to shared deliverables.

**Recommended setup:** Create an organization (`Wingspann Global Private Limited`), assign generous quota (e.g., `500000 MB`), and provision individual accounts using strong unique passwords (never share the `super_admin` login).

## 2. Processing Nodes & Resource Governance (`/processing`)
- Default Docker-compose stack auto-registers `Configured NodeODM` (`http://nodeodm:3000`).
- Use **Check** to verify online status, RAM, CPU cores, and ODM version.
- Only add trusted internal LAN NodeODM URLs (link-local/metadata SSRF is blocked).
- Monitor live container RAM/swap/CPU/disk from `/dashboard` (**Server Hardware Resources**) or `GET /api/system/resources`.
- **Single-node rule:** Keep `MAX_CONCURRENT_TASKS=1` on ≤32 GB RAM servers to avoid concurrent OpenMVS/texrecon OOM kills.

## 3. Backups & Restoration
Run automated backups daily (Windows Task Scheduler or Linux `cron`):
```powershell
# Windows (backs up PostgreSQL pg_dump + MinIO mc mirror if configured)
.\scripts\backup.ps1
```
```bash
# Ubuntu Linux
./scripts/backup.sh
```
Always test restores into an **isolated** database (`aeromap_restore_test`) and bucket (`aeromap-restore-test`) quarterly — see [BACKUP_RESTORE_GUIDE.md](BACKUP_RESTORE_GUIDE.md).

## 4. Monitoring & Health Checks
- Public health probe: `GET /api/health` → verify `database.ok: true` (`postgresql`, `schema_version: 7`), `storage.ok: true` (`s3`), and `queue.mode: "celery"`.
- Container health: `docker compose ps` (all AeroMap services should show `Up (healthy)` except `nginx`/`nodeodm` which show `Up`).
- Live logs: `docker logs --tail 100 aeromap-web`, `aeromap-worker`, `aeromap-nodeodm`.

## 5. Common Troubleshooting
| Symptom | Cause | Fix |
|---|---|---|
| `502 Bad Gateway` right after rebuild | Gunicorn still binding or startup import error | Wait 5–10 s; inspect `docker logs --tail 40 aeromap-web` |
| Task stays `Queued` | `aeromap-worker` stopped or unhealthy | `docker compose restart worker`; verify `celery inspect ping` |
| NodeODM shows `offline` | Container restarting or wrong URL | `docker logs --tail 50 aeromap-nodeodm`; click **Check** on `/processing` |
| OOM / Exit `137` on large 18 MP job | Insufficient RAM/swap | Switch to `Low Memory` or `Large Dataset (Split-Merge)` preset; expand server RAM (≥32–64 GB recommended) |
| Browser GPS blocked over LAN HTTP | Browser requires HTTPS outside `localhost` | Enable internal TLS (`PILOT_DEPLOYMENT_GUIDE.md` §3) |

## 6. Software Updates & Rollback
```bash
# 1. Back up PostgreSQL + MinIO FIRST
./scripts/backup.sh
# 2. Pull release tag
git fetch origin --tags && git checkout v1.0.0-internal-pilot
# 3. Rebuild app & worker cleanly (volumes persist all DB/S3/asset data!)
docker compose up -d --build web worker
# 4. Verify health
curl -fsS http://127.0.0.1:8080/api/health
```

## 7. Security Controls
- Keep `ALLOW_LEGACY_DRONE_TOKEN=0`; issue per-drone revocable `am_*` tokens in `/live`.
- Never expose PostgreSQL (`5432`), Redis (`6379`), MinIO API (`9000`), or NodeODM (`3002`) directly to untrusted networks.
- Rotate `.env` secrets periodically and restrict `.env` file permissions (`chmod 600 .env`).
- Audit user actions regularly under `/admin` → **Audit Logs**.

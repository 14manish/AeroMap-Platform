# AeroMap Platform — Commercial Release Checklist (Phase 9)

Do **not** deploy publicly or sell as a commercial SaaS until every item below is checked and verified with evidence:

## Legal & Licensing
- [ ] Obtain written license/permission from original `Anish091718/aeromap-ai` author (no `LICENSE` file in upstream repo)
- [ ] Complete legal review of **AGPL-3.0** obligations for OpenDroneMap, NodeODM, and MinIO (or procure alternative commercial licenses / comply with source-disclosure terms)
- [ ] Confirm licenses for any external `.onnx` model weights placed in `storage/models/`

## Infrastructure & Persistence
- [ ] Wire `db.py` / SQLAlchemy `models_pg.py` so `DATABASE_URL` actively reads/writes **PostgreSQL/PostGIS** (no silent fallback to SQLite)
- [ ] Wire `storage_backend.py` (`S3StorageBackend`) into all upload, chunk, asset, and download routes (no silent fallback to local disk) and auto-create MinIO bucket
- [ ] Wire `task_queue.py` to dispatch jobs through **Celery + Valkey/Redis** instead of in-memory threads
- [ ] Move session/rate-limiter/live-telemetry state to Valkey/Redis before running `gunicorn --workers > 1`
- [ ] Rebuild Docker image (`docker compose up -d --build`) to pick up Phase 7–9 code and verify `aeromap-worker` turns `healthy`
- [ ] Verify backup & restore drill (`scripts/backup.sh` / `backup.ps1`) against live PostGIS + MinIO volumes
- [ ] Replace `${POSTGRES_PASSWORD:-change_me}` / `${MINIO_ROOT_PASSWORD:-change_me_minio}` with required secrets (`:?required`)

## Security
- [ ] Apply `require_permission()` across all mutating endpoints in `app.py` and all blueprints (`OPEN-01`)
- [ ] Enforce `organization_id` scoping & project sharing ACLs across all project queries (`OPEN-02`)
- [ ] Enable TLS/HTTPS + HSTS + `COOKIE_SECURE=1` in Nginx (`OPEN-04`)
- [ ] Add strict `Content-Security-Policy` header and convert remaining `innerHTML` uses (`OPEN-05`)
- [ ] Deprecate legacy static HMAC drone token (`make_drone_token`) in favor of revocable `am_*` tokens (`OPEN-06`)

## Real-World Photogrammetry & AI Validation
- [ ] Run end-to-end ODM jobs on real open drone datasets (50, 100, 500, and 1,000 images with `--split` on ≥32 GB RAM host)
- [ ] Record real wall time, peak RAM, CPU, disk usage, ODM reprojection error, and independent checkpoint RMSE in `REAL_DATA_TEST_REPORT.md`
- [ ] Install appropriately licensed, validated `.onnx` building/road models in `storage/models/` and verify georeferenced polygon output on real aerial imagery
- [ ] Vendor Leaflet / Leaflet.draw locally + add offline basemap/MBTiles support for air-gapped deployments

## Already Verified (Phase 9)
- [x] `32/32` authenticated HTML pages return HTTP `200` (`0` failures)
- [x] Independent WGS84 geodesic (`0.000000%` error), UTM round-trip (`≤ 2 nm`), and exact prism/pit volume (`0.00%` error) validation
- [x] Live NodeODM `2.2.4` / ODM `3.5.6` reachable (`21/21` options match)
- [x] `live.js` & `map_workspace.js` XSS sinks eliminated
- [x] `/api/nodes` `POST`/`DELETE` & `/api/tasks/recover` RBAC enforced
- [x] NodeODM SSRF metadata/link-local guard added
- [x] Duplicate Nginx security headers eliminated & Compose worker/MinIO healthchecks added
- [x] `docker compose config --quiet` exited `0`

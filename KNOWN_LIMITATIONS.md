# AeroMap Platform — Known Limitations (Phase 9)

1. **Runtime Database & Storage Wiring:** Despite `docker-compose.yml` running live `postgis` and `minio`, `app.py` currently reads/writes **SQLite** (`db.py`) and **local filesystem** (`storage/`). `models_pg.py` and `S3StorageBackend` require full repository-layer wiring before multi-replica horizontal scaling.
2. **Background Worker Dispatch:** `task_queue.py` uses in-process Python threads rather than dispatching to `celery_app.py` / Valkey. Coupled with `gunicorn --workers 2`, in-memory queue/telemetry/rate-limiter state is not shared across workers.
3. **No Real Drone Imagery Validation Yet:** `0` real survey photo sets exist in the repo, so 50/100/500/1,000-image end-to-end ODM runs (and DTM vegetation accuracy / ODM reprojection error reports) have not yet been executed.
4. **Hardware Memory Headroom:** Current Docker Desktop host allocates `7.57 GiB` RAM (`~5.74 GiB` available), which is tight for 500–1,000 full-resolution images without split-and-merge (`--split`) and swap.
5. **Empty ONNX Model Registry:** `onnxruntime 1.32.0` works locally, but no trained building-footprint or road-extraction `.onnx` weights are included in `storage/models/`.
6. **Point Cloud LOD:** The WebGL `AMPC` streamer handles 100k–1M points efficiently, but datasets with 10M+ points still need octree/EPT/Potree level-of-detail streaming.
7. **Offline Leaflet & Basemaps:** `map_viewer.html`, `gcp.html`, `live.html`, and `project.html` still load Leaflet/Leaflet.draw from `unpkg.com` and imagery tiles from ArcGIS. Truly air-gapped deployments must vendor Leaflet locally and serve MBTiles/offline tiles.
8. **Missing Photogrammetry Extras:** `--split`/`--split-overlap` large-dataset splitting, raw-photo GCP marking UI, camera calibration profiles, image overlap heatmaps, vertical datum/geoid grid corrections (`PROJ NETWORK_ENABLED=OFF`), and `.gpkg` export (`fiona` not installed).
9. **Incomplete Multi-Tenant RBAC & Org Isolation:** Only `admin_routes.py`, `/api/nodes` (`POST`/`DELETE`), and `/api/tasks/recover` enforce `rbac.py` permissions. Remaining project routes still rely on `owner_id=?` without `organization_id` isolation.
10. **Unresolved Licensing:** Original upstream `Anish091718/aeromap-ai` has no `LICENSE` file. OpenDroneMap, NodeODM, and MinIO carry **AGPL-3.0** obligations for networked SaaS redistribution.
11. **HTTPS / TLS:** `nginx/nginx.conf` listens on HTTP only; TLS termination, HSTS, and `COOKIE_SECURE=1` must be configured before public internet exposure.
12. **Legacy Non-Revocable Drone Token:** `make_drone_token()` still works alongside revocable Phase 7 `am_*` tokens; deprecate it in production.

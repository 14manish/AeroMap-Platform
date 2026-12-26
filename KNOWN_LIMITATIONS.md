# AeroMap Platform — Known Limitations (Phase 9 Updated)

1. **No Real Drone Imagery Validation Yet:** `0` real survey photo sets exist in the repo, so 50/100/500/1,000-image end-to-end ODM runs (and DTM vegetation accuracy / ODM reprojection error reports) have not yet been executed. Open CC0-1.0 datasets (`odm_data_bellus`, `odm_data_aukerman`) were confirmed reachable on GitHub.
2. **Hardware Memory Headroom:** Current Docker Desktop host allocates `7.57 GiB` RAM (`~5.74 GiB` available), which is tight for 500–1,000 full-resolution images without `Large Dataset (Split-Merge)` (`--split`) and swap.
3. **Empty ONNX Model Registry:** `onnxruntime 1.32.0` works locally, but no trained building-footprint or road-extraction `.onnx` weights are included in `storage/models/`.
4. **Point Cloud LOD:** The WebGL `AMPC` streamer handles 100k–1M points efficiently, but datasets with 10M+ points still need octree/EPT/Potree level-of-detail streaming.
5. **Offline Basemap Tiles:** Leaflet `1.9.4` and Leaflet.draw `1.0.4` are now vendored locally (`static/vendor/`), but satellite background tiles still reference ArcGIS online tiles when internet is available (no local MBTiles server bundled).
6. **Missing Photogrammetry Extras:** Raw-photo click-on-image GCP marking UI, dedicated camera calibration profile DB, image overlap heatmaps, vertical datum/geoid grid corrections (`PROJ NETWORK_ENABLED=OFF`), and `.gpkg` export (`fiona` not installed).
7. **Unresolved Licensing:** Original upstream `Anish091718/aeromap-ai` has no `LICENSE` file. OpenDroneMap, NodeODM, and MinIO carry **AGPL-3.0** obligations for networked SaaS redistribution.
8. **HTTPS / TLS:** `nginx/nginx.conf` listens on HTTP only; TLS termination, HSTS, and `COOKIE_SECURE=1` must be configured before public internet exposure.
9. **In-Memory Live Telemetry & Rate Limiter:** Gunicorn is safely pinned to `--workers 1 --threads 8` so `DroneHub` telemetry stays consistent; scaling to multiple `web` replicas requires moving telemetry/rate-limiting/sessions to Valkey/Redis.
10. **CSP `'unsafe-inline'`:** Required temporarily for existing Jinja inline scripts; migrate inline scripts to static JS modules to tighten CSP further.

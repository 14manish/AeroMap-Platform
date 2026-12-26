# AeroMap Platform — Known Limitations (Internal Scope — Wingspann Global Private Limited)

> **Scope:** Internal company deployment only. Commercial licensing activation, billing, subscriptions, external customer onboarding, and public SaaS packaging are intentionally **out of scope**. Existing third-party licence notices remain preserved in `THIRD_PARTY_LICENSES.md`.

1. **Hardware Memory Headroom:** Current Docker Desktop host allocates `7.57 GiB` RAM (`~5.74 GiB` available), which is tight for 500–1,000 full-resolution images without `Large Dataset (Split-Merge)` (`--split`) and ≥32 GB RAM on the internal server.
2. **Empty ONNX Model Registry:** `onnxruntime 1.32.0` works locally, but no trained building-footprint or road-extraction `.onnx` weights are currently stored in `storage/models/`.
3. **Point Cloud LOD:** The WebGL `AMPC` streamer handles 100k–1M points efficiently, but datasets with 10M+ points still need octree/EPT/Potree level-of-detail streaming.
4. **Offline Basemap Tiles:** Leaflet `1.9.4` and Leaflet.draw `1.0.4` are vendored locally (`static/vendor/`), but satellite background tiles still reference ArcGIS online tiles when internet is available (no local MBTiles server bundled).
5. **Missing Photogrammetry Extras:** Raw-photo click-on-image GCP marking UI, dedicated camera calibration profile DB, image overlap heatmaps, vertical datum/geoid grid corrections (`PROJ NETWORK_ENABLED=OFF`), and `.gpkg` export (`fiona` not installed).
6. **Internal HTTPS / TLS:** `nginx/nginx.conf` listens on HTTP only; configure internal LAN TLS certificate (or self-signed/internal CA) and `COOKIE_SECURE=1` when enabling browser GPS on remote workstations.
7. **Single-Replica Web Telemetry & Rate Limiter:** Gunicorn is safely pinned to `--workers 1 --threads 8` so `DroneHub` telemetry stays consistent; scaling to multiple `web` replicas requires moving telemetry/rate-limiting/sessions to Valkey/Redis.
8. **CSP `'unsafe-inline'`:** Required temporarily for existing Jinja inline scripts; migrate inline scripts to static JS modules to tighten CSP further.
9. **Third-Party Notices Retained:** Existing notices for OpenDroneMap, NodeODM, MinIO, and Python dependencies remain intact in `THIRD_PARTY_LICENSES.md`.

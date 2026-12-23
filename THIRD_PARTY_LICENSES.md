# AeroMap AI — Third-Party Licenses & Commercial Readiness

**Last Updated:** 2026-12-23

> **Important Legal Notice:** This document is a technical inventory, not legal advice. Have qualified legal counsel review all license obligations—especially **AGPL-3.0** (OpenDroneMap / NodeODM) and missing repository licensing—prior to commercial distribution or SaaS offering.

## 1. Existing Repository License

- **Source:** `https://github.com/Anish091718/aeromap-ai`
- **LICENSE file in checkout:** **NONE FOUND**
- **Action Required:** Obtain explicit written license/permission from the original author before commercial modification, redistribution, or proprietary relicensing.

## 2. Existing Python Dependencies (`requirements.txt`)

| Package | License | Commercial Use Notes |
|---|---|---|
| Flask | BSD-3-Clause | Permissive; keep copyright notice |
| Werkzeug | BSD-3-Clause | Permissive |
| Jinja2 | BSD-3-Clause | Permissive |
| rasterio | BSD-3-Clause | Permissive (note: bundles GDAL C libs, mostly MIT/X) |
| mercantile | BSD-3-Clause | Permissive |
| numpy | BSD-3-Clause | Permissive |
| Pillow (PIL) | MIT-CMU | Permissive |
| reportlab | BSD-3-Clause | Permissive (ReportLab open-source edition) |
| openpyxl | MIT | Permissive |
| pymavlink | LGPL-3.0 | Dynamic linking/import allowed; distribute modified pymavlink source if changed |
| pyserial | BSD-3-Clause | Permissive |

## 3. Additional Core / Recommended Dependencies

| Package | License | Phase | Commercial Use Notes |
|---|---|---|---|
| opencv-python | Apache-2.0 | Phase 1 | Permissive |
| scipy | BSD-3-Clause | Phase 1/2 | Permissive |
| pyproj | MIT | Phase 1/2 | Permissive |
| shapely | BSD-3-Clause | Phase 1/2 | Permissive |
| SQLAlchemy | MIT | Phase 5 | Permissive |
| Alembic | MIT | Phase 5 | Permissive |
| GeoAlchemy2 | MIT | Phase 5 | Permissive |
| Celery | BSD-3-Clause | Phase 5 | Permissive |
| Redis (server) | RSALv2 / SSPLv1 (or Valkey BSD-3) | Phase 5 | Consider Valkey for unrestricted commercial SaaS |
| MinIO | AGPL-3.0 | Phase 5 | Copyleft network obligations; review or use S3-compatible alternative |
| PostgreSQL / PostGIS | PostgreSQL License / GPL-2.0 (PostGIS) | Phase 5 | Separate DB service; confirm obligations if distributing bundled |
| FastAPI | MIT | Optional | Permissive |
| pytest | MIT | Testing | Dev/test only |

## 4. Photogrammetry & GIS External Engines

| Component | License | Commercial Use Notes |
|---|---|---|
| **OpenDroneMap (ODM)** | **AGPL-3.0** | Strong copyleft (network use clause). Running unmodified container vs distributing modified code has significant obligations. Do NOT blindly copy source code. |
| **NodeODM** | **AGPL-3.0** | Same AGPL-3.0 obligations as ODM. Accessed cleanly over HTTP API. |
| **WebODM** *(functional reference only)* | **AGPL-3.0** | No source code copied; referenced functionally only. |
| **GDAL / PROJ / PDAL** | MIT/X / BSD | Permissive core; watch optional GPL plugins |
| **TiTiler** | MIT | Permissive |

## 5. Frontend Libraries

| Library | License | Notes |
|---|---|---|
| Leaflet | BSD-2-Clause | Permissive (loaded via CDN currently; vendor locally for offline mode) |
| Leaflet.Draw | MIT | Permissive |
| Three.js | MIT | Phase 3 — Permissive |
| Potree | BSD-2-Clause | Phase 3 — Permissive |
| CesiumJS | Apache-2.0 | Optional — Permissive |
| Recharts / Chart.js | MIT | Phase 2 — Permissive |

## 6. Map Basemap Tiles Notice

- Esri World Imagery and OpenStreetMap public tile servers have usage/rate/offline-caching Terms of Service. Do **not** scrape or redistribute public tiles for offline commercial use. Use properly licensed offline GeoTIFF/MBTiles/PMTiles or self-hosted maps in commercial offline deployments.

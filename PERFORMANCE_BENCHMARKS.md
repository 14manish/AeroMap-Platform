# AeroMap Platform — Performance Benchmarks (Phase 9)

**Environment:** Windows 11, Python `3.14.6`, `16` logical CPUs, Docker Desktop `29.5.3` (`7.57 GiB` RAM allocated to WSL2/Docker).  
**Note:** Only actually measured timings are recorded. Full ODM image-scale runs (50/100/500/1,000 real photos) are **pending real drone datasets** (not fabricated).

---

## 1. Measured Application & GIS Processing Benchmarks

| Operation | Input Size | Measured Time | Notes |
|---|---|---|---|
| Route registration check | `154` Flask routes | Instant at boot | Includes `/api/tasks/recover` |
| HTML page render smoke check | `32` authenticated routes | `37 s` incl. GIS tests | `0` failures (`32/32` HTTP `200`) |
| Image validation + SHA-256 + EXIF + CV quality | `50` JPEGs (`256×256`) | `0.189 s` | `image_metadata.py` |
| DEM slope + aspect + TRI roughness | `512×512` float32 DEM | `0.045 s` | `terrain_analysis.py` |
| Marching-squares contour extraction | `256×256` DEM, `2.0 m` | `0.034 s` | `9` GeoJSON contour features |
| Point cloud `AMPC` binary WebGL pack | `100,000` points | `0.003 s` | `1,600,224` bytes (`1.53 MiB`) |
| Geodesic / UTM / exact volume test suite (`test_phase9.py`) | 4 tests | `2.04 s` | `4/4` passed |

---

## 2. Live Docker / NodeODM Capacity Constraints

- **NodeODM Container (`aeromap-nodeodm`):** `16` CPU cores, `7.57 GiB` total RAM (`5.74 GiB` available), `maxParallelTasks: 1`.
- **Scaling Risk:** Processing `500–1,000` full-resolution 20 MP drone photos without **split-and-merge** or ≥32 GB RAM will likely trigger OOM kills inside Docker Desktop/WSL2.
- **Multi-Worker Risk:** `gunicorn --workers 2` in `Dockerfile` isolates in-memory queues/telemetry across workers until Redis-backed state and Celery dispatch are wired.
- **Raster/Point Cloud Memory:** GeoTIFF derivatives cap preview downsampling cleanly (`max_dim=512`), while huge rasters/point clouds still lack full HTTP range-based COG/Entwine streaming (TiTiler / EPT / Potree octree LOD).

---

## 3. Pending Real-Imagery ODM Benchmarks

| Scale | Preset | Wall Time | Peak RAM | CPU % | Output Size | Status |
|---|---|---|---|---|---|---|
| 50 images | Standard Mapping | — | — | — | — | Pending real dataset |
| 100 images | Standard Mapping | — | — | — | — | Pending real dataset |
| 500 images | Standard Mapping | — | — | — | — | Pending real dataset + RAM check |
| 1,000 images | Split-Merge | — | — | — | — | Missing split-merge + real dataset |

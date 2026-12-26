# AeroMap Platform — Performance Benchmarks (Phase 9 Updated)

**Environment:** Windows 11, Intel Core i5-13400, 16 GB physical RAM, Python `3.14.6`, Docker Desktop `29.5.3` (**`9.71 GiB` RAM + `16 GiB` NVMe swap, `12` logical CPUs**).

---

## 1. Real-World `ODM 3.5.6` Photogrammetry Benchmarks (`CC0-1.0` Aukerman, 50 Images)

| Run | Images / Size | Options | ODM Time | Total Wall | Peak RAM | Peak Swap | Peak CPU | Outputs |
|---|---|---|---|---|---|---|---|---|
| Run #1 (pre-fix, 7.57 GiB) | 50 × `18 MP` (`359.9 MB`) | Urlencoded bug | — | `809.5 s` | `4.42 GiB`+ | `0` | `1591%` | **OOM at 54%** (`texrecon`) |
| Run #5 (pre-fix, 7.57 GiB) | 50 × `1600 px` (`35.8 MB`) | Urlencoded bug | `457.39 s` | `476.85 s` | `6.04 GiB` | `0` | `1599%` | Ortho + 4.47M cloud + GLB + PDF *(no DSM/DTM)* |
| Run #6 (fixed, 7.57 GiB) | 50 × `1600 px` (`35.8 MB`) | `multipart` (15 opts) | `219.66 s` | `238.53 s` | `2.70 GiB` | `0` | `902%` | ALL 7 outputs (`8.43 cm/px` avg GSD) |
| **Run #7 (fixed, 9.7 GiB + 16 GiB swap)** | **50 × FULL `18 MP` (`343.21 MiB`)** | **`multipart`, `max-concurrency=4`** | **`874.45 s`** | **`907.95 s`** | **`9.15 GiB`** | **`8.47 GiB`** | **`1145%`** | **ALL 7 FULL-RES outputs (`2.81 cm/px` avg GSD, zero resizing, `3.4 GB` disk)** |

- **Step breakdown (Run #6 OpenSfM):** Feature Extraction `7.20 s`, Matching `1.75 s`, Tracks Merging `0.43 s`, Reconstruction `4.53 s` (Total SfM: `13.91 s`).
- **Download & Extraction:** `141.44 MB` archive.
- **Image EXIF/CV audit (`image_metadata.py`):** `50 × 1600 px` in `1.432 s`; `50 × 18 MP` in `6.634–6.851 s`.
- **Upload + commit (`NodeODMClient`):** `0.43 s` (`35.8 MB`); `1.73–2.84 s` (`215–360 MB`).

---

## 2. Application & GIS Processing Benchmarks

| Operation | Input | Measured Time |
|---|---|---|
| Real Aukerman Orthomosaic `inspect_geotiff` | `4787×3800`, `4` bands (`35.7 MB`) | `0.482 s` |
| Real Aukerman DSM / DTM `inspect_geotiff` + stats | `3632×2883`, `1` band (`11–17 MB`) | `0.122–0.136 s` |
| Real Aukerman summary + `479` contours (`2 m`) + profile | `3632×2883` DSM | `0.464 s` |
| Real Aukerman `.laz` inspect + stream (`49,299` pts) + `AMPC` | `1,084,566` points (`4.9 MB`) | `0.153 s` |
| Real Aukerman `.glb` mesh inspect | `100,081` verts / `144,557` faces (`7.1 MB`) | `0.001 s` |
| Synthetic `50` JPEGs (`256×256`) EXIF + CV quality | `50` images | `0.189 s` |
| Synthetic `512×512` slope + aspect + TRI roughness | `512×512` float32 DEM | `0.045 s` |
| Synthetic `100,000` pts `AMPC` binary stream pack | `100k` points (`1.53 MiB`) | `0.003 s` |
| Authenticated HTML smoke check | `32` pages | `32/32` HTTP `200` |

---

## 3. Memory Recommendations for Wingspann Internal Server
- **50 images (`18 MP` raw, zero resizing):** **Measured peak ≈ `17.6 GiB` combined RAM+swap** (`9.15 GiB` RAM + `8.47 GiB` swap during `texrecon` local seam leveling; `3.4 GB` disk). Provision **≥24–32 GB physical RAM** for zero-swap speed.
- **500–1,000+ images (`18–20 MP` raw):** ≥ **32–64 GB RAM** + **`Large Dataset (Split-Merge)`** preset (`split=200`, `split-overlap=150 m`).

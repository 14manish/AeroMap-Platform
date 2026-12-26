# AeroMap Platform V1.0 — Hardware Requirements & Sizing Guide (Wingspann Internal)

Measured results are kept **strictly separated** from preliminary estimates.

---

## 1. Measured Reference Benchmark (`OpenDroneMap/odm_data_aukerman`, `CC0-1.0`)

| Hardware Spec | Value (Measured Workstation) |
|---|---|
| CPU | Intel Core i5-13400 (10 physical / 16 logical; `12` allocated to WSL2) |
| Physical RAM | 16 GB |
| Docker-Visible RAM | `9.71 GiB` (`7.97 GiB` available at job start) |
| Swap | `16 GiB` NVMe swap |
| Storage | NVMe SSD (`~937 GB` free) |

| Run | Dataset | Wall Time | Peak RAM | Peak Swap | Peak Combined | Task Disk | Outputs |
|---|---|---|---|---|---|---|---|
| Run #6 | 50 × `1600 px` (`35.8 MB`) | `238.53 s` | `2.70 GiB` | `0` | `2.70 GiB` | — | All 7 (`8.43 cm/px` avg GSD) |
| **Run #7** | **50 × `18 MP` (`343.21 MiB`)** | **`907.95 s`** | **`9.15 GiB`** | **`8.47 GiB`** | **`~17.6 GiB`** | **`3.4 GB`** | **All 7 (`2.81 cm/px` avg GSD, zero resize)** |

> **Important:** Swap is **not** equivalent to physical RAM. Heavy swap usage during `texrecon` local seam leveling keeps jobs from crashing but slows runtime substantially.

---

## 2. Preliminary Sizing Recommendations (Estimated — Validate Before Procurement)

*Treat the 32 GB / 64 GB rows below as preliminary engineering estimates until 100 / 500 / 1,000-image internal benchmarks are executed.*

| Target Workload | Recommended Preset | Preliminary Physical RAM | CPU Cores | Free SSD Disk |
|---|---|---|---|---|
| Up to 50 × 18 MP (fast preview / reduced res) | `Low Memory` | 16 GB | 8–12 | 50 GB+ |
| 50–100 × 18–20 MP (full-res, low swap) | `Standard Mapping` / `Low Memory` | **32 GB (preliminary)** | 12–16 | 100 GB+ |
| 500–1,000+ × 18–20 MP | `Large Dataset (Split-Merge)` | **64 GB+ (preliminary)** | 16–32 | 300–500 GB+ NVMe |
| Internal App Host (Web/PG/MinIO/Valkey only) | N/A | 8–16 GB | 4+ | 100 GB+ |

*Note: Do not change host `.wslconfig` or Docker Desktop memory limits without administrator approval.*

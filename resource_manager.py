"""Intelligent Hardware Resource Manager & Benchmark-Calibrated Estimator.

Clearly distinguishes:
- Measured container/host resources (RAM, swap, cgroup limits, CPU, disk, GPU).
- Remote NodeODM node resources (reported by /info).
- Estimated processing requirements calibrated from AeroMap's real Run #6/#7 benchmarks
  (50 x 1600px => 2.70 GiB peak; 50 x 18MP => 9.15 GiB RAM + 8.47 GiB swap ~ 17.6 GiB peak).

Never silently resizes images or disables requested outputs.
"""
import os
import shutil
import subprocess
from pathlib import Path

import config
from db import db

# Real measured baseline constants (OpenDroneMap/odm_data_aukerman, ODM 3.5.6)
BASELINE_18MP_50_IMG_MIB = 343.21
BASELINE_18MP_50_PEAK_MEM_GIB = 17.62  # 9.15 GiB RAM + 8.47 GiB swap
BASELINE_18MP_50_DISK_GIB = 3.40
BASELINE_18MP_50_WALL_S = 907.95
BASELINE_2MP_50_PEAK_MEM_GIB = 2.70
BASELINE_2MP_50_WALL_S = 238.53


def _read_cgroup_memory_limit_bytes() -> int | None:
    """Return container cgroup memory cap in bytes, or None if uncapped."""
    for p in (
        Path("/sys/fs/cgroup/memory.max"),
        Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    ):
        try:
            if p.is_file():
                raw = p.read_text(encoding="utf-8").strip()
                if raw == "max":
                    return None
                val = int(raw)
                # Treat absurdly huge kernel sentinel values as uncapped
                if val > 0 and val < (1 << 50):
                    return val
        except (OSError, ValueError):
            pass
    return None


def _read_proc_meminfo() -> dict:
    info = {}
    p = Path("/proc/meminfo")
    if not p.is_file():
        return info
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                info[parts[0].rstrip(":")] = int(parts[1]) * 1024  # kB -> bytes
    except OSError:
        pass
    return info


def _detect_gpu() -> dict:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader"],
            text=True, timeout=3, stderr=subprocess.DEVNULL,
        ).strip()
        if out:
            return {"available": True, "summary": out.splitlines()[0]}
    except Exception:
        pass
    return {"available": False, "summary": "No NVIDIA GPU detected (CPU mode)"}


def get_system_resources() -> dict:
    """Return measured RAM, swap, cgroup cap, CPU count, disk space, GPU, and active jobs."""
    mem = _read_proc_meminfo()
    total_ram = mem.get("MemTotal")
    avail_ram = mem.get("MemAvailable", mem.get("MemFree"))
    total_swap = mem.get("SwapTotal")
    free_swap = mem.get("SwapFree")
    swap_used = (total_swap - free_swap) if (total_swap is not None and free_swap is not None) else None
    cgroup_cap = _read_cgroup_memory_limit_bytes()

    disk_target = config.STORAGE_ROOT if config.STORAGE_ROOT.exists() else config.BASE_DIR
    du = shutil.disk_usage(disk_target)

    cpu_count = os.cpu_count() or 1
    load_avg = None
    try:
        load_avg = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        pass

    active_tasks = 0
    try:
        with db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM processing_tasks WHERE status IN ('Preparing','Running','Post-Processing')"
            ).fetchone()
            active_tasks = int(row[0]) if row else 0
    except Exception:
        pass

    def _gib(b):
        return round(b / (1024 ** 3), 2) if b is not None else None

    return {
        "source": "container_proc" if mem else "os_basic",
        "ram_total_gib": _gib(total_ram),
        "ram_available_gib": _gib(avail_ram),
        "cgroup_limit_gib": _gib(cgroup_cap),
        "swap_total_gib": _gib(total_swap),
        "swap_used_gib": _gib(swap_used),
        "swap_warning": bool(swap_used is not None and total_swap and swap_used > 2 * (1024 ** 3)),
        "cpu_logical": cpu_count,
        "load_avg": load_avg,
        "disk_total_gib": _gib(du.total),
        "disk_free_gib": _gib(du.free),
        "gpu": _detect_gpu(),
        "active_processing_tasks": active_tasks,
    }


def analyze_project_dataset(project_id: int) -> dict:
    """Analyze real uploaded project_images metadata without modifying any files."""
    with db() as conn:
        rows = conn.execute(
            """
            SELECT file_size, width, height, lat, lon, quality_score, is_duplicate
            FROM project_images
            WHERE project_id=?
            """,
            (project_id,),
        ).fetchall()
    if not rows:
        return {
            "image_count": 0, "unique_count": 0, "duplicate_count": 0,
            "total_mib": 0.0, "avg_megapixels": 0.0, "max_resolution": None,
            "gps_count": 0, "avg_quality_score": None,
        }
    sizes = [int(r["file_size"] or 0) for r in rows]
    mps = [((int(r["width"] or 0) * int(r["height"] or 0)) / 1e6) for r in rows if r["width"] and r["height"]]
    max_wh = max(((int(r["width"] or 0), int(r["height"] or 0)) for r in rows), default=(0, 0))
    gps_cnt = sum(1 for r in rows if r["lat"] is not None and r["lon"] is not None)
    dup_cnt = sum(1 for r in rows if r["is_duplicate"])
    qscores = [float(r["quality_score"]) for r in rows if r["quality_score"] is not None]
    return {
        "image_count": len(rows),
        "unique_count": len(rows) - dup_cnt,
        "duplicate_count": dup_cnt,
        "total_mib": round(sum(sizes) / (1024 ** 2), 2),
        "avg_megapixels": round(sum(mps) / len(mps), 2) if mps else 0.0,
        "max_resolution": f"{max_wh[0]}x{max_wh[1]}" if max_wh[0] else None,
        "gps_count": gps_cnt,
        "avg_quality_score": round(sum(qscores) / len(qscores), 1) if qscores else None,
    }


def estimate_workload(
    dataset: dict,
    node_total_ram_gib: float | None = None,
    node_avail_ram_gib: float | None = None,
    node_cpu_cores: int | None = None,
    requested_preset: str = "standard",
) -> dict:
    """Estimate peak RAM+swap, disk, duration & recommend preset (clearly marked as estimates)."""
    n = max(0, int(dataset.get("unique_count") or dataset.get("image_count") or 0))
    mp = float(dataset.get("avg_megapixels") or 12.0)
    if mp <= 0:
        mp = 12.0

    res = get_system_resources()
    ram_total = node_total_ram_gib if node_total_ram_gib is not None else (res["ram_total_gib"] or 8.0)
    ram_avail = node_avail_ram_gib if node_avail_ram_gib is not None else (res["ram_available_gib"] or ram_total)
    cpus = node_cpu_cores if node_cpu_cores is not None else res["cpu_logical"]

    if n == 0:
        return {
            "is_estimate": True,
            "recommended_preset": "standard",
            "recommended_concurrency": max(1, min(4, cpus // 2)),
            "warnings": ["Upload at least 2 images to estimate processing requirements."],
        }

    # Linear/mildly-superlinear calibration anchored to real Run #6 (2MP) & Run #7 (18MP)
    mp_scale = max(0.15, min(2.5, mp / 18.0))
    img_scale = max(0.2, n / 50.0)
    est_peak_mem_gib = round(
        max(1.5, BASELINE_2MP_50_PEAK_MEM_GIB + (BASELINE_18MP_50_PEAK_MEM_GIB - BASELINE_2MP_50_PEAK_MEM_GIB) * mp_scale)
        * (img_scale ** 0.75),
        2,
    )
    est_disk_gib = round(max(0.5, BASELINE_18MP_50_DISK_GIB * mp_scale * img_scale), 2)
    est_wall_min = round(
        max(1.5, ((BASELINE_2MP_50_WALL_S + (BASELINE_18MP_50_WALL_S - BASELINE_2MP_50_WALL_S) * mp_scale) * (img_scale ** 0.9)) / 60.0),
        1,
    )

    warnings = []
    if n >= 500:
        rec = "large_dataset"
        rec_conc = max(2, min(6, cpus // 2))
    elif est_peak_mem_gib > ram_avail * 1.1:
        rec = "low_memory"
        rec_conc = max(1, min(4, cpus // 3))
        warnings.append(
            f"Estimated peak memory (~{est_peak_mem_gib} GiB virtual) exceeds currently free RAM ({ram_avail:.1f} GiB). "
            "Processing may rely heavily on swap or trigger OOM unless using Low Memory / Split-Merge or adding RAM."
        )
    elif requested_preset in ("high_accuracy", "high_resolution"):
        rec = requested_preset
        rec_conc = max(2, min(6, cpus // 2))
    else:
        rec = "standard"
        rec_conc = max(2, min(6, cpus // 2))

    if res["disk_free_gib"] is not None and est_disk_gib > res["disk_free_gib"] * 0.8:
        warnings.append(f"Low disk warning: estimated ~{est_disk_gib} GiB needed vs {res['disk_free_gib']:.1f} GiB free.")
    if dataset.get("gps_count", 0) == 0:
        warnings.append("No EXIF GPS tags detected; outputs may not be georeferenced without GCPs.")

    return {
        "is_estimate": True,
        "calibration_basis": "Measured 50x18MP Aukerman Run #7 (~17.6 GiB peak, 15.1 min, 3.4 GB disk) & 50x1600px Run #6 (2.7 GiB peak, 4.0 min)",
        "estimated_peak_virtual_gib": est_peak_mem_gib,
        "estimated_disk_gib": est_disk_gib,
        "estimated_duration_min": est_wall_min,
        "node_ram_total_gib": round(float(ram_total), 2),
        "node_ram_available_gib": round(float(ram_avail), 2),
        "node_cpu_cores": int(cpus),
        "recommended_preset": rec,
        "recommended_concurrency": rec_conc,
        "warnings": warnings,
    }

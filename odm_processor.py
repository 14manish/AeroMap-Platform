"""OpenDroneMap (Docker) task runner, real stage parser, and output discovery."""
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config import IMAGE_EXTS, MIN_IMAGES, ODM_EXTRA_ARGS, ODM_IMAGE, ODM_ROOT, UPLOAD_FOLDER
from processing_config import options_to_cli_args

# Ordered stage patterns matched strictly against real ODM stdout lines (no fake percentages)
ODM_STAGE_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"running\s+dataset\s+stage", re.I), "Image Validation"),
    (re.compile(r"running\s+split\s+stage", re.I), "Dataset Splitting"),
    (re.compile(r"running\s+opensfm\s+stage", re.I), "Structure from Motion (OpenSfM)"),
    (re.compile(r"detecting\s+features", re.I), "Feature Extraction"),
    (re.compile(r"matching\s+features", re.I), "Feature Matching"),
    (re.compile(r"reconstruct|bundle\s+adjustment", re.I), "Camera Calibration & Reconstruction"),
    (re.compile(r"running\s+openmvs\s+stage|densif", re.I), "Dense Point Cloud Generation"),
    (re.compile(r"running\s+odm_filterpoints\s+stage", re.I), "Point Cloud Filtering"),
    (re.compile(r"running\s+odm_meshing\s+stage", re.I), "Mesh Reconstruction"),
    (re.compile(r"running\s+mvs_texturing\s+stage", re.I), "Texture Generation"),
    (re.compile(r"running\s+odm_georeferencing\s+stage", re.I), "Georeferencing"),
    (re.compile(r"running\s+odm_dem\s+stage", re.I), "Elevation Model Generation (DSM/DTM)"),
    (re.compile(r"running\s+odm_orthophoto\s+stage", re.I), "Orthorectification & Orthomosaic"),
    (re.compile(r"running\s+odm_report\s+stage", re.I), "Quality Report Generation"),
    (re.compile(r"running\s+odm_postprocess\s+stage", re.I), "Output Optimization"),
]


def parse_odm_stage(log_line: str) -> str | None:
    """Return a human-readable stage name when ODM announces a real pipeline stage."""
    if not log_line:
        return None
    for pattern, stage_name in ODM_STAGE_PATTERNS:
        if pattern.search(log_line):
            return stage_name
    return None


def dataset_dir(project_id) -> Path:
    """Legacy per-project ODM directory (preserved for backward compatibility)."""
    return ODM_ROOT / f"project_{project_id}"


def task_dataset_dir(project_id, task_id) -> Path:
    """Isolated per-task ODM directory so multiple configs never overwrite each other."""
    return ODM_ROOT / f"project_{project_id}" / f"task_{task_id}"


def orthophoto_path(project_id, task_id=None) -> Path:
    root = task_dataset_dir(project_id, task_id) if task_id is not None else dataset_dir(project_id)
    return root / "project" / "odm_orthophoto" / "odm_orthophoto.tif"


def check_docker_odm_status(odm_image: str | None = None) -> dict:
    """Truthfully probe Docker CLI, daemon availability, and ODM image presence."""
    image = odm_image or ODM_IMAGE
    status = {
        "docker_cli": False,
        "docker_daemon": False,
        "odm_image_present": False,
        "image": image,
        "message": "",
    }
    try:
        ver = subprocess.run(
            ["docker", "--version"],
            capture_output=True, text=True, timeout=5,
        )
        if ver.returncode != 0:
            status["message"] = "Docker CLI returned an error."
            return status
        status["docker_cli"] = True
    except FileNotFoundError:
        status["message"] = "Docker CLI not found. Install Docker Desktop to run local ODM."
        return status
    except Exception as exc:
        status["message"] = f"Docker check failed: {exc}"
        return status

    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=8,
        )
        if info.returncode != 0:
            status["message"] = "Docker daemon is not running or inaccessible."
            return status
        status["docker_daemon"] = True
        status["server_version"] = info.stdout.strip()
    except Exception as exc:
        status["message"] = f"Docker daemon unreachable: {exc}"
        return status

    try:
        img = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True, text=True, timeout=8,
        )
        status["odm_image_present"] = img.returncode == 0
        if not status["odm_image_present"]:
            status["message"] = f"Docker is running, but image '{image}' is not pulled yet."
        else:
            status["message"] = f"Ready ({image})"
    except Exception as exc:
        status["message"] = f"Could not inspect ODM image: {exc}"

    return status


def discover_odm_outputs(project_root: Path) -> dict[str, Path]:
    """Locate actual output files produced inside an ODM project directory.

    Accepts either `<dataset_root>` (containing `project/`) or extracted NodeODM root.
    """
    project_root = Path(project_root)
    base = project_root / "project" if (project_root / "project").is_dir() else project_root
    candidates: dict[str, list[Path]] = {
        "orthomosaic": [
            base / "odm_orthophoto" / "odm_orthophoto.tif",
        ],
        "dsm": [
            base / "odm_dem" / "dsm.tif",
        ],
        "dtm": [
            base / "odm_dem" / "dtm.tif",
        ],
        "point_cloud": [
            base / "odm_georeferencing" / "odm_georeferenced_model.laz",
            base / "odm_georeferencing" / "odm_georeferenced_model.las",
            base / "entwine_pointcloud" / "ept.json",
        ],
        "mesh": [
            base / "odm_texturing" / "odm_textured_model_geo.glb",
            base / "odm_texturing" / "odm_textured_model_geo.obj",
            base / "odm_texturing" / "odm_textured_model.obj",
        ],
        "report": [
            base / "odm_report" / "report.pdf",
        ],
        "shots": [
            base / "odm_report" / "shots.geojson",
        ],
    }
    found: dict[str, Path] = {}
    for asset_type, paths in candidates.items():
        for p in paths:
            if p.is_file() and p.stat().st_size > 0:
                found[asset_type] = p
                break
    return found


@dataclass
class ODMResult:
    ok: bool
    exit_code: int | None
    cancelled: bool = False
    error: str = ""
    dataset_root: Path | None = None
    outputs: dict[str, Path] = field(default_factory=dict)


def run_odm_task(
    project_id: int,
    task_id: int,
    image_paths: list[Path],
    options: dict | None = None,
    on_log: Callable[[str, str], None] | None = None,
    on_stage: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    odm_image: str | None = None,
) -> ODMResult:
    """Run ODM in Docker inside an isolated per-task folder with live log streaming."""
    def log(msg: str, level: str = "INFO"):
        if on_log:
            on_log(msg, level)
        else:
            print(f"[ODM task={task_id}] {msg}")

    if len(image_paths) < MIN_IMAGES:
        msg = f"Need at least {MIN_IMAGES} valid images, found {len(image_paths)}."
        log(msg, "ERROR")
        return ODMResult(ok=False, exit_code=None, error=msg)

    root = task_dataset_dir(project_id, task_id)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    images_dir = root / "project" / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    # Copy images into isolated task workspace without mutating originals
    if on_stage:
        on_stage("Preparing Dataset")
    log(f"Copying {len(image_paths)} images into {images_dir}...")
    used_names: set[str] = set()
    for src in image_paths:
        if cancel_event and cancel_event.is_set():
            log("Task cancelled while copying images.", "WARN")
            return ODMResult(ok=False, exit_code=None, cancelled=True, error="Cancelled by user.", dataset_root=root)
        p = Path(src)
        if not p.is_file():
            continue
        dst_name = p.name
        if dst_name in used_names:
            dst_name = f"{len(used_names)}_{p.name}"
        used_names.add(dst_name)
        shutil.copy2(p, images_dir / dst_name)

    extra_args = options_to_cli_args(options) if options else list(ODM_EXTRA_ARGS)
    image = odm_image or ODM_IMAGE
    command = [
        "docker", "run", "--rm",
        "-v", f"{root.resolve()}:/datasets",
        image,
        "--project-path", "/datasets", "project",
        *extra_args,
    ]
    log("Executing: " + " ".join(command))

    process = None
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
        )
        last_stage = None
        if process.stdout:
            for line in process.stdout:
                if cancel_event and cancel_event.is_set():
                    log("Cancellation requested — terminating ODM process...", "WARN")
                    try:
                        process.terminate()
                        process.wait(timeout=10)
                    except Exception:
                        try:
                            process.kill()
                        except Exception:
                            pass
                    return ODMResult(
                        ok=False,
                        exit_code=process.returncode,
                        cancelled=True,
                        error="Cancelled by user.",
                        dataset_root=root,
                    )
                clean = line.rstrip("\r\n")
                if clean:
                    log(clean, "INFO")
                    stage = parse_odm_stage(clean)
                    if stage and stage != last_stage:
                        last_stage = stage
                        if on_stage:
                            on_stage(stage)

        code = process.wait()
    except FileNotFoundError:
        msg = "Docker CLI was not found. Install and start Docker Desktop (or configure a NodeODM node)."
        log(msg, "ERROR")
        return ODMResult(ok=False, exit_code=None, error=msg, dataset_root=root)
    except Exception as exc:
        msg = f"Failed to execute ODM container: {exc}"
        log(msg, "ERROR")
        return ODMResult(ok=False, exit_code=None, error=msg, dataset_root=root)

    outputs = discover_odm_outputs(root)
    if code == 0 and "orthomosaic" in outputs:
        log(f"ODM finished successfully. Discovered outputs: {', '.join(sorted(outputs.keys()))}")
        return ODMResult(ok=True, exit_code=0, dataset_root=root, outputs=outputs)

    err_msg = (
        f"ODM exited with code {code}."
        if code != 0
        else "ODM completed (exit 0) but odm_orthophoto.tif was not produced."
    )
    log(err_msg, "ERROR")
    return ODMResult(ok=False, exit_code=code, error=err_msg, dataset_root=root, outputs=outputs)


def run_odm(project_id) -> bool:
    """Legacy synchronous wrapper preserved for backward compatibility."""
    upload_dir = UPLOAD_FOLDER / f"project_{project_id}"
    if not upload_dir.is_dir():
        print(f"[ODM] Upload folder missing: {upload_dir}")
        return False
    images = [f for f in upload_dir.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS]
    res = run_odm_task(project_id, 0, images)
    return res.ok

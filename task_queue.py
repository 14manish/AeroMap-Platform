"""Persistent background FIFO processing queue for Docker ODM, NodeODM, and raster tiling.

Guarantees:
- No fabricated progress percentages or fake ETAs (progress_pct is NULL unless reported by engine).
- Isolated per-task directories and asset registration.
- Real log streaming persisted to SQLite task_logs.
- Cooperative cancellation & retry.
"""
import json
import queue
import shutil
import threading
import time
import traceback
import zipfile
from pathlib import Path

import config
from db import add_task_log, db, set_status
from generate_tiles import generate_tiles
from nodeodm_client import NODEODM_STATUS_CODES, NodeODMClient, NodeODMError
from odm_processor import discover_odm_outputs, run_odm_task, task_dataset_dir
from processing_config import options_to_nodeodm_json, validate_and_build_options
from raster_processor import capabilities, generate_dem_tiles, inspect_geotiff


def _safe_extract_zip(zip_path: Path, dest_dir: Path):
    """Extract zip safely preventing Zip Slip path traversal."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_resolved / member.filename).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise ValueError(f"Unsafe zip member path detected: {member.filename}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)


def _format_processing_error(err: str) -> str:
    low = (err or "").lower()
    if any(k in low for k in ("out of memory", "std::bad_alloc", "oom", "killed", "code 137", "exit status 137", "memoryerror")):
        return (
            f"{err} — Out-of-memory detected. Try the 'Low Memory' or 'Large Dataset (Split-Merge)' preset, "
            "reduce max-concurrency, or allocate more RAM/swap to the processing node. Original images were preserved."
        )
    return str(err)


def resolve_project_image_paths(project_id: int) -> list[Path]:
    """Return existing local file paths for all project images (fetching from S3 if cached copy missing)."""
    paths: list[Path] = []
    with db() as conn:
        rows = conn.execute(
            """
            SELECT image_name, storage_backend, is_duplicate
            FROM project_images
            WHERE project_id=?
            ORDER BY id ASC
            """,
            (project_id,),
        ).fetchall()
    s3_backend = None
    for row in rows:
        name = row["image_name"]
        backend = row["storage_backend"]
        if backend in ("private", "s3"):
            p = config.PRIVATE_UPLOAD_ROOT / f"project_{project_id}" / name
        else:
            p = config.UPLOAD_FOLDER / f"project_{project_id}" / name
        if not p.is_file() and backend == "s3":
            try:
                if s3_backend is None:
                    from storage_backend import get_storage_backend
                    s3_backend = get_storage_backend()
                from storage_backend import _project_key
                data = s3_backend.get_bytes(_project_key(project_id, "uploads", name))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            except Exception:
                pass
        if p.is_file() and p.suffix.lower() in config.IMAGE_EXTS:
            paths.append(p)
    return paths


def _update_task(task_id: int, **fields):
    if not fields:
        return
    cols = []
    vals = []
    for k, v in fields.items():
        cols.append(f"{k}=?")
        vals.append(v)
    cols.append("updated_at=CURRENT_TIMESTAMP")
    vals.append(task_id)
    with db() as conn:
        conn.execute(f"UPDATE processing_tasks SET {', '.join(cols)} WHERE id=?", vals)


def _select_node(node_id: int | None = None):
    with db() as conn:
        if node_id is not None:
            row = conn.execute("SELECT * FROM processing_nodes WHERE id=?", (node_id,)).fetchone()
            if row is None:
                raise ValueError("Selected processing node does not exist.")
            return dict(row)
        # Prefer default node, else online nodeodm, else docker_odm
        row = conn.execute(
            """
            SELECT * FROM processing_nodes
            ORDER BY
                CASE WHEN status='online' THEN 0 ELSE 1 END,
                is_default DESC,
                id ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            raise ValueError("No processing node is configured.")
        return dict(row)


def register_raster_asset(
    project_id: int,
    task_id: int | None,
    asset_type: str,
    name: str,
    file_path: Path,
    tiles_dir: Path | None = None,
    tiles_url: str | None = None,
    min_zoom: int | None = None,
    max_zoom: int | None = None,
    stats: dict | None = None,
) -> int:
    """Inspect (if rasterio available) and record a real output asset in project_assets."""
    file_path = Path(file_path)
    meta = {
        "file_size": int(file_path.stat().st_size) if file_path.is_file() else 0,
        "crs": None,
        "bounds_json": None,
        "width": None,
        "height": None,
        "gsd_cm": None,
        "bands": None,
        "dtype": None,
        "stats_json": json.dumps(stats) if stats else None,
    }
    mime_map = {
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".laz": "application/octet-stream",
        ".las": "application/octet-stream",
        ".obj": "text/plain",
        ".glb": "model/gltf-binary",
        ".gltf": "model/gltf+json",
        ".pdf": "application/pdf",
        ".geojson": "application/geo+json",
        ".json": "application/json",
    }
    mime_type = mime_map.get(file_path.suffix.lower(), "application/octet-stream")

    if file_path.suffix.lower() in config.TIFF_EXTS and capabilities()["rasterio"]:
        try:
            info = inspect_geotiff(file_path, compute_stats=(asset_type in ("dsm", "dtm") and stats is None))
            meta.update({
                "crs": info.get("crs"),
                "bounds_json": json.dumps(info.get("bounds")),
                "width": info.get("width"),
                "height": info.get("height"),
                "gsd_cm": info.get("gsd_cm"),
                "bands": info.get("bands"),
                "dtype": info.get("dtype"),
            })
            if info.get("stats") and not meta["stats_json"]:
                meta["stats_json"] = json.dumps(info["stats"])
        except Exception:
            pass

    with db() as conn:
        cur = conn.execute(
            """
            INSERT INTO project_assets (
                project_id, task_id, asset_type, name, file_path, file_size, mime_type,
                crs, bounds_json, width, height, gsd_cm, bands, dtype, stats_json,
                tiles_dir, tiles_url, min_zoom, max_zoom
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, task_id, asset_type, name, str(file_path), meta["file_size"], mime_type,
                meta["crs"], meta["bounds_json"], meta["width"], meta["height"], meta["gsd_cm"],
                meta["bands"], meta["dtype"], meta["stats_json"],
                str(tiles_dir) if tiles_dir else None,
                tiles_url,
                min_zoom,
                max_zoom,
            ),
        )
        return int(cur.lastrowid)


def _process_discovered_outputs(project_id: int, task_id: int, outputs: dict[str, Path], log_fn):
    asset_root = config.ASSETS_ROOT / f"project_{project_id}" / f"task_{task_id}"
    asset_root.mkdir(parents=True, exist_ok=True)
    caps = capabilities()
    tile_root = config.TILES_ROOT / f"project_{project_id}" / f"task_{task_id}"

    # Mirror primary orthomosaic to legacy ORTHO_ROOT for backward compatibility
    if "orthomosaic" in outputs:
        src_ortho = outputs["orthomosaic"]
        dst_ortho = asset_root / "orthomosaic.tif"
        shutil.copy2(src_ortho, dst_ortho)

        legacy_dir = config.ORTHO_ROOT / f"project_{project_id}"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_ortho, legacy_dir / "orthomosaic.tif")

        ortho_tiles_dir = tile_root / "orthomosaic"
        ortho_tiles_url = None
        min_z = max_z = None
        if caps["rasterio"] and caps["mercantile"]:
            try:
                log_fn("Generating orthomosaic XYZ map tiles...")
                generate_tiles(dst_ortho, ortho_tiles_dir)
                # Copy bounds.json to legacy tile folder only if tiles succeed
                legacy_tiles = legacy_dir / "tiles"
                if legacy_tiles.exists():
                    shutil.rmtree(legacy_tiles, ignore_errors=True)
                shutil.copytree(ortho_tiles_dir, legacy_tiles)
                ortho_tiles_url = f"/media/tiles/{project_id}/{task_id}/orthomosaic/{{z}}/{{x}}/{{y}}.png"
                min_z, max_z = config.MIN_ZOOM, config.MAX_ZOOM
            except Exception as exc:
                log_fn(f"Orthomosaic tiling failed (GeoTIFF preserved): {exc}", "WARN")
        else:
            log_fn(
                "rasterio/mercantile not installed — skipped XYZ tile generation. GeoTIFF saved.",
                "WARN",
            )
        register_raster_asset(
            project_id, task_id, "orthomosaic", f"Orthomosaic (Task #{task_id})",
            dst_ortho,
            tiles_dir=ortho_tiles_dir if ortho_tiles_url else None,
            tiles_url=ortho_tiles_url,
            min_zoom=min_z,
            max_zoom=max_z,
        )

    for dem_key, label, cmap in (("dsm", "DSM (Surface Model)", "terrain"), ("dtm", "DTM (Terrain Model)", "terrain")):
        if dem_key not in outputs:
            continue
        dst_dem = asset_root / f"{dem_key}.tif"
        shutil.copy2(outputs[dem_key], dst_dem)
        dem_tiles_dir = tile_root / dem_key
        hs_tiles_dir = tile_root / f"{dem_key}_hillshade"
        dem_tiles_url = None
        min_z = max_z = None
        stats = None
        if caps["rasterio"] and caps["mercantile"]:
            try:
                log_fn(f"Generating colorized {dem_key.upper()} and hillshade tiles...")
                meta = generate_dem_tiles(
                    dst_dem, dem_tiles_dir, hillshade_dir=hs_tiles_dir,
                    cmap_name=cmap, min_zoom=config.MIN_ZOOM, max_zoom=config.DEM_MAX_ZOOM,
                )
                stats = meta.get("stats")
                dem_tiles_url = f"/media/tiles/{project_id}/{task_id}/{dem_key}/{{z}}/{{x}}/{{y}}.png"
                min_z, max_z = config.MIN_ZOOM, config.DEM_MAX_ZOOM
                register_raster_asset(
                    project_id, task_id, f"hillshade_{dem_key}",
                    f"{dem_key.upper()} Hillshade (Task #{task_id})",
                    dst_dem,
                    tiles_dir=hs_tiles_dir,
                    tiles_url=f"/media/tiles/{project_id}/{task_id}/{dem_key}_hillshade/{{z}}/{{x}}/{{y}}.png",
                    min_zoom=min_z,
                    max_zoom=max_z,
                    stats=stats,
                )
            except Exception as exc:
                log_fn(f"{dem_key.upper()} tile generation failed (GeoTIFF preserved): {exc}", "WARN")
        else:
            log_fn(f"rasterio/mercantile not installed — skipped {dem_key.upper()} tiling.", "WARN")
        register_raster_asset(
            project_id, task_id, dem_key, f"{label} (Task #{task_id})",
            dst_dem,
            tiles_dir=dem_tiles_dir if dem_tiles_url else None,
            tiles_url=dem_tiles_url,
            min_zoom=min_z,
            max_zoom=max_z,
            stats=stats,
        )

    for key, label in (
        ("point_cloud", "Dense Point Cloud"),
        ("mesh", "3D Textured Mesh"),
        ("report", "ODM Quality Report (PDF)"),
        ("shots", "Camera Positions (GeoJSON)"),
    ):
        if key in outputs:
            src_f = outputs[key]
            dst_f = asset_root / src_f.name
            shutil.copy2(src_f, dst_f)
            register_raster_asset(project_id, task_id, key, f"{label} (Task #{task_id})", dst_f)


class TaskQueueManager:
    def __init__(self):
        self._q: queue.Queue[int] = queue.Queue()
        self._lock = threading.Lock()
        self._active_tasks: dict[int, int] = {}         # task_id -> project_id
        self._cancel_events: dict[int, threading.Event] = {}
        self._workers: list[threading.Thread] = []
        self._started = False

    def ensure_started(self):
        with self._lock:
            if self._started:
                return
            self._started = True
            for i in range(config.MAX_CONCURRENT_TASKS):
                t = threading.Thread(
                    target=self._worker_loop, name=f"aeromap-worker-{i+1}", daemon=True
                )
                t.start()
                self._workers.append(t)

    def is_project_running(self, project_id: int) -> bool:
        with self._lock:
            return project_id in self._active_tasks.values()

    def is_task_running(self, task_id: int) -> bool:
        with self._lock:
            return task_id in self._active_tasks

    def snapshot(self) -> dict:
        with self._lock:
            active_ids = sorted(self._active_tasks.keys())
        with db() as conn:
            counts = {
                row["status"]: row["cnt"]
                for row in conn.execute(
                    "SELECT status, COUNT(*) AS cnt FROM processing_tasks GROUP BY status"
                ).fetchall()
            }
        return {
            "mode": "celery" if config.CELERY_ENABLED else "thread",
            "active_task_ids": active_ids,
            "queued_in_memory": self._q.qsize(),
            "max_concurrency": config.MAX_CONCURRENT_TASKS,
            "counts": counts,
        }

    def _dispatch(self, task_id: int):
        if config.CELERY_ENABLED:
            from celery_app import execute_processing_task
            execute_processing_task.delay(int(task_id))
            return
        with self._lock:
            self._cancel_events[task_id] = threading.Event()
        self.ensure_started()
        self._q.put(task_id)

    def recover_interrupted_tasks(self) -> dict:
        """Reconcile tasks left in-progress across an application restart.

        - NodeODM tasks that still have an engine_task_id are marked for honest
          remote re-attachment rather than silently left stuck.
        - Local Docker ODM / tile tasks with no live worker are marked Failed
          with an explicit recovery message so users can Retry safely.
        """
        reattached = []
        failed = []
        with db() as conn:
            rows = conn.execute(
                """
                SELECT id, project_id, backend, engine_task_id, node_id, status
                FROM processing_tasks
                WHERE status IN ('Queued', 'Preparing', 'Running', 'Post-Processing')
                ORDER BY id ASC
                """
            ).fetchall()
        for r in rows:
            tid = int(r["id"])
            if self.is_task_running(tid):
                continue
            if r["backend"] == "nodeodm" and r["engine_task_id"] and r["node_id"]:
                try:
                    node = _select_node(r["node_id"])
                    info = NodeODMClient(node["url"], node["token"], timeout=5.0).task_info(r["engine_task_id"])
                    code = (info.get("status") or {}).get("code")
                    if code in (10, 20, 40):
                        add_task_log(tid, f"Detected live remote NodeODM task {r['engine_task_id']} (code={code}) after restart; re-attaching.")
                        with self._lock:
                            self._cancel_events.setdefault(tid, threading.Event())
                        reattached.append(tid)
                        continue
                except Exception as exc:
                    add_task_log(tid, f"Could not reach remote NodeODM task after restart: {exc}", "WARN")
            msg = "Interrupted by application restart — use Retry to re-run."
            _update_task(tid, status="Failed", stage="Interrupted", error_message=msg)
            add_task_log(tid, msg, "WARN")
            set_status(int(r["project_id"]), "Failed", 0)
            failed.append(tid)
        return {"reattached": reattached, "marked_failed": failed}

    def enqueue_odm_task(
        self,
        project_id: int,
        user_id: int | None,
        task_name: str | None = None,
        preset: str = "standard",
        custom_options: dict | None = None,
        node_id: int | None = None,
    ) -> int:
        node = _select_node(node_id)
        preset_key, validated = validate_and_build_options(preset, custom_options)
        images = resolve_project_image_paths(project_id)
        if len(images) < config.MIN_IMAGES:
            raise ValueError(f"Upload at least {config.MIN_IMAGES} valid images before processing.")

        label = (task_name or f"{preset_key.replace('_', ' ').title()} Run").strip()[:120]
        with db() as conn:
            cur = conn.execute(
                """
                INSERT INTO processing_tasks
                (project_id, task_name, preset, backend, node_id, options_json,
                 status, stage, progress_pct, image_count, created_by)
                VALUES (?, ?, ?, ?, ?, ?, 'Queued', 'Queued', NULL, ?, ?)
                """,
                (
                    project_id, label, preset_key, node["node_type"], node["id"],
                    json.dumps(validated), len(images), user_id,
                ),
            )
            task_id = int(cur.lastrowid)

        add_task_log(task_id, f"Task queued on node '{node['name']}' ({node['node_type']}) with preset '{preset_key}' ({'celery' if config.CELERY_ENABLED else 'thread'}).")
        set_status(project_id, "Processing", 0)
        self._dispatch(task_id)
        return task_id

    def enqueue_tiles_task(self, project_id: int, user_id: int | None, ortho_path: Path, asset_id: int | None = None) -> int:
        with db() as conn:
            cur = conn.execute(
                """
                INSERT INTO processing_tasks
                (project_id, task_name, preset, backend, options_json,
                 status, stage, progress_pct, image_count, output_dir, created_by)
                VALUES (?, 'Build Tiles (Imported GeoTIFF)', 'custom', 'tiles_only', ?,
                        'Queued', 'Queued', NULL, 0, ?, ?)
                """,
                (
                    project_id,
                    json.dumps({"asset_id": asset_id, "ortho_path": str(ortho_path)}),
                    str(Path(ortho_path).parent),
                    user_id,
                ),
            )
            task_id = int(cur.lastrowid)
        add_task_log(task_id, f"Queued tile generation for {Path(ortho_path).name}.")
        set_status(project_id, "Processing", 0)
        self._dispatch(task_id)
        return task_id

    def cancel_task(self, task_id: int) -> tuple[bool, str]:
        with db() as conn:
            row = conn.execute("SELECT * FROM processing_tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            return False, "Task not found."
        status = row["status"]
        if status in ("Completed", "Failed", "Cancelled"):
            return False, f"Task is already {status}."

        with self._lock:
            ev = self._cancel_events.get(task_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_events[task_id] = ev
            ev.set()

        if status == "Queued":
            _update_task(
                task_id, status="Cancelled", stage="Cancelled",
                error_message="Cancelled before execution.",
            )
            add_task_log(task_id, "Task cancelled while queued.", "WARN")
            set_status(row["project_id"], "Failed", 0)
            return True, "Task cancelled."

        # If NodeODM task is running, send remote cancel request
        if row["backend"] == "nodeodm" and row["engine_task_id"] and row["node_id"]:
            try:
                node = _select_node(row["node_id"])
                NodeODMClient(node["url"], node["token"]).cancel_task(row["engine_task_id"])
            except Exception as exc:
                add_task_log(task_id, f"Remote cancel error: {exc}", "WARN")

        add_task_log(task_id, "Cancellation requested by user.", "WARN")
        return True, "Cancellation signal sent."

    def cancel_project_tasks(self, project_id: int):
        with db() as conn:
            rows = conn.execute(
                """
                SELECT id FROM processing_tasks
                WHERE project_id=? AND status IN ('Queued', 'Preparing', 'Running', 'Post-Processing')
                """,
                (project_id,),
            ).fetchall()
        for r in rows:
            self.cancel_task(r["id"])

    def retry_task(self, task_id: int, user_id: int | None) -> int:
        with db() as conn:
            row = conn.execute("SELECT * FROM processing_tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Task not found.")
        if row["backend"] == "tiles_only":
            opts = json.loads(row["options_json"] or "{}")
            return self.enqueue_tiles_task(row["project_id"], user_id, Path(opts["ortho_path"]), opts.get("asset_id"))
        opts = json.loads(row["options_json"] or "{}")
        return self.enqueue_odm_task(
            project_id=row["project_id"],
            user_id=user_id,
            task_name=f"{row['task_name']} (Retry)",
            preset=row["preset"] or "standard",
            custom_options=opts,
            node_id=row["node_id"],
        )

    def _worker_loop(self):
        while True:
            task_id = self._q.get()
            try:
                self._execute_task(task_id)
            except Exception as exc:
                traceback.print_exc()
                try:
                    add_task_log(task_id, f"Unhandled worker error: {exc}", "ERROR")
                    _update_task(task_id, status="Failed", stage="Failed", error_message=str(exc))
                except Exception:
                    pass
            finally:
                self._q.task_done()

    def _execute_task(self, task_id: int):
        with db() as conn:
            task = conn.execute("SELECT * FROM processing_tasks WHERE id=?", (task_id,)).fetchone()
        if task is None:
            return
        task = dict(task)
        project_id = task["project_id"]

        if task["status"] == "Cancelled":
            return

        with self._lock:
            cancel_event = self._cancel_events.setdefault(task_id, threading.Event())
            if cancel_event.is_set():
                _update_task(task_id, status="Cancelled", stage="Cancelled", error_message="Cancelled by user.")
                set_status(project_id, "Failed", 0)
                return
            self._active_tasks[task_id] = project_id

        try:
            _update_task(
                task_id,
                status="Preparing",
                stage="Preparing",
                started_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                error_message=None,
            )
            set_status(project_id, "Processing", 0)

            backend = task["backend"]
            if backend == "tiles_only":
                self._run_tiles_only(task, cancel_event)
            elif backend == "nodeodm":
                self._run_nodeodm(task, cancel_event)
            else:
                self._run_docker_odm(task, cancel_event)
        finally:
            with self._lock:
                self._active_tasks.pop(task_id, None)
                self._cancel_events.pop(task_id, None)

    def _run_tiles_only(self, task: dict, cancel_event: threading.Event):
        task_id = task["id"]
        project_id = task["project_id"]
        opts = json.loads(task["options_json"] or "{}")
        ortho_path = Path(opts["ortho_path"])
        legacy_tiles = config.ORTHO_ROOT / f"project_{project_id}" / "tiles"

        _update_task(task_id, status="Running", stage="Generating Map Tiles", progress_pct=0.0)
        try:
            def on_prog(frac: float):
                pct = round(max(0.0, min(100.0, frac * 100.0)), 1)
                _update_task(task_id, progress_pct=pct)
                set_status(project_id, "Processing", int(pct))

            generate_tiles(ortho_path, legacy_tiles, progress=on_prog)
            asset_id = opts.get("asset_id")
            if asset_id:
                with db() as conn:
                    conn.execute(
                        """
                        UPDATE project_assets
                        SET tiles_dir=?, tiles_url=?, min_zoom=?, max_zoom=?
                        WHERE id=? AND project_id=?
                        """,
                        (
                            str(legacy_tiles),
                            f"/media/ortho-tiles/{project_id}/{{z}}/{{x}}/{{y}}.png",
                            config.MIN_ZOOM,
                            config.MAX_ZOOM,
                            asset_id,
                            project_id,
                        ),
                    )
            add_task_log(task_id, "Map tiles generated successfully.")
            _update_task(
                task_id, status="Completed", stage="Completed", progress_pct=100.0,
                completed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            set_status(project_id, "Completed", 100)
        except Exception as exc:
            add_task_log(task_id, f"Tile generation failed: {exc}", "ERROR")
            _update_task(task_id, status="Failed", stage="Failed", error_message=str(exc))
            set_status(project_id, "Failed", 0)

    def _run_docker_odm(self, task: dict, cancel_event: threading.Event):
        task_id = task["id"]
        project_id = task["project_id"]
        images = resolve_project_image_paths(project_id)
        options = json.loads(task["options_json"] or "{}")

        _update_task(task_id, status="Running", stage="Starting ODM Container", progress_pct=None)
        res = run_odm_task(
            project_id=project_id,
            task_id=task_id,
            image_paths=images,
            options=options,
            on_log=lambda msg, lvl: add_task_log(task_id, msg, lvl),
            on_stage=lambda st: _update_task(task_id, stage=st),
            cancel_event=cancel_event,
        )
        if res.cancelled:
            _update_task(task_id, status="Cancelled", stage="Cancelled", error_message="Cancelled by user.")
            set_status(project_id, "Failed", 0)
            return
        if not res.ok:
            msg = _format_processing_error(res.error or "ODM processing failed.")
            _update_task(task_id, status="Failed", stage="Failed", error_message=msg)
            set_status(project_id, "Failed", 0)
            return

        _update_task(task_id, status="Post-Processing", stage="Registering Outputs & Tiles", output_dir=str(res.dataset_root))
        _process_discovered_outputs(project_id, task_id, res.outputs, lambda m, l="INFO": add_task_log(task_id, m, l))
        _update_task(
            task_id, status="Completed", stage="Completed",
            completed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        set_status(project_id, "Completed", 100)

    def _run_nodeodm(self, task: dict, cancel_event: threading.Event):
        task_id = task["id"]
        project_id = task["project_id"]
        images = resolve_project_image_paths(project_id)
        options = json.loads(task["options_json"] or "{}")

        def log(msg: str, level: str = "INFO"):
            add_task_log(task_id, msg, level)

        try:
            node = _select_node(task["node_id"])
            client = NodeODMClient(node["url"], node["token"])
            log(f"Connecting to NodeODM at {node['url']}...")
            opt_list = options_to_nodeodm_json(options)
            engine_uuid = client.new_task_init(task["task_name"], opt_list)
            _update_task(task_id, engine_task_id=engine_uuid, stage="Uploading Images to NodeODM")
            log(f"Created NodeODM task {engine_uuid}. Uploading {len(images)} images...")

            def up_cb(idx, total, name):
                if cancel_event.is_set():
                    raise InterruptedError("Cancelled during upload.")
                if idx == 1 or idx == total or idx % 10 == 0:
                    log(f"Uploaded {idx}/{total}: {name}")

            client.upload_images(engine_uuid, images, progress_cb=up_cb)
            client.commit_task(engine_uuid)
            _update_task(task_id, status="Running", stage="Queued on NodeODM")
            log("Committed task to NodeODM processing queue.")

            last_line = 0
            while True:
                if cancel_event.is_set():
                    try:
                        client.cancel_task(engine_uuid)
                    except Exception:
                        pass
                    _update_task(task_id, status="Cancelled", stage="Cancelled", error_message="Cancelled by user.")
                    set_status(project_id, "Failed", 0)
                    return

                info = client.task_info(engine_uuid)
                status_obj = info.get("status") or {}
                code = status_obj.get("code")
                label = NODEODM_STATUS_CODES.get(code, "RUNNING")
                raw_progress = info.get("progress")
                progress_pct = None
                if isinstance(raw_progress, (int, float)) and not isinstance(raw_progress, bool):
                    progress_pct = round(max(0.0, min(100.0, float(raw_progress))), 1)

                lines = client.task_output(engine_uuid, line=last_line)
                for ln in lines:
                    log(ln)
                last_line += len(lines)

                _update_task(task_id, stage=f"NodeODM: {label}", progress_pct=progress_pct)
                if progress_pct is not None:
                    set_status(project_id, "Processing", int(progress_pct))

                if code == 40:  # COMPLETED
                    break
                if code == 30:  # FAILED
                    err = status_obj.get("errorMessage") or "NodeODM task failed."
                    raise NodeODMError(err)
                if code == 50:  # CANCELED
                    _update_task(task_id, status="Cancelled", stage="Cancelled", error_message="Cancelled on NodeODM.")
                    set_status(project_id, "Failed", 0)
                    return
                time.sleep(3.0)

            _update_task(task_id, status="Post-Processing", stage="Downloading NodeODM Outputs")
            root = task_dataset_dir(project_id, task_id)
            root.mkdir(parents=True, exist_ok=True)
            zip_path = root / "all.zip"
            log("Downloading results archive from NodeODM...")
            client.download_all(engine_uuid, zip_path)
            extract_dir = root / "extracted"
            _safe_extract_zip(zip_path, extract_dir)
            zip_path.unlink(missing_ok=True)

            outputs = discover_odm_outputs(extract_dir)
            if "orthomosaic" not in outputs:
                raise NodeODMError("NodeODM completed, but odm_orthophoto.tif was not found in downloaded outputs.")
            _process_discovered_outputs(project_id, task_id, outputs, log)
            _update_task(
                task_id, status="Completed", stage="Completed",
                progress_pct=100.0, output_dir=str(extract_dir),
                completed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            set_status(project_id, "Completed", 100)
        except InterruptedError:
            _update_task(task_id, status="Cancelled", stage="Cancelled", error_message="Cancelled by user.")
            set_status(project_id, "Failed", 0)
        except Exception as exc:
            msg = _format_processing_error(str(exc))
            log(f"NodeODM processing failed: {msg}", "ERROR")
            _update_task(task_id, status="Failed", stage="Failed", error_message=msg)
            set_status(project_id, "Failed", 0)


task_queue = TaskQueueManager()

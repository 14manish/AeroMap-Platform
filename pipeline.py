"""Backward-compatible wrapper delegating processing jobs to task_queue."""
import config
from task_queue import task_queue


def is_running(project_id):
    return task_queue.is_project_running(project_id)


def start_processing(project_id, user_id=None, preset="standard", options=None, task_name=None, node_id=None):
    """Queue an ODM/NodeODM processing task. Returns False if project already has an active job."""
    if task_queue.is_project_running(project_id):
        return False
    task_queue.enqueue_odm_task(
        project_id=project_id,
        user_id=user_id,
        task_name=task_name,
        preset=preset,
        custom_options=options,
        node_id=node_id,
    )
    return True


def start_tiles_only(project_id, user_id=None, ortho_path=None, asset_id=None):
    """Queue tile generation from an already uploaded GeoTIFF."""
    if task_queue.is_project_running(project_id):
        return False
    path = ortho_path or (config.ORTHO_ROOT / f"project_{project_id}" / "orthomosaic.tif")
    task_queue.enqueue_tiles_task(project_id, user_id, path, asset_id=asset_id)
    return True

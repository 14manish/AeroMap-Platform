"""Celery distributed background worker configuration (Redis / Valkey broker)."""
import os

from celery import Celery

BROKER_URL = os.environ.get("CELERY_BROKER_URL", os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", BROKER_URL)

celery_app = Celery(
    "aeromap",
    broker=BROKER_URL,
    backend=RESULT_BACKEND,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    timezone="UTC",
)


@celery_app.task(name="aeromap.execute_task")
def execute_processing_task(task_id: int):
    """Execute a queued photogrammetry task on a Celery worker."""
    from task_queue import task_queue
    task_queue._execute_task(int(task_id))
    return {"task_id": task_id, "status": "completed_worker_run"}


@celery_app.task(name="aeromap.check_node")
def check_node_task(node_id: int):
    """Periodic NodeODM / Docker ODM health check task."""
    import json
    from db import db
    from nodeodm_client import NodeODMClient
    from odm_processor import check_docker_odm_status

    with db() as conn:
        row = conn.execute("SELECT * FROM processing_nodes WHERE id=?", (node_id,)).fetchone()
    if row is None:
        return {"ok": False, "error": "Node not found"}
    if row["node_type"] == "docker_odm":
        info = check_docker_odm_status()
        status = "online" if (info["docker_daemon"] and info["odm_image_present"]) else "offline"
    else:
        try:
            info = NodeODMClient(row["url"], row["token"], timeout=10.0).info()
            status = "online"
        except Exception as exc:
            info = {"error": str(exc)}
            status = "offline"
    with db() as conn:
        conn.execute(
            "UPDATE processing_nodes SET status=?, last_checked_at=CURRENT_TIMESTAMP, last_info_json=? WHERE id=?",
            (status, json.dumps(info), node_id),
        )
    return {"ok": True, "node_id": node_id, "status": status}

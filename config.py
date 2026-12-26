import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

DATABASE = BASE_DIR / "database" / "users.db"
DATABASE_BACKUP_DIR = BASE_DIR / "database" / "backups"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
CELERY_ENABLED = os.environ.get("CELERY_ENABLED", "0").strip() == "1"
ALLOW_LEGACY_DRONE_TOKEN = os.environ.get("ALLOW_LEGACY_DRONE_TOKEN", "1").strip() == "1"
REDIS_URL = os.environ.get("REDIS_URL", "").strip()

# Legacy paths preserved for compatibility
UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
ODM_ROOT = BASE_DIR / "odm_datasets"              # one separate folder per project/task
ORTHO_ROOT = BASE_DIR / "static" / "orthomosaic"  # legacy tiles + GeoTIFF location

# Private authenticated storage (new uploads, chunks, assets, task outputs)
STORAGE_ROOT = BASE_DIR / "storage"
PRIVATE_UPLOAD_ROOT = STORAGE_ROOT / "uploads"
CHUNK_UPLOAD_ROOT = STORAGE_ROOT / "chunks"
ASSETS_ROOT = STORAGE_ROOT / "assets"
TILES_ROOT = STORAGE_ROOT / "tiles"
MODELS_ROOT = STORAGE_ROOT / "models"
BASEMAPS_ROOT = STORAGE_ROOT / "basemaps"


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise create and reuse a random key file."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = BASE_DIR / "database" / "secret.key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        if key:
            return key
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    return key


SECRET_KEY = _load_secret_key()

# Security
CSRF_ENABLED = os.environ.get("CSRF_ENABLED", "1") == "1"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH_MB", "2048")) * 1024 * 1024
MAX_UPLOAD_CHUNK_BYTES = int(os.environ.get("MAX_UPLOAD_CHUNK_MB", "16")) * 1024 * 1024
AUTH_RATE_LIMIT_MAX = int(os.environ.get("AUTH_RATE_LIMIT_MAX", "20"))
AUTH_RATE_LIMIT_WINDOW_S = int(os.environ.get("AUTH_RATE_LIMIT_WINDOW_S", "300"))
DRONE_PUSH_RATE_LIMIT_MAX = int(os.environ.get("DRONE_PUSH_RATE_LIMIT_MAX", "120"))
DRONE_PUSH_RATE_LIMIT_WINDOW_S = int(os.environ.get("DRONE_PUSH_RATE_LIMIT_WINDOW_S", "60"))

# OpenDroneMap / NodeODM
ODM_IMAGE = os.environ.get("ODM_IMAGE", "opendronemap/odm:latest")
ODM_EXTRA_ARGS = []   # Legacy fallback only; prefer task presets/options
NODEODM_DEFAULT_URL = os.environ.get("NODEODM_URL", "").strip()
NODEODM_DEFAULT_TOKEN = os.environ.get("NODEODM_TOKEN", "").strip()
MAX_CONCURRENT_TASKS = max(1, int(os.environ.get("MAX_CONCURRENT_TASKS", "1")))
MIN_IMAGES = 2

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".jfif", ".tif", ".tiff"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
TIFF_EXTS = {".tif", ".tiff"}

# Tiles
TILE_SIZE = 256
MIN_ZOOM = int(os.environ.get("TILE_MIN_ZOOM", "14"))
MAX_ZOOM = int(os.environ.get("TILE_MAX_ZOOM", "20"))
DEM_MAX_ZOOM = int(os.environ.get("DEM_MAX_ZOOM", "19"))

# Live drone tracking
DRONE_TRACK_MAX_POINTS = 5000   # flight-path points kept in memory per user
DRONE_STALE_SECONDS = 5         # no new position for this long -> "No signal"


def ensure_runtime_dirs():
    """Ensure required storage directories exist."""
    for folder in (
        DATABASE.parent,
        DATABASE_BACKUP_DIR,
        UPLOAD_FOLDER,
        ODM_ROOT,
        ORTHO_ROOT,
        STORAGE_ROOT,
        PRIVATE_UPLOAD_ROOT,
        CHUNK_UPLOAD_ROOT,
        ASSETS_ROOT,
        TILES_ROOT,
        MODELS_ROOT,
        BASEMAPS_ROOT,
    ):
        folder.mkdir(parents=True, exist_ok=True)

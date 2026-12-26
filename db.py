import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import config

LATEST_SCHEMA_VERSION = 7

_NO_ID_TABLES = {"schema_meta", "system_settings", "upload_sessions"}


def db_backend() -> str:
    url = os.environ.get("DATABASE_URL", config.DATABASE_URL).strip().lower()
    if url.startswith("postgresql://") or url.startswith("postgresql+psycopg2://") or url.startswith("postgres://"):
        return "postgresql"
    return "sqlite"


def _pg_dsn() -> str:
    url = os.environ.get("DATABASE_URL", config.DATABASE_URL).strip()
    return url.replace("postgresql+psycopg2://", "postgresql://", 1)


def _translate_sql_to_pg(sql: str) -> tuple[str, bool]:
    """Translate parameterized SQLite SQL into PostgreSQL/psycopg2 SQL safely."""
    s = sql.strip()
    # Replace SQLite INSERT OR IGNORE INTO -> INSERT INTO ... ON CONFLICT DO NOTHING
    is_ignore = False
    if re.match(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", s, flags=re.I):
        s = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, count=1, flags=re.I)
        is_ignore = True
    # Replace ? placeholders outside single-quoted string literals with %s
    out = []
    in_sq = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "'":
            out.append(ch)
            if in_sq and i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_sq = not in_sq
        elif ch == "?" and not in_sq:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    s = "".join(out).rstrip(";")
    if is_ignore and "ON CONFLICT" not in s.upper():
        s += " ON CONFLICT DO NOTHING"

    wants_returning = False
    m_ins = re.match(r"^INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", s, flags=re.I)
    if m_ins and m_ins.group(1).lower() not in _NO_ID_TABLES and "RETURNING" not in s.upper():
        s += " RETURNING id"
        wants_returning = True
    return s, wants_returning


def _sqlite_ddl_to_pg(script: str) -> list[str]:
    stmts = []
    for raw in script.split(";"):
        st = raw.strip()
        if not st:
            continue
        st = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", st, flags=re.I)
        st = re.sub(r"\bREAL\b", "DOUBLE PRECISION", st)
        stmts.append(st)
    return stmts


class _PgRow:
    """sqlite3.Row-compatible row supporting dict keys, numeric index, iteration, and dict()."""

    __slots__ = ("_cols", "_vals", "_map")

    def __init__(self, cols, vals):
        self._cols = cols
        self._vals = vals
        self._map = dict(zip(cols, vals))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return self._map[key]

    def get(self, key, default=None):
        return self._map.get(key, default)

    def keys(self):
        return self._cols

    def __iter__(self):
        return iter(self._vals)

    def __len__(self):
        return len(self._vals)

    def __repr__(self):
        return f"_PgRow({self._map!r})"


class _PgCursor:
    def __init__(self, cur, lastrowid=None):
        self._cur = cur
        self.lastrowid = lastrowid
        self.rowcount = cur.rowcount

    def _wrap(self, row):
        if row is None:
            return None
        cols = [d.name for d in (self._cur.description or ())]
        return _PgRow(cols, tuple(row))

    def fetchone(self):
        return self._wrap(self._cur.fetchone())

    def fetchall(self):
        cols = [d.name for d in (self._cur.description or ())]
        return [_PgRow(cols, tuple(r)) for r in self._cur.fetchall()]

    def __iter__(self):
        for r in self.fetchall():
            yield r


class _PgConnWrapper:
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql: str, params=None):
        if sql.strip().upper().startswith("PRAGMA"):
            cur = self._conn.cursor()
            return _PgCursor(cur)
        pg_sql, wants_ret = _translate_sql_to_pg(sql)
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params) if params is not None else None)
        lastrowid = None
        if wants_ret:
            row = cur.fetchone()
            lastrowid = int(row[0]) if row and row[0] is not None else None
        return _PgCursor(cur, lastrowid=lastrowid)

    def executescript(self, script: str):
        cur = self._conn.cursor()
        for stmt in _sqlite_ddl_to_pg(script):
            cur.execute(stmt)
        return _PgCursor(cur)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    role TEXT DEFAULT 'user',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_name TEXT NOT NULL,
    location TEXT,
    description TEXT,
    client_name TEXT,
    survey_date TEXT,
    drone_model TEXT,
    camera_info TEXT,
    crs TEXT DEFAULT 'EPSG:4326',
    boundary_geojson TEXT,
    archived INTEGER DEFAULT 0,
    area_sqm REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'Pending',
    progress INTEGER DEFAULT 0,
    owner_id INTEGER REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    image_name TEXT NOT NULL,
    original_name TEXT,
    file_hash TEXT,
    file_size INTEGER,
    width INTEGER,
    height INTEGER,
    mime_type TEXT,
    lat REAL,
    lon REAL,
    alt REAL,
    camera_make TEXT,
    camera_model TEXT,
    focal_length REAL,
    captured_at TEXT,
    exif_json TEXT,
    quality_score REAL,
    blur_score REAL,
    overexposed_pct REAL,
    underexposed_pct REAL,
    exposure_status TEXT,
    is_duplicate INTEGER DEFAULT 0,
    duplicate_of_id INTEGER,
    storage_backend TEXT DEFAULT 'legacy',
    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    plot_name TEXT NOT NULL,
    measurement_type TEXT DEFAULT 'area',
    area_sqm REAL,
    area_hectares REAL,
    area_acres REAL,
    perimeter_m REAL,
    notes TEXT,
    crs TEXT DEFAULT 'EPSG:4326',
    server_verified INTEGER DEFAULT 0,
    coordinates TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS processing_nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    node_type TEXT NOT NULL CHECK(node_type IN ('docker_odm', 'nodeodm')),
    url TEXT,
    token TEXT,
    status TEXT DEFAULT 'unknown',
    max_concurrency INTEGER DEFAULT 1,
    is_default INTEGER DEFAULT 0,
    last_checked_at TIMESTAMP,
    last_info_json TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS processing_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_name TEXT NOT NULL,
    preset TEXT DEFAULT 'standard',
    backend TEXT NOT NULL DEFAULT 'docker_odm',
    node_id INTEGER REFERENCES processing_nodes(id) ON DELETE SET NULL,
    engine_task_id TEXT,
    options_json TEXT DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'Queued',
    stage TEXT DEFAULT 'Queued',
    progress_pct REAL,
    error_message TEXT,
    image_count INTEGER DEFAULT 0,
    output_dir TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES processing_tasks(id) ON DELETE CASCADE,
    level TEXT DEFAULT 'INFO',
    message TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS project_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id INTEGER REFERENCES processing_tasks(id) ON DELETE SET NULL,
    asset_type TEXT NOT NULL,
    name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size INTEGER,
    mime_type TEXT,
    crs TEXT,
    bounds_json TEXT,
    width INTEGER,
    height INTEGER,
    gsd_cm REAL,
    bands INTEGER,
    dtype TEXT,
    stats_json TEXT,
    tiles_dir TEXT,
    tiles_url TEXT,
    min_zoom INTEGER,
    max_zoom INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    resource_type TEXT,
    resource_id TEXT,
    details_json TEXT,
    ip_address TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS upload_sessions (
    id TEXT PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    total_size INTEGER NOT NULL,
    total_chunks INTEGER NOT NULL,
    received_chunks_json TEXT DEFAULT '[]',
    status TEXT DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    feature_type TEXT DEFAULT 'marker',
    geojson TEXT NOT NULL,
    color TEXT DEFAULT '#0ea5e9',
    notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS gis_layers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    layer_type TEXT NOT NULL DEFAULT 'geojson',
    geojson TEXT NOT NULL,
    style_json TEXT DEFAULT '{}',
    visible INTEGER DEFAULT 1,
    source_filename TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS contour_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id INTEGER REFERENCES project_assets(id) ON DELETE SET NULL,
    interval_m REAL NOT NULL,
    major_every INTEGER DEFAULT 5,
    min_elev REAL,
    max_elev REAL,
    feature_count INTEGER DEFAULT 0,
    geojson_path TEXT NOT NULL,
    crs TEXT DEFAULT 'EPSG:4326',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ground_control_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    point_type TEXT NOT NULL DEFAULT 'gcp' CHECK(point_type IN ('gcp', 'checkpoint')),
    crs TEXT DEFAULT 'EPSG:4326',
    x REAL NOT NULL,
    y REAL NOT NULL,
    z REAL NOT NULL,
    lat REAL,
    lon REAL,
    h_accuracy_m REAL,
    v_accuracy_m REAL,
    rtk_ppk_flag TEXT DEFAULT 'none',
    survey_method TEXT,
    measured_x REAL,
    measured_y REAL,
    measured_z REAL,
    residual_x REAL,
    residual_y REAL,
    residual_z REAL,
    notes TEXT,
    image_marks_json TEXT DEFAULT '[]',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS survey_comparisons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    base_asset_id INTEGER REFERENCES project_assets(id) ON DELETE SET NULL,
    compare_asset_id INTEGER REFERENCES project_assets(id) ON DELETE SET NULL,
    change_threshold_m REAL DEFAULT 0.25,
    stats_json TEXT NOT NULL,
    diff_png_path TEXT,
    bounds_json TEXT,
    crs TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS organizations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    storage_quota_mb INTEGER DEFAULT 10240,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    level TEXT DEFAULT 'info',
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    is_read INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    analysis_type TEXT NOT NULL,
    source_asset_id INTEGER REFERENCES project_assets(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    model_name TEXT,
    confidence_note TEXT,
    limitations TEXT,
    results_json TEXT DEFAULT '{}',
    geojson_output TEXT,
    reviewed_status TEXT DEFAULT 'pending' CHECK(reviewed_status IN ('pending', 'approved', 'rejected')),
    reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_assistant_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    sources_json TEXT DEFAULT '[]',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS spectral_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_asset_id INTEGER REFERENCES project_assets(id) ON DELETE SET NULL,
    analysis_kind TEXT NOT NULL CHECK(analysis_kind IN ('multispectral', 'thermal')),
    index_name TEXT NOT NULL,
    is_calibrated INTEGER DEFAULT 0,
    stats_json TEXT DEFAULT '{}',
    output_tif_path TEXT,
    overlay_png_path TEXT,
    bounds_json TEXT,
    crs TEXT,
    notes TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS flight_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source TEXT,
    connection_info TEXT,
    started_at TEXT,
    ended_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    point_count INTEGER DEFAULT 0,
    distance_m REAL DEFAULT 0,
    max_alt_m REAL,
    min_battery_pct REAL,
    geojson_track TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS drone_api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS survey_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    company_name TEXT,
    company_info TEXT,
    logo_path TEXT,
    remarks TEXT,
    limitations TEXT,
    prepared_by TEXT,
    reviewed_by TEXT,
    config_json TEXT DEFAULT '{}',
    html_path TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

INDEXES_SCHEMA = """
CREATE INDEX IF NOT EXISTS idx_projects_owner ON projects(owner_id);
CREATE INDEX IF NOT EXISTS idx_images_project ON project_images(project_id);
CREATE INDEX IF NOT EXISTS idx_images_hash ON project_images(project_id, file_hash);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON processing_tasks(project_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON processing_tasks(status);
CREATE INDEX IF NOT EXISTS idx_task_logs_task ON task_logs(task_id, id);
CREATE INDEX IF NOT EXISTS idx_assets_project ON project_assets(project_id, asset_type);
CREATE INDEX IF NOT EXISTS idx_measurements_project ON measurements(project_id);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_annotations_project ON annotations(project_id);
CREATE INDEX IF NOT EXISTS idx_gis_layers_project ON gis_layers(project_id);
CREATE INDEX IF NOT EXISTS idx_contour_sets_project ON contour_sets(project_id);
CREATE INDEX IF NOT EXISTS idx_gcp_project ON ground_control_points(project_id);
CREATE INDEX IF NOT EXISTS idx_comparisons_project ON survey_comparisons(project_id);
CREATE INDEX IF NOT EXISTS idx_reports_project ON survey_reports(project_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read, id DESC);
CREATE INDEX IF NOT EXISTS idx_ai_analyses_project ON ai_analyses(project_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_ai_messages_project ON ai_assistant_messages(project_id, id ASC);
CREATE INDEX IF NOT EXISTS idx_spectral_project ON spectral_analyses(project_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_flight_logs_user ON flight_logs(user_id, id DESC);
"""

# Additive columns for upgrading legacy databases safely
ADDITIVE_COLUMNS = {
    "users": [
        ("role", "TEXT DEFAULT 'survey_engineer'"),
        ("organization_id", "INTEGER REFERENCES organizations(id) ON DELETE SET NULL"),
        ("is_active", "INTEGER DEFAULT 1"),
        ("created_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
    ],
    "projects": [
        ("client_name", "TEXT"),
        ("survey_date", "TEXT"),
        ("drone_model", "TEXT"),
        ("camera_info", "TEXT"),
        ("crs", "TEXT DEFAULT 'EPSG:4326'"),
        ("boundary_geojson", "TEXT"),
        ("archived", "INTEGER DEFAULT 0"),
        ("area_sqm", "REAL"),
        ("organization_id", "INTEGER REFERENCES organizations(id) ON DELETE SET NULL"),
        ("shared_with_org", "INTEGER DEFAULT 0"),
        ("updated_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
        ("owner_id", "INTEGER REFERENCES users(id) ON DELETE CASCADE"),
    ],
    "project_images": [
        ("original_name", "TEXT"),
        ("file_hash", "TEXT"),
        ("file_size", "INTEGER"),
        ("width", "INTEGER"),
        ("height", "INTEGER"),
        ("mime_type", "TEXT"),
        ("lat", "REAL"),
        ("lon", "REAL"),
        ("alt", "REAL"),
        ("camera_make", "TEXT"),
        ("camera_model", "TEXT"),
        ("focal_length", "REAL"),
        ("captured_at", "TEXT"),
        ("exif_json", "TEXT"),
        ("quality_score", "REAL"),
        ("blur_score", "REAL"),
        ("overexposed_pct", "REAL"),
        ("underexposed_pct", "REAL"),
        ("exposure_status", "TEXT"),
        ("is_duplicate", "INTEGER DEFAULT 0"),
        ("duplicate_of_id", "INTEGER"),
        ("storage_backend", "TEXT DEFAULT 'legacy'"),
        ("uploaded_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
    ],
    "measurements": [
        ("measurement_type", "TEXT DEFAULT 'area'"),
        ("perimeter_m", "REAL"),
        ("distance_m", "REAL"),
        ("volume_cut_m3", "REAL"),
        ("volume_fill_m3", "REAL"),
        ("volume_net_m3", "REAL"),
        ("elevation_min", "REAL"),
        ("elevation_max", "REAL"),
        ("elevation_diff_m", "REAL"),
        ("reference_plane", "TEXT"),
        ("source_asset_id", "INTEGER"),
        ("notes", "TEXT"),
        ("crs", "TEXT DEFAULT 'EPSG:4326'"),
        ("server_verified", "INTEGER DEFAULT 0"),
        ("updated_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
    ],
}


@contextmanager
def db():
    if db_backend() == "postgresql":
        import psycopg2
        raw = psycopg2.connect(_pg_dsn(), connect_timeout=10)
        wrapper = _PgConnWrapper(raw)
        try:
            yield wrapper
            wrapper.commit()
        except Exception:
            wrapper.rollback()
            raise
        finally:
            wrapper.close()
        return

    config.DATABASE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DATABASE, timeout=30.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _existing_columns(conn, table_name: str) -> set[str]:
    if db_backend() == "postgresql":
        rows = conn.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema='public' AND table_name=?
            """,
            (table_name,),
        ).fetchall()
        return {row[0] for row in rows}
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}


def _backup_database_if_needed():
    if not config.DATABASE.exists() or config.DATABASE.stat().st_size == 0:
        return
    try:
        conn = sqlite3.connect(config.DATABASE)
        has_meta = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_meta'"
        ).fetchone()
        version = 0
        if has_meta:
            row = conn.execute(
                "SELECT value FROM schema_meta WHERE key='schema_version'"
            ).fetchone()
            version = int(row[0]) if row else 0
        conn.close()
        if version < LATEST_SCHEMA_VERSION:
            config.DATABASE_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            backup_path = config.DATABASE_BACKUP_DIR / f"users_pre_v{LATEST_SCHEMA_VERSION}_{ts}.db"
            shutil.copy2(config.DATABASE, backup_path)
    except Exception:
        # Never block startup if backup check cannot read version; migrations remain additive
        pass


def init_db(recover_interrupted: bool = True):
    config.ensure_runtime_dirs()
    is_pg = db_backend() == "postgresql"
    if not is_pg:
        _backup_database_if_needed()

    with db() as conn:
        if is_pg:
            conn.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        else:
            try:
                conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass
        conn.executescript(BASE_SCHEMA)

        # Apply additive column upgrades safely for legacy DBs
        for table, cols in ADDITIVE_COLUMNS.items():
            existing = _existing_columns(conn, table)
            for col_name, col_def in cols:
                if col_name not in existing:
                    if is_pg:
                        pg_def = re.sub(r"\bREAL\b", "DOUBLE PRECISION", col_def, flags=re.I)
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col_name} {pg_def}")
                    else:
                        # SQLite cannot add a column with non-constant default like CURRENT_TIMESTAMP
                        safe_def = col_def.replace(" DEFAULT CURRENT_TIMESTAMP", "")
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {safe_def}")

        conn.executescript(INDEXES_SCHEMA)

        # Safe legacy migration: only auto-assign old projects when exactly one account exists
        user_rows = conn.execute("SELECT id FROM users ORDER BY id").fetchall()
        if len(user_rows) == 1:
            conn.execute(
                "UPDATE projects SET owner_id=? WHERE owner_id IS NULL",
                (user_rows[0][0],),
            )

        # Seed default organization & system settings idempotently
        conn.execute(
            """
            INSERT OR IGNORE INTO organizations (name, slug, storage_quota_mb)
            VALUES ('Default Organization', 'default', 51200)
            """
        )
        default_org = conn.execute("SELECT id FROM organizations WHERE slug='default'").fetchone()
        if default_org:
            conn.execute("UPDATE users SET organization_id=? WHERE organization_id IS NULL", (default_org[0],))
            conn.execute("UPDATE projects SET organization_id=? WHERE organization_id IS NULL", (default_org[0],))

        # Seed default Local Docker ODM processing node idempotently
        has_docker = conn.execute(
            "SELECT 1 FROM processing_nodes WHERE node_type='docker_odm' LIMIT 1"
        ).fetchone()
        if not has_docker:
            conn.execute(
                """
                INSERT INTO processing_nodes (name, node_type, url, token, status, max_concurrency, is_default)
                VALUES (?, 'docker_odm', '', '', 'unknown', ?, 1)
                """,
                ("Local Docker ODM", config.MAX_CONCURRENT_TASKS),
            )

        if config.NODEODM_DEFAULT_URL:
            has_node = conn.execute(
                "SELECT 1 FROM processing_nodes WHERE node_type='nodeodm' AND url=? LIMIT 1",
                (config.NODEODM_DEFAULT_URL,),
            ).fetchone()
            if not has_node:
                conn.execute(
                    """
                    INSERT INTO processing_nodes (name, node_type, url, token, status, max_concurrency, is_default)
                    VALUES (?, 'nodeodm', ?, ?, 'unknown', ?, 0)
                    """,
                    (
                        "Configured NodeODM",
                        config.NODEODM_DEFAULT_URL,
                        config.NODEODM_DEFAULT_TOKEN,
                        config.MAX_CONCURRENT_TASKS,
                    ),
                )

        if recover_interrupted:
            conn.execute(
                "UPDATE projects SET status='Failed', progress=0 WHERE status='Processing'"
            )
            conn.execute(
                """
                UPDATE processing_tasks
                SET status='Failed',
                    stage='Interrupted',
                    error_message='Application restarted before this task finished. Retry the task to run it again.',
                    updated_at=CURRENT_TIMESTAMP
                WHERE status IN ('Preparing', 'Running', 'Post-Processing')
                """
            )

        conn.execute(
            """
            INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (str(LATEST_SCHEMA_VERSION),),
        )


def set_status(project_id, status, progress):
    with db() as conn:
        conn.execute(
            """
            UPDATE projects
            SET status=?, progress=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=?
            """,
            (status, progress, project_id),
        )


def add_task_log(task_id: int, message: str, level: str = "INFO"):
    msg = (message or "").rstrip("\r\n")
    if not msg:
        return
    with db() as conn:
        conn.execute(
            "INSERT INTO task_logs (task_id, level, message) VALUES (?, ?, ?)",
            (task_id, level[:16], msg[:4000]),
        )

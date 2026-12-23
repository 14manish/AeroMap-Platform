"""Safe SQLite -> PostgreSQL/PostGIS migration CLI.

Usage:
  python scripts/migrate_sqlite_to_pg.py --dry-run
  python scripts/migrate_sqlite_to_pg.py --pg-url postgresql://user:pass@host:5432/aeromap

Never deletes or modifies the source SQLite database.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config

MIGRATION_TABLES = [
    "organizations",
    "users",
    "projects",
    "project_images",
    "processing_nodes",
    "processing_tasks",
    "task_logs",
    "project_assets",
    "measurements",
    "annotations",
    "gis_layers",
    "contour_sets",
    "ground_control_points",
    "survey_comparisons",
    "survey_reports",
    "audit_logs",
    "system_settings",
    "notifications",
]


def inspect_sqlite(sqlite_path: Path) -> dict[str, int]:
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")
    conn = sqlite3.connect(sqlite_path)
    counts = {}
    try:
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for tbl in MIGRATION_TABLES:
            if tbl in existing:
                counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
    finally:
        conn.close()
    return counts


def migrate(sqlite_path: Path, pg_url: str, dry_run: bool = False) -> dict:
    counts = inspect_sqlite(sqlite_path)
    if dry_run:
        return {"mode": "dry_run", "source": str(sqlite_path), "tables": counts, "total_rows": sum(counts.values())}

    from sqlalchemy import MetaData, Table, create_engine, text
    from models_pg import Base

    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row
    engine = create_engine(pg_url, future=True)

    with engine.begin() as pg_conn:
        pg_conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        Base.metadata.create_all(pg_conn)

    meta = MetaData()
    meta.reflect(bind=engine)
    copied = {}
    try:
        with engine.begin() as pg_conn:
            for tbl in MIGRATION_TABLES:
                if tbl not in counts or counts[tbl] == 0 or tbl not in meta.tables:
                    copied[tbl] = 0
                    continue
                target_table: Table = meta.tables[tbl]
                valid_cols = {c.name for c in target_table.columns}
                rows = [dict(r) for r in src.execute(f"SELECT * FROM {tbl}").fetchall()]
                payload = [{k: v for k, v in row.items() if k in valid_cols} for row in rows]
                if payload:
                    pg_conn.execute(target_table.insert(), payload)
                copied[tbl] = len(payload)
    finally:
        src.close()

    return {"mode": "live", "source": str(sqlite_path), "copied_rows": copied, "total_copied": sum(copied.values())}


def main():
    parser = argparse.ArgumentParser(description="Migrate AeroMap AI SQLite database to PostgreSQL/PostGIS.")
    parser.add_argument("--sqlite", default=str(config.DATABASE), help="Path to source SQLite DB")
    parser.add_argument("--pg-url", default="", help="Target PostgreSQL SQLAlchemy URL")
    parser.add_argument("--dry-run", action="store_true", help="Inspect source DB without writing to PostgreSQL")
    args = parser.parse_args()

    if not args.dry_run and not args.pg_url:
        print("Error: --pg-url is required unless --dry-run is specified.", file=sys.stderr)
        sys.exit(2)

    result = migrate(Path(args.sqlite), args.pg_url, dry_run=args.dry_run)
    import json
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

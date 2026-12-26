"""Offline MBTiles Basemap Manager (pure stdlib sqlite3 — zero external services).

Supports:
- Validation & import of standard MBTiles 1.1–1.3 SQLite files into storage/basemaps/.
- Reading metadata (name, format, bounds, minzoom, maxzoom, attribution).
- Serving XYZ slippy-map tile coordinates by translating Y -> TMS row = (2^z - 1) - y.
- Listing & deleting installed offline basemaps safely (path-traversal blocked).
"""
import sqlite3
from pathlib import Path

from werkzeug.utils import secure_filename

import config

_MIME_BY_FMT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "pbf": "application/x-protobuf",
}


def basemaps_dir() -> Path:
    d = getattr(config, "BASEMAPS_ROOT", config.STORAGE_ROOT / "basemaps")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_mbtiles_path(name: str) -> Path | None:
    clean = secure_filename(Path(name).name)
    if not clean or not clean.lower().endswith(".mbtiles"):
        return None
    base = basemaps_dir().resolve()
    target = (base / clean).resolve()
    if base not in target.parents:
        return None
    return target


def inspect_mbtiles(path: Path) -> dict:
    """Validate SQLite MBTiles schema and extract metadata without mutating the file."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"MBTiles file not found: {path.name}")
    with open(path, "rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            raise ValueError("Invalid MBTiles file: not a SQLite 3 database.")

    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()}
        if "tiles" not in tables:
            raise ValueError("Invalid MBTiles file: missing required 'tiles' table.")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tiles)").fetchall()}
        required = {"zoom_level", "tile_column", "tile_row", "tile_data"}
        if not required.issubset(cols):
            raise ValueError(f"Invalid MBTiles 'tiles' schema; missing {sorted(required - cols)}.")

        meta = {}
        if "metadata" in tables:
            for k, v in conn.execute("SELECT name, value FROM metadata").fetchall():
                meta[str(k)] = str(v)

        row_agg = conn.execute("SELECT COUNT(*), MIN(zoom_level), MAX(zoom_level) FROM tiles").fetchone()
        tile_count = int(row_agg[0] or 0)
        z_min = int(meta["minzoom"]) if "minzoom" in meta and meta["minzoom"].isdigit() else (int(row_agg[1]) if row_agg[1] is not None else 0)
        z_max = int(meta["maxzoom"]) if "maxzoom" in meta and meta["maxzoom"].isdigit() else (int(row_agg[2]) if row_agg[2] is not None else 0)

        fmt = meta.get("format", "png").strip().lower()
        if fmt not in _MIME_BY_FMT:
            fmt = "png"

        bounds = None
        if "bounds" in meta:
            parts = [p.strip() for p in meta["bounds"].split(",")]
            if len(parts) == 4:
                try:
                    w, s, e, n = [float(x) for x in parts]
                    bounds = [[s, w], [n, e]]
                except ValueError:
                    bounds = None

        return {
            "filename": path.name,
            "name": meta.get("name") or path.stem,
            "format": fmt,
            "mime_type": _MIME_BY_FMT[fmt],
            "minzoom": z_min,
            "maxzoom": z_max,
            "bounds": bounds,
            "attribution": meta.get("attribution", "Offline MBTiles"),
            "tile_count": tile_count,
            "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
        }
    finally:
        conn.close()


def list_mbtiles() -> list[dict]:
    items = []
    for f in sorted(basemaps_dir().glob("*.mbtiles")):
        if not f.is_file():
            continue
        try:
            items.append(inspect_mbtiles(f))
        except Exception as exc:
            items.append({"filename": f.name, "name": f.stem, "error": str(exc)[:180], "tile_count": 0})
    return items


def read_mbtiles_tile(filename: str, z: int, x: int, y: int) -> tuple[bytes, str] | None:
    """Return (tile_bytes, mime_type) for XYZ coordinate (z, x, y) or None if absent."""
    target = _safe_mbtiles_path(filename)
    if target is None or not target.is_file():
        return None
    if z < 0 or z > 24 or x < 0 or y < 0:
        return None
    tms_row = (1 << z) - 1 - y
    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    try:
        fmt_row = None
        try:
            fmt_row = conn.execute("SELECT value FROM metadata WHERE name='format'").fetchone()
        except sqlite3.OperationalError:
            pass
        fmt = (fmt_row[0].strip().lower() if fmt_row and fmt_row[0] else "png")
        mime = _MIME_BY_FMT.get(fmt, "image/png")
        row = conn.execute(
            "SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
            (int(z), int(x), int(tms_row)),
        ).fetchone()
        if not row or not row[0]:
            return None
        return bytes(row[0]), mime
    finally:
        conn.close()


def delete_mbtiles(filename: str) -> bool:
    target = _safe_mbtiles_path(filename)
    if target is None or not target.is_file():
        return False
    target.unlink()
    return True

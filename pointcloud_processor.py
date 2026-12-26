"""Real point cloud inspection, stride/clip streaming, and conversion.

Supports:
- Uncompressed binary LAS (1.0–1.4, point data formats 0, 1, 2, 3, 6, 7, 8)
- Compressed LAZ (header inspected natively; point decoding requires laspy[lazrs] if installed)
- PLY point clouds (ASCII & binary_little_endian)
- XYZ ASCII point clouds (X Y Z [R G B])
"""
import importlib.util
import json
import math
import struct
from pathlib import Path

import numpy as np

from mesh_processor import parse_ply

SUPPORTED_PC_EXTS = {".las", ".laz", ".ply", ".xyz", ".txt"}

ASPRS_CLASSES = {
    0: "Created / Never Classified",
    1: "Unclassified",
    2: "Ground",
    3: "Low Vegetation",
    4: "Medium Vegetation",
    5: "High Vegetation",
    6: "Building",
    7: "Low Point (Noise)",
    8: "Model Key-point",
    9: "Water",
    10: "Rail",
    11: "Road Surface",
    13: "Wire - Guard",
    14: "Wire - Conductor",
    17: "Bridge Deck",
    18: "High Noise",
}


def _has_laspy() -> bool:
    return importlib.util.find_spec("laspy") is not None


# ============================================================ LAS Header
def read_las_header(path: Path) -> dict:
    path = Path(path)
    with open(path, "rb") as fh:
        base = fh.read(227)
        if len(base) < 227 or base[:4] != b"LASF":
            raise ValueError("Invalid LAS/LAZ file: missing 'LASF' magic signature.")

        ver_major, ver_minor = base[24], base[25]
        header_size = struct.unpack_from("<H", base, 94)[0]
        offset_to_points = struct.unpack_from("<I", base, 96)[0]
        num_vlrs = struct.unpack_from("<I", base, 100)[0]
        raw_fmt = base[104]
        compressed = bool(raw_fmt & 0x80) or path.suffix.lower() == ".laz"
        point_format = raw_fmt & 0x7F
        rec_len = struct.unpack_from("<H", base, 105)[0]
        legacy_count = struct.unpack_from("<I", base, 107)[0]
        sx, sy, sz = struct.unpack_from("<ddd", base, 131)
        ox, oy, oz = struct.unpack_from("<ddd", base, 155)
        max_x, min_x, max_y, min_y, max_z, min_z = struct.unpack_from("<dddddd", base, 179)

        point_count = legacy_count
        if ver_major == 1 and ver_minor >= 4 and header_size >= 255:
            fh.seek(247)
            ext_count = struct.unpack("<Q", fh.read(8))[0]
            if ext_count > 0:
                point_count = ext_count

        # Scan VLRs for GeoKey EPSG hint
        crs_hint = None
        fh.seek(header_size)
        for _ in range(min(num_vlrs, 32)):
            vlr_hdr = fh.read(54)
            if len(vlr_hdr) < 54:
                break
            user_id = vlr_hdr[2:18].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
            rec_id = struct.unpack_from("<H", vlr_hdr, 18)[0]
            rec_size = struct.unpack_from("<H", vlr_hdr, 20)[0]
            payload = fh.read(rec_size)
            if user_id == "LASF_Projection" and rec_id == 34735 and len(payload) >= 8:
                num_keys = struct.unpack_from("<H", payload, 6)[0]
                for k in range(num_keys):
                    off = 8 + k * 8
                    if off + 8 > len(payload):
                        break
                    kid, loc, cnt, val = struct.unpack_from("<HHHH", payload, off)
                    if loc == 0 and cnt == 1 and kid in (3072, 2048) and val != 32767:
                        crs_hint = f"EPSG:{val}"
                        if kid == 3072:
                            break
            elif user_id == "LASF_Projection" and rec_id == 2112 and crs_hint is None:
                crs_hint = payload.decode("utf-8", errors="ignore").strip("\x00")[:120]

    has_rgb = point_format in (2, 3, 7, 8)
    return {
        "format": "laz" if compressed else "las",
        "compressed": compressed,
        "decompressor_available": _has_laspy() if compressed else True,
        "las_version": f"{ver_major}.{ver_minor}",
        "point_format": int(point_format),
        "record_length": int(rec_len),
        "offset_to_points": int(offset_to_points),
        "point_count": int(point_count),
        "scale": [sx, sy, sz],
        "offset": [ox, oy, oz],
        "has_rgb": has_rgb,
        "has_classification": True,
        "crs": crs_hint,
        "bounds": {
            "min": [round(min_x, 4), round(min_y, 4), round(min_z, 4)],
            "max": [round(max_x, 4), round(max_y, 4), round(max_z, 4)],
            "size": [round(max_x - min_x, 4), round(max_y - min_y, 4), round(max_z - min_z, 4)],
            "center": [round((min_x + max_x) * 0.5, 4), round((min_y + max_y) * 0.5, 4), round((min_z + max_z) * 0.5, 4)],
        },
        "file_size": int(path.stat().st_size),
    }


def _read_las_points_uncompressed(
    path: Path,
    header: dict,
    max_points: int = 50000,
    bbox_clip: tuple[float, float, float, float, float, float] | None = None,
) -> dict:
    p_count = header["point_count"]
    rec_len = header["record_length"]
    pfmt = header["point_format"]
    sx, sy, sz = header["scale"]
    ox, oy, oz = header["offset"]
    cls_offset = 16 if pfmt >= 6 else 15
    rgb_offset = {2: 20, 3: 28, 7: 30, 8: 30}.get(pfmt)

    if p_count <= 0:
        raise ValueError("LAS file contains 0 points.")

    # When clipping, scan denser (up to 400k candidate records) before capping at max_points
    if bbox_clip is not None:
        scan_stride = max(1, p_count // max(max_points * 8, 200_000))
    else:
        scan_stride = max(1, int(math.ceil(p_count / max_points)))

    with open(path, "rb") as fh:
        fh.seek(header["offset_to_points"])
        raw = fh.read()
    actual_records = min(p_count, len(raw) // rec_len)
    if actual_records <= 0:
        raise ValueError("LAS point buffer is empty or truncated.")

    buf = np.frombuffer(raw[:actual_records * rec_len], dtype=np.uint8).reshape(actual_records, rec_len)
    sampled = buf[::scan_stride]

    xi = np.ascontiguousarray(sampled[:, 0:4]).view(np.int32).ravel().astype(np.float64) * sx + ox
    yi = np.ascontiguousarray(sampled[:, 4:8]).view(np.int32).ravel().astype(np.float64) * sy + oy
    zi = np.ascontiguousarray(sampled[:, 8:12]).view(np.int32).ravel().astype(np.float64) * sz + oz
    raw_int = np.ascontiguousarray(sampled[:, 12:14]).view(np.uint16).ravel()
    max_int = int(raw_int.max(initial=0))
    intensity = ((raw_int / max_int * 255.0).astype(np.uint8) if max_int > 0 else np.zeros(len(xi), dtype=np.uint8))
    has_intensity = max_int > 0
    cls_raw = sampled[:, cls_offset].astype(np.uint8)
    cls = (cls_raw if pfmt >= 6 else (cls_raw & 0x1F)).astype(np.uint8)

    if rgb_offset is not None and rgb_offset + 6 <= rec_len:
        r16 = np.ascontiguousarray(sampled[:, rgb_offset:rgb_offset + 2]).view(np.uint16).ravel()
        g16 = np.ascontiguousarray(sampled[:, rgb_offset + 2:rgb_offset + 4]).view(np.uint16).ravel()
        b16 = np.ascontiguousarray(sampled[:, rgb_offset + 4:rgb_offset + 6]).view(np.uint16).ravel()
        # Scale 16-bit LAS RGB to 8-bit if values exceed 255
        max_rgb = int(max(r16.max(initial=0), g16.max(initial=0), b16.max(initial=0)))
        if max_rgb > 255:
            rgb = np.column_stack([(r16 >> 8), (g16 >> 8), (b16 >> 8)]).astype(np.uint8)
        else:
            rgb = np.column_stack([r16, g16, b16]).astype(np.uint8)
        has_rgb = True
    else:
        rgb = np.full((len(xi), 3), 200, dtype=np.uint8)
        has_rgb = False

    if bbox_clip is not None:
        minx, miny, minz, maxx, maxy, maxz = bbox_clip
        keep = (xi >= minx) & (xi <= maxx) & (yi >= miny) & (yi <= maxy) & (zi >= minz) & (zi <= maxz)
        xi, yi, zi, rgb, cls, intensity = xi[keep], yi[keep], zi[keep], rgb[keep], cls[keep], intensity[keep]

    if len(xi) > max_points:
        step = max(1, int(math.ceil(len(xi) / max_points)))
        xi, yi, zi, rgb, cls, intensity = xi[::step], yi[::step], zi[::step], rgb[::step], cls[::step], intensity[::step]

    pos = np.column_stack([xi, yi, zi]).astype(np.float64)
    return {
        "positions": pos, "colors": rgb, "classifications": cls, "intensity": intensity,
        "has_rgb": has_rgb, "has_intensity": has_intensity, "stride": scan_stride,
    }


# ============================================================ XYZ
def _read_xyz(path: Path, max_points: int = 50000, bbox_clip=None) -> tuple[dict, dict]:
    pts = []
    cols = []
    has_rgb = False
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.replace(",", " ").split()
            if len(parts) < 3:
                continue
            try:
                x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
            except ValueError:
                continue
            if bbox_clip is not None:
                minx, miny, minz, maxx, maxy, maxz = bbox_clip
                if not (minx <= x <= maxx and miny <= y <= maxy and minz <= z <= maxz):
                    continue
            pts.append([x, y, z])
            if len(parts) >= 6:
                try:
                    cols.append([int(float(parts[3])), int(float(parts[4])), int(float(parts[5]))])
                    has_rgb = True
                except ValueError:
                    cols.append([200, 200, 200])
            else:
                cols.append([200, 200, 200])

    if not pts:
        raise ValueError("XYZ file contains no valid numeric points.")
    total = len(pts)
    stride = max(1, int(math.ceil(total / max_points))) if max_points and total > max_points else 1
    pos = np.asarray(pts[::stride], dtype=np.float64)
    rgb = np.asarray(cols[::stride], dtype=np.uint8)
    cls = np.zeros(len(pos), dtype=np.uint8)
    vmin, vmax = pos.min(axis=0), pos.max(axis=0)
    header = {
        "format": "xyz",
        "compressed": False,
        "point_count": int(total),
        "has_rgb": has_rgb,
        "has_classification": False,
        "crs": None,
        "bounds": {
            "min": [round(float(x), 4) for x in vmin],
            "max": [round(float(x), 4) for x in vmax],
            "size": [round(float(x), 4) for x in (vmax - vmin)],
            "center": [round(float(x), 4) for x in (vmin + vmax) * 0.5],
        },
        "file_size": int(Path(path).stat().st_size),
    }
    return header, {"positions": pos, "colors": rgb, "classifications": cls, "has_rgb": has_rgb, "stride": stride}


# ============================================================ Unified API
def inspect_pointcloud(path: Path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Point cloud not found: {path}")
    ext = path.suffix.lower()
    if ext in (".las", ".laz"):
        hdr = read_las_header(path)
        if not hdr["compressed"]:
            try:
                sample = _read_las_points_uncompressed(path, hdr, max_points=50000)
                vals, cnts = np.unique(sample["classifications"], return_counts=True)
                hdr["classification_counts"] = [
                    {"code": int(c), "name": ASPRS_CLASSES.get(int(c), f"Class {int(c)}"), "sample_count": int(n)}
                    for c, n in zip(vals, cnts)
                ]
            except Exception:
                hdr["classification_counts"] = []
        return hdr
    if ext == ".ply":
        info = parse_ply(path, load_geometry=False, max_points=50000)
        return {
            "format": "ply",
            "compressed": False,
            "point_count": info["vertex_count"],
            "has_rgb": info["has_rgb"],
            "has_classification": False,
            "crs": None,
            "bounds": info["bounds"],
            "file_size": info["file_size"],
            "classification_counts": [],
        }
    if ext in (".xyz", ".txt"):
        hdr, _ = _read_xyz(path, max_points=50000)
        hdr["classification_counts"] = []
        return hdr
    raise ValueError(f"Unsupported point cloud format: '{ext}'. Supported: las, laz, ply, xyz.")


def read_point_sample(
    path: Path,
    max_points: int = 50000,
    bbox_clip: tuple[float, float, float, float, float, float] | None = None,
) -> tuple[dict, dict]:
    path = Path(path)
    max_points = max(100, min(250_000, int(max_points)))
    ext = path.suffix.lower()
    if ext in (".las", ".laz"):
        hdr = read_las_header(path)
        if hdr["compressed"]:
            if not _has_laspy():
                raise RuntimeError(
                    "LAZ decompression requires 'laspy[lazrs]'. Header is readable, but streaming "
                    "compressed LAZ points requires: pip install \"laspy[lazrs]\""
                )
            import laspy
            las = laspy.read(str(path))
            xi = np.asarray(las.x, dtype=np.float64)
            yi = np.asarray(las.y, dtype=np.float64)
            zi = np.asarray(las.z, dtype=np.float64)
            cls = np.asarray(getattr(las, "classification", np.zeros(len(xi))), dtype=np.uint8)
            if hasattr(las, "intensity"):
                raw_int = np.asarray(las.intensity, dtype=np.float64)
                max_int = float(raw_int.max(initial=0.0))
                intensity = ((raw_int / max_int * 255.0).astype(np.uint8) if max_int > 0 else np.zeros(len(xi), dtype=np.uint8))
                has_intensity = max_int > 0
            else:
                intensity = np.zeros(len(xi), dtype=np.uint8)
                has_intensity = False
            if hasattr(las, "red"):
                r16, g16, b16 = np.asarray(las.red), np.asarray(las.green), np.asarray(las.blue)
                # Some encoders (including ODM/PDAL outputs) store 8-bit 0-255 values inside uint16 fields
                max_rgb = int(max(r16.max(initial=0), g16.max(initial=0), b16.max(initial=0)))
                if max_rgb > 255:
                    rgb = np.column_stack([(r16 >> 8), (g16 >> 8), (b16 >> 8)]).astype(np.uint8)
                else:
                    rgb = np.column_stack([r16, g16, b16]).astype(np.uint8)
                has_rgb = True
            else:
                rgb = np.full((len(xi), 3), 200, dtype=np.uint8)
                has_rgb = False
            if bbox_clip is not None:
                minx, miny, minz, maxx, maxy, maxz = bbox_clip
                keep = (xi >= minx) & (xi <= maxx) & (yi >= miny) & (yi <= maxy) & (zi >= minz) & (zi <= maxz)
                xi, yi, zi, rgb, cls, intensity = xi[keep], yi[keep], zi[keep], rgb[keep], cls[keep], intensity[keep]
            stride = max(1, int(math.ceil(len(xi) / max_points))) if len(xi) > max_points else 1
            return hdr, {
                "positions": np.column_stack([xi[::stride], yi[::stride], zi[::stride]]),
                "colors": rgb[::stride],
                "classifications": cls[::stride],
                "intensity": intensity[::stride],
                "has_rgb": has_rgb,
                "has_intensity": has_intensity,
                "stride": stride,
            }
        return hdr, _read_las_points_uncompressed(path, hdr, max_points=max_points, bbox_clip=bbox_clip)

    if ext == ".ply":
        parsed = parse_ply(path, load_geometry=True, max_points=max_points)
        pos = parsed["_vertices"].astype(np.float64)
        rgb = parsed["_colors"] if parsed["_colors"] is not None else np.full((len(pos), 3), 200, dtype=np.uint8)
        cls = np.zeros(len(pos), dtype=np.uint8)
        if bbox_clip is not None:
            minx, miny, minz, maxx, maxy, maxz = bbox_clip
            keep = (
                (pos[:, 0] >= minx) & (pos[:, 0] <= maxx)
                & (pos[:, 1] >= miny) & (pos[:, 1] <= maxy)
                & (pos[:, 2] >= minz) & (pos[:, 2] <= maxz)
            )
            pos, rgb, cls = pos[keep], rgb[keep], cls[keep]
        hdr = {
            "format": "ply", "compressed": False, "point_count": parsed["vertex_count"],
            "has_rgb": parsed["has_rgb"], "has_classification": False, "crs": None,
            "bounds": parsed["bounds"], "file_size": parsed["file_size"],
        }
        return hdr, {"positions": pos, "colors": rgb, "classifications": cls, "has_rgb": parsed["has_rgb"], "stride": 1}

    if ext in (".xyz", ".txt"):
        return _read_xyz(path, max_points=max_points, bbox_clip=bbox_clip)

    raise ValueError(f"Unsupported point cloud format: '{ext}'.")


def pack_point_stream_binary(header: dict, sample: dict) -> bytes:
    """Pack sampled points into a compact binary buffer for WebGL GPU upload.

    Layout:
      4 bytes magic 'AMPC'
      4 bytes uint32 header_json_length
      N bytes UTF-8 JSON header (origin center, bounds, counts, has_rgb)
      padded to 4 bytes
      count * 3 * float32 local positions (relative to center for float32 precision!)
      count * 3 * uint8 RGB colors
      count * 1 * uint8 classification code
    """
    pos = sample["positions"]
    cols = sample["colors"]
    cls = sample["classifications"]
    count = int(len(pos))
    center = np.asarray(header["bounds"]["center"], dtype=np.float64) if count else np.zeros(3)
    local_pos = np.ascontiguousarray(pos - center, dtype=np.float32)
    cols_u8 = np.ascontiguousarray(cols, dtype=np.uint8)
    cls_u8 = np.ascontiguousarray(cls, dtype=np.uint8)
    has_int = bool(sample.get("has_intensity") and sample.get("intensity") is not None)
    int_bytes = np.ascontiguousarray(sample["intensity"], dtype=np.uint8).tobytes() if has_int else b""

    meta = {
        "count": count,
        "total_points": int(header["point_count"]),
        "center": [float(c) for c in center],
        "bounds": header["bounds"],
        "has_rgb": bool(sample["has_rgb"]),
        "has_classification": bool(header.get("has_classification", False)),
        "has_intensity": has_int,
        "crs": header.get("crs"),
        "stride": int(sample["stride"]),
    }
    meta_b = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    pad = (-len(meta_b)) % 4
    meta_b += b" " * pad
    return struct.pack("<4sI", b"AMPC", len(meta_b)) + meta_b + local_pos.tobytes() + cols_u8.tobytes() + cls_u8.tobytes() + int_bytes


def convert_pointcloud_file(path: Path, target_fmt: str, max_points: int = 200_000) -> tuple[bytes, str, str]:
    path = Path(path)
    src_ext = path.suffix.lower().lstrip(".")
    fmt = (target_fmt or src_ext).strip().lower()
    if fmt == src_ext:
        return path.read_bytes(), "application/octet-stream", path.name

    _hdr, sample = read_point_sample(path, max_points=max_points)
    pos, cols = sample["positions"], sample["colors"]
    stem = path.stem

    if fmt == "ply":
        hdr = (
            "ply\nformat ascii 1.0\ncomment Exported by AeroMap AI\n"
            f"element vertex {len(pos)}\n"
            "property float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\n"
            "end_header\n"
        )
        lines = [hdr.rstrip("\n")]
        for (x, y, z), (r, g, b) in zip(pos, cols):
            lines.append(f"{x:.4f} {y:.4f} {z:.4f} {int(r)} {int(g)} {int(b)}")
        return ("\n".join(lines) + "\n").encode("ascii"), "application/octet-stream", f"{stem}.ply"

    if fmt == "xyz":
        lines = []
        for (x, y, z), (r, g, b) in zip(pos, cols):
            lines.append(f"{x:.4f} {y:.4f} {z:.4f} {int(r)} {int(g)} {int(b)}")
        return ("\n".join(lines) + "\n").encode("ascii"), "text/plain", f"{stem}.xyz"

    raise ValueError(f"Unsupported point cloud conversion: {src_ext} -> {fmt}.")

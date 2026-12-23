"""Real photogrammetric 3D mesh validation, inspection, and format conversion.

Supports Wavefront OBJ, PLY (ASCII & binary_little_endian), glTF (.gltf), and GLB (.glb).
Converts cleanly between OBJ, PLY, and valid glTF 2.0 binary (GLB) using pure Python + NumPy.
Never generates fake or placeholder geometry.
"""
import io
import json
import math
import struct
from pathlib import Path

import numpy as np

SUPPORTED_MESH_EXTS = {".obj", ".ply", ".glb", ".gltf"}


def _bbox_stats(verts: np.ndarray) -> dict:
    if verts.size == 0 or verts.ndim != 2 or verts.shape[1] < 3:
        return {"min": [0, 0, 0], "max": [0, 0, 0], "size": [0, 0, 0], "center": [0, 0, 0]}
    vmin = verts[:, :3].min(axis=0)
    vmax = verts[:, :3].max(axis=0)
    size = vmax - vmin
    center = (vmin + vmax) * 0.5
    return {
        "min": [round(float(x), 4) for x in vmin],
        "max": [round(float(x), 4) for x in vmax],
        "size": [round(float(x), 4) for x in size],
        "center": [round(float(x), 4) for x in center],
    }


def _surface_area(verts: np.ndarray, faces: np.ndarray) -> float:
    if len(faces) == 0 or len(verts) == 0:
        return 0.0
    v0 = verts[faces[:, 0], :3]
    v1 = verts[faces[:, 1], :3]
    v2 = verts[faces[:, 2], :3]
    cross = np.cross(v1 - v0, v2 - v0)
    return float(0.5 * np.sum(np.linalg.norm(cross, axis=1)))


# ============================================================ OBJ
def parse_obj(path: Path, load_geometry: bool = True) -> dict:
    verts = []
    faces = []
    uvs_count = 0
    normals_count = 0
    has_mtl = False

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("v "):
                parts = s.split()
                if len(parts) >= 4:
                    verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif s.startswith("vt "):
                uvs_count += 1
            elif s.startswith("vn "):
                normals_count += 1
            elif s.startswith("mtllib "):
                has_mtl = True
            elif s.startswith("f "):
                parts = s.split()[1:]
                if len(parts) >= 3:
                    idxs = []
                    for p in parts:
                        tok = p.split("/")[0]
                        if not tok:
                            continue
                        idx = int(tok)
                        idx = idx - 1 if idx > 0 else (len(verts) + idx)
                        idxs.append(idx)
                    # Fan triangulate n-gons
                    for k in range(1, len(idxs) - 1):
                        faces.append([idxs[0], idxs[k], idxs[k + 1]])

    if not verts:
        raise ValueError("OBJ file contains no vertices.")
    v_arr = np.asarray(verts, dtype=np.float32)
    f_arr = np.asarray(faces, dtype=np.int32) if faces else np.zeros((0, 3), dtype=np.int32)
    if f_arr.size and (f_arr.min() < 0 or f_arr.max() >= len(v_arr)):
        raise ValueError("OBJ file contains out-of-range face vertex indices.")

    info = {
        "format": "obj",
        "vertex_count": int(len(v_arr)),
        "face_count": int(len(f_arr)),
        "uv_count": int(uvs_count),
        "normal_count": int(normals_count),
        "has_materials": has_mtl,
        "bounds": _bbox_stats(v_arr),
        "surface_area": round(_surface_area(v_arr.astype(np.float64), f_arr), 3) if len(f_arr) <= 500_000 else None,
        "file_size": int(Path(path).stat().st_size),
    }
    if load_geometry:
        info["_vertices"] = v_arr
        info["_faces"] = f_arr
    return info


# ============================================================ PLY
def parse_ply(path: Path, load_geometry: bool = True, max_points: int | None = None) -> dict:
    with open(path, "rb") as fh:
        header_lines = []
        while True:
            raw = fh.readline()
            if not raw:
                raise ValueError("Invalid PLY: unexpected end of header.")
            line = raw.decode("ascii", errors="replace").strip()
            header_lines.append(line)
            if line == "end_header":
                break
        if not header_lines or header_lines[0] != "ply":
            raise ValueError("Invalid PLY signature (must start with 'ply').")

        fmt = None
        elements = []
        cur_el = None
        for line in header_lines[1:]:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "format" and len(parts) >= 2:
                fmt = parts[1]
            elif parts[0] == "element" and len(parts) >= 3:
                cur_el = {"name": parts[1], "count": int(parts[2]), "props": []}
                elements.append(cur_el)
            elif parts[0] == "property" and cur_el is not None:
                cur_el["props"].append(parts[1:])

        if fmt not in ("ascii", "binary_little_endian"):
            raise ValueError(f"Unsupported PLY format: {fmt}. Supported: ascii, binary_little_endian.")

        v_el = next((e for e in elements if e["name"] == "vertex"), None)
        f_el = next((e for e in elements if e["name"] == "face"), None)
        if v_el is None or v_el["count"] <= 0:
            raise ValueError("PLY file contains no vertex element.")

        ply_type_map = {
            "char": ("b", 1), "int8": ("b", 1),
            "uchar": ("B", 1), "uint8": ("B", 1),
            "short": ("h", 2), "int16": ("h", 2),
            "ushort": ("H", 2), "uint16": ("H", 2),
            "int": ("i", 4), "int32": ("i", 4),
            "uint": ("I", 4), "uint32": ("I", 4),
            "float": ("f", 4), "float32": ("f", 4),
            "double": ("d", 8), "float64": ("d", 8),
        }

        v_names = [p[-1] for p in v_el["props"] if p[0] != "list"]
        for req in ("x", "y", "z"):
            if req not in v_names:
                raise ValueError(f"PLY vertex missing required '{req}' property.")
        has_rgb = all(c in v_names for c in ("red", "green", "blue"))
        ix, iy, iz = v_names.index("x"), v_names.index("y"), v_names.index("z")
        ir, ig, ib = (v_names.index("red"), v_names.index("green"), v_names.index("blue")) if has_rgb else (None, None, None)

        v_count = v_el["count"]
        f_count = f_el["count"] if f_el else 0
        stride = 1
        if max_points and v_count > max_points and f_count == 0:
            stride = max(1, int(math.ceil(v_count / max_points)))

        verts_list = []
        colors_list = []
        faces_list = []

        if fmt == "ascii":
            for i in range(v_count):
                row = fh.readline().decode("ascii", errors="replace").split()
                if len(row) < len(v_names):
                    break
                if i % stride == 0:
                    verts_list.append([float(row[ix]), float(row[iy]), float(row[iz])])
                    if has_rgb:
                        colors_list.append([int(float(row[ir])), int(float(row[ig])), int(float(row[ib]))])
            if f_el and load_geometry:
                for _ in range(f_count):
                    row = fh.readline().decode("ascii", errors="replace").split()
                    if not row:
                        break
                    n = int(row[0])
                    if n >= 3 and len(row) >= n + 1:
                        idxs = [int(x) for x in row[1:n + 1]]
                        for k in range(1, n - 1):
                            faces_list.append([idxs[0], idxs[k], idxs[k + 1]])
        else:
            struct_fmt = "<" + "".join(ply_type_map[p[0]][0] for p in v_el["props"] if p[0] != "list")
            rec_size = struct.calcsize(struct_fmt)
            data_blob = fh.read(rec_size * v_count)
            if len(data_blob) < rec_size * v_count:
                raise ValueError("PLY binary vertex buffer truncated.")
            unpack = struct.Struct(struct_fmt).unpack_from
            for i in range(0, v_count, stride):
                vals = unpack(data_blob, i * rec_size)
                verts_list.append([float(vals[ix]), float(vals[iy]), float(vals[iz])])
                if has_rgb:
                    colors_list.append([int(vals[ir]), int(vals[ig]), int(vals[ib])])
            if f_el and load_geometry:
                for _ in range(f_count):
                    cnt_b = fh.read(1)
                    if not cnt_b:
                        break
                    n = cnt_b[0]
                    ib_raw = fh.read(4 * n)
                    if len(ib_raw) < 4 * n:
                        break
                    if n >= 3:
                        idxs = struct.unpack(f"<{n}i", ib_raw)
                        for k in range(1, n - 1):
                            faces_list.append([idxs[0], idxs[k], idxs[k + 1]])

    v_arr = np.asarray(verts_list, dtype=np.float32)
    f_arr = np.asarray(faces_list, dtype=np.int32) if faces_list else np.zeros((0, 3), dtype=np.int32)
    c_arr = np.asarray(colors_list, dtype=np.uint8) if colors_list else None
    info = {
        "format": "ply",
        "ply_encoding": fmt,
        "vertex_count": int(v_count),
        "sampled_vertex_count": int(len(v_arr)),
        "face_count": int(len(f_arr)) if load_geometry else int(f_count),
        "has_rgb": has_rgb,
        "bounds": _bbox_stats(v_arr),
        "file_size": int(Path(path).stat().st_size),
    }
    if load_geometry:
        info["_vertices"] = v_arr
        info["_faces"] = f_arr
        info["_colors"] = c_arr
    return info


# ============================================================ GLB / GLTF
def parse_glb(path: Path) -> dict:
    with open(path, "rb") as fh:
        header = fh.read(12)
        if len(header) < 12:
            raise ValueError("Invalid GLB: file too short.")
        magic, version, length = struct.unpack("<III", header)
        if magic != 0x46546C67:
            raise ValueError("Invalid GLB magic header (expected 'glTF').")
        if version != 2:
            raise ValueError(f"Unsupported glTF version {version} (expected 2).")
        chunk_hdr = fh.read(8)
        if len(chunk_hdr) < 8:
            raise ValueError("Invalid GLB: missing JSON chunk.")
        chunk_len, chunk_type = struct.unpack("<II", chunk_hdr)
        if chunk_type != 0x4E4F534A:
            raise ValueError("Invalid GLB: first chunk is not JSON.")
        gltf = json.loads(fh.read(chunk_len).decode("utf-8"))
    return _summarize_gltf_dict(gltf, "glb", int(Path(path).stat().st_size))


def parse_gltf(path: Path) -> dict:
    gltf = json.loads(Path(path).read_text(encoding="utf-8"))
    return _summarize_gltf_dict(gltf, "gltf", int(Path(path).stat().st_size))


def _summarize_gltf_dict(gltf: dict, fmt: str, file_size: int) -> dict:
    accessors = gltf.get("accessors") or []
    meshes = gltf.get("meshes") or []
    vertex_count = 0
    face_count = 0
    mins = []
    maxs = []
    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            pos_idx = (prim.get("attributes") or {}).get("POSITION")
            if pos_idx is not None and pos_idx < len(accessors):
                acc = accessors[pos_idx]
                vertex_count += int(acc.get("count", 0))
                if "min" in acc and len(acc["min"]) >= 3:
                    mins.append(acc["min"][:3])
                if "max" in acc and len(acc["max"]) >= 3:
                    maxs.append(acc["max"][:3])
            idx_acc = prim.get("indices")
            if idx_acc is not None and idx_acc < len(accessors):
                face_count += int(accessors[idx_acc].get("count", 0)) // 3
            elif pos_idx is not None and pos_idx < len(accessors):
                face_count += int(accessors[pos_idx].get("count", 0)) // 3
    bounds = {"min": [0, 0, 0], "max": [0, 0, 0], "size": [0, 0, 0], "center": [0, 0, 0]}
    if mins and maxs:
        vmin = np.min(np.asarray(mins, dtype=np.float64), axis=0)
        vmax = np.max(np.asarray(maxs, dtype=np.float64), axis=0)
        bounds = {
            "min": [round(float(x), 4) for x in vmin],
            "max": [round(float(x), 4) for x in vmax],
            "size": [round(float(x), 4) for x in (vmax - vmin)],
            "center": [round(float(x), 4) for x in (vmin + vmax) * 0.5],
        }
    return {
        "format": fmt,
        "gltf_version": (gltf.get("asset") or {}).get("version", "2.0"),
        "mesh_count": len(meshes),
        "material_count": len(gltf.get("materials") or []),
        "texture_count": len(gltf.get("textures") or []),
        "vertex_count": int(vertex_count),
        "face_count": int(face_count),
        "bounds": bounds,
        "file_size": file_size,
    }


def inspect_mesh_file(path: Path) -> dict:
    """Validate and inspect any supported mesh file without returning private arrays."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Mesh file not found: {path}")
    ext = path.suffix.lower()
    if ext == ".obj":
        info = parse_obj(path, load_geometry=False)
    elif ext == ".ply":
        info = parse_ply(path, load_geometry=False)
    elif ext == ".glb":
        info = parse_glb(path)
    elif ext == ".gltf":
        info = parse_gltf(path)
    else:
        raise ValueError(f"Unsupported mesh format: '{ext}'. Supported: obj, ply, glb, gltf.")
    return {k: v for k, v in info.items() if not k.startswith("_")}


# ============================================================ Conversions
def _compute_vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    normals = np.zeros_like(verts, dtype=np.float32)
    if len(faces) == 0:
        normals[:, 2] = 1.0
        return normals
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    np.add.at(normals, faces[:, 0], fn)
    np.add.at(normals, faces[:, 1], fn)
    np.add.at(normals, faces[:, 2], fn)
    lens = np.linalg.norm(normals, axis=1, keepdims=True)
    lens = np.where(lens < 1e-12, 1.0, lens)
    return (normals / lens).astype(np.float32)


def load_mesh_arrays(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Load (vertices float32, faces int32, normals float32) from OBJ or PLY."""
    ext = Path(path).suffix.lower()
    if ext == ".obj":
        parsed = parse_obj(path, load_geometry=True)
    elif ext == ".ply":
        parsed = parse_ply(path, load_geometry=True)
    else:
        raise ValueError(f"Array loading supports OBJ and PLY directly; got '{ext}'.")
    v = parsed["_vertices"]
    f = parsed["_faces"]
    n = _compute_vertex_normals(v, f)
    return v, f, n


def arrays_to_glb_bytes(verts: np.ndarray, faces: np.ndarray, normals: np.ndarray | None = None, name: str = "AeroMapMesh") -> bytes:
    """Serialize real triangle mesh arrays into a spec-compliant glTF 2.0 binary (.glb)."""
    v = np.ascontiguousarray(verts[:, :3], dtype=np.float32)
    f = np.ascontiguousarray(faces[:, :3], dtype=np.uint32)
    if normals is None:
        normals = _compute_vertex_normals(v, f.astype(np.int32))
    n = np.ascontiguousarray(normals[:, :3], dtype=np.float32)

    pos_bytes = v.tobytes()
    nrm_bytes = n.tobytes()
    idx_bytes = f.ravel().tobytes()

    def pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + fill * (4 - rem)

    pos_off = 0
    nrm_off = len(pad4(pos_bytes))
    idx_off = nrm_off + len(pad4(nrm_bytes))
    bin_chunk = pad4(pos_bytes) + pad4(nrm_bytes) + pad4(idx_bytes)

    vmin = [float(x) for x in v.min(axis=0)]
    vmax = [float(x) for x in v.max(axis=0)]

    gltf = {
        "asset": {"version": "2.0", "generator": "AeroMap AI Mesh Exporter"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": name}],
        "materials": [{
            "name": "Surface",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.78, 0.84, 0.88, 1.0],
                "metallicFactor": 0.05,
                "roughnessFactor": 0.85,
            },
        }],
        "meshes": [{
            "name": name,
            "primitives": [{
                "attributes": {"POSITION": 0, "NORMAL": 1},
                "indices": 2,
                "material": 0,
            }],
        }],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": nrm_off, "byteLength": len(nrm_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": int(len(v)), "type": "VEC3", "min": vmin, "max": vmax},
            {"bufferView": 1, "componentType": 5126, "count": int(len(n)), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": int(f.size), "type": "SCALAR"},
        ],
    }
    json_chunk = pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    return (
        struct.pack("<III", 0x46546C67, 2, total_len)
        + struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
        + struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    )


def arrays_to_obj_bytes(verts: np.ndarray, faces: np.ndarray) -> bytes:
    lines = ["# Exported by AeroMap AI"]
    for x, y, z in verts[:, :3]:
        lines.append(f"v {x:.5f} {y:.5f} {z:.5f}")
    for a, b, c in faces[:, :3]:
        lines.append(f"f {int(a)+1} {int(b)+1} {int(c)+1}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def arrays_to_ply_bytes(verts: np.ndarray, faces: np.ndarray) -> bytes:
    header = (
        "ply\n"
        "format ascii 1.0\n"
        "comment Exported by AeroMap AI\n"
        f"element vertex {len(verts)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        f"element face {len(faces)}\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    )
    lines = [header.rstrip("\n")]
    for x, y, z in verts[:, :3]:
        lines.append(f"{x:.5f} {y:.5f} {z:.5f}")
    for a, b, c in faces[:, :3]:
        lines.append(f"3 {int(a)} {int(b)} {int(c)}")
    return ("\n".join(lines) + "\n").encode("ascii")


def convert_mesh_file(path: Path, target_fmt: str) -> tuple[bytes, str, str]:
    path = Path(path)
    src_ext = path.suffix.lower().lstrip(".")
    fmt = (target_fmt or src_ext).strip().lower()
    stem = path.stem

    mime_map = {
        "obj": "text/plain",
        "ply": "application/octet-stream",
        "glb": "model/gltf-binary",
        "gltf": "model/gltf+json",
    }
    if fmt == src_ext:
        return path.read_bytes(), mime_map.get(fmt, "application/octet-stream"), path.name

    v, f, n = load_mesh_arrays(path)
    if fmt == "glb":
        return arrays_to_glb_bytes(v, f, n, name=stem), "model/gltf-binary", f"{stem}.glb"
    if fmt == "obj":
        return arrays_to_obj_bytes(v, f), "text/plain", f"{stem}.obj"
    if fmt == "ply":
        return arrays_to_ply_bytes(v, f), "application/octet-stream", f"{stem}.ply"
    raise ValueError(f"Unsupported mesh conversion: {src_ext} -> {fmt}.")

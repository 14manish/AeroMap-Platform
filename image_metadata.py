"""Drone image validation, SHA-256 hashing, EXIF GPS conversion, and quality analysis.

Uses Pillow, NumPy, and OpenCV for real image inspection (no fabricated scores).
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFile, UnidentifiedImageError
from PIL.ExifTags import GPSTAGS, TAGS

try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False

# Allow safe upper limit for high-res aerial imagery (still protects against bombs)
Image.MAX_IMAGE_PIXELS = 250_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = False

ALLOWED_FORMATS = {"JPEG", "MPO", "PNG", "TIFF"}

# Heuristic thresholds documented explicitly (not ground-truth photogrammetry guarantee)
BLUR_WARN_THRESHOLD = 60.0       # Laplacian variance on 1024px-max grayscale proxy
OVEREXPOSED_THRESHOLD = 250      # 8-bit luminance cutoff
UNDEREXPOSED_THRESHOLD = 5       # 8-bit luminance cutoff
EXPOSURE_BAD_PCT = 25.0          # % pixels clipped to trigger warning


def _to_float(val) -> float | None:
    """Convert PIL IFDRational, (num, den) tuple, int, float, or str safely."""
    if val is None:
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, tuple) and len(val) == 2:
        num, den = val
        try:
            den_f = float(den)
            if den_f == 0:
                return None
            f = float(num) / den_f
            return f if math.isfinite(f) else None
        except (TypeError, ValueError):
            return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def dms_to_decimal(dms, ref: str | None) -> float | None:
    """Convert EXIF DMS rational tuple + N/S/E/W reference to signed decimal degrees."""
    if not dms or not isinstance(dms, (list, tuple)) or len(dms) != 3:
        return None
    deg = _to_float(dms[0])
    minutes = _to_float(dms[1])
    seconds = _to_float(dms[2])
    if deg is None or minutes is None or seconds is None:
        return None
    if not (0 <= minutes < 60 and 0 <= seconds < 60):
        return None
    decimal = deg + minutes / 60.0 + seconds / 3600.0
    if ref and str(ref).strip().upper() in ("S", "W"):
        decimal = -decimal
    if not math.isfinite(decimal):
        return None
    return round(decimal, 8)


def _json_safe(value: Any):
    """Convert EXIF values to compact JSON-serializable scalars/lists."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value[:12]]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in list(value.items())[:50]}
    f = _to_float(value)
    if f is not None:
        return f
    return str(value)[:200]


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def validate_image_file(path: Path) -> tuple[bool, str, dict]:
    """Validate file magic bytes and image header via Pillow.

    Returns (ok, error_message, basic_info).
    """
    path = Path(path)
    if not path.is_file():
        return False, "File does not exist.", {}
    size = path.stat().st_size
    if size <= 0:
        return False, "File is empty (0 bytes).", {}
    try:
        with Image.open(path) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                return False, f"Unsupported image format: {fmt or 'unknown'}.", {}
            width, height = img.size
            mode = img.mode
            if width <= 0 or height <= 0:
                return False, "Image has invalid dimensions.", {}
            img.verify()
    except Image.DecompressionBombError:
        return False, "Image exceeds maximum safe resolution limit.", {}
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        return False, f"Invalid or corrupt image file: {exc}", {}

    mime_map = {
        "JPEG": "image/jpeg",
        "MPO": "image/jpeg",
        "PNG": "image/png",
        "TIFF": "image/tiff",
    }
    return True, "", {
        "format": fmt,
        "mime_type": mime_map.get(fmt, "application/octet-stream"),
        "width": int(width),
        "height": int(height),
        "mode": mode,
        "file_size": int(size),
    }


def extract_exif_metadata(path: Path) -> dict:
    """Extract normalized EXIF, GPS (WGS84 decimal), and camera metadata."""
    meta = {
        "width": None,
        "height": None,
        "lat": None,
        "lon": None,
        "alt": None,
        "camera_make": None,
        "camera_model": None,
        "focal_length": None,
        "captured_at": None,
        "orientation": None,
        "exif_summary": {},
        "has_gps": False,
    }
    try:
        with Image.open(path) as img:
            meta["width"], meta["height"] = img.size
            exif = img.getexif()
            if not exif:
                return meta

            named = {TAGS.get(k, str(k)): v for k, v in exif.items()}
            # Merge Exif sub-IFD (0x8769) for DateTimeOriginal, FocalLength, etc.
            try:
                sub = exif.get_ifd(0x8769)
                if sub:
                    for k, v in sub.items():
                        named.setdefault(TAGS.get(k, str(k)), v)
            except Exception:
                pass

            make = named.get("Make")
            model = named.get("Model")
            meta["camera_make"] = str(make).strip().strip("\x00")[:100] if make else None
            meta["camera_model"] = str(model).strip().strip("\x00")[:100] if model else None
            meta["focal_length"] = _to_float(named.get("FocalLength"))
            dt = named.get("DateTimeOriginal") or named.get("DateTime")
            meta["captured_at"] = str(dt).strip().strip("\x00")[:40] if dt else None
            ori = named.get("Orientation")
            meta["orientation"] = int(ori) if isinstance(ori, int) else None

            # GPS sub-IFD (0x8825)
            gps_raw = None
            try:
                gps_raw = exif.get_ifd(0x8825)
            except Exception:
                gps_raw = named.get("GPSInfo")

            if isinstance(gps_raw, dict) and gps_raw:
                gps = {GPSTAGS.get(k, str(k)): v for k, v in gps_raw.items()}
                lat = dms_to_decimal(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef"))
                lon = dms_to_decimal(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef"))
                if lat is not None and lon is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                    meta["lat"] = lat
                    meta["lon"] = lon
                    meta["has_gps"] = True
                alt = _to_float(gps.get("GPSAltitude"))
                if alt is not None:
                    alt_ref = gps.get("GPSAltitudeRef", 0)
                    if alt_ref in (1, b"\x01"):
                        alt = -alt
                    meta["alt"] = round(alt, 3)

                summary_keys = (
                    "Make", "Model", "LensModel", "FocalLength", "FocalLengthIn35mmFilm",
                    "ExposureTime", "FNumber", "ISOSpeedRatings", "DateTimeOriginal",
                    "Software", "Orientation",
                )
                meta["exif_summary"] = {k: _json_safe(named[k]) for k in summary_keys if k in named}
                meta["exif_summary"]["gps_tags_present"] = sorted(str(k) for k in gps.keys())
            else:
                summary_keys = (
                    "Make", "Model", "FocalLength", "ExposureTime", "FNumber",
                    "ISOSpeedRatings", "DateTimeOriginal", "Software",
                )
                meta["exif_summary"] = {k: _json_safe(named[k]) for k in summary_keys if k in named}
    except Exception as exc:
        meta["exif_summary"] = {"error": str(exc)[:200]}
    return meta


def _compute_laplacian_variance(gray_u8: np.ndarray) -> float:
    """Compute variance of the Laplacian (sharpness proxy)."""
    if CV2_AVAILABLE:
        return float(cv2.Laplacian(gray_u8, cv2.CV_64F).var())
    # Pure NumPy fallback (3x3 discrete Laplacian)
    g = gray_u8.astype(np.float64)
    lap = (
        g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
        - 4.0 * g[1:-1, 1:-1]
    )
    return float(lap.var()) if lap.size else 0.0


def analyze_image_quality(path: Path, max_dim: int = 1024) -> dict:
    """Evaluate real blur, exposure clipping, and contrast on a resized grayscale proxy.

    Note: The composite quality_score (0..100) is a deterministic CV heuristic
    useful for pre-flight triage — it does not guarantee photogrammetric tie points.
    """
    result = {
        "blur_score": None,
        "overexposed_pct": None,
        "underexposed_pct": None,
        "mean_brightness": None,
        "contrast_std": None,
        "exposure_status": "unknown",
        "quality_score": None,
    }
    try:
        with Image.open(path) as img:
            if img.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
                arr = np.asarray(img, dtype=np.float64)
                finite = np.isfinite(arr)
                if not finite.any():
                    return result
                lo, hi = np.percentile(arr[finite], [1, 99])
                scale = (hi - lo) if hi > lo else 1.0
                norm = np.clip((arr - lo) / scale * 255.0, 0, 255).astype(np.uint8)
                gray_img = Image.fromarray(norm, mode="L")
            else:
                gray_img = img.convert("L")

            if max(gray_img.size) > max_dim:
                gray_img.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
            gray = np.asarray(gray_img, dtype=np.uint8)
    except Exception:
        return result

    if gray.size < 16 or min(gray.shape) < 4:
        return result

    blur_var = _compute_laplacian_variance(gray)
    over_pct = float(np.mean(gray >= OVEREXPOSED_THRESHOLD) * 100.0)
    under_pct = float(np.mean(gray <= UNDEREXPOSED_THRESHOLD) * 100.0)
    mean_b = float(np.mean(gray))
    std_b = float(np.std(gray))

    # Deterministic heuristic score (0..100)
    sharp_pts = min(50.0, (blur_var / 250.0) * 50.0)
    clip_penalty = min(35.0, (over_pct + under_pct) * 0.7)
    contrast_pts = min(15.0, (std_b / 55.0) * 15.0)
    score = max(0.0, min(100.0, sharp_pts + (35.0 - clip_penalty) + contrast_pts))

    if over_pct >= EXPOSURE_BAD_PCT:
        status = "overexposed"
    elif under_pct >= EXPOSURE_BAD_PCT:
        status = "underexposed"
    elif blur_var < BLUR_WARN_THRESHOLD:
        status = "blurry"
    elif std_b < 15.0:
        status = "low_contrast"
    else:
        status = "ok"

    result.update({
        "blur_score": round(blur_var, 2),
        "overexposed_pct": round(over_pct, 2),
        "underexposed_pct": round(under_pct, 2),
        "mean_brightness": round(mean_b, 2),
        "contrast_std": round(std_b, 2),
        "exposure_status": status,
        "quality_score": round(score, 1),
    })
    return result


def inspect_image_full(path: Path) -> tuple[bool, str, dict]:
    """Run full Phase 1 validation + hash + EXIF + quality analysis on an image."""
    ok, err, basic = validate_image_file(path)
    if not ok:
        return False, err, {}
    file_hash = sha256_file(path)
    exif = extract_exif_metadata(path)
    quality = analyze_image_quality(path)
    info = {
        **basic,
        "file_hash": file_hash,
        "lat": exif["lat"],
        "lon": exif["lon"],
        "alt": exif["alt"],
        "has_gps": exif["has_gps"],
        "camera_make": exif["camera_make"],
        "camera_model": exif["camera_model"],
        "focal_length": exif["focal_length"],
        "captured_at": exif["captured_at"],
        "exif_json": json.dumps(exif["exif_summary"]),
        **quality,
    }
    return True, "", info

"""Validated OpenDroneMap / NodeODM processing option catalog and presets.

Every option is validated against strict types, enums, and numeric ranges before
being converted into Docker CLI arguments or NodeODM JSON payloads.
"""
import math
from typing import Any

# Authoritative subset of widely supported ODM / NodeODM options
OPTION_SPECS: dict[str, dict[str, Any]] = {
    "feature-quality": {
        "type": "choice",
        "choices": ["lowest", "low", "medium", "high", "ultra"],
        "default": "high",
        "category": "feature_extraction",
        "label": "Feature Extraction Quality",
        "description": "Higher quality extracts more keypoints (slower, higher accuracy).",
    },
    "feature-type": {
        "type": "choice",
        "choices": ["dspsift", "akaze", "hahog", "orb", "sift"],
        "default": "dspsift",
        "category": "feature_extraction",
        "label": "Feature Descriptor",
        "description": "Keypoint extractor algorithm used in SfM matching.",
    },
    "matcher-neighbors": {
        "type": "int",
        "min": 0,
        "max": 50,
        "default": 0,
        "category": "matching",
        "label": "Matcher Neighbors",
        "description": "Match each image with N nearest GPS neighbors (0 = auto).",
    },
    "pc-quality": {
        "type": "choice",
        "choices": ["lowest", "low", "medium", "high", "ultra"],
        "default": "medium",
        "category": "point_cloud",
        "label": "Point Cloud Quality",
        "description": "Controls dense point cloud density and reconstruction time.",
    },
    "pc-filter": {
        "type": "float",
        "min": 0.0,
        "max": 20.0,
        "default": 5.0,
        "category": "point_cloud",
        "label": "Point Cloud Noise Filter (std dev)",
        "description": "Removes outlier noise points (0 disables filtering).",
    },
    "fast-orthophoto": {
        "type": "bool",
        "default": False,
        "category": "orthomosaic",
        "label": "Fast Orthophoto",
        "description": "Skips dense reconstruction and builds orthophoto faster (no dense 3D).",
    },
    "orthophoto-resolution": {
        "type": "float",
        "min": 0.1,
        "max": 50.0,
        "default": 2.0,
        "category": "orthomosaic",
        "label": "Orthomosaic Resolution (cm/pixel)",
        "description": "Target ground sampling distance for orthomosaic export.",
    },
    "dem-resolution": {
        "type": "float",
        "min": 0.5,
        "max": 100.0,
        "default": 5.0,
        "category": "elevation",
        "label": "DEM Resolution (cm/pixel)",
        "description": "Target resolution for DSM and DTM GeoTIFF outputs.",
    },
    "dsm": {
        "type": "bool",
        "default": True,
        "category": "elevation",
        "label": "Generate DSM",
        "description": "Produce Digital Surface Model (buildings, trees, terrain).",
    },
    "dtm": {
        "type": "bool",
        "default": False,
        "category": "elevation",
        "label": "Generate DTM",
        "description": "Produce Digital Terrain Model (ground-filtered bare earth).",
    },
    "mesh-size": {
        "type": "int",
        "min": 10000,
        "max": 1000000,
        "default": 200000,
        "category": "mesh",
        "label": "Maximum Mesh Vertex Count",
        "description": "Higher values keep finer 3D geometry at greater RAM/size cost.",
    },
    "mesh-octree-depth": {
        "type": "int",
        "min": 6,
        "max": 13,
        "default": 11,
        "category": "mesh",
        "label": "Mesh Octree Depth",
        "description": "Poisson surface reconstruction depth.",
    },
    "auto-boundary": {
        "type": "bool",
        "default": True,
        "category": "georeferencing",
        "label": "Automatic Cropping / Boundary",
        "description": "Automatically crop noisy outer edges of the reconstruction.",
    },
    "crop": {
        "type": "float",
        "min": 0.0,
        "max": 50.0,
        "default": 3.0,
        "category": "georeferencing",
        "label": "Crop Buffer (meters)",
        "description": "Buffer margin when cropping outputs (0 disables).",
    },
    "gps-accuracy": {
        "type": "float",
        "min": 0.01,
        "max": 100.0,
        "default": 10.0,
        "category": "georeferencing",
        "label": "GPS Accuracy (meters)",
        "description": "Expected camera GPS error for bundle adjustment weighting.",
    },
    "camera-lens": {
        "type": "choice",
        "choices": ["auto", "perspective", "brown", "fisheye", "fisheye_opencv", "spherical"],
        "default": "auto",
        "category": "camera",
        "label": "Camera Lens Model",
        "description": "Lens distortion model used during camera calibration.",
    },
    "radiometric-calibration": {
        "type": "choice",
        "choices": ["none", "camera", "camera+sun"],
        "default": "none",
        "category": "multispectral",
        "label": "Radiometric Calibration",
        "description": "Apply radiometric correction where camera/panel tags support it.",
    },
    "skip-3dmodel": {
        "type": "bool",
        "default": False,
        "category": "mesh",
        "label": "Skip 3D Textured Model",
        "description": "Skip mesh generation/texturing when only 2D/DEM outputs are needed.",
    },
    "skip-report": {
        "type": "bool",
        "default": False,
        "category": "outputs",
        "label": "Skip PDF Quality Report",
        "description": "Skip ODM's internal quality report generation.",
    },
    "cog": {
        "type": "bool",
        "default": True,
        "category": "outputs",
        "label": "Cloud Optimized GeoTIFF (COG)",
        "description": "Write orthomosaic and DEMs as tiled Cloud Optimized GeoTIFFs.",
    },
    "max-concurrency": {
        "type": "int",
        "min": 1,
        "max": 64,
        "default": 4,
        "category": "performance",
        "label": "Max CPU Threads",
        "description": "Upper limit on worker threads inside ODM.",
    },
    "split": {
        "type": "int",
        "min": 0,
        "max": 100000,
        "default": 0,
        "category": "large_datasets",
        "label": "Split-Merge Submodel Size (images)",
        "description": "Average images per submodel for huge datasets (0 disables; e.g. 200-400 for 500-1000+ photo sets).",
    },
    "split-overlap": {
        "type": "float",
        "min": 0.0,
        "max": 500.0,
        "default": 150.0,
        "category": "large_datasets",
        "label": "Split-Merge Overlap (meters)",
        "description": "Overlap buffer in meters between split-merge submodels.",
    },
    "sfm-algorithm": {
        "type": "choice",
        "choices": ["incremental", "triangulation", "planar"],
        "default": "incremental",
        "category": "feature_extraction",
        "label": "SfM Algorithm",
        "description": "Structure-from-Motion solver (planar works well for flat terrain; triangulation for very large nadir sets).",
    },
    "auto-boundary-distance": {
        "type": "float",
        "min": 0.0,
        "max": 500.0,
        "default": 0.0,
        "category": "georeferencing",
        "label": "Auto-Boundary Distance (m)",
        "description": "Distance from camera positions for auto-boundary cropping (0 = auto).",
    },
    "orthophoto-kmz": {
        "type": "bool",
        "default": False,
        "category": "outputs",
        "label": "Export Orthomosaic KMZ",
        "description": "Generate Google Earth KMZ overlay alongside GeoTIFF.",
    },
    "tiles": {
        "type": "bool",
        "default": False,
        "category": "outputs",
        "label": "Generate ODM Map Tiles",
        "description": "Ask ODM/NodeODM to also render static map tiles.",
    },
    "3d-tiles": {
        "type": "bool",
        "default": False,
        "category": "mesh",
        "label": "Generate 3D Tiles (Cesium)",
        "description": "Export OGC 3D Tiles pyramid where supported by ODM 3.5+.",
    },
    "texturing-skip-global-seam-leveling": {
        "type": "bool",
        "default": False,
        "category": "performance",
        "label": "Skip Global Seam Leveling (Low RAM)",
        "description": "Reduces peak RAM during orthophoto/mesh texturing on lower-memory workstations.",
    },
}

PRESETS: dict[str, dict[str, Any]] = {
    "low_memory": {
        "label": "Low Memory",
        "description": "Hardware-aware preset for 8-16 GB RAM workstations. Preserves original uploaded images and keeps requested DSM/DTM outputs while lowering concurrency and seam-leveling peak RAM.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "medium",
            "pc-quality": "low",
            "orthophoto-resolution": 5.0,
            "dem-resolution": 10.0,
            "dsm": True,
            "dtm": True,
            "mesh-size": 100000,
            "skip-3dmodel": False,
            "texturing-skip-global-seam-leveling": True,
            "auto-boundary": True,
            "cog": True,
            "max-concurrency": 4,
        },
    },
    "fast": {
        "label": "Fast Processing",
        "description": "Quick orthomosaic preview with reduced resolution. Ideal for field checks.",
        "options": {
            "fast-orthophoto": True,
            "feature-quality": "low",
            "pc-quality": "low",
            "orthophoto-resolution": 5.0,
            "dem-resolution": 10.0,
            "dsm": False,
            "dtm": False,
            "skip-3dmodel": True,
            "auto-boundary": True,
            "cog": True,
        },
    },
    "recommended_daily": {
        "label": "Recommended Daily (Balanced, 8 Threads)",
        "description": "Benchmark-selected daily profile for i7-14700 / 64 GB RAM (48 GB WSL2). Uses max-concurrency=8 with full orthomosaic, DSM, DTM, and 3D mesh at zero swap.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "high",
            "pc-quality": "medium",
            "orthophoto-resolution": 2.0,
            "dem-resolution": 5.0,
            "dsm": True,
            "dtm": True,
            "mesh-size": 200000,
            "skip-3dmodel": False,
            "auto-boundary": True,
            "cog": True,
            "max-concurrency": 8,
        },
    },
    "standard": {
        "label": "Standard Mapping",
        "description": "Balanced orthomosaic, DSM, and textured model for general drone mapping.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "high",
            "pc-quality": "medium",
            "orthophoto-resolution": 2.0,
            "dem-resolution": 5.0,
            "dsm": True,
            "dtm": False,
            "skip-3dmodel": False,
            "auto-boundary": True,
            "cog": True,
        },
    },
    "high_accuracy": {
        "label": "High Accuracy Survey",
        "description": "High feature quality with DSM + DTM generation and tight GPS weighting.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "ultra",
            "pc-quality": "high",
            "orthophoto-resolution": 1.0,
            "dem-resolution": 2.0,
            "dsm": True,
            "dtm": True,
            "pc-filter": 3.0,
            "auto-boundary": True,
            "cog": True,
        },
    },
    "high_resolution": {
        "label": "High Resolution Mapping",
        "description": "Sharp 1 cm/px orthomosaic and dense DSM for inspection and detail mapping.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "high",
            "pc-quality": "high",
            "orthophoto-resolution": 1.0,
            "dem-resolution": 2.5,
            "dsm": True,
            "dtm": True,
            "auto-boundary": True,
            "cog": True,
        },
    },
    "3d_reconstruction": {
        "label": "3D Reconstruction",
        "description": "Prioritizes dense point cloud and high-detail textured 3D mesh.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "high",
            "pc-quality": "high",
            "mesh-size": 400000,
            "mesh-octree-depth": 12,
            "dsm": True,
            "dtm": False,
            "skip-3dmodel": False,
            "orthophoto-resolution": 2.0,
            "dem-resolution": 5.0,
            "cog": True,
        },
    },
    "agricultural": {
        "label": "Agricultural Mapping",
        "description": "Optimized for flat crop fields with DSM/DTM and optional radiometric calibration.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "medium",
            "pc-quality": "medium",
            "orthophoto-resolution": 3.0,
            "dem-resolution": 8.0,
            "dsm": True,
            "dtm": True,
            "skip-3dmodel": True,
            "auto-boundary": True,
            "radiometric-calibration": "none",
            "cog": True,
        },
    },
    "large_dataset": {
        "label": "Large Dataset (Split-Merge)",
        "description": "Splits 500-1,000+ photo surveys into overlapping submodels to avoid out-of-memory failures.",
        "options": {
            "fast-orthophoto": False,
            "feature-quality": "medium",
            "pc-quality": "medium",
            "sfm-algorithm": "incremental",
            "split": 200,
            "split-overlap": 150.0,
            "orthophoto-resolution": 3.0,
            "dem-resolution": 6.0,
            "dsm": True,
            "dtm": False,
            "auto-boundary": True,
            "cog": True,
        },
    },
    "custom": {
        "label": "Custom Processing",
        "description": "Manually configure all validated ODM/NodeODM processing options.",
        "options": {},
    },
}


def _coerce_option(name: str, value: Any, spec: dict[str, Any]):
    opt_type = spec["type"]
    if opt_type == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("true", "1", "yes", "on"):
                return True
            if low in ("false", "0", "no", "off", ""):
                return False
        raise ValueError(f"Option '{name}' must be a boolean.")
    if opt_type == "int":
        if isinstance(value, bool):
            raise ValueError(f"Option '{name}' must be an integer.")
        try:
            iv = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"Option '{name}' must be an integer.")
        if iv < spec["min"] or iv > spec["max"]:
            raise ValueError(f"Option '{name}' must be between {spec['min']} and {spec['max']}.")
        return iv
    if opt_type == "float":
        if isinstance(value, bool):
            raise ValueError(f"Option '{name}' must be a number.")
        try:
            fv = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Option '{name}' must be a number.")
        if not math.isfinite(fv) or fv < spec["min"] or fv > spec["max"]:
            raise ValueError(f"Option '{name}' must be between {spec['min']} and {spec['max']}.")
        return round(fv, 4)
    if opt_type == "choice":
        sv = str(value).strip().lower()
        if sv not in spec["choices"]:
            raise ValueError(
                f"Option '{name}' must be one of: {', '.join(spec['choices'])}."
            )
        return sv
    raise ValueError(f"Unsupported option type for '{name}'.")


def validate_and_build_options(
    preset: str = "standard",
    custom_options: dict[str, Any] | None = None,
    supported_keys: set[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate preset + overrides against OPTION_SPECS (and optional node-supported keys)."""
    preset_key = (preset or "standard").strip().lower()
    if preset_key not in PRESETS:
        raise ValueError(f"Unknown processing preset '{preset}'.")

    merged: dict[str, Any] = dict(PRESETS[preset_key]["options"])
    if custom_options:
        if not isinstance(custom_options, dict):
            raise ValueError("Processing options must be an object/dict.")
        for key, val in custom_options.items():
            if val is None or val == "":
                continue
            merged[str(key).strip()] = val

    validated: dict[str, Any] = {}
    for key, raw_val in merged.items():
        if key not in OPTION_SPECS:
            raise ValueError(f"Unsupported or unknown ODM option: '{key}'.")
        if supported_keys is not None and key not in supported_keys:
            raise ValueError(f"Option '{key}' is not supported by the selected processing node.")
        validated[key] = _coerce_option(key, raw_val, OPTION_SPECS[key])

    return preset_key, validated


def options_to_cli_args(options: dict[str, Any]) -> list[str]:
    """Convert validated options into safe argv list for Docker ODM (never uses shell=True)."""
    args: list[str] = []
    for key, val in options.items():
        if key not in OPTION_SPECS:
            continue
        spec = OPTION_SPECS[key]
        if spec["type"] == "bool":
            if val:
                args.append(f"--{key}")
        else:
            args.extend([f"--{key}", str(val)])
    return args


def options_to_nodeodm_json(options: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert validated options into NodeODM API options array."""
    payload = []
    for key, val in options.items():
        if key not in OPTION_SPECS:
            continue
        payload.append({"name": key, "value": val})
    return payload


def public_catalog() -> dict[str, Any]:
    """Return frontend-friendly catalog of presets and option metadata."""
    return {
        "presets": [
            {
                "id": pid,
                "label": meta["label"],
                "description": meta["description"],
                "options": meta["options"],
            }
            for pid, meta in PRESETS.items()
        ],
        "options": OPTION_SPECS,
    }

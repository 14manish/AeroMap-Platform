# AeroMap Platform — AI Feature Detection User Guide

**Workspace:** `/ai/<project_id>` (sidebar: **AI Intelligence**)  
**Modes:** Building Detection · Road Detection · Vegetation Detection · Image Audit · DEM Stockpile · Change Clusters · Grounded AI Assistant

---

## 1. Prerequisites
- A project with at least one georeferenced **RGB Orthomosaic GeoTIFF** (produced by ODM/NodeODM or imported via `/project/<id>` → `Assets & Elevation`).
- Wait for any active photogrammetry job to finish before running AI detection on a 16 GB workstation (AeroMap blocks heavy simultaneous inference with HTTP `409` to protect RAM).

## 2. Running Detection (3 Independent Tools)

### 1. Building Detection *(Red overlay)*
1. Select **`vegetation_openearthmap_unet.onnx (MIT)`** *(recommended — multi-class aerial, verified on drone orthomosaics)* or `building_segformer_b0_spacenet.onnx (MIT)` *(best for dense urban satellite tiles similar to SpaceNet 2 Paris)*.
2. Choose your project's Orthomosaic and set **Confidence Threshold** (default `0.50`; `0.30–0.45` works well for rural/isolated structures).
3. Click **Start Building Detection**.
4. Outputs: exact georeferenced footprint polygons, **building count**, **total building area (`m²`)**, mean confidence, overlay map, and `GeoJSON` / `SHP` exports.

### 2. Road Detection *(Blue overlay)*
1. Select **`vegetation_openearthmap_unet.onnx (MIT)`** *(recommended — detects highways, aisles, and paved/gravel paths)* or `road_unet_massachusetts_256.onnx (MIT)`.
2. Choose threshold (`0.35–0.50`) and click **Start Road Detection**.
3. Outputs: road mask polygons, **road area (`m²`)**, estimated **thinned centerline length (`m`)**, mean confidence, and GIS exports.

### 3. Vegetation Detection *(Green overlay)*
1. Select **`vegetation_openearthmap_unet.onnx (MIT)`** *(semantic tree/grass/agriculture classes)* or **`ExG RGB Greenness Index`** *(ultra-fast deterministic formula, no model weights needed)*.
2. Click **Start Vegetation Detection**.
3. Outputs: vegetation polygons, **vegetation area (`m²`)**, and **vegetation coverage %** relative to valid non-nodata orthomosaic area.
> **Important Scientific Note:** RGB/land-cover vegetation detection measures **visible green/canopy cover only**. It is **strictly NOT equivalent to calibrated near-infrared NDVI** crop health analysis (use `/multispectral/<id>` with calibrated NIR bands for true NDVI/NDRE).

## 3. Viewing, Reviewing & Exporting Results
- Toggle **Buildings**, **Roads**, and **Vegetation** checkboxes on the **AI Detection Overlay Map** (100% offline vendored Leaflet).
- In **Analysis History, Exports & Human Review**, click **Approve** or **Reject** after visual inspection.
- Download vector polygons as **`GeoJSON`** or **`SHP`** (ZIP) — or call `/api/projects/<pid>/ai/analyses/<aid>/export/<fmt>` for `geojson`, `kml`, `kmz`, `dxf`, `shp`, or `csv`.

## 4. Uploading Additional Custom `.onnx` Models
Use **Upload & Validate `.onnx` Model** at the top of `/ai`. AeroMap validates the graph using `onnxruntime.InferenceSession` before saving it into `storage/models/`. Only install models with verified usage permissions.

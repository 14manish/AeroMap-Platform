# AeroMap Platform V1.0 — Operator User Manual

**Audience:** Survey Engineers, Drone Pilots, GIS Analysts  
**Access:** `http://<server-ip>:8080` (or `https://aeromap.wingspann.local` once LAN TLS is active)

---

## 1. Getting Started & Projects
1. **Login:** Sign in with your Wingspann account (`viewer`, `drone_pilot`, `gis_analyst`, `survey_engineer`, `admin`, or `super_admin`).
2. **Overview Dashboard (`/dashboard`):** View project counts, active/failed jobs, surveyed area, processing nodes, live drone status, and **live Server Hardware Resources** (RAM, swap, CPU, active jobs, disk, GPU).
3. **Create a Project (`/projects`):** Enter Project Name, Client, Location, Survey Date, Drone Model, Camera Info, and CRS (default `EPSG:4326`). You can archive, duplicate, or share projects within your organization.

## 2. Uploading Drone Imagery (`/project/<id>` → `Images & GPS`)
1. Drag and drop images or select an entire flight folder (JPEG, PNG, TIFF).
2. Uploads use **resumable 4 MB chunks**, SHA-256 duplicate detection, magic-byte validation, EXIF GPS extraction, and CV blur/exposure scoring.
3. Click **Retry Failed** if any chunk fails, then reload to view thumbnails and the **Pre-Processing GPS Footprint Map**.

## 3. Photogrammetry Processing (`/project/<id>` → `Photogrammetry` & `/processing`)
1. Review the **Resource Estimate (calibrated)** panel showing estimated peak RAM+swap, disk, duration, and recommended preset (**Apply Recommended** button). *Original images are never resized or discarded.*
2. Choose a preset (`Fast`, `Standard Mapping`, `High Accuracy`, `High Resolution`, `3D Reconstruction`, `Agricultural`, `Low Memory`, `Large Dataset (Split-Merge)`, or `Custom`) and an **online** processing node (`Configured NodeODM`).
3. Click **Queue Processing Task**. Track real engine stages, logs, progress, cancel, or retry from **Tasks & Logs** or `/processing`.
4. All outputs register automatically under **Assets & Elevation** (`Orthomosaic`, `DSM`, `DTM`, hillshades, `Dense Point Cloud`, `3D Textured Mesh`, `Quality Report PDF`, `Camera Positions GeoJSON`).

## 4. 2D GIS Mapping Workspace (`/map-viewer/<id>`)
- **Base Layers:** Switch between `None (Orthomosaic Only)`, installed **Offline MBTiles**, or optional online Satellite/Streets. Import `.mbtiles` files directly from the left panel.
- **Overlays:** Adjust opacity slider, toggle Image GPS Footprints, Contours, DEM derivatives (Hillshade, Slope, Aspect, Roughness, Elevation Class), or import GeoJSON/KML/KMZ vectors.
- **Survey Tools (Right Panel):** `Area`, `Distance`, `Height Diff`, `Profile` (collapsible SVG chart + CSV export), `Volume` (best-fit plane, lowest point, mean boundary, or custom elevation), `Elevation` spot lookup, and `Annotation` — all server-verified in WGS84/UTM.
- **Export:** Download measurements in `GEOJSON`, `KML`, `KMZ`, `DXF`, `SHP`, or `CSV`.

## 5. Terrain Analysis (`/terrain/<id>`)
Inspect real DEM min/max/mean/median/std statistics and generate configurable contour intervals (`0.5–10 m`) saved to the map workspace.

## 6. 3D Models (`/3d-models/<id>`) & Point Clouds (`/point-clouds/<id>`)
- **3D Models:** View real reconstructed photogrammetric meshes (`.obj`/`.ply`/uncompressed `.glb`). Switch between **Shaded**, **Wireframe**, and **Normals**. Orbit (left drag), Pan (right drag/Shift), Zoom (wheel), Fullscreen, or export `GLB/OBJ/PLY`. *(Note: Draco-compressed GLBs display a friendly fallback notice.)*
- **Point Clouds:** Stream `.laz`/`.las`/`.ply`/`.xyz` with density budgets (`10k–200k` pts), **RGB / Elevation / Class / Intensity** coloring, Z-slice clipping, and double-click **3D coordinate & distance/ΔZ measurement**.
- *Note: Live drone 3D trajectory is separate under **3D Flight Path** (`/3d-viewer`).*

## 7. Survey Accuracy, Comparison & Reports
- **GCP & Accuracy (`/gcp/<id>`):** Add manual GCPs or import CSV / ODM `gcp_list.txt`. Mark independent checkpoints to compute honest RMSE & ASPRS NSSDA 95% accuracy.
- **Compare Surveys (`/compare/<id>`):** Compare aligned DSM/DTM rasters from two dates with an interactive swipe slider, cut/fill/net volume diff, and changed area statistics.
- **Reports (`/reports/<id>`):** Generate customizable branded HTML/PDF survey reports with company logo, metadata, measurements, GCP RMSE, comparisons, limitations, and signature block.

## 8. AI Intelligence (`/ai/<id>`)
- Run **Image Quality & Coverage Audit**, **DEM Stockpile Detector**, or **Aligned Change Clusters** — all with human **Approve / Reject** review.
- Ask the **Grounded AI Survey Assistant** factual questions (area, elevation, stockpile volume, flagged images); replies cite verified database records only.
- Upload license-cleared `.onnx` weights in the Model Registry to enable single-image or tiled GeoTIFF ML inference.

## 9. Multispectral (`/multispectral/<id>`), Thermal (`/thermal/<id>`) & Live Drone (`/live`)
- **Multispectral:** Generate `NDVI`, `NDRE`, `GNDVI`, `SAVI`, `VARI` GeoTIFFs (*NIR/RedEdge indices are strictly blocked on RGB-only data*).
- **Thermal:** Inspect thermal GeoTIFFs & hotspots (*°C values require explicit radiometric calibration*).
- **Live Drone:** Connect Simulator, MAVLink (Serial/UDP), HTTP Push (revocable `am_*` tokens), or Browser GPS; save persistent flight logs and expose read-only `/api/gcs/v1/status`.

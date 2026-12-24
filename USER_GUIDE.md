# AeroMap AI — User Guide

## Getting Started
1. Start the server (`python app.py` or `docker compose up -d --build`).
2. Open `/signup` — the **first account created** becomes **`super_admin`** (can manage users, roles, organizations, and global settings).
3. Switch between **Light** and **Dark** themes or collapse the sidebar from the topbar.

## Typical Drone Survey Workflow
1. **Create a Project** (`/projects`): Enter project name, client, location, survey date, drone model, camera info, and CRS.
2. **Upload Drone Imagery** (`/project/<id>` → **Images & GPS**): Drag-and-drop images or select an entire flight folder. Transfers use resumable 4 MB chunks with automatic retry, SHA-256 duplicate warnings, EXIF WGS84 GPS extraction, blur/exposure scoring, and a pre-processing GPS map.
3. **Run Photogrammetry** (`/project/<id>` → **Photogrammetry** or `/processing`): Choose one of 7 validated presets (`Fast Processing`, `Standard Mapping`, `High Accuracy Survey`, `High Resolution Mapping`, `3D Reconstruction`, `Agricultural Mapping`, `Custom Processing`), pick Local Docker ODM or a remote **NodeODM** node (e.g. `http://127.0.0.1:3001`), and queue the job. Inspect real engine stage updates and live logs under **Tasks & Logs**.
4. **Analyze in 2D Mapping Workspace** (`/map-viewer/<id>`): Toggle orthomosaic, DSM/DTM, hillshade, slope/aspect/roughness overlays, contours, image GPS points, and imported GeoJSON/KML/KMZ layers. Measure server-verified **Area**, **Distance**, **Height Diff**, **Volume (cut/fill)**, **Elevation Profile** (interactive SVG chart linked to map cursor), or add **Annotations**. Export to GeoJSON, KML, KMZ, DXF, SHP, CSV, XLSX, or PDF.
5. **Terrain Analysis** (`/terrain/<id>`): Inspect real elevation/slope/roughness stats, render derivative PNG overlays, and extract contours (0.5, 1, 2, 5, 10 m, or custom).
6. **3D Reconstruction & Point Clouds:**
   - `/3d-models/<id>` — Offline WebGL mesh viewer (`Shaded`, `Wireframe`, `Normals`) for OBJ/PLY/GLB/GLTF + conversions.
   - `/point-clouds/<id>` — Offline WebGL GPU point cloud viewer (`RGB`, `Elevation`, `ASPRS Class`), Z-clipping, density control, LAS/LAZ/PLY/XYZ import, double-click 3D coordinate & ΔZ measurement.
   - `/3d-viewer` — Separate **Live Drone 3D Flight Path** viewer.
7. **GCP & Accuracy Assessment** (`/gcp/<id>`): Add or import CSV / ODM `gcp_list.txt` points, separate **GCPs** vs **Independent Checkpoints**, evaluate Z residuals against your DEM, review RMSE & NSSDA 95% accuracy tiers, and export `gcp_list.txt`.
8. **Compare Surveys** (`/compare/<id>`): Align two DSM/DTM surveys in the same CRS/grid, compute elevation/volume changes and changed area %, and inspect via the **interactive swipe slider**.
9. **Generate Reports** (`/reports/<id>`): Customize company branding, logo, remarks, limitations, and signatures. Preview/print to PDF in-browser or download native ReportLab PDF.
10. **AI Intelligence** (`/ai/<id>`): Audit image quality & GPS spacing coverage, detect stockpiles/mounds & change clusters from DEMs (with Approve/Reject human review), upload/run `.onnx` models, and ask questions of the strictly database-grounded **AI Survey Assistant**.
11. **Multispectral & Thermal** (`/multispectral/<id>`, `/thermal/<id>`): Compute `NDVI`, `NDRE`, `GNDVI`, `SAVI` (only when real NIR/RedEdge bands exist!) or `VARI` (RGB), and analyze thermal GeoTIFFs (quantitative °C strictly guarded by radiometric calibration).
12. **Live Drone Monitoring** (`/live`): Connect Simulator, MAVLink (`udpin:0.0.0.0:14550`, `tcp:...`, `COMx,baud`), Browser GPS, or HTTP push (with revocable `am_*` API tokens). Monitor live alerts (connection loss, low battery), save persistent flight logs, and integrate via read-only `/api/gcs/v1/status`.
13. **Administration & Settings** (`/admin`, `/settings`): Manage 7 RBAC roles, organizations, storage quotas, audit logs, platform defaults, and notifications.

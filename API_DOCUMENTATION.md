# AeroMap AI — REST API Documentation

All mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) require a valid session cookie and **`X-CSRF-Token`** header (or `csrf_token` form field), except token-authenticated `/api/drone/push`.  
Cross-user ownership checks enforce `404` on unauthorized project/asset access and `403` on admin-only routes.

---

## 1. System & Health
- `GET /api/health` *(public)* — DB status, `schema_version`, storage backend health, queue snapshot (no secrets).
- `GET /api/system/status` — Detailed CPU count, storage health, installed library capability matrix, roles.
- `GET /api/formats` — Centralized GIS vector/raster/report format support matrix.
- `GET /api/geo/utm?lat=&lon=` — Auto-UTM EPSG code, Easting, Northing.

## 2. Projects & Images
- `POST /api/uploads/init` — Initialize chunked resumable upload session (`project_id`, `filename`, `total_size`, `total_chunks`).
- `POST /api/uploads/chunk` — Upload chunk (`session_id`, `chunk_index`, `chunk` file).
- `POST /api/uploads/complete` — Assemble chunks, validate magic bytes/header, compute SHA-256 duplicate flag, extract EXIF GPS & CV quality metrics.
- `GET /api/uploads/status/<session_id>` — Resume status & received chunk indices.
- `GET /api/projects/<pid>/images` — List images with EXIF GPS, camera, dimensions, quality, duplicate flags.
- `GET /api/projects/<pid>/images/geojson` — GeoJSON `FeatureCollection` of geotagged image footprints + bounds.
- `GET /media/uploads/<pid>/<filename>` — Authenticated private image serving.
- `GET /media/ortho-tiles/<pid>/<z>/<x>/<y>.png` — Authenticated legacy orthomosaic tiles.
- `GET /media/tiles/<pid>/<task_id>/<layer>/<z>/<x>/<y>.png` — Authenticated task raster tiles (`orthomosaic`, `dsm`, `dtm`, `dsm_hillshade`, `dtm_hillshade`).
- `GET /api/assets/<aid>/download` — Authenticated asset download.
- `GET /api/projects/<pid>/assets` — List registered project assets.

## 3. Photogrammetry Processing & Nodes
- `GET /api/processing/presets` — 7 validated presets + `OPTION_SPECS`.
- `GET /api/processing/capabilities` — Libraries, Docker ODM probe, queue status.
- `GET /api/projects/<pid>/tasks` / `POST /api/projects/<pid>/tasks` — List or queue ODM/NodeODM task.
- `GET /api/tasks/<tid>` — Task status, real stage, nullable `progress_pct` (never fabricated).
- `GET /api/tasks/<tid>/logs?after_id=0&limit=200` — Incremental live log polling.
- `POST /api/tasks/<tid>/cancel` / `POST /api/tasks/<tid>/retry` — Cancel or retry task.
- `GET /api/nodes` / `POST /api/nodes` / `POST /api/nodes/<nid>/check` / `DELETE /api/nodes/<nid>` — Manage Docker ODM & NodeODM nodes.

## 4. GIS, Measurements, Terrain & Contours
- `POST /save-measurement/<pid>` — Save WGS84 server-verified polygon area (ignores client area).
- `GET /api/measurements/<pid>` — List saved measurements.
- `POST /api/projects/<pid>/measurements` — Save typed measurement (`area`, `distance`, `height`, `volume`).
- `PATCH /api/measurements/<pid>/<mid>` / `DELETE /api/measurements/<pid>/<mid>` — Rename, notes, coordinates, delete.
- `GET /api/projects/<pid>/measurements/export/<fmt>` — Export (`geojson`, `kml`, `kmz`, `dxf`, `shp`, `csv`, `xlsx`, `pdf`).
- `GET /api/projects/<pid>/dems` — List DSM/DTM assets.
- `POST /api/projects/<pid>/import-dem` — Validate & import external DSM/DTM GeoTIFF (generates stats + XYZ/hillshade tiles via `rasterio`).
- `GET /api/projects/<pid>/terrain/summary/<asset_id>` — Real DEM elevation/slope/roughness stats.
- `GET /api/projects/<pid>/terrain/overlay/<asset_id>/<product>` — RGBA PNG overlay (`slope`, `aspect`, `hillshade`, `roughness`, `elevation_class`).
- `POST /api/projects/<pid>/terrain/elevation` — Bilinear elevation lookup at `(lat, lon)`.
- `POST /api/projects/<pid>/terrain/height` — 2-point height/elevation diff & slope %.
- `POST /api/projects/<pid>/terrain/profile[?format=csv]` — Elevation transect profile + 3D terrain distance.
- `POST /api/projects/<pid>/terrain/volume` — Cut/fill/net volume (`plane`, `lowest_point`, `mean_boundary`, `best_fit_plane`).
- `GET/POST /api/projects/<pid>/terrain/contours` — List or generate marching-squares contours.
- `GET /api/projects/<pid>/terrain/contours/<cid>/export/<fmt>` — Export contours (`geojson`, `kml`, `kmz`, `dxf`, `shp`, `csv`).
- `GET/POST /api/projects/<pid>/annotations` / `DELETE .../<aid>` — Map annotations CRUD.
- `GET/POST /api/projects/<pid>/gis-layers` / `DELETE .../<lid>` / `GET .../<lid>/export/<fmt>` — Import GeoJSON/KML/KMZ & export.

## 5. 3D Models & Point Clouds
- `GET /api/projects/<pid>/meshes` / `POST .../meshes/import`
- `GET /api/projects/<pid>/meshes/<aid>/stats` / `.../data` / `.../preview` (GLB) / `.../export/<obj|ply|glb>`
- `GET /api/projects/<pid>/pointclouds` / `POST .../pointclouds/import`
- `GET /api/projects/<pid>/pointclouds/<aid>/stats` / `.../export/<ply|xyz>`
- `GET /api/projects/<pid>/pointclouds/<aid>/stream?max_points=50000&format=bin|json[&minx=&miny=&minz=&maxx=&maxy=&maxz=]` — Streams compact **`AMPC`** binary or JSON points (supports compressed `.laz` via `laspy[lazrs]`).

## 6. GCP, Survey Comparisons & Branded Reports
- `GET/POST /api/projects/<pid>/gcp`, `PATCH/DELETE .../<gid>`
- `POST /api/projects/<pid>/gcp/import` — Import CSV or ODM `gcp_list.txt`.
- `POST /api/projects/<pid>/gcp/check-dem` — Compute real vertical residuals vs project DEM.
- `GET /api/projects/<pid>/gcp/accuracy` — Horizontal/vertical/3D RMSE & NSSDA 95% + verification tier.
- `GET /api/projects/<pid>/gcp/export/<odm_txt|csv|geojson>`
- `GET/POST /api/projects/<pid>/comparisons`, `GET .../<cid>/overlay`, `DELETE .../<cid>`
- `GET/POST /api/projects/<pid>/reports`, `GET .../<rid>/preview`, `GET .../<rid>/pdf`, `DELETE .../<rid>`

## 7. AI Intelligence & ONNX Model Registry
- `GET /api/ai/capabilities`
- `GET /api/ai/models`, `POST /api/ai/models/upload`, `DELETE /api/ai/models/<name>`
- `GET /api/projects/<pid>/ai/analyses`, `PATCH .../<aid>/review` (`approved`|`rejected`|`pending`)
- `POST /api/projects/<pid>/ai/image-audit`
- `POST /api/projects/<pid>/ai/detect-stockpiles`
- `POST /api/projects/<pid>/ai/detect-changes`
- `POST /api/projects/<pid>/ai/detect-ml` (real CPU ONNX inference)
- `GET/POST /api/projects/<pid>/ai/assistant` (strictly database-grounded Q&A with cited sources)

## 8. Multispectral, Thermal & Live Drone / GCS
- `GET/POST /api/projects/<pid>/spectral`, `GET .../<sid>/overlay`, `GET .../<sid>/geotiff` (`ndvi`, `ndre`, `gndvi`, `savi`, `vari`)
- `GET/POST /api/projects/<pid>/thermal`, `GET .../<tid>/overlay`, `GET .../<tid>/geotiff`
- `POST /api/drone/connect`, `POST /api/drone/disconnect`, `GET /api/drone/telemetry?since=0`, `GET /api/drone/track.geojson`
- `POST /api/drone/push` *(session or `X-Drone-Token` / `Bearer` — CSRF exempt)*
- `GET /api/gcs/v1/status` *(read-only GCS API)*
- `GET /api/drone/flights`, `POST /api/drone/flights/save`, `GET /api/drone/flights/<fid>/geojson`
- `GET/POST /api/drone/tokens`, `DELETE /api/drone/tokens/<tid>`

## 9. Administration, Settings & Notifications
- `GET/POST /api/admin/users`, `PATCH /api/admin/users/<uid>` *(admin/super_admin)*
- `GET/POST /api/admin/organizations` *(admin/super_admin)*
- `GET /api/admin/audit-logs` *(admin/super_admin)*
- `GET/POST /api/settings` *(write requires admin)*
- `GET /api/notifications`, `POST /api/notifications/<nid>/read`

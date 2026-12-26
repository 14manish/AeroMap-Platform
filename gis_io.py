"""Centralized GIS vector import & export manager.

Supports native pure-Python exports (no external binaries required):
- GeoJSON (RFC 7946)
- KML 2.2 & KMZ
- DXF (AutoCAD-compatible ASCII entities with Z elevations)
- ESRI Shapefile ZIP (.shp + .shx + .dbf + .prj)
- CSV

And safe imports:
- GeoJSON
- KML / KMZ

Optional exports (XLSX via openpyxl, PDF via reportlab) report honest availability.
"""
import csv
import io
import json
import struct
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from raster_processor import capabilities

WGS84_PRJ = (
    'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],'
    'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]'
)


def supported_formats() -> dict:
    caps = capabilities()
    return {
        "vector_export": {
            "geojson": {"status": "native", "mime": "application/geo+json", "ext": ".geojson"},
            "kml": {"status": "native", "mime": "application/vnd.google-earth.kml+xml", "ext": ".kml"},
            "kmz": {"status": "native", "mime": "application/vnd.google-earth.kmz", "ext": ".kmz"},
            "dxf": {"status": "native", "mime": "application/dxf", "ext": ".dxf"},
            "shp": {"status": "native", "mime": "application/zip", "ext": "_shp.zip"},
            "csv": {"status": "native", "mime": "text/csv", "ext": ".csv"},
            "gpkg": {"status": "planned", "note": "Requires fiona/GDAL (Phase 5 container)"},
        },
        "vector_import": {
            "geojson": {"status": "native"},
            "kml": {"status": "native"},
            "kmz": {"status": "native"},
        },
        "raster": {
            "geotiff": {"status": "native" if caps["rasterio"] else "limited_fallback", "note": "Full support via rasterio; uncompressed single-band DEM fallback active."},
            "cog": {"status": "requires_dependency" if not caps["rasterio"] else "driver_dependent", "note": "Requires rasterio/GDAL COG driver."},
            "png": {"status": "native"},
            "jpeg": {"status": "native"},
        },
        "reports": {
            "xlsx": {"status": "native" if caps["openpyxl"] else "requires_dependency", "package": "openpyxl"},
            "pdf": {"status": "native" if caps["reportlab"] else "requires_dependency", "package": "reportlab"},
        },
    }


def _normalize_fc(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("GeoJSON must be an object.")
    t = data.get("type")
    if t == "FeatureCollection":
        feats = data.get("features")
        if not isinstance(feats, list):
            raise ValueError("FeatureCollection must have a 'features' list.")
        return {"type": "FeatureCollection", "features": feats}
    if t == "Feature":
        return {"type": "FeatureCollection", "features": [data]}
    if t in ("Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon"):
        return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": data}]}
    raise ValueError(f"Unsupported GeoJSON type: {t}")


# ============================================================ Exports
def export_geojson_bytes(fc: dict) -> bytes:
    return json.dumps(_normalize_fc(fc), indent=2, default=str).encode("utf-8")


def export_kml_bytes(fc: dict, document_name: str = "AeroMap AI Export") -> bytes:
    fc = _normalize_fc(fc)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<kml xmlns="http://www.opengis.net/kml/2.2">',
        "<Document>",
        f"<name>{xml_escape(document_name)}</name>",
    ]
    for idx, feat in enumerate(fc["features"], 1):
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        name = str(props.get("name") or props.get("plot_name") or props.get("label") or f"Feature {idx}")
        desc = "\n".join(f"{k}: {v}" for k, v in props.items() if v is not None)
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if not coords:
            continue
        parts.append("<Placemark>")
        parts.append(f"<name>{xml_escape(name)}</name>")
        if desc:
            parts.append(f"<description>{xml_escape(desc)}</description>")

        def fmt_pt(c):
            return f"{c[0]},{c[1]},{c[2] if len(c) > 2 else 0}"

        if gtype == "Point":
            parts.append(f"<Point><coordinates>{fmt_pt(coords)}</coordinates></Point>")
        elif gtype == "LineString":
            cstr = " ".join(fmt_pt(c) for c in coords)
            parts.append(f"<LineString><altitudeMode>clampToGround</altitudeMode><coordinates>{cstr}</coordinates></LineString>")
        elif gtype == "Polygon" and coords:
            outer = " ".join(fmt_pt(c) for c in coords[0])
            parts.append(
                "<Polygon><outerBoundaryIs><LinearRing>"
                f"<coordinates>{outer}</coordinates>"
                "</LinearRing></outerBoundaryIs></Polygon>"
            )
        parts.append("</Placemark>")
    parts.extend(["</Document>", "</kml>"])
    return "\n".join(parts).encode("utf-8")


def export_kmz_bytes(fc: dict, document_name: str = "AeroMap AI Export") -> bytes:
    kml = export_kml_bytes(fc, document_name=document_name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("doc.kml", kml)
    return buf.getvalue()


def export_dxf_bytes(fc: dict) -> bytes:
    """Export FeatureCollection as ASCII AutoCAD DXF (layers, POINT, POLYLINE/LWPOLYLINE with Z)."""
    fc = _normalize_fc(fc)
    lines = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for feat in fc["features"]:
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        layer = "CONTOUR_MAJOR" if props.get("is_major") else ("CONTOUR" if "elevation" in props else "AEROMAP")
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if not coords:
            continue
        if gtype == "Point":
            x, y = float(coords[0]), float(coords[1])
            z = float(coords[2]) if len(coords) > 2 else 0.0
            lines += ["0", "POINT", "8", layer, "10", f"{x:.7f}", "20", f"{y:.7f}", "30", f"{z:.3f}"]
        elif gtype in ("LineString", "Polygon"):
            ring = coords[0] if gtype == "Polygon" else coords
            if not ring:
                continue
            elev = float(props.get("elevation", ring[0][2] if len(ring[0]) > 2 else 0.0))
            closed = "1" if gtype == "Polygon" else "0"
            lines += ["0", "POLYLINE", "8", layer, "66", "1", "70", closed, "30", f"{elev:.3f}"]
            for c in ring:
                z = float(c[2]) if len(c) > 2 else elev
                lines += ["0", "VERTEX", "8", layer, "10", f"{float(c[0]):.7f}", "20", f"{float(c[1]):.7f}", "30", f"{z:.3f}"]
            lines += ["0", "SEQEND", "8", layer]
    lines += ["0", "ENDSEC", "0", "EOF"]
    return ("\n".join(lines) + "\n").encode("ascii", errors="replace")


def export_csv_bytes(fc: dict) -> bytes:
    fc = _normalize_fc(fc)
    prop_keys: list[str] = []
    seen = set()
    for f in fc["features"]:
        for k in (f.get("properties") or {}).keys():
            if k not in seen:
                seen.add(k)
                prop_keys.append(k)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["feature_id", "geometry_type", *prop_keys, "geometry_wkt_or_json"])
    for idx, f in enumerate(fc["features"], 1):
        geom = f.get("geometry") or {}
        props = f.get("properties") or {}
        w.writerow([idx, geom.get("type", ""), *[props.get(k, "") for k in prop_keys], json.dumps(geom)])
    return buf.getvalue().encode("utf-8")


def _write_dbf_bytes(rows: list[dict], fields: list[tuple[str, str, int, int]]) -> bytes:
    """Write a minimal dBASE III (.dbf) file matching ESRI Shapefile requirements."""
    num_records = len(rows)
    header_len = 32 + len(fields) * 32 + 1
    record_len = 1 + sum(f[2] for f in fields)
    out = bytearray()
    out += struct.pack("<BBBBIHH20x", 3, 26, 12, 23, num_records, header_len, record_len)
    for name, ftype, flen, fdec in fields:
        name_b = name.encode("ascii", "ignore")[:11].ljust(11, b"\x00")
        out += struct.pack("<11sc4xBB14x", name_b, ftype.encode("ascii"), flen, fdec)
    out += b"\x0d"
    for row in rows:
        out += b" "  # active record marker
        for name, ftype, flen, fdec in fields:
            val = row.get(name, "")
            if ftype == "N":
                try:
                    num = float(val) if val not in (None, "") else 0.0
                    s = f"{num:.{fdec}f}" if fdec > 0 else f"{int(round(num))}"
                except (TypeError, ValueError):
                    s = "0"
                out += s[-flen:].rjust(flen, " ").encode("ascii")
            else:
                s = str("" if val is None else val).encode("ascii", "replace")[:flen]
                out += s.ljust(flen, b" ")
    out += b"\x1a"
    return bytes(out)


def export_shapefile_zip_bytes(fc: dict, base_name: str = "aeromap_export") -> bytes:
    """Write a valid ESRI Shapefile bundle (.shp/.shx/.dbf/.prj) zipped in memory.

    If features contain mixed geometry types, the dominant non-empty geometry type is exported.
    """
    fc = _normalize_fc(fc)
    grouped = {"Point": [], "LineString": [], "Polygon": []}
    for feat in fc["features"]:
        gt = (feat.get("geometry") or {}).get("type")
        if gt in grouped:
            grouped[gt].append(feat)

    # Pick dominant type
    shape_map = {"Point": 1, "LineString": 3, "Polygon": 5}
    chosen_type = max(grouped.keys(), key=lambda k: len(grouped[k]))
    feats = grouped[chosen_type]
    if not feats:
        raise ValueError("No exportable Point, LineString, or Polygon features found.")
    shape_code = shape_map[chosen_type]

    shp_body = bytearray()
    shx_body = bytearray()
    all_xs: list[float] = []
    all_ys: list[float] = []
    dbf_rows: list[dict] = []

    offset_words = 50  # 100-byte header = 50 16-bit words
    for idx, feat in enumerate(feats, 1):
        geom = feat["geometry"]
        props = feat.get("properties") or {}
        coords = geom["coordinates"]
        if chosen_type == "Point":
            x, y = float(coords[0]), float(coords[1])
            all_xs.append(x)
            all_ys.append(y)
            content = struct.pack("<idd", shape_code, x, y)
        else:
            ring = coords[0] if chosen_type == "Polygon" else coords
            pts = [(float(c[0]), float(c[1])) for c in ring]
            if chosen_type == "Polygon" and pts[0] != pts[-1]:
                pts.append(pts[0])
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            all_xs.extend(xs)
            all_ys.extend(ys)
            content = struct.pack(
                "<i4dii",
                shape_code,
                min(xs), min(ys), max(xs), max(ys),
                1, len(pts),
            )
            content += struct.pack("<i", 0)
            for x, y in pts:
                content += struct.pack("<dd", x, y)

        content_words = len(content) // 2
        shp_body += struct.pack(">ii", idx, content_words) + content
        shx_body += struct.pack(">ii", offset_words, content_words)
        offset_words += 4 + content_words
        dbf_rows.append({
            "ID": idx,
            "NAME": str(props.get("name") or props.get("plot_name") or props.get("label") or f"Feat {idx}"),
            "ELEVATION": props.get("elevation", 0.0),
            "AREA_SQM": props.get("area_sqm", 0.0),
            "DIST_M": props.get("distance_m", 0.0),
            "VOL_NET": props.get("volume_net_m3", 0.0),
        })

    bbox = (min(all_xs), min(all_ys), max(all_xs), max(all_ys))
    shp_len_words = 50 + len(shp_body) // 2
    shx_len_words = 50 + len(shx_body) // 2
    shp_header = struct.pack(">iiiiiii", 9994, 0, 0, 0, 0, 0, shp_len_words) + struct.pack("<ii4d4d", 1000, shape_code, *bbox, 0, 0, 0, 0)
    shx_header = struct.pack(">iiiiiii", 9994, 0, 0, 0, 0, 0, shx_len_words) + struct.pack("<ii4d4d", 1000, shape_code, *bbox, 0, 0, 0, 0)
    dbf_bytes = _write_dbf_bytes(
        dbf_rows,
        [("ID", "N", 10, 0), ("NAME", "C", 64, 0), ("ELEVATION", "N", 12, 3), ("AREA_SQM", "N", 14, 2), ("DIST_M", "N", 12, 2), ("VOL_NET", "N", 14, 2)],
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{base_name}.shp", shp_header + bytes(shp_body))
        zf.writestr(f"{base_name}.shx", shx_header + bytes(shx_body))
        zf.writestr(f"{base_name}.dbf", dbf_bytes)
        zf.writestr(f"{base_name}.prj", WGS84_PRJ.encode("ascii"))
    return buf.getvalue()


def export_feature_collection(fc: dict, fmt: str, name: str = "aeromap_export") -> tuple[bytes, str, str]:
    fmt = (fmt or "geojson").strip().lower()
    if fmt == "geojson":
        return export_geojson_bytes(fc), "application/geo+json", f"{name}.geojson"
    if fmt == "kml":
        return export_kml_bytes(fc, name), "application/vnd.google-earth.kml+xml", f"{name}.kml"
    if fmt == "kmz":
        return export_kmz_bytes(fc, name), "application/vnd.google-earth.kmz", f"{name}.kmz"
    if fmt == "dxf":
        return export_dxf_bytes(fc), "application/dxf", f"{name}.dxf"
    if fmt == "shp":
        return export_shapefile_zip_bytes(fc, name), "application/zip", f"{name}_shp.zip"
    if fmt == "csv":
        return export_csv_bytes(fc), "text/csv", f"{name}.csv"
    raise ValueError(f"Unsupported vector export format: '{fmt}'.")


# ============================================================ Imports
def _parse_kml_coords(text: str) -> list[list[float]]:
    out = []
    for tok in (text or "").replace("\n", " ").replace("\t", " ").split():
        parts = tok.split(",")
        if len(parts) < 2:
            continue
        lon, lat = float(parts[0]), float(parts[1])
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("KML coordinate out of WGS84 range.")
        if len(parts) >= 3:
            out.append([lon, lat, float(parts[2])])
        else:
            out.append([lon, lat])
    return out


def parse_kml_bytes(raw: bytes) -> dict:
    """Safely parse KML bytes into a normalized GeoJSON FeatureCollection."""
    text = raw.decode("utf-8", errors="replace")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise ValueError("XML DOCTYPE/ENTITY declarations are not permitted in KML uploads.")
    root = ET.fromstring(text)
    strip_ns = lambda tag: tag.split("}", 1)[1] if "}" in tag else tag

    features = []
    for elem in root.iter():
        if strip_ns(elem.tag) != "Placemark":
            continue
        name = ""
        desc = ""
        geom = None
        for child in elem.iter():
            t = strip_ns(child.tag)
            if t == "name" and child.text and not name:
                name = child.text.strip()[:120]
            elif t == "description" and child.text and not desc:
                desc = child.text.strip()[:500]
            elif t == "Point":
                ce = next((c for c in child.iter() if strip_ns(c.tag) == "coordinates"), None)
                if ce is not None and ce.text:
                    pts = _parse_kml_coords(ce.text)
                    if pts:
                        geom = {"type": "Point", "coordinates": pts[0]}
            elif t == "LineString":
                ce = next((c for c in child.iter() if strip_ns(c.tag) == "coordinates"), None)
                if ce is not None and ce.text:
                    pts = _parse_kml_coords(ce.text)
                    if len(pts) >= 2:
                        geom = {"type": "LineString", "coordinates": pts}
            elif t == "Polygon":
                ce = next((c for c in child.iter() if strip_ns(c.tag) == "coordinates"), None)
                if ce is not None and ce.text:
                    pts = _parse_kml_coords(ce.text)
                    if len(pts) >= 3:
                        if pts[0][:2] != pts[-1][:2]:
                            pts.append(pts[0])
                        geom = {"type": "Polygon", "coordinates": [pts]}
        if geom:
            features.append({"type": "Feature", "properties": {"name": name or "KML Feature", "description": desc}, "geometry": geom})
    if not features:
        raise ValueError("No supported Placemark geometries found in KML.")
    return {"type": "FeatureCollection", "features": features}


def parse_gis_upload(filename: str, raw: bytes) -> tuple[str, dict]:
    """Parse an uploaded GeoJSON, KML, or KMZ file into (layer_type, FeatureCollection)."""
    low = (filename or "").lower()
    if low.endswith((".geojson", ".json")):
        data = json.loads(raw.decode("utf-8"))
        return "geojson", _normalize_fc(data)
    if low.endswith(".kml"):
        return "kml", parse_kml_bytes(raw)
    if low.endswith(".kmz"):
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            kml_name = next((n for n in zf.namelist() if n.lower().endswith(".kml")), None)
            if not kml_name:
                raise ValueError("KMZ archive does not contain a .kml file.")
            return "kml", parse_kml_bytes(zf.read(kml_name))
    raise ValueError("Unsupported GIS layer format. Upload .geojson, .json, .kml, or .kmz.")

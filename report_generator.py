"""Professional branded Survey Report generator (HTML preview + ReportLab PDF when installed).

Pulls strictly real project metadata, processing configs, assets, measurements,
volumes, GCP/checkpoint RMSE assessment, comparisons, and explicit limitations.
"""
import base64
import html
import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path


def _esc(val) -> str:
    return html.escape("" if val is None else str(val))


def _fmt_num(val, digits: int = 2) -> str:
    if val is None:
        return "-"
    try:
        return f"{float(val):,.{digits}f}"
    except (TypeError, ValueError):
        return "-"


def build_report_html(context: dict) -> str:
    """Build a crisp, print-ready, self-contained HTML survey report."""
    proj = context["project"]
    cfg = context["report"]
    images_meta = context["images_meta"]
    tasks = context["tasks"]
    assets = context["assets"]
    measurements = context["measurements"]
    accuracy = context["accuracy"]
    gcps = context["gcps"]
    comparisons = context["comparisons"]

    logo_html = ""
    logo_path = cfg.get("logo_path")
    if logo_path and Path(logo_path).is_file():
        p = Path(logo_path)
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        logo_html = f'<img src="data:{mime};base64,{b64}" alt="Company Logo" style="max-height:60px;max-width:180px">'

    task_rows = "".join(
        f"<tr><td>#{t['id']} {_esc(t['task_name'])}</td><td>{_esc(t['preset'])}</td>"
        f"<td>{_esc(t['backend'])}</td><td>{_esc(t['status'])}</td>"
        f"<td>{_esc(t['completed_at'] or t['created_at'])}</td></tr>"
        for t in tasks
    ) or '<tr><td colspan="5">No processing tasks recorded.</td></tr>'

    asset_rows = "".join(
        f"<tr><td>{_esc(a['name'])}</td><td>{_esc(a['asset_type'])}</td>"
        f"<td>{_esc(a['crs'] or '-')}</td>"
        f"<td>{str(a['width']) + '×' + str(a['height']) if a.get('width') else '-'}</td>"
        f"<td>{_fmt_num(a.get('gsd_cm'), 2) + ' cm/px' if a.get('gsd_cm') else '-'}</td></tr>"
        for a in assets
    ) or '<tr><td colspan="5">No output assets registered.</td></tr>'

    meas_rows = ""
    for m in measurements:
        mt = m.get("measurement_type") or "area"
        if mt == "volume":
            val = f"Net {_fmt_num(m.get('volume_net_m3'))} m³ (Cut {_fmt_num(m.get('volume_cut_m3'))} / Fill {_fmt_num(m.get('volume_fill_m3'))})"
        elif mt == "distance":
            val = f"{_fmt_num(m.get('distance_m'))} m"
        elif mt == "height":
            val = f"Δ {_fmt_num(m.get('elevation_diff_m'), 3)} m"
        else:
            val = f"{_fmt_num(m.get('area_sqm'))} m² ({_fmt_num(m.get('area_hectares'), 4)} ha)"
        meas_rows += (
            f"<tr><td>{_esc(m.get('plot_name'))}</td><td>{_esc(mt)}</td>"
            f"<td>{_esc(val)}</td><td>{'Server-Verified' if m.get('server_verified') else 'Legacy'}</td>"
            f"<td>{_esc(m.get('notes') or '-')}</td></tr>"
        )
    if not meas_rows:
        meas_rows = '<tr><td colspan="5">No measurements saved.</td></tr>'

    gcp_rows = "".join(
        f"<tr><td>{_esc(g['label'])}</td><td>{_esc(g['point_type']).upper()}</td>"
        f"<td>{_esc(g['crs'])}</td>"
        f"<td>{_fmt_num(g['x'], 3)}, {_fmt_num(g['y'], 3)}, {_fmt_num(g['z'], 3)}</td>"
        f"<td>{_fmt_num(g.get('residual_x'), 3)} / {_fmt_num(g.get('residual_y'), 3)} / {_fmt_num(g.get('residual_z'), 3)}</td>"
        f"<td>{_esc(g.get('rtk_ppk_flag') or 'none').upper()}</td></tr>"
        for g in gcps
    ) or '<tr><td colspan="6">No GCPs or checkpoints recorded.</td></tr>'

    comp_rows = ""
    for c in comparisons:
        st = json.loads(c["stats_json"]) if isinstance(c["stats_json"], str) else c["stats_json"]
        comp_rows += (
            f"<tr><td>{_esc(c['name'])}</td><td>{_fmt_num(st.get('overlap_area_sqm'))} m²</td>"
            f"<td>{_fmt_num(st.get('changed_area_sqm'))} m² ({_fmt_num(st.get('changed_pct'))}%)</td>"
            f"<td>Fill {_fmt_num(st.get('volume_fill_m3'))} / Cut {_fmt_num(st.get('volume_cut_m3'))} / Net {_fmt_num(st.get('volume_net_m3'))} m³</td></tr>"
        )
    if not comp_rows:
        comp_rows = '<tr><td colspan="4">No multi-date survey comparisons generated.</td></tr>'

    cp_s = accuracy["checkpoint_stats"]
    gcp_s = accuracy["gcp_stats"]
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_esc(cfg.get('title') or proj['project_name'])} — Survey Report</title>
<style>
  body {{ font-family: "Segoe UI", Arial, sans-serif; color: #0f172a; margin: 0; padding: 28px; background: #fff; font-size: 13px; line-height: 1.5; }}
  .hdr {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 3px solid #0e7490; padding-bottom: 14px; margin-bottom: 18px; }}
  h1 {{ font-size: 22px; margin: 0; color: #0f172a; }}
  h2 {{ font-size: 15px; margin: 22px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #cbd5e1; color: #0e7490; }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px; border-radius: 6px; }}
  .meta-grid div small {{ display: block; color: #64748b; font-size: 11px; text-transform: uppercase; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .kpi-row {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 8px 0; }}
  .kpi {{ border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px 10px; background: #f8fafc; }}
  .kpi small {{ display: block; color: #64748b; font-size: 11px; }}
  .kpi b {{ font-size: 16px; }}
  .note {{ background: #fffbeb; border: 1px solid #fcd34d; padding: 10px; border-radius: 6px; font-size: 12px; }}
  .sigs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 40px; margin-top: 32px; }}
  .sig-line {{ border-top: 1px solid #0f172a; padding-top: 6px; margin-top: 36px; font-size: 12px; }}
  @media print {{ body {{ padding: 12px; }} .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:14px;text-align:right">
    <button onclick="window.print()" style="padding:6px 14px;cursor:pointer">Print / Save as PDF</button>
  </div>
  <header class="hdr">
    <div>
      <div style="font-weight:700;font-size:15px;color:#0e7490">{_esc(cfg.get('company_name') or 'AeroMap AI Survey')}</div>
      <h1>{_esc(cfg.get('title') or (proj['project_name'] + ' — Survey Report'))}</h1>
      <div style="color:#64748b;font-size:12px">{_esc(cfg.get('company_info') or '')}</div>
    </div>
    <div>{logo_html}</div>
  </header>

  <h2>1. Project &amp; Survey Information</h2>
  <div class="meta-grid">
    <div><small>Project</small><strong>{_esc(proj['project_name'])}</strong></div>
    <div><small>Client</small><strong>{_esc(proj.get('client_name') or '-')}</strong></div>
    <div><small>Location</small><strong>{_esc(proj.get('location') or '-')}</strong></div>
    <div><small>Survey Date</small><strong>{_esc(proj.get('survey_date') or '-')}</strong></div>
    <div><small>Drone / Camera</small><strong>{_esc(proj.get('drone_model') or '-')} / {_esc(proj.get('camera_info') or '-')}</strong></div>
    <div><small>CRS</small><strong>{_esc(proj.get('crs') or 'EPSG:4326')}</strong></div>
    <div><small>Images (Total / Geotagged)</small><strong>{images_meta['total']} / {images_meta['geotagged']}</strong></div>
    <div><small>Duplicates / Quality Warnings</small><strong>{images_meta['duplicates']} / {images_meta['warnings']}</strong></div>
    <div><small>Report Generated</small><strong>{generated_at}</strong></div>
  </div>

  <h2>2. Processing Configuration &amp; History</h2>
  <table>
    <tr><th>Task</th><th>Preset</th><th>Engine</th><th>Status</th><th>Timestamp</th></tr>
    {task_rows}
  </table>

  <h2>3. Generated &amp; Imported Geospatial Assets</h2>
  <table>
    <tr><th>Asset</th><th>Type</th><th>CRS</th><th>Dimensions</th><th>GSD</th></tr>
    {asset_rows}
  </table>

  <h2>4. Survey Measurements &amp; Volume Calculations</h2>
  <table>
    <tr><th>Name</th><th>Type</th><th>Value</th><th>Verification</th><th>Notes</th></tr>
    {meas_rows}
  </table>

  <h2>5. Ground Control &amp; Accuracy Assessment</h2>
  <div class="kpi-row">
    <div class="kpi"><small>Verification Tier</small><b style="font-size:13px">{_esc(accuracy['verification_tier'])}</b></div>
    <div class="kpi"><small>Checkpoint RMSE XY / Z</small><b>{_fmt_num(cp_s['rmse_xy_m'], 3)} / {_fmt_num(cp_s['rmse_z_m'], 3)} m</b></div>
    <div class="kpi"><small>GCP Fit RMSE XY / Z</small><b>{_fmt_num(gcp_s['rmse_xy_m'], 3)} / {_fmt_num(gcp_s['rmse_z_m'], 3)} m</b></div>
    <div class="kpi"><small>NSSDA 95% (CP H / V)</small><b>{_fmt_num(cp_s['nssda_horizontal_95_m'], 3)} / {_fmt_num(cp_s['nssda_vertical_95_m'], 3)} m</b></div>
  </div>
  <p class="note">{_esc(accuracy['summary'])} {_esc(accuracy['disclaimer'])}</p>
  <table>
    <tr><th>Label</th><th>Type</th><th>CRS</th><th>Reference (X, Y, Z)</th><th>Residuals (dx / dy / dz m)</th><th>RTK/PPK</th></tr>
    {gcp_rows}
  </table>

  <h2>6. Multi-Date Survey Comparisons</h2>
  <table>
    <tr><th>Comparison</th><th>Overlap Area</th><th>Changed Area</th><th>Volume Change (Compare − Base)</th></tr>
    {comp_rows}
  </table>

  <h2>7. Survey Limitations &amp; Remarks</h2>
  <p><strong>Limitations:</strong> {_esc(cfg.get('limitations') or 'DTM bare-earth estimates may retain error under dense vegetation or occlusion. Accuracy statements apply strictly to measured residuals documented in Section 5.')}</p>
  <p><strong>Remarks:</strong> {_esc(cfg.get('remarks') or 'None recorded.')}</p>

  <div class="sigs">
    <div><div class="sig-line"><strong>Prepared By:</strong> {_esc(cfg.get('prepared_by') or '-')}</div></div>
    <div><div class="sig-line"><strong>Reviewed / Approved By:</strong> {_esc(cfg.get('reviewed_by') or '-')}</div></div>
  </div>
</body>
</html>"""


def build_report_pdf_bytes(context: dict) -> bytes:
    """Build native PDF survey report via ReportLab (raises ImportError if not installed)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    proj = context["project"]
    cfg = context["report"]
    accuracy = context["accuracy"]
    measurements = context["measurements"]

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=cfg.get("title") or proj["project_name"])
    styles = getSampleStyleSheet()
    el = [
        Paragraph(cfg.get("company_name") or "AeroMap AI Survey", styles["Heading3"]),
        Paragraph(cfg.get("title") or f"{proj['project_name']} — Survey Report", styles["Title"]),
        Spacer(1, 10),
        Paragraph(f"Client: {proj.get('client_name') or '-'} | Location: {proj.get('location') or '-'} | Date: {proj.get('survey_date') or '-'}", styles["Normal"]),
        Paragraph(f"Drone: {proj.get('drone_model') or '-'} | Camera: {proj.get('camera_info') or '-'} | CRS: {proj.get('crs') or 'EPSG:4326'}", styles["Normal"]),
        Spacer(1, 14),
        Paragraph("Accuracy Assessment", styles["Heading2"]),
        Paragraph(f"Tier: {accuracy['verification_tier']} — {accuracy['summary']}", styles["Normal"]),
        Spacer(1, 10),
        Paragraph("Measurements", styles["Heading2"]),
    ]
    rows = [["Name", "Type", "Area (m²)", "Dist (m)", "Net Vol (m³)"]]
    for m in measurements:
        rows.append([
            str(m.get("plot_name") or ""),
            str(m.get("measurement_type") or "area"),
            _fmt_num(m.get("area_sqm")),
            _fmt_num(m.get("distance_m")),
            _fmt_num(m.get("volume_net_m3")),
        ])
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0e7490")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    el.append(t)
    el.append(Spacer(1, 14))
    el.append(Paragraph(f"Limitations: {cfg.get('limitations') or accuracy['disclaimer']}", styles["Normal"]))
    el.append(Paragraph(f"Remarks: {cfg.get('remarks') or '-'}", styles["Normal"]))
    doc.build(el)
    return buf.getvalue()

(() => {
  const CFG = window.MAP_CFG || {};
  const BLANK = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
  const $ = id => document.getElementById(id);

  const projSel = $('project-select');
  if (projSel) {
    projSel.addEventListener('change', e => {
      location.href = e.target.value ? '/map-viewer/' + e.target.value : '/map-viewer';
    });
  }

  const map = L.map('map', { maxZoom: 22 }).setView([22.5, 80], 5);
  const noneBase = L.tileLayer(BLANK, { maxZoom: 22, attribution: 'Orthomosaic / Local Layers Only' });
  const sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    { maxZoom: 22, maxNativeZoom: 19, attribution: 'Imagery &copy; Esri (Optional Online)' });
  const streets = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    { maxZoom: 22, maxNativeZoom: 19, attribution: '&copy; OpenStreetMap contributors (Optional Online)' });
  const baseLayers = { 'None (Orthomosaic Only)': noneBase, 'Satellite (Online)': sat, 'Streets (Online)': streets };
  sat.addTo(map);

  const overlays = {};
  const rasterTileLayers = [];
  let projectBounds = null;
  let primaryOrtho = null;

  (CFG.layers || []).forEach((l, idx) => {
    const tl = L.tileLayer(l.tiles_url, {
      minZoom: l.min_zoom || 14,
      maxNativeZoom: l.max_zoom || 20,
      maxZoom: 22,
      errorTileUrl: BLANK,
    });
    const label = l.name + (idx > 0 ? ' [' + l.asset_type + ']' : '');
    overlays[label] = tl;
    rasterTileLayers.push(tl);
    if (l.bounds && !projectBounds) projectBounds = l.bounds;
    if (!primaryOrtho && l.asset_type === 'orthomosaic') {
      primaryOrtho = tl;
      tl.addTo(map);
      if (l.bounds) { projectBounds = l.bounds; map.fitBounds(l.bounds); }
    }
  });
  if (!primaryOrtho && rasterTileLayers.length) {
    rasterTileLayers[0].addTo(map);
    if (projectBounds) map.fitBounds(projectBounds);
  }
  const layersCtrl = L.control.layers(baseLayers, overlays).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);

  // Load locally installed offline MBTiles basemaps without external network access
  async function loadOfflineBasemaps() {
    const listEl = $('basemaps-list');
    try {
      const r = await fetch('/api/basemaps');
      const d = await r.json();
      if (!d.ok) return;
      const items = (d.basemaps || []).filter(b => !b.error);
      if (!items.length) {
        if (listEl) listEl.textContent = 'Orthomosaic-only mode available (no MBTiles installed).';
        return;
      }
      if (listEl) listEl.innerHTML = '';
      items.forEach(b => {
        const tl = L.tileLayer(`/media/basemaps/${encodeURIComponent(b.filename)}/{z}/{x}/{y}.${b.format || 'png'}`, {
          minZoom: b.minzoom || 0,
          maxNativeZoom: b.maxzoom || 20,
          maxZoom: 22,
          attribution: b.attribution || 'Offline MBTiles',
          errorTileUrl: BLANK,
        });
        layersCtrl.addBaseLayer(tl, `Offline: ${b.name}`);
        if (listEl) {
          const row = document.createElement('div');
          row.className = 'row between';
          row.style.margin = '.2rem 0';
          const lbl = document.createElement('span');
          lbl.textContent = `${b.name} (${b.tile_count} tiles)`;
          const btn = document.createElement('button');
          btn.type = 'button'; btn.className = 'btn secondary small'; btn.textContent = 'Use';
          btn.addEventListener('click', () => {
            Object.values(baseLayers).forEach(x => map.removeLayer(x));
            map.removeLayer(sat); map.removeLayer(streets); map.removeLayer(noneBase);
            tl.addTo(map);
            if (b.bounds && !projectBounds) map.fitBounds(b.bounds);
          });
          row.append(lbl, btn);
          listEl.appendChild(row);
        }
      });
    } catch (e) {}
  }
  loadOfflineBasemaps();
  const mbForm = $('mbtiles-import-form');
  if (mbForm) {
    mbForm.addEventListener('submit', async e => {
      e.preventDefault();
      const r = await window.apiFetch('/api/basemaps/import', { method: 'POST', body: new FormData(mbForm) });
      const d = await r.json();
      if (d.ok) { mbForm.reset(); loadOfflineBasemaps(); }
      else alert(d.message || 'MBTiles import failed');
    });
  }

  if (CFG.projectId === null) return;

  const PID = CFG.projectId;

  // ---- Fullscreen & Fit Extent
  const fsBtn = $('btn-fullscreen');
  if (fsBtn) {
    fsBtn.addEventListener('click', () => {
      const target = document.querySelector('.gis-workspace');
      if (!document.fullscreenElement) target.requestFullscreen?.();
      else document.exitFullscreen?.();
    });
  }
  const fitBtn = $('btn-fit-extent');
  if (fitBtn) {
    fitBtn.addEventListener('click', () => {
      if (projectBounds) map.fitBounds(projectBounds);
      else if (savedGroup.getLayers().length) map.fitBounds(savedGroup.getBounds());
    });
  }

  // ---- Opacity control
  const opSlider = $('layer-opacity');
  let activeTerrainOverlay = null;
  if (opSlider) {
    opSlider.addEventListener('input', () => {
      const v = parseInt(opSlider.value, 10) / 100;
      $('opacity-val').textContent = opSlider.value + '%';
      rasterTileLayers.forEach(tl => tl.setOpacity(v));
      if (activeTerrainOverlay) activeTerrainOverlay.setOpacity(v);
    });
  }

  // ---- Live cursor WGS84 + auto-UTM readout
  const coordsBar = $('coords-bar');
  let utmTimer = null;
  map.on('mousemove', e => {
    const lat = e.latlng.lat.toFixed(6);
    const lon = e.latlng.lng.toFixed(6);
    if (coordsBar) coordsBar.textContent = `WGS84 ${lat}, ${lon}`;
    if (utmTimer) clearTimeout(utmTimer);
    utmTimer = setTimeout(async () => {
      try {
        const r = await fetch(`/api/geo/utm?lat=${lat}&lon=${lon}`);
        const d = await r.json();
        if (d.ok && coordsBar) {
          coordsBar.textContent = `WGS84 ${lat}, ${lon} | ${d.epsg} E:${d.easting} N:${d.northing}`;
        }
      } catch (err) {}
    }, 350);
  });

  // ---- Active tool mode
  let activeTool = 'area';
  document.querySelectorAll('.tool-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tool-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      activeTool = btn.dataset.tool;
      const hints = {
        area: 'Draw a polygon or rectangle to save a server-verified WGS84 geodesic area.',
        distance: 'Draw a polyline to measure multi-point geodesic distance.',
        height: 'Draw a 2-point polyline across the DEM to compute elevation difference & slope.',
        profile: 'Draw a polyline across the DEM to plot its elevation profile.',
        volume: 'Draw a polygon over the DEM to compute stockpile (cut), excavation (fill) & net volume.',
        inspect: 'Click anywhere on the map to sample real DEM elevation.',
        annotation: 'Place a marker, line, or polygon to save a project annotation.',
      };
      $('tool-hint').textContent = hints[activeTool] || '';
      $('vol-opts').classList.toggle('hidden', activeTool !== 'volume');
    });
  });

  // ---- Click-to-inspect elevation
  map.on('click', async e => {
    if (activeTool !== 'inspect') return;
    const demId = $('dem-select')?.value;
    if (!demId) {
      $('tool-result').textContent = 'No DSM/DTM DEM available for this project.';
      return;
    }
    const r = await window.apiFetch(`/api/projects/${PID}/terrain/elevation`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_id: parseInt(demId, 10), lat: e.latlng.lat, lon: e.latlng.lng }),
    });
    const d = await r.json();
    if (!d.ok) { $('tool-result').textContent = d.message || 'Error'; return; }
    const txt = d.found ? `${d.elevation_m} m (${d.source.toUpperCase()})` : 'Outside DEM coverage';
    $('tool-result').textContent = `Lat ${d.lat.toFixed(6)}, Lon ${d.lon.toFixed(6)} → ${txt}`;
    L.popup().setLatLng(e.latlng).setContent(`<b>Elevation (${d.source.toUpperCase()})</b><br>${txt}`).openOn(map);
  });

  // ---- Terrain overlay toggle (Slope/Aspect/Hillshade/Roughness/Elevation Class)
  const loadOverlayBtn = $('btn-load-overlay');
  if (loadOverlayBtn) {
    loadOverlayBtn.addEventListener('click', async () => {
      const demId = $('dem-select')?.value;
      const prod = $('overlay-product')?.value;
      if (activeTerrainOverlay) { map.removeLayer(activeTerrainOverlay); activeTerrainOverlay = null; }
      if (!demId || !prod) return;
      const metaRes = await fetch(`/api/projects/${PID}/terrain/overlay/${demId}/${prod}?meta=1`);
      const meta = await metaRes.json();
      if (!meta.ok) { alert(meta.message || 'Could not render overlay'); return; }
      const url = `/api/projects/${PID}/terrain/overlay/${demId}/${prod}?t=${Date.now()}`;
      const op = parseInt(opSlider?.value || '100', 10) / 100;
      activeTerrainOverlay = L.imageOverlay(url, meta.bounds, { opacity: op }).addTo(map);
      if (!projectBounds) projectBounds = meta.bounds;
      map.fitBounds(meta.bounds);
      $('overlay-legend').textContent = `${meta.legend.label}: ${meta.legend.min} – ${meta.legend.max} ${meta.legend.unit}`;
    });
  }

  // ---- Image GPS Layer toggle
  let gpsLayer = null;
  $('toggle-gps')?.addEventListener('change', async e => {
    if (e.target.checked) {
      if (!gpsLayer) {
        const res = await fetch(`/api/projects/${PID}/images/geojson`);
        const fc = await res.json();
        gpsLayer = L.geoJSON(fc, {
          pointToLayer: (feat, ll) => L.circleMarker(ll, { radius: 5, color: '#fff', weight: 1, fillColor: '#06b6d4', fillOpacity: .9 }),
          onEachFeature: (feat, lyr) => lyr.bindPopup(`<b>${feat.properties.name}</b><br>Alt: ${feat.properties.alt ?? '-'} m`),
        });
      }
      gpsLayer.addTo(map);
    } else if (gpsLayer) {
      map.removeLayer(gpsLayer);
    }
  });

  // ---- Contour toggle
  const contourLayers = {};
  document.querySelectorAll('.contour-toggle').forEach(cb => {
    cb.addEventListener('change', async () => {
      const cid = cb.dataset.contourId;
      if (cb.checked) {
        if (!contourLayers[cid]) {
          const r = await fetch(`/api/projects/${PID}/terrain/contours/${cid}/export/geojson`);
          const fc = await r.json();
          contourLayers[cid] = L.geoJSON(fc, {
            style: f => ({
              color: f.properties.is_major ? '#7c2d12' : '#d97706',
              weight: f.properties.is_major ? 2 : 1,
              opacity: 0.9,
            }),
            onEachFeature: (f, lyr) => lyr.bindTooltip(`${f.properties.elevation} m`),
          });
        }
        contourLayers[cid].addTo(map);
      } else if (contourLayers[cid]) {
        map.removeLayer(contourLayers[cid]);
      }
    });
  });

  // ---- Imported GIS Layers
  const gisGroup = new L.FeatureGroup().addTo(map);
  async function loadGisLayers() {
    const el = $('gis-layers-list');
    if (!el) return;
    gisGroup.clearLayers();
    const r = await fetch(`/api/projects/${PID}/gis-layers`);
    const d = await r.json();
    el.innerHTML = '';
    if (!d.ok || !d.layers.length) { el.innerHTML = '<div class="muted small">None imported yet.</div>'; return; }
    d.layers.forEach(lyr => {
      const gl = L.geoJSON(lyr.geojson, { style: { color: '#0284c7', weight: 2, fillOpacity: .15 } }).addTo(gisGroup);
      const item = document.createElement('div');
      item.className = 'list-item row between';
      const titleSpan = document.createElement('span');
      titleSpan.className = 'title-link';
      titleSpan.textContent = String(lyr.name || 'Layer');
      titleSpan.onclick = () => { try { map.fitBounds(gl.getBounds()); } catch (e) {} };
      const actions = document.createElement('span');
      actions.className = 'row';
      actions.style.gap = '4px';
      const del = document.createElement('button');
      del.className = 'btn danger small'; del.textContent = '×';
      del.onclick = async () => {
        await window.apiFetch(`/api/projects/${PID}/gis-layers/${lyr.id}`, { method: 'DELETE' });
        loadGisLayers();
      };
      actions.appendChild(del);
      item.append(titleSpan, actions);
      el.appendChild(item);
    });
  }
  $('gis-import-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const r = await window.apiFetch(`/api/projects/${PID}/gis-layers`, { method: 'POST', body: new FormData(e.target) });
    const d = await r.json();
    if (d.ok) { e.target.reset(); loadGisLayers(); } else alert(d.message || 'Import failed');
  });

  // ---- Undo/Redo stack for drawn sketches
  const drawnItems = new L.FeatureGroup().addTo(map);
  const undoStack = [];
  const redoStack = [];
  function updateUndoRedo() {
    if ($('btn-undo')) $('btn-undo').disabled = !undoStack.length;
    if ($('btn-redo')) $('btn-redo').disabled = !redoStack.length;
  }
  $('btn-undo')?.addEventListener('click', () => {
    const lyr = undoStack.pop();
    if (lyr) { drawnItems.removeLayer(lyr); redoStack.push(lyr); updateUndoRedo(); }
  });
  $('btn-redo')?.addEventListener('click', () => {
    const lyr = redoStack.pop();
    if (lyr) { drawnItems.addLayer(lyr); undoStack.push(lyr); updateUndoRedo(); }
  });

  const drawControl = new L.Control.Draw({
    draw: {
      polygon: { allowIntersection: false, showArea: true, metric: true },
      rectangle: {},
      polyline: { metric: true },
      marker: {},
      circle: false,
      circlemarker: false,
    },
    edit: { featureGroup: drawnItems },
  });
  map.addControl(drawControl);

  // ---- Elevation Profile SVG Chart (pure SVG, zero external CDN)
  let profileMarker = null;
  let lastProfileCoords = null;
  let lastProfileAssetId = null;

  function renderProfileChart(prof) {
    const bottom = $('profile-panel');
    bottom.classList.remove('collapsed');
    const s = prof.stats;
    $('profile-stats').textContent =
      `Dist: ${s.horizontal_distance_m} m (3D: ${s.terrain_distance_m} m) | ` +
      `Min: ${s.min_elevation_m} m | Max: ${s.max_elevation_m} m | Avg: ${s.avg_elevation_m} m | ` +
      `Gain: +${s.elevation_gain_m} m | Loss: -${s.elevation_loss_m} m | Max slope: ${s.max_slope_pct}%`;

    const svg = $('profile-svg');
    const W = 800, H = 130, P = { l: 48, r: 16, t: 10, b: 22 };
    const samples = prof.samples.filter(pt => pt.elevation_m !== null);
    if (!samples.length) return;
    const maxD = Math.max(1, s.horizontal_distance_m);
    const minE = s.min_elevation_m, maxE = Math.max(minE + 0.1, s.max_elevation_m);
    const sx = d => P.l + (d / maxD) * (W - P.l - P.r);
    const sy = e => P.t + (1 - (e - minE) / (maxE - minE)) * (H - P.t - P.b);

    const linePts = samples.map(p => `${sx(p.distance_m).toFixed(1)},${sy(p.elevation_m).toFixed(1)}`).join(' ');
    const areaPts = `${sx(samples[0].distance_m).toFixed(1)},${H - P.b} ${linePts} ${sx(samples[samples.length - 1].distance_m).toFixed(1)},${H - P.b}`;
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.innerHTML =
      `<polygon points="${areaPts}" fill="rgba(14,116,144,0.22)" />` +
      `<polyline points="${linePts}" fill="none" stroke="#0e7490" stroke-width="2" />` +
      `<line x1="${P.l}" y1="${P.t}" x2="${P.l}" y2="${H - P.b}" stroke="#94a3b8" stroke-width="1" />` +
      `<line x1="${P.l}" y1="${H - P.b}" x2="${W - P.r}" y2="${H - P.b}" stroke="#94a3b8" stroke-width="1" />` +
      `<text x="4" y="${P.t + 8}" font-size="10" fill="#64748b">${maxE.toFixed(1)}m</text>` +
      `<text x="4" y="${H - P.b}" font-size="10" fill="#64748b">${minE.toFixed(1)}m</text>` +
      `<text x="${P.l}" y="${H - 5}" font-size="10" fill="#64748b">0 m</text>` +
      `<text x="${W - P.r - 45}" y="${H - 5}" font-size="10" fill="#64748b">${maxD.toFixed(1)} m</text>` +
      `<circle id="prof-cursor" cx="-10" cy="-10" r="4" fill="#ea580c" stroke="#fff" stroke-width="1.5" />`;

    svg.onmousemove = ev => {
      const rect = svg.getBoundingClientRect();
      const x = ((ev.clientX - rect.left) / rect.width) * W;
      const frac = Math.max(0, Math.min(1, (x - P.l) / (W - P.l - P.r)));
      const targetD = frac * maxD;
      let best = samples[0];
      for (const sp of samples) {
        if (Math.abs(sp.distance_m - targetD) < Math.abs(best.distance_m - targetD)) best = sp;
      }
      const cur = svg.querySelector('#prof-cursor');
      if (cur) { cur.setAttribute('cx', sx(best.distance_m)); cur.setAttribute('cy', sy(best.elevation_m)); }
      if (!profileMarker) {
        profileMarker = L.circleMarker([best.lat, best.lon], { radius: 6, color: '#fff', weight: 2, fillColor: '#ea580c', fillOpacity: 1 }).addTo(map);
      } else {
        profileMarker.setLatLng([best.lat, best.lon]);
      }
      profileMarker.bindTooltip(`${best.elevation_m} m @ ${best.distance_m} m`);
    };
  }
  $('btn-close-profile')?.addEventListener('click', () => {
    $('profile-panel').classList.add('collapsed');
    if (profileMarker) { map.removeLayer(profileMarker); profileMarker = null; }
  });
  $('btn-export-profile-csv')?.addEventListener('click', async () => {
    if (!lastProfileCoords) return;
    const r = await window.apiFetch(`/api/projects/${PID}/terrain/profile?format=csv`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_id: lastProfileAssetId, coordinates: lastProfileCoords }),
    });
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `project_${PID}_elevation_profile.csv`;
    a.click();
  });

  // ---- Saved Measurements & Annotations
  const savedGroup = new L.FeatureGroup().addTo(map);
  const annGroup = new L.FeatureGroup().addTo(map);

  function fmtSummary(m) {
    if (m.measurement_type === 'distance') return `${(m.distance_m || 0).toFixed(2)} m`;
    if (m.measurement_type === 'height') return `Δ ${(m.elevation_diff_m || 0).toFixed(3)} m (H: ${(m.distance_m || 0).toFixed(1)} m)`;
    if (m.measurement_type === 'volume') return `Net ${(m.volume_net_m3 || 0).toFixed(1)} m³ (Cut ${(m.volume_cut_m3 || 0).toFixed(1)} / Fill ${(m.volume_fill_m3 || 0).toFixed(1)})`;
    return `${(m.area_sqm || 0).toLocaleString(undefined, { maximumFractionDigits: 1 })} m² (${(m.area_hectares || 0).toFixed(4)} ha)`;
  }

  async function loadMeasurements() {
    const list = $('plot-list');
    savedGroup.clearLayers();
    const r = await fetch(`/api/measurements/${PID}`);
    const rows = await r.json();
    list.innerHTML = '';
    if (!rows.length) { list.innerHTML = '<div class="muted small">No saved measurements yet.</div>'; return; }
    rows.forEach(m => {
      let lyr;
      if (m.measurement_type === 'distance' || m.measurement_type === 'height') {
        lyr = L.polyline(m.coordinates, { color: '#0284c7', weight: 3 }).addTo(savedGroup);
      } else {
        lyr = L.polygon(m.coordinates, { color: '#ea580c', weight: 2, fillOpacity: .15 }).addTo(savedGroup);
      }
      lyr.bindTooltip(`${m.plot_name}: ${fmtSummary(m)}`);
      const item = document.createElement('div');
      item.className = 'list-item';
      item.innerHTML =
        `<div class="row between"><span class="title-link"></span><span class="badge">${m.measurement_type}</span></div>` +
        `<div class="muted small"></div>` +
        `<div class="row" style="margin-top:4px;gap:4px"></div>`;
      item.querySelector('.title-link').textContent = m.plot_name + (m.server_verified ? ' ✓' : '');
      item.querySelector('.title-link').onclick = () => map.fitBounds(lyr.getBounds());
      item.querySelector('.muted').textContent = fmtSummary(m);

      const renBtn = document.createElement('button');
      renBtn.className = 'btn secondary small'; renBtn.textContent = 'Rename';
      renBtn.onclick = async () => {
        const nn = prompt('New name:', m.plot_name);
        if (!nn || !nn.trim()) return;
        await window.apiFetch(`/api/measurements/${PID}/${m.id}`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ plot_name: nn.trim() }),
        });
        loadMeasurements();
      };
      const delBtn = document.createElement('button');
      delBtn.className = 'btn danger small'; delBtn.textContent = 'Delete';
      delBtn.onclick = async () => {
        if (!confirm(`Delete "${m.plot_name}"?`)) return;
        await window.apiFetch(`/api/measurements/${PID}/${m.id}`, { method: 'DELETE' });
        loadMeasurements();
      };
      item.querySelector('.row:last-child').append(renBtn, delBtn);
      list.appendChild(item);
    });
  }

  async function loadAnnotations() {
    const el = $('annotations-list');
    if (!el) return;
    annGroup.clearLayers();
    const r = await fetch(`/api/projects/${PID}/annotations`);
    const d = await r.json();
    el.innerHTML = '';
    if (!d.ok || !d.annotations.length) { el.innerHTML = '<div class="muted small">None yet.</div>'; return; }
    d.annotations.forEach(a => {
      const gl = L.geoJSON(a.geojson, { style: { color: a.color || '#0ea5e9', weight: 2 } }).addTo(annGroup);
      gl.bindTooltip(a.name);
      const item = document.createElement('div');
      item.className = 'list-item row between';
      item.innerHTML = `<span class="title-link"></span><button class="btn danger small">×</button>`;
      item.querySelector('.title-link').textContent = a.name;
      item.querySelector('.title-link').onclick = () => { try { map.fitBounds(gl.getBounds()); } catch (e) {} };
      item.querySelector('button').onclick = async () => {
        await window.apiFetch(`/api/projects/${PID}/annotations/${a.id}`, { method: 'DELETE' });
        loadAnnotations();
      };
      el.appendChild(item);
    });
  }

  // ---- Handle drawn geometries according to active tool
  map.on(L.Draw.Event.CREATED, async e => {
    const layer = e.layer;
    drawnItems.addLayer(layer);
    undoStack.push(layer);
    redoStack.length = 0;
    updateUndoRedo();

    const gtype = e.layerType;
    if (activeTool === 'annotation' || gtype === 'marker') {
      const name = prompt('Annotation name:');
      if (!name || !name.trim()) return;
      const r = await window.apiFetch(`/api/projects/${PID}/annotations`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), feature_type: gtype, geojson: layer.toGeoJSON() }),
      });
      if ((await r.json()).ok) loadAnnotations();
      return;
    }

    if (gtype === 'polyline') {
      const latlngs = layer.getLatLngs().map(p => [p.lat, p.lng]);
      const demId = $('dem-select')?.value ? parseInt($('dem-select').value, 10) : null;
      if (activeTool === 'profile') {
        if (!demId) { alert('No DSM/DTM available for elevation profile.'); return; }
        const r = await window.apiFetch(`/api/projects/${PID}/terrain/profile`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ asset_id: demId, coordinates: latlngs }),
        });
        const d = await r.json();
        if (!d.ok) { alert(d.message); return; }
        lastProfileCoords = latlngs;
        lastProfileAssetId = demId;
        renderProfileChart(d);
        return;
      }
      if (activeTool === 'height') {
        if (!demId) { alert('No DSM/DTM available for height measurement.'); return; }
        const name = prompt('Height measurement name:') || 'Height Check';
        const r = await window.apiFetch(`/api/projects/${PID}/measurements`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            plot_name: name.trim(), measurement_type: 'height',
            asset_id: demId, coordinates: [latlngs[0], latlngs[latlngs.length - 1]],
          }),
        });
        const d = await r.json();
        if (!d.ok) { alert(d.message); return; }
        $('tool-result').textContent = `Δ Elevation: ${d.elevation_diff_m} m | Horiz: ${d.distance_m} m`;
        loadMeasurements();
        return;
      }
      // Default polyline -> Distance measurement
      const name = prompt('Distance measurement name:');
      if (!name || !name.trim()) return;
      const r = await window.apiFetch(`/api/projects/${PID}/measurements`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ plot_name: name.trim(), measurement_type: 'distance', coordinates: latlngs }),
      });
      const d = await r.json();
      if (!d.ok) alert(d.message);
      else $('tool-result').textContent = `Total Distance: ${d.distance_m.toFixed(2)} m`;
      loadMeasurements();
      return;
    }

    // Polygon or Rectangle
    const latlngs = layer.getLatLngs()[0].map(p => [p.lat, p.lng]);
    if (activeTool === 'volume') {
      const demId = $('dem-select')?.value ? parseInt($('dem-select').value, 10) : null;
      if (!demId) { alert('No DSM/DTM available for volume calculation.'); return; }
      const method = $('vol-method')?.value || 'best_fit_plane';
      const refRaw = $('vol-ref')?.value;
      const refElev = refRaw !== '' ? parseFloat(refRaw) : null;
      const name = prompt('Volume / Stockpile name:') || 'Stockpile Volume';
      const r = await window.apiFetch(`/api/projects/${PID}/measurements`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          plot_name: name.trim(), measurement_type: 'volume',
          asset_id: demId, method, ref_elevation: refElev, coordinates: latlngs,
        }),
      });
      const d = await r.json();
      if (!d.ok) { alert(d.message); return; }
      $('tool-result').textContent =
        `Cut: ${d.volume_cut_m3} m³ | Fill: ${d.volume_fill_m3} m³ | Net: ${d.volume_net_m3} m³ (${d.reference_plane})`;
      loadMeasurements();
      return;
    }

    const approxArea = L.GeometryUtil.geodesicArea(layer.getLatLngs()[0]);
    const name = prompt(`Plot name (approx ${approxArea.toFixed(1)} m²)`);
    if (!name || !name.trim()) return;
    const r = await window.apiFetch(`/api/projects/${PID}/measurements`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ plot_name: name.trim(), measurement_type: 'area', coordinates: latlngs }),
    });
    const d = await r.json();
    if (!d.ok) alert(d.message);
    else $('tool-result').textContent = `Area: ${d.area_sqm.toFixed(2)} m² (${d.area_hectares.toFixed(4)} ha), Perimeter: ${d.perimeter_m.toFixed(2)} m`;
    loadMeasurements();
  });

  updateUndoRedo();
  loadMeasurements();
  loadAnnotations();
  loadGisLayers();
})();

(() => {
  const CFG = window.PC_CFG || {};
  const canvas = document.getElementById('pc-canvas');
  if (!canvas || !CFG.projectId) return;

  const gl = canvas.getContext('webgl', { antialias: false }) || canvas.getContext('experimental-webgl');
  const statusEl = document.getElementById('pc-status');
  const statsEl = document.getElementById('pc-stats');
  const measureEl = document.getElementById('pc-measure');

  if (!gl) { statusEl.textContent = 'WebGL is unavailable in this browser.'; return; }

  const VS = `
    attribute vec3 aPos;
    attribute vec3 aColor;
    uniform mat4 uMVP;
    uniform float uPointSize;
    varying vec3 vColor;
    void main() {
      vColor = aColor;
      gl_Position = uMVP * vec4(aPos, 1.0);
      gl_PointSize = uPointSize;
    }
  `;
  const FS = `
    precision mediump float;
    varying vec3 vColor;
    void main() {
      vec2 c = gl_PointCoord - vec2(0.5);
      if (dot(c, c) > 0.25) discard;
      gl_FragColor = vec4(vColor, 1.0);
    }
  `;

  function compile(t, s) {
    const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
    return sh;
  }
  const prog = gl.createProgram();
  gl.attachShader(prog, compile(gl.VERTEX_SHADER, VS));
  gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(prog);
  gl.useProgram(prog);

  const locPos = gl.getAttribLocation(prog, 'aPos');
  const locColor = gl.getAttribLocation(prog, 'aColor');
  const uMVP = gl.getUniformLocation(prog, 'uMVP');
  const uPointSize = gl.getUniformLocation(prog, 'uPointSize');

  const CLASS_COLORS = {
    0: [0.65, 0.70, 0.75],
    1: [0.75, 0.78, 0.80],
    2: [0.65, 0.45, 0.25],  // Ground
    3: [0.45, 0.78, 0.35],  // Low Veg
    4: [0.22, 0.65, 0.25],  // Med Veg
    5: [0.10, 0.48, 0.16],  // High Veg
    6: [0.85, 0.25, 0.22],  // Building
    7: [0.90, 0.15, 0.85],  // Noise
    9: [0.15, 0.48, 0.88],  // Water
    11: [0.35, 0.35, 0.38], // Road
  };

  function perspective(fov, aspect, near, far) {
    const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far);
    return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
  }
  function lookAt(eye, target, up) {
    let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
    let zl = Math.hypot(zx, zy, zz) || 1; zx /= zl; zy /= zl; zz /= zl;
    let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
    let xl = Math.hypot(xx, xy, xz) || 1; xx /= xl; xy /= xl; xz /= xl;
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
    return new Float32Array([
      xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
      -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
      -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
      -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1,
    ]);
  }
  function mul(a, b) {
    const o = new Float32Array(16);
    for (let i = 0; i < 4; i++)
      for (let j = 0; j < 4; j++)
        o[i * 4 + j] = a[j] * b[i * 4] + a[4 + j] * b[i * 4 + 1] + a[8 + j] * b[i * 4 + 2] + a[12 + j] * b[i * 4 + 3];
    return o;
  }

  let yaw = 0.7, pitch = 0.5, dist = 10, panX = 0, panY = 0;
  let colorMode = 'elev';
  let pointSize = 2.5;
  let state = null; // { count, pos, rgb, cls, meta, posBuf, colBuf, extent }
  let activeAssetId = null;
  let pickedPts = [];
  let lastMVP = null;

  function rampElev(t) {
    // Blue -> Cyan -> Green -> Yellow -> Red
    const c = Math.max(0, Math.min(1, t));
    if (c < 0.25) return [0.15, 0.3 + c * 2.4, 0.9];
    if (c < 0.50) return [0.1, 0.85, 0.9 - (c - 0.25) * 2.4];
    if (c < 0.75) return [(c - 0.5) * 3.4, 0.9, 0.25];
    return [0.95, 0.9 - (c - 0.75) * 2.8, 0.2];
  }

  function buildColorBuffer() {
    if (!state) return;
    const n = state.count;
    const col = new Float32Array(n * 3);
    let minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < n; i++) {
      const z = state.pos[i * 3 + 2];
      if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
    }
    const span = Math.max(0.01, maxZ - minZ);
    for (let i = 0; i < n; i++) {
      let c;
      if (colorMode === 'rgb' && state.meta.has_rgb) {
        c = [state.rgb[i * 3] / 255, state.rgb[i * 3 + 1] / 255, state.rgb[i * 3 + 2] / 255];
      } else if (colorMode === 'class') {
        c = CLASS_COLORS[state.cls[i]] || [0.7, 0.7, 0.7];
      } else if (colorMode === 'intensity' && state.intensity) {
        const v = state.intensity[i] / 255;
        c = [v, v, v];
      } else {
        c = rampElev((state.pos[i * 3 + 2] - minZ) / span);
      }
      col[i * 3] = c[0]; col[i * 3 + 1] = c[1]; col[i * 3 + 2] = c[2];
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, state.colBuf);
    gl.bufferData(gl.ARRAY_BUFFER, col, gl.STATIC_DRAW);
  }

  function decodeBinary(buf) {
    const dv = new DataView(buf);
    const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
    if (magic !== 'AMPC') throw new Error('Invalid point stream payload.');
    const metaLen = dv.getUint32(4, true);
    const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, metaLen)));
    const offPos = 8 + metaLen;
    const pos = new Float32Array(buf, offPos, meta.count * 3);
    const offRgb = offPos + meta.count * 12;
    const rgb = new Uint8Array(buf, offRgb, meta.count * 3);
    const offCls = offRgb + meta.count * 3;
    const cls = new Uint8Array(buf, offCls, meta.count);
    const offInt = offCls + meta.count;
    const intensity = (meta.has_intensity && buf.byteLength >= offInt + meta.count)
      ? new Uint8Array(buf, offInt, meta.count)
      : null;
    return { meta, pos, rgb, cls, intensity, count: meta.count };
  }

  function resize() {
    const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, r.width * dpr);
    canvas.height = Math.max(1, r.height * dpr);
    gl.viewport(0, 0, canvas.width, canvas.height);
    draw();
  }

  function draw() {
    gl.clearColor(0.04, 0.06, 0.10, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    if (!state || !state.count) return;

    const aspect = canvas.width / Math.max(1, canvas.height);
    const proj = perspective(Math.PI / 4, aspect, Math.max(0.05, state.extent * 0.005), Math.max(500, state.extent * 25));
    const ex = dist * Math.cos(pitch) * Math.sin(yaw) + panX;
    const ey = dist * Math.cos(pitch) * Math.cos(yaw) + panY;
    const ez = dist * Math.sin(pitch);
    const view = lookAt([ex, ey, ez], [panX, panY, 0], [0, 0, 1]);
    lastMVP = mul(proj, view);
    gl.uniformMatrix4fv(uMVP, false, lastMVP);
    gl.uniform1f(uPointSize, pointSize * (window.devicePixelRatio || 1));

    gl.bindBuffer(gl.ARRAY_BUFFER, state.posBuf);
    gl.enableVertexAttribArray(locPos);
    gl.vertexAttribPointer(locPos, 3, gl.FLOAT, false, 0, 0);

    gl.bindBuffer(gl.ARRAY_BUFFER, state.colBuf);
    gl.enableVertexAttribArray(locColor);
    gl.vertexAttribPointer(locColor, 3, gl.FLOAT, false, 0, 0);

    gl.drawArrays(gl.POINTS, 0, state.count);
  }

  async function loadCloud(assetId, clipParams = '') {
    activeAssetId = assetId;
    const maxPts = document.getElementById('pc-density')?.value || '50000';
    statusEl.textContent = `Streaming up to ${Number(maxPts).toLocaleString()} points...`;

    try {
      const statsRes = await fetch(`/api/projects/${CFG.projectId}/pointclouds/${assetId}/stats`);
      const sd = await statsRes.json();
      if (sd.ok && statsEl) {
        const st = sd.stats;
        let clsHtml = '';
        if (st.classification_counts && st.classification_counts.length) {
          clsHtml = '<div class="small muted" style="margin-top:.4rem"><strong>Classes:</strong> ' +
            st.classification_counts.map(c => `${c.name} (${c.sample_count})`).join(', ') + '</div>';
        }
        statsEl.innerHTML =
          `<div class="telemetry">` +
          `<div><small>Total Points</small><b>${(st.point_count || 0).toLocaleString()}</b></div>` +
          `<div><small>Format</small><b>${(st.format || '-').toUpperCase()}</b></div>` +
          `<div><small>RGB</small><b>${st.has_rgb ? 'Yes' : 'No'}</b></div>` +
          `<div style="grid-column:1 / -1;min-width:0"><small>CRS</small><b class="small" style="display:block;overflow-wrap:anywhere;word-break:break-word;white-space:normal;max-height:4.2em;overflow:auto" title="${String(st.crs || 'Unknown').replace(/"/g, '&quot;')}">${(() => { const s = String(st.crs || 'Unknown'); const m = s.match(/EPSG::?(\d+)/i); const p = s.match(/PROJCS\["([^"]+)"/i); return m ? `EPSG:${m[1]}` : (p && p[1] !== 'unknown' ? p[1] : (s.length > 48 ? s.slice(0, 48) + '…' : s)); })()}</b></div>` +
          `</div>` +
          `<div class="muted small mono" style="margin-top:.35rem">Z: ${st.bounds.min[2]} → ${st.bounds.max[2]}</div>` + clsHtml;
      }

      const r = await fetch(`/api/projects/${CFG.projectId}/pointclouds/${assetId}/stream?max_points=${maxPts}${clipParams}`);
      if (!r.ok) {
        const err = await r.json().catch(() => ({ message: 'Stream unavailable.' }));
        statusEl.textContent = err.message;
        return;
      }
      const decoded = decodeBinary(await r.arrayBuffer());
      const posBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
      gl.bufferData(gl.ARRAY_BUFFER, decoded.pos, gl.STATIC_DRAW);
      const colBuf = gl.createBuffer();

      const sz = decoded.meta.bounds.size;
      const extent = Math.max(sz[0], sz[1], sz[2], 1.0);
      state = { ...decoded, posBuf, colBuf, extent };
      if (decoded.meta.has_rgb && colorMode === 'elev') {
        colorMode = 'rgb';
        document.querySelectorAll('.cmode-btn').forEach(btn => {
          btn.classList.toggle('active', btn.dataset.cmode === 'rgb');
        });
      }
      buildColorBuffer();
      dist = extent * 1.6;
      panX = 0; panY = 0;
      statusEl.textContent = `Showing ${decoded.count.toLocaleString()} of ${decoded.meta.total_points.toLocaleString()} pts (stride ${decoded.meta.stride})`;
      document.querySelectorAll('.pc-dl').forEach(a => {
        a.href = `/api/projects/${CFG.projectId}/pointclouds/${assetId}/export/${a.dataset.fmt}`;
      });
      draw();
    } catch (err) {
      statusEl.textContent = 'Error: ' + err.message;
    }
  }

  // Screen-space closest point picker for real coordinate inspection & 3D measurement
  canvas.addEventListener('dblclick', e => {
    if (!state || !lastMVP) return;
    const rect = canvas.getBoundingClientRect();
    const mx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const my = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
    const m = lastMVP;
    let bestIdx = -1, bestD2 = 0.004;
    const step = Math.max(1, Math.floor(state.count / 15000));
    for (let i = 0; i < state.count; i += step) {
      const x = state.pos[i * 3], y = state.pos[i * 3 + 1], z = state.pos[i * 3 + 2];
      const w = m[3] * x + m[7] * y + m[11] * z + m[15];
      if (w <= 0) continue;
      const sx = (m[0] * x + m[4] * y + m[8] * z + m[12]) / w;
      const sy = (m[1] * x + m[5] * y + m[9] * z + m[13]) / w;
      const d2 = (sx - mx) ** 2 + (sy - my) ** 2;
      if (d2 < bestD2) { bestD2 = d2; bestIdx = i; }
    }
    if (bestIdx < 0) { measureEl.textContent = 'No point close to double-click.'; return; }
    const ctr = state.meta.center;
    const world = [
      state.pos[bestIdx * 3] + ctr[0],
      state.pos[bestIdx * 3 + 1] + ctr[1],
      state.pos[bestIdx * 3 + 2] + ctr[2],
    ];
    pickedPts.push(world);
    if (pickedPts.length > 2) pickedPts = [world];
    if (pickedPts.length === 1) {
      measureEl.textContent = `P1: X=${world[0].toFixed(3)} Y=${world[1].toFixed(3)} Z=${world[2].toFixed(3)} (Class ${state.cls[bestIdx]})`;
    } else {
      const [a, b] = pickedPts;
      const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
      const d3 = Math.hypot(dx, dy, dz), dh = Math.hypot(dx, dy);
      measureEl.textContent = `3D Dist: ${d3.toFixed(3)} m | Horiz: ${dh.toFixed(3)} m | ΔZ: ${dz.toFixed(3)} m`;
    }
  });

  // UI listeners
  document.getElementById('pc-select')?.addEventListener('change', e => {
    if (e.target.value) loadCloud(e.target.value);
  });
  document.getElementById('pc-density')?.addEventListener('change', () => {
    if (activeAssetId) loadCloud(activeAssetId);
  });
  document.getElementById('pc-size')?.addEventListener('input', e => {
    pointSize = parseFloat(e.target.value);
    document.getElementById('pc-size-val').textContent = pointSize.toFixed(1) + ' px';
    draw();
  });
  document.querySelectorAll('.cmode-btn').forEach(b => b.addEventListener('click', () => {
    document.querySelectorAll('.cmode-btn').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    colorMode = b.dataset.cmode;
    buildColorBuffer();
    draw();
  }));
  document.getElementById('btn-clip')?.addEventListener('click', () => {
    if (!activeAssetId || !state) return;
    const minZPct = parseFloat(document.getElementById('clip-zmin').value) / 100;
    const maxZPct = parseFloat(document.getElementById('clip-zmax').value) / 100;
    const b = state.meta.bounds;
    const zSpan = b.max[2] - b.min[2];
    const q = `&minx=${b.min[0]}&miny=${b.min[1]}&minz=${(b.min[2] + zSpan * minZPct).toFixed(3)}` +
              `&maxx=${b.max[0]}&maxy=${b.max[1]}&maxz=${(b.min[2] + zSpan * maxZPct).toFixed(3)}`;
    loadCloud(activeAssetId, q);
  });
  document.getElementById('btn-reset')?.addEventListener('click', () => {
    yaw = 0.7; pitch = 0.5; panX = 0; panY = 0;
    if (state) dist = state.extent * 1.6;
    draw();
  });
  document.getElementById('btn-fullscreen')?.addEventListener('click', () => {
    const el = canvas.parentElement;
    if (!document.fullscreenElement) el.requestFullscreen?.();
    else document.exitFullscreen?.();
  });

  // Orbit / pan / zoom
  let drag = null;
  canvas.addEventListener('contextmenu', e => e.preventDefault());
  canvas.addEventListener('pointerdown', e => {
    drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointerup', () => drag = null);
  canvas.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (drag.pan) {
      const s = dist * 0.002; panX -= dx * s; panY += dy * s;
    } else {
      yaw -= dx * 0.008;
      pitch = Math.max(-1.5, Math.min(1.5, pitch + dy * 0.008));
    }
    drag = { ...drag, x: e.clientX, y: e.clientY };
    draw();
  });
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    dist = Math.max(0.1, dist * (e.deltaY > 0 ? 1.12 : 0.89));
    draw();
  }, { passive: false });

  window.addEventListener('resize', resize);
  resize();
  const initial = document.getElementById('pc-select')?.value;
  if (initial) loadCloud(initial);
})();

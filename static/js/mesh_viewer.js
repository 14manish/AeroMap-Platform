(() => {
  const CFG = window.MESH_CFG || {};
  const canvas = document.getElementById('mesh-canvas');
  if (!canvas || !CFG.projectId) return;

  const gl = canvas.getContext('webgl', { antialias: true }) || canvas.getContext('experimental-webgl');
  const statusEl = document.getElementById('mesh-status');
  const statsEl = document.getElementById('mesh-stats');

  if (!gl) {
    statusEl.textContent = 'WebGL is unavailable in this browser.';
    return;
  }

  // Shaders: Phong shading + surface normal inspection
  const VS = `
    attribute vec3 aPos;
    attribute vec3 aNorm;
    uniform mat4 uMVP;
    varying vec3 vNorm;
    varying vec3 vPos;
    void main() {
      vNorm = aNorm;
      vPos = aPos;
      gl_Position = uMVP * vec4(aPos, 1.0);
    }
  `;
  const FS = `
    precision mediump float;
    varying vec3 vNorm;
    varying vec3 vPos;
    uniform int uMode; // 0=shaded, 1=wireframe, 2=normals
    void main() {
      vec3 n = normalize(vNorm);
      if (uMode == 1) {
        gl_FragColor = vec4(0.13, 0.83, 0.93, 1.0);
        return;
      }
      if (uMode == 2) {
        gl_FragColor = vec4(n * 0.5 + 0.5, 1.0);
        return;
      }
      vec3 l1 = normalize(vec3(0.6, 0.8, 0.5));
      vec3 l2 = normalize(vec3(-0.5, -0.3, 0.7));
      float d1 = abs(dot(n, l1));
      float d2 = abs(dot(n, l2)) * 0.35;
      float amb = 0.25;
      vec3 base = vec3(0.76, 0.82, 0.87);
      gl_FragColor = vec4(base * (amb + d1 * 0.65 + d2), 1.0);
    }
  `;

  function compile(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  const prog = gl.createProgram();
  gl.attachShader(prog, compile(gl.VERTEX_SHADER, VS));
  gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(prog);
  gl.useProgram(prog);

  const locPos = gl.getAttribLocation(prog, 'aPos');
  const locNorm = gl.getAttribLocation(prog, 'aNorm');
  const uMVP = gl.getUniformLocation(prog, 'uMVP');
  const uMode = gl.getUniformLocation(prog, 'uMode');

  // Minimal 4x4 matrix math (column-major)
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
    for (let i = 0; i < 4; i++) {
      for (let j = 0; j < 4; j++) {
        o[i * 4 + j] = a[j] * b[i * 4] + a[4 + j] * b[i * 4 + 1] + a[8 + j] * b[i * 4 + 2] + a[12 + j] * b[i * 4 + 3];
      }
    }
    return o;
  }

  // Camera state
  let yaw = 0.7, pitch = 0.45, dist = 3.0, panX = 0, panY = 0;
  let renderMode = 0;
  let meshData = null; // { posBuf, normBuf, idxBuf, wireBuf, idxCount, wireCount, idxType, radius }

  function parseGlb(buffer) {
    const dv = new DataView(buffer);
    if (dv.getUint32(0, true) !== 0x46546C67) throw new Error('Not a valid GLB binary.');
    const jsonLen = dv.getUint32(12, true);
    const jsonText = new TextDecoder().decode(new Uint8Array(buffer, 20, jsonLen));
    const gltf = JSON.parse(jsonText);
    const binStart = 20 + jsonLen + 8;
    const bin = buffer.slice(binStart);

    const exts = gltf.extensionsUsed || [];
    if (exts.includes('KHR_draco_mesh_compression')) {
      throw new Error('This GLB uses Draco compression, which the offline WebGL viewer cannot decode. Select or upload the uncompressed .obj/.ply/.glb mesh.');
    }

    const readAccessor = idx => {
      const acc = gltf.accessors[idx];
      if (!acc || acc.bufferView === undefined) {
        throw new Error('GLB accessor is missing bufferView data (compressed or external buffer unsupported).');
      }
      const bv = gltf.bufferViews[acc.bufferView];
      const off = (bv.byteOffset || 0) + (acc.byteOffset || 0);
      const compCount = acc.type === 'VEC3' ? 3 : (acc.type === 'VEC2' ? 2 : 1);
      const n = acc.count * compCount;
      if (acc.componentType === 5126) return new Float32Array(bin, off, n);
      if (acc.componentType === 5125) return new Uint32Array(bin, off, n);
      if (acc.componentType === 5123) return new Uint16Array(bin, off, n);
      throw new Error('Unsupported GLB component type ' + acc.componentType);
    };

    const prims = [];
    for (const mesh of (gltf.meshes || [])) {
      for (const p of (mesh.primitives || [])) {
        if (p.attributes && p.attributes.POSITION !== undefined) prims.push(p);
      }
    }
    if (!prims.length) throw new Error('GLB contains no renderable mesh primitives.');

    let totalVerts = 0, totalIdx = 0;
    const parts = prims.map(p => {
      const pos = readAccessor(p.attributes.POSITION);
      const norm = p.attributes.NORMAL !== undefined ? readAccessor(p.attributes.NORMAL) : null;
      const idx = p.indices !== undefined ? readAccessor(p.indices) : null;
      totalVerts += pos.length / 3;
      totalIdx += idx ? idx.length : (pos.length / 3);
      return { pos, norm, idx };
    });

    const rawPos = new Float32Array(totalVerts * 3);
    const rawNorm = new Float32Array(totalVerts * 3);
    const indices = new Uint32Array(totalIdx);
    let vOff = 0, iOff = 0, hasAnyNorm = false;
    for (const pt of parts) {
      rawPos.set(pt.pos, vOff * 3);
      if (pt.norm) {
        rawNorm.set(pt.norm, vOff * 3);
        hasAnyNorm = true;
      } else {
        for (let k = 0; k < pt.pos.length; k += 3) rawNorm[vOff * 3 + k + 2] = 1;
      }
      if (pt.idx) {
        for (let k = 0; k < pt.idx.length; k++) indices[iOff + k] = pt.idx[k] + vOff;
        iOff += pt.idx.length;
      } else {
        const cnt = pt.pos.length / 3;
        for (let k = 0; k < cnt; k++) indices[iOff + k] = vOff + k;
        iOff += cnt;
      }
      vOff += pt.pos.length / 3;
    }

    // Center & scale model for clean camera framing
    let minX = Infinity, minY = Infinity, minZ = Infinity, maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (let i = 0; i < rawPos.length; i += 3) {
      if (rawPos[i] < minX) minX = rawPos[i]; if (rawPos[i] > maxX) maxX = rawPos[i];
      if (rawPos[i + 1] < minY) minY = rawPos[i + 1]; if (rawPos[i + 1] > maxY) maxY = rawPos[i + 1];
      if (rawPos[i + 2] < minZ) minZ = rawPos[i + 2]; if (rawPos[i + 2] > maxZ) maxZ = rawPos[i + 2];
    }
    const cx = (minX + maxX) * 0.5, cy = (minY + maxY) * 0.5, cz = (minZ + maxZ) * 0.5;
    const extent = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 0.001);
    const pos = new Float32Array(rawPos.length);
    for (let i = 0; i < rawPos.length; i += 3) {
      pos[i] = rawPos[i] - cx;
      pos[i + 1] = rawPos[i + 1] - cy;
      pos[i + 2] = rawPos[i + 2] - cz;
    }
    return { pos, norm: rawNorm, indices: hasAnyNorm || totalIdx ? indices : null, extent, verts: rawPos.length / 3, tris: indices.length / 3 };
  }

  function buildWireIndices(indices) {
    const out = new Uint32Array(indices.length * 2);
    let o = 0;
    for (let i = 0; i < indices.length; i += 3) {
      const a = indices[i], b = indices[i + 1], c = indices[i + 2];
      out[o++] = a; out[o++] = b;
      out[o++] = b; out[o++] = c;
      out[o++] = c; out[o++] = a;
    }
    return out;
  }

  function uploadMesh(m) {
    const extUint = gl.getExtension('OES_element_index_uint');
    const posBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, m.pos, gl.STATIC_DRAW);

    const normBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, normBuf);
    gl.bufferData(gl.ARRAY_BUFFER, m.norm, gl.STATIC_DRAW);

    let idxBuf = null, wireBuf = null, idxCount = 0, wireCount = 0, idxType = gl.UNSIGNED_SHORT;
    if (m.indices) {
      const use32 = m.indices instanceof Uint32Array && extUint;
      const idxArr = use32 ? m.indices : new Uint16Array(m.indices);
      idxType = use32 ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;
      idxBuf = gl.createBuffer();
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, idxBuf);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idxArr, gl.STATIC_DRAW);
      idxCount = idxArr.length;

      if (m.tris <= 250000 && extUint) {
        const wIdx = buildWireIndices(m.indices);
        wireBuf = gl.createBuffer();
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, wireBuf);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, wIdx, gl.STATIC_DRAW);
        wireCount = wIdx.length;
      }
    }
    dist = m.extent * 1.85;
    panX = 0; panY = 0;
    meshData = { posBuf, normBuf, idxBuf, wireBuf, idxCount, wireCount, idxType, extent: m.extent };
  }

  function resize() {
    const r = canvas.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, r.width * dpr);
    canvas.height = Math.max(1, r.height * dpr);
    gl.viewport(0, 0, canvas.width, canvas.height);
    draw();
  }

  function draw() {
    gl.clearColor(0.05, 0.08, 0.12, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    if (!meshData) return;

    const aspect = canvas.width / Math.max(1, canvas.height);
    const far = Math.max(100, meshData.extent * 25);
    const proj = perspective(Math.PI / 4, aspect, meshData.extent * 0.005, far);
    const ex = dist * Math.cos(pitch) * Math.sin(yaw) + panX;
    const ey = dist * Math.cos(pitch) * Math.cos(yaw) + panY;
    const ez = dist * Math.sin(pitch);
    const view = lookAt([ex, ey, ez], [panX, panY, 0], [0, 0, 1]);
    gl.uniformMatrix4fv(uMVP, false, mul(proj, view));

    gl.bindBuffer(gl.ARRAY_BUFFER, meshData.posBuf);
    gl.enableVertexAttribArray(locPos);
    gl.vertexAttribPointer(locPos, 3, gl.FLOAT, false, 0, 0);

    gl.bindBuffer(gl.ARRAY_BUFFER, meshData.normBuf);
    gl.enableVertexAttribArray(locNorm);
    gl.vertexAttribPointer(locNorm, 3, gl.FLOAT, false, 0, 0);

    if (renderMode === 1 && meshData.wireBuf) {
      gl.uniform1i(uMode, 1);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, meshData.wireBuf);
      gl.drawElements(gl.LINES, meshData.wireCount, gl.UNSIGNED_INT, 0);
    } else if (meshData.idxBuf) {
      gl.uniform1i(uMode, renderMode === 2 ? 2 : 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, meshData.idxBuf);
      gl.drawElements(gl.TRIANGLES, meshData.idxCount, meshData.idxType, 0);
    }
  }

  async function loadAsset(assetId) {
    statusEl.textContent = 'Loading 3D mesh...';
    document.querySelectorAll('.mesh-dl').forEach(a => {
      a.href = `/api/projects/${CFG.projectId}/meshes/${assetId}/export/${a.dataset.fmt}`;
    });
    try {
      const statsRes = await fetch(`/api/projects/${CFG.projectId}/meshes/${assetId}/stats`);
      const sd = await statsRes.json();
      if (sd.ok && statsEl) {
        const st = sd.stats;
        statsEl.innerHTML =
          `<div class="telemetry">` +
          `<div><small>Vertices</small><b>${(st.vertex_count || 0).toLocaleString()}</b></div>` +
          `<div><small>Faces</small><b>${(st.face_count || 0).toLocaleString()}</b></div>` +
          `<div><small>Format</small><b>${(st.format || '-').toUpperCase()}</b></div>` +
          `<div><small>File Size</small><b>${((st.file_size || 0) / 1024).toFixed(1)} KB</b></div>` +
          `</div>` +
          ((st.texture_count || st.material_count)
            ? `<div class="muted small" style="margin-top:.35rem">Textures: ${st.texture_count || 0} · Materials: ${st.material_count || 0}</div>`
            : (st.has_materials ? `<div class="muted small" style="margin-top:.35rem">Materials: MTL referenced${st.uv_count ? ` · ${st.uv_count.toLocaleString()} UVs` : ''}</div>` : '')) +
          (st.surface_area ? `<div class="muted small" style="margin-top:.35rem">Surface area: ${st.surface_area.toLocaleString()} units²</div>` : '') +
          `<div class="muted small mono" style="margin-top:.25rem">Size: ${st.bounds.size.join(' × ')}</div>`;
      }
      const r = await fetch(`/api/projects/${CFG.projectId}/meshes/${assetId}/preview`);
      if (!r.ok) {
        const err = await r.json().catch(() => ({ message: 'Preview unavailable' }));
        statusEl.textContent = err.message;
        return;
      }
      const buf = await r.arrayBuffer();
      const parsed = parseGlb(buf);
      uploadMesh(parsed);
      statusEl.textContent = `Loaded ${parsed.verts.toLocaleString()} vertices, ${parsed.tris.toLocaleString()} triangles`;
      draw();
    } catch (err) {
      statusEl.textContent = 'Error: ' + err.message;
    }
  }

  // Controls
  document.getElementById('mesh-select')?.addEventListener('change', e => {
    if (e.target.value) loadAsset(e.target.value);
  });
  document.querySelectorAll('.mode-btn').forEach(b => b.addEventListener('click', () => {
    document.querySelectorAll('.mode-btn').forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    renderMode = parseInt(b.dataset.mode, 10);
    draw();
  }));
  document.getElementById('btn-reset')?.addEventListener('click', () => {
    yaw = 0.7; pitch = 0.45;
    if (meshData) dist = meshData.extent * 1.85;
    panX = 0; panY = 0; draw();
  });
  document.getElementById('btn-fullscreen')?.addEventListener('click', () => {
    const el = canvas.parentElement;
    if (!document.fullscreenElement) el.requestFullscreen?.();
    else document.exitFullscreen?.();
  });

  // Mouse orbit/pan/zoom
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
      const s = dist * 0.002;
      panX -= dx * s; panY += dy * s;
    } else {
      yaw -= dx * 0.008;
      pitch = Math.max(-1.5, Math.min(1.5, pitch + dy * 0.008));
    }
    drag = { ...drag, x: e.clientX, y: e.clientY };
    draw();
  });
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    dist = Math.max(0.05, dist * (e.deltaY > 0 ? 1.12 : 0.89));
    draw();
  }, { passive: false });

  window.addEventListener('resize', resize);
  resize();

  const initial = document.getElementById('mesh-select')?.value;
  if (initial) loadAsset(initial);
})();

/* ==========================================================================
   video_editor.js — Reproductor frame-accurate, ROI Crop, AOIs (Rect + Polígono)
   y edición completa de bloques guardados
   ========================================================================== */
(() => {
  const { $, state, setStatus, api, getFPS, leerParametros, subirSensoresASesion, escapeHtml } = window.Studio;
  const movie = $('movie'), overlay = $('gazeOverlay'), octx = overlay.getContext('2d');
  const board = $('board'), ctx = board.getContext('2d');

  // Estado Zoom/Pan del Video
  let vZoom = 1, vPanX = 0, vPanY = 0, vPanning = false, vPanStart = null;
  // Estado Zoom/Pan del Editor AOI/ROI
  let bZoom = 1, bPanX = 0, bPanY = 0, bTool = 'rect', bPanning = false, bPanStart = null;
  let dragMode = null, dragCorner = null, dragOffset = null, anchor = null;
  let polyDraft = [], mouseBoardPt = null;

  function switchCaptureSubtab(tab) {
    const isVideo = tab === 'video';
    $('videoPanel').hidden = !isVideo;
    $('editorPanel').hidden = isVideo;
    $('videoQuickTools').hidden = !isVideo;
    $('tabVideoStage').classList.toggle('active', isVideo);
    $('tabEditorStage').classList.toggle('active', !isVideo);
    if (!isVideo) {
      if (!state.foto && movie.readyState >= 2) capturarFrame();
      pintar();
    }
  }
  $('tabVideoStage').onclick = () => switchCaptureSubtab('video');
  $('tabEditorStage').onclick = () => switchCaptureSubtab('editor');

  function duracionActual() {
    if (Number.isFinite(movie.duration) && movie.duration > 0) return movie.duration;
    return state.metaInfo ? state.metaInfo.duracion_gaze : 0;
  }
  function totalFrames() { return Math.max(1, Math.round(duracionActual() * getFPS())); }
  function frameActual() { return Math.min(totalFrames() - 1, Math.max(0, Math.round(movie.currentTime * getFPS()))); }

  function irAFotograma(f) {
    const fps = getFPS();
    const maxF = totalFrames() - 1;
    const target = Math.min(maxF, Math.max(0, Math.round(f)));
    movie.pause();
    $('playBtn').textContent = 'Play';
    movie.currentTime = (target + 0.002) / fps;
  }

  function syncSegDesdeFrames() {
    const fps = getFPS();
    const fi = Math.max(0, Math.round($('fStart').valueAsNumber || 0));
    const ff = Math.max(fi, Math.round($('fEnd').valueAsNumber || 0));
    $('start').value = (fi / fps).toFixed(3);
    $('end').value = ((ff + 1) / fps).toFixed(3);
    state.dirty = true;
  }

  function syncFramesDesdeSeg() {
    const fps = getFPS();
    const s = Math.max(0, $('start').valueAsNumber || 0);
    const t = Math.max(s, $('end').valueAsNumber || 0);
    $('fStart').value = Math.round(s * fps);
    $('fEnd').value = Math.max(Math.round(s * fps), Math.round(t * fps) - 1);
    state.dirty = true;
  }

  function actualizarMetaRes() {
    if (!state.metaInfo) return;
    const res = movie.videoWidth
      ? (movie.videoWidth + '×' + movie.videoHeight)
      : (state.metaInfo.ancho_meta ? (state.metaInfo.ancho_meta + '×' + state.metaInfo.alto_meta) : '1920×1080');
    $('m-res').textContent = res + (state.metaInfo.tiene_3d ? ' · 3D' : ' · 2D');
  }

  function cargarVideo(file) {
    movie.removeAttribute('src'); movie.load();
    if (state.videoUrl) URL.revokeObjectURL(state.videoUrl);
    state.bloques = []; state.editingBlockIdx = -1;
    resetEditor(); resetVideoZoom(); renderListaBloques();
    $('start').value = 0; $('end').value = ''; $('fStart').value = 0; $('fEnd').value = 0;
    state.videoUrl = URL.createObjectURL(file);
    movie.src = state.videoUrl;
  }
  window.Studio.cargarVideo = cargarVideo;

  window.Studio.onPreviewLoaded = meta => {
    actualizarMetaRes();
    if (!$('end').value && !Number.isFinite(movie.duration)) {
      $('end').value = meta.duracion_gaze.toFixed(3);
      syncFramesDesdeSeg();
    }
    renderTimeline();
  };

  window.Studio.onEnterCapture = () => {
    const hint = $('captureEmptyHint');
    if (hint) hint.hidden = Boolean(state.videoUrl || state.foto || state.files?.video || state.files?.gaze);
    renderTimeline();
    renderListaBloques();
    renderAoiList();
    actualizarRoiBadge();
    if (state.foto) pintar();
  };

  window.Studio.syncEditorFromState = () => {
    renderListaBloques();
    renderAoiList();
    actualizarRoiBadge();
    renderTimeline();
    if (state.foto) pintar();
  };

  // ==================== ZOOM/PAN VIDEO ====================
  function aplicarZoomVideo() {
    const vp = $('videoViewport');
    const maxX = Math.max(0, vp.clientWidth * (vZoom - 1));
    const maxY = Math.max(0, vp.clientHeight * (vZoom - 1));
    vPanX = Math.min(0, Math.max(-maxX, vPanX));
    vPanY = Math.min(0, Math.max(-maxY, vPanY));
    $('videoStage').style.transform = `translate(${vPanX}px, ${vPanY}px) scale(${vZoom})`;
    const b = $('videoZoomBadge');
    b.hidden = vZoom <= 1.01;
    b.textContent = Math.round(vZoom * 100) + '%';
    vp.style.cursor = vZoom > 1.01 ? (vPanning ? 'grabbing' : 'grab') : 'default';
  }
  function resetVideoZoom() { vZoom = 1; vPanX = 0; vPanY = 0; aplicarZoomVideo(); }
  function ajustarZoomVideo(nuevoZoom, cxRatio = 0.5, cyRatio = 0.5) {
    const vp = $('videoViewport');
    const prev = vZoom;
    vZoom = Math.min(4, Math.max(1, nuevoZoom));
    if (vZoom === 1) return resetVideoZoom();
    const cx = vp.clientWidth * cxRatio, cy = vp.clientHeight * cyRatio;
    vPanX = cx - ((cx - vPanX) / prev) * vZoom;
    vPanY = cy - ((cy - vPanY) / prev) * vZoom;
    aplicarZoomVideo();
  }
  $('vZoomIn').onclick = () => ajustarZoomVideo(vZoom + 0.5);
  $('vZoomOut').onclick = () => ajustarZoomVideo(vZoom - 0.5);
  $('vZoomReset').onclick = resetVideoZoom;

  const vVp = $('videoViewport');
  vVp.onwheel = e => {
    if (!movie.src) return;
    e.preventDefault();
    const r = vVp.getBoundingClientRect();
    ajustarZoomVideo(vZoom + (e.deltaY < 0 ? 0.35 : -0.35), (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
  };
  vVp.onpointerdown = e => {
    if (vZoom <= 1.01) return;
    vPanning = true; vPanStart = [e.clientX - vPanX, e.clientY - vPanY];
    vVp.setPointerCapture(e.pointerId); aplicarZoomVideo();
  };
  vVp.onpointermove = e => {
    if (!vPanning) return;
    vPanX = e.clientX - vPanStart[0]; vPanY = e.clientY - vPanStart[1];
    aplicarZoomVideo();
  };
  vVp.onpointerup = vVp.onpointercancel = () => { vPanning = false; aplicarZoomVideo(); };

  // ==================== TRANSPORTE Y MIRADA EN VIVO ====================
  movie.onloadedmetadata = () => {
    if (!$('end').value) $('end').value = movie.duration.toFixed(3);
    syncFramesDesdeSeg();
    actualizarMetaRes();
    renderTimeline();
  };
  movie.onplay = () => { $('playBtn').textContent = 'Pausa'; };
  movie.onpause = () => { $('playBtn').textContent = 'Play'; };
  movie.onerror = () => setStatus('No se pudo reproducir el video. Verifica que sea MP4 compatible.', true);

  $('playBtn').onclick = () => { if (movie.paused) movie.play(); else movie.pause(); };
  $('stepM25').onclick = () => irAFotograma(frameActual() - 25);
  $('stepM5').onclick = () => irAFotograma(frameActual() - 5);
  $('stepM1').onclick = () => irAFotograma(frameActual() - 1);
  $('stepP1').onclick = () => irAFotograma(frameActual() + 1);
  $('stepP5').onclick = () => irAFotograma(frameActual() + 5);
  $('stepP25').onclick = () => irAFotograma(frameActual() + 25);
  $('playRate').onchange = () => { movie.playbackRate = Number($('playRate').value) || 1; };
  $('muteBtn').onclick = () => { movie.muted = !movie.muted; $('muteBtn').textContent = movie.muted ? 'Silenciado' : 'Audio'; };

  function buscarTiempo(arr, t) {
    let lo = 0, hi = arr.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (arr[mid] < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  function dibujarMiradaVivo() {
    requestAnimationFrame(dibujarMiradaVivo);
    if (state.currentView !== 'capture' || $('videoPanel').hidden) return;
    const w = movie.clientWidth, h = movie.clientHeight;
    const dur = duracionActual();
    const curF = frameActual(), totF = totalFrames() - 1;
    $('hudFrame').textContent = `${curF} / ${totF}`;
    $('hudTime').textContent = `${movie.currentTime.toFixed(3)} s`;

    if (dur > 0) {
      $('tlHead').style.left = Math.min(100, Math.max(0, (movie.currentTime / dur) * 100)) + '%';
    }
    if (!w || !h) return;
    if (overlay.width !== w || overlay.height !== h) { overlay.width = w; overlay.height = h; }
    octx.clearRect(0, 0, w, h);

    const gp = state.gazePreview;
    if (!gp || !gp.t.length) return;
    const origen = Number($('origen').value) || 0;
    const tSensor = movie.currentTime + origen;
    const idx = buscarTiempo(gp.t, tSensor);
    if (Math.abs(gp.t[idx] - tSensor) > 0.25) {
      $('hudGaze').textContent = 'Sin señal'; $('hudPup').textContent = '—'; $('hudZ').textContent = '—';
      return;
    }
    const gx0 = gp.x[idx], gy0 = gp.y[idx];
    const vw = movie.videoWidth || state.metaInfo?.ancho_meta || 1920;
    const vh = movie.videoHeight || state.metaInfo?.alto_meta || 1080;
    $('hudGaze').textContent = (gx0 !== null && gy0 !== null) ? `(${Math.round(gx0 * vw)}, ${Math.round(gy0 * vh)}) px` : 'Parpadeo / Fuera';
    $('hudPup').textContent = gp.pup[idx] !== null ? `${gp.pup[idx].toFixed(2)} mm` : '—';
    $('hudZ').textContent = gp.z[idx] !== null ? `${Math.round(gp.z[idx])} mm` : '—';

    if (!$('toggleGaze').checked) return;
    const start = Math.max(0, idx - 8);
    for (let i = start; i <= idx; i++) {
      const gx = gp.x[i], gy = gp.y[i];
      if (gx === null || gy === null) continue;
      const alpha = (i - start + 1) / (idx - start + 1);
      const px = gx * w, py = gy * h;
      if (i < idx) {
        octx.beginPath();
        octx.arc(px, py, 2.5 + alpha * 3.5, 0, Math.PI * 2);
        octx.fillStyle = `rgba(245,158,11,${(alpha * 0.5).toFixed(2)})`;
        octx.fill();
      } else {
        octx.beginPath();
        octx.arc(px, py, 13, 0, Math.PI * 2);
        octx.fillStyle = 'rgba(0,119,182,0.22)';
        octx.fill();
        octx.lineWidth = 2.6;
        octx.strokeStyle = '#f59e0b';
        octx.stroke();
        octx.beginPath();
        octx.arc(px, py, 3, 0, Math.PI * 2);
        octx.fillStyle = '#ffffff';
        octx.fill();
      }
    }
  }
  requestAnimationFrame(dibujarMiradaVivo);

  // ==================== TIMELINE Y EVENTOS ====================
  function categoriasVisibles() {
    const c = [];
    if ($('fltExp').checked) c.push('experimento');
    if ($('fltTtl').checked) c.push('ttl');
    if ($('fltSys').checked) c.push('sistema');
    return c;
  }

  function renderTimeline() {
    const bar = $('timelineBar'), head = $('tlHead');
    bar.replaceChildren(head);
    const dur = duracionActual();
    if (dur <= 0) return;
    const origen = Number($('origen').value) || 0;
    const cats = categoriasVisibles();

    state.bloques.forEach(b => {
      const d = document.createElement('div');
      d.className = 'tl-block';
      d.style.left = (b.t_ini / dur * 100) + '%';
      d.style.width = Math.max(0.8, (b.t_fin - b.t_ini) / dur * 100) + '%';
      d.textContent = b.nombre;
      d.title = `${b.nombre} (F: ${b.frame_inicio}–${b.frame_fin} | ${b.t_ini.toFixed(2)}–${b.t_fin.toFixed(2)} s)`;
      d.onclick = ev => { ev.stopPropagation(); irAFotograma(b.frame_inicio); };
      bar.append(d);
    });

    state.eventosPreview.filter(e => cats.includes(e.cat)).forEach(ev => {
      const tVid = ev.t - origen;
      if (tVid < 0 || tVid > dur) return;
      const m = document.createElement('div');
      m.className = 'tl-ev cat-' + ev.cat;
      m.style.left = (tVid / dur * 100) + '%';
      m.title = `[${ev.cat.toUpperCase()}] F:${Math.round(tVid * getFPS())} (${tVid.toFixed(2)} s) · ${ev.label}`;
      m.onclick = e => { e.stopPropagation(); irAFotograma(Math.round(tVid * getFPS())); };
      bar.append(m);
    });
  }

  ['fltExp', 'fltTtl', 'fltSys'].forEach(id => $(id).onchange = renderTimeline);
  $('origen').oninput = renderTimeline;
  $('fpsInput').onchange = () => { syncFramesDesdeSeg(); renderTimeline(); };

  $('timelineBar').onclick = e => {
    const dur = duracionActual(); if (dur <= 0) return;
    const r = $('timelineBar').getBoundingClientRect();
    const t = Math.min(dur, Math.max(0, ((e.clientX - r.left) / r.width) * dur));
    irAFotograma(Math.round(t * getFPS()));
  };

  $('setStart').onclick = () => { $('fStart').value = frameActual(); syncSegDesdeFrames(); setStatus(`Inicio marcado en fotograma ${$('fStart').value}.`); };
  $('setEnd').onclick = () => { $('fEnd').value = frameActual(); syncSegDesdeFrames(); setStatus(`Fin marcado en fotograma ${$('fEnd').value}.`); };
  $('fStart').oninput = syncSegDesdeFrames;
  $('fEnd').oninput = syncSegDesdeFrames;
  $('start').oninput = syncFramesDesdeSeg;
  $('end').oninput = syncFramesDesdeSeg;
  $('nombre').oninput = () => { state.dirty = true; };

  $('autoBlocks').onclick = () => {
    const dur = duracionActual(), fps = getFPS(), cats = categoriasVisibles();
    if (!dur || !state.eventosPreview.length) return;
    const origen = Number($('origen').value) || 0;
    const evs = state.eventosPreview
      .filter(e => cats.includes(e.cat))
      .map(e => ({ t: e.t - origen, label: e.label }))
      .filter(e => e.t >= 0 && e.t < dur)
      .sort((a, b) => a.t - b.t);
    const limpios = [];
    for (const e of evs) {
      if (!limpios.length || Math.abs(e.t - limpios[limpios.length - 1].t) >= 0.08) limpios.push(e);
    }
    if (!limpios.length) return setStatus('Activa una categoría de eventos visible dentro del video.', true);

    let imgData = null;
    if (state.foto) imgData = state.foto.toDataURL('image/jpeg', 0.84);
    else if (movie.readyState >= 2) { capturarFrame(); imgData = state.foto.toDataURL('image/jpeg', 0.84); }

    const common = {
      recorte: state.roiCrop ? { ...state.roiCrop } : null,
      recortar_aoi: $('cropToAoi').checked,
      filtrar_metricas_recorte: $('filterMetricsToCrop').checked,
      apartados: clonarAreas(state.areas),
      imagen: imgData,
    };

    const nuevos = [];
    if (limpios[0].t > 0.5) {
      const ff = Math.max(0, Math.round(limpios[0].t * fps) - 1);
      nuevos.push({ nombre: 'Pre-evento', frame_inicio: 0, frame_fin: ff, fps, t_ini: 0, t_fin: (ff + 1) / fps, ...common });
    }
    for (let i = 0; i < limpios.length; i++) {
      const fi = Math.round(limpios[i].t * fps);
      const tFin = i + 1 < limpios.length ? limpios[i + 1].t : dur;
      const ff = Math.max(fi, Math.round(tFin * fps) - 1);
      if ((ff + 1 - fi) / fps >= 0.1) {
        nuevos.push({
          nombre: `${i + 1}. ${limpios[i].label}`,
          frame_inicio: fi, frame_fin: ff, fps, t_ini: fi / fps, t_fin: (ff + 1) / fps,
          ...common, apartados: clonarAreas(state.areas),
        });
      }
    }
    state.bloques = nuevos; state.dirty = false; state.editingBlockIdx = -1;
    renderListaBloques(); renderTimeline();
    setStatus(`Se generaron ${state.bloques.length} bloques desde los eventos seleccionados.`);
  };

  // Atajos de teclado
  document.addEventListener('keydown', e => {
    if (state.currentView !== 'capture') return;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
    const k = e.key.toLowerCase();
    if (k === 'escape' && polyDraft.length) {
      polyDraft = []; $('finishPolyBtn').hidden = true; pintar(); return;
    }
    if (k === 'enter' && bTool === 'poly' && polyDraft.length >= 3) {
      e.preventDefault(); cerrarPoligono(); return;
    }
    if (k === ' ') { e.preventDefault(); $('playBtn').click(); }
    else if (k === 'a') { e.preventDefault(); irAFotograma(frameActual() - 1); }
    else if (k === 'd') { e.preventDefault(); irAFotograma(frameActual() + 1); }
    else if (k === 'q') { e.preventDefault(); irAFotograma(frameActual() - 25); }
    else if (k === 'e') { e.preventDefault(); irAFotograma(frameActual() + 25); }
    else if (k === 'i') { e.preventDefault(); $('setStart').click(); }
    else if (k === 'f') { e.preventDefault(); $('setEnd').click(); }
    else if (k === 'c') { e.preventDefault(); $('freeze').click(); }
    else if (k === 'z' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $('undoArea').click(); }
  });

  // ==================== EDITOR ROI + AOIs (Estáticas y Dinámicas) ====================
  function clonarKeyframes(kfs) {
    if (!Array.isArray(kfs) || !kfs.length) return undefined;
    return kfs.map(k => ({
      frame: Number(k.frame),
      x1: k.x1, y1: k.y1, x2: k.x2, y2: k.y2,
      puntos: k.puntos ? k.puntos.map(p => [p[0], p[1]]) : undefined,
    }));
  }

  function clonarAreas(arr) {
    return (arr || []).map(a => {
      const out = {
        ...a,
        puntos: a.puntos ? a.puntos.map(p => [p[0], p[1]]) : undefined,
      };
      if (Array.isArray(a.keyframes) && a.keyframes.length) out.keyframes = clonarKeyframes(a.keyframes);
      else delete out.keyframes;
      if (a.start_frame == null || a.start_frame === '') delete out.start_frame;
      if (a.end_frame == null || a.end_frame === '') delete out.end_frame;
      return out;
    });
  }

  function esAoiDinamicaJS(a) {
    if (!a) return false;
    return a.start_frame != null || a.end_frame != null || (Array.isArray(a.keyframes) && a.keyframes.length > 0);
  }

  function interpolarAoiJS(a, frame) {
    if (!a) return null;
    const f = Number(frame || 0);
    const inRange = (a.start_frame == null || f >= Number(a.start_frame)) && (a.end_frame == null || f <= Number(a.end_frame));
    const kfs = Array.isArray(a.keyframes) ? a.keyframes : [];
    if (!kfs.length) return { ...a, _active: inRange };

    let g;
    if (kfs.length === 1 || f <= kfs[0].frame) {
      g = kfs[0];
    } else if (f >= kfs[kfs.length - 1].frame) {
      g = kfs[kfs.length - 1];
    } else {
      let k0 = kfs[0], k1 = kfs[kfs.length - 1];
      for (let i = 0; i < kfs.length - 1; i++) {
        if (kfs[i].frame <= f && f <= kfs[i + 1].frame) { k0 = kfs[i]; k1 = kfs[i + 1]; break; }
      }
      const denom = k1.frame - k0.frame;
      const alpha = denom > 1e-9 ? (f - k0.frame) / denom : 0;
      if (a.tipo === 'poly' && k0.puntos && k1.puntos && k0.puntos.length === k1.puntos.length) {
        const pts = k0.puntos.map((p, idx) => [
          Math.round((1 - alpha) * p[0] + alpha * k1.puntos[idx][0]),
          Math.round((1 - alpha) * p[1] + alpha * k1.puntos[idx][1]),
        ]);
        const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
        g = { puntos: pts, x1: Math.min(...xs), y1: Math.min(...ys), x2: Math.max(...xs), y2: Math.max(...ys) };
      } else {
        g = {
          x1: Math.round((1 - alpha) * k0.x1 + alpha * k1.x1),
          y1: Math.round((1 - alpha) * k0.y1 + alpha * k1.y1),
          x2: Math.round((1 - alpha) * k0.x2 + alpha * k1.x2),
          y2: Math.round((1 - alpha) * k0.y2 + alpha * k1.y2),
        };
      }
    }
    return {
      ...a,
      x1: g.x1, y1: g.y1, x2: g.x2, y2: g.y2,
      puntos: g.puntos ? g.puntos.map(p => [p[0], p[1]]) : a.puntos,
      _active: inRange,
    };
  }

  function sincronizarAoisAlFrame(frame) {
    const f = Number(frame ?? state.refFrame ?? 0);
    state.areas.forEach(a => {
      if (!Array.isArray(a.keyframes) || !a.keyframes.length) return;
      const geom = interpolarAoiJS(a, f);
      if (!geom) return;
      a.x1 = geom.x1; a.y1 = geom.y1; a.x2 = geom.x2; a.y2 = geom.y2;
      if (a.tipo === 'poly' && geom.puntos) a.puntos = geom.puntos.map(p => [p[0], p[1]]);
    });
  }

  function upsertKeyframeEnFrame(a, frame) {
    if (!a) return false;
    const f = Math.max(0, Math.round(Number(frame ?? state.refFrame ?? 0)));
    if (!Array.isArray(a.keyframes)) a.keyframes = [];
    if (a.tipo === 'poly') {
      const lockedN = a.vertex_count || (a.keyframes.length ? a.keyframes[0].puntos?.length : a.puntos?.length);
      if (!Array.isArray(a.puntos) || a.puntos.length < 3 || (lockedN && a.puntos.length !== lockedN)) {
        setStatus(`Polígono dinámico bloqueado en ${lockedN} vértices (orden 1..${lockedN}). Mueve los vértices existentes sin alterar su cantidad.`, true);
        return false;
      }
      a.vertex_count = lockedN;
      a.vertex_order_locked = true;
    }
    const entry = a.tipo === 'poly'
      ? { frame: f, puntos: a.puntos.map(p => [p[0], p[1]]), x1: a.x1, y1: a.y1, x2: a.x2, y2: a.y2 }
      : { frame: f, x1: a.x1, y1: a.y1, x2: a.x2, y2: a.y2 };
    const exIdx = a.keyframes.findIndex(k => Math.round(Number(k.frame)) === f);
    if (exIdx >= 0) a.keyframes[exIdx] = entry;
    else a.keyframes.push(entry);
    a.keyframes.sort((k1, k2) => Number(k1.frame) - Number(k2.frame));
    return true;
  }

  function actualizarRoiBadge() {
    const b = $('roiBadge');
    if (state.roiCrop) {
      const w = Math.round(state.roiCrop.x2 - state.roiCrop.x1);
      const h = Math.round(state.roiCrop.y2 - state.roiCrop.y1);
      b.textContent = `ROI: ${w}×${h} px`;
    } else if (state.areas.length) {
      b.textContent = 'Auto (AOIs)';
    } else {
      b.textContent = 'Escena completa';
    }
  }

  function aplicarZoomBoard() {
    const vp = $('boardViewport');
    const baseW = board.clientWidth || vp.clientWidth;
    const baseH = board.clientHeight || vp.clientHeight;
    const maxX = Math.max(0, baseW * bZoom - vp.clientWidth);
    const maxY = Math.max(0, baseH * bZoom - vp.clientHeight);
    bPanX = Math.min(0, Math.max(-maxX, bPanX));
    bPanY = Math.min(0, Math.max(-maxY, bPanY));
    board.style.transform = `translate(${bPanX}px, ${bPanY}px) scale(${bZoom})`;
    const b = $('boardZoomBadge');
    b.hidden = bZoom <= 1.01;
    b.textContent = Math.round(bZoom * 100) + '%';
  }
  function resetBoardZoom() { bZoom = 1; bPanX = 0; bPanY = 0; aplicarZoomBoard(); }
  function ajustarZoomBoard(nuevoZoom, cxRatio = 0.5, cyRatio = 0.5) {
    const vp = $('boardViewport');
    const prev = bZoom;
    bZoom = Math.min(4, Math.max(1, nuevoZoom));
    if (bZoom === 1) return resetBoardZoom();
    const cx = vp.clientWidth * cxRatio, cy = vp.clientHeight * cyRatio;
    bPanX = cx - ((cx - bPanX) / prev) * bZoom;
    bPanY = cy - ((cy - bPanY) / prev) * bZoom;
    aplicarZoomBoard();
  }

  function setBoardTool(mode) {
    bTool = mode;
    polyDraft = [];
    $('finishPolyBtn').hidden = true;
    $('modeRoiBtn').classList.toggle('tool-active', mode === 'roi');
    $('modeRectBtn').classList.toggle('tool-active', mode === 'rect');
    $('modePolyBtn').classList.toggle('tool-active', mode === 'poly');
    $('modePanBtn').classList.toggle('tool-active', mode === 'pan');
    board.style.cursor = mode === 'pan' ? 'grab' : 'crosshair';
    const tips = {
      roi: 'Arrastra sobre la imagen para definir el marco de recorte (ROI). Todo lo externo se ocultará en el mapa de calor.',
      rect: 'Arrastra para crear una AOI rectangular, o mueve/redimensiona esquinas de una existente.',
      poly: 'Haz clic en cada vértice del polígono (4+ puntos para superficies en perspectiva). Haz clic en el primer punto o pulsa Enter para cerrar.',
      pan: 'Arrastra para desplazarte sobre la imagen ampliada.',
    };
    $('editorTip').textContent = tips[mode] || '';
    pintar();
  }
  $('modeRoiBtn').onclick = () => setBoardTool('roi');
  $('modeRectBtn').onclick = () => setBoardTool('rect');
  $('modePolyBtn').onclick = () => setBoardTool('poly');
  $('modePanBtn').onclick = () => setBoardTool('pan');
  $('bZoomIn').onclick = () => ajustarZoomBoard(bZoom + 0.5);
  $('bZoomOut').onclick = () => ajustarZoomBoard(bZoom - 0.5);
  $('bZoomReset').onclick = resetBoardZoom;

  $('boardViewport').onwheel = e => {
    if (!state.foto) return;
    e.preventDefault();
    const r = $('boardViewport').getBoundingClientRect();
    ajustarZoomBoard(bZoom + (e.deltaY < 0 ? 0.35 : -0.35), (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
  };
  board.oncontextmenu = e => e.preventDefault();

  function resetEditor() {
    state.areas = []; state.roiCrop = null; state.selectedArea = -1;
    state.foto = null; state.refTime = null;
    anchor = null; dragMode = null; polyDraft = [];
    $('finishPolyBtn').hidden = true;
    $('areaName').value = 'Área 1';
    state.dirty = false;
    resetBoardZoom();
    renderAoiList();
    actualizarRoiBadge();
  }

  function capturarFrame() {
    if (movie.readyState < 2) throw Error('Espera a que cargue el video antes de capturar el fotograma.');
    movie.pause();
    board.width = movie.videoWidth;
    board.height = movie.videoHeight;
    const f = document.createElement('canvas');
    f.width = board.width; f.height = board.height;
    f.getContext('2d').drawImage(movie, 0, 0);
    state.foto = f;
    state.refTime = movie.currentTime;
    state.refFrame = frameActual();
    sincronizarAoisAlFrame(state.refFrame);
    $('capturedFrameLbl').textContent = `Frame #${state.refFrame} (${state.refTime.toFixed(3)} s)`;
    renderAoiDynPanel();
    pintar();
  }

  function cargarDataUrlEnBoard(dataUrl) {
    return new Promise(resolve => {
      if (!dataUrl) return resolve();
      const img = new Image();
      img.onload = () => {
        board.width = img.naturalWidth;
        board.height = img.naturalHeight;
        const f = document.createElement('canvas');
        f.width = board.width; f.height = board.height;
        f.getContext('2d').drawImage(img, 0, 0);
        state.foto = f;
        pintar();
        resolve();
      };
      img.onerror = () => resolve();
      img.src = dataUrl;
    });
  }

  $('freeze').onclick = () => {
    try {
      capturarFrame();
      switchCaptureSubtab('editor');
      state.dirty = true;
      renderAoiList();
      actualizarRoiBadge();
      setStatus(`Fotograma #${state.refFrame} capturado. Define tu marco de recorte (ROI) y/o áreas AOI.`);
    } catch (e) { setStatus(e.message, true); }
  };

  function handleRadius() { return Math.max(10, (board.width / 75) / Math.sqrt(bZoom)); }

  function posBoard(e) {
    const r = board.getBoundingClientRect();
    return [
      Math.min(board.width - 1, Math.max(0, Math.round((e.clientX - r.left) * board.width / r.width))),
      Math.min(board.height - 1, Math.max(0, Math.round((e.clientY - r.top) * board.height / r.height))),
    ];
  }

  function hitCorner(x, y, a) {
    const h = handleRadius();
    const corners = { nw: [a.x1, a.y1], ne: [a.x2, a.y1], sw: [a.x1, a.y2], se: [a.x2, a.y2] };
    for (const [k, [cx, cy]] of Object.entries(corners)) {
      if (Math.hypot(x - cx, y - cy) <= h) return k;
    }
    return null;
  }

  function hitPolyVertex(x, y, a) {
    if (a.tipo !== 'poly' || !a.puntos) return -1;
    const h = handleRadius();
    for (let i = 0; i < a.puntos.length; i++) {
      if (Math.hypot(x - a.puntos[i][0], y - a.puntos[i][1]) <= h) return i;
    }
    return -1;
  }

  function puntoEnPoligonoJS(x, y, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi)) inside = !inside;
    }
    return inside;
  }

  function recalcPolyBbox(a) {
    const xs = a.puntos.map(p => p[0]), ys = a.puntos.map(p => p[1]);
    a.x1 = Math.min(...xs); a.x2 = Math.max(...xs);
    a.y1 = Math.min(...ys); a.y2 = Math.max(...ys);
  }

  function pintar(tempRect = null, tempRoi = null) {
    if (!state.foto) return;
    ctx.drawImage(state.foto, 0, 0);

    const roi = tempRoi || state.roiCrop;
    if (roi) {
      ctx.save();
      ctx.fillStyle = 'rgba(15, 23, 42, 0.56)';
      ctx.beginPath();
      ctx.rect(0, 0, board.width, board.height);
      ctx.rect(roi.x1, roi.y1, roi.x2 - roi.x1, roi.y2 - roi.y1);
      ctx.fill('evenodd');

      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = Math.max(3, board.width / 360);
      ctx.setLineDash([12, 7]);
      ctx.strokeRect(roi.x1, roi.y1, roi.x2 - roi.x1, roi.y2 - roi.y1);
      ctx.setLineDash([]);

      const fsR = Math.max(13, Math.round(board.width / 72));
      ctx.font = `700 ${fsR}px "Segoe UI", system-ui, sans-serif`;
      const lbl = `RECORTE ROI (${Math.round(roi.x2 - roi.x1)}×${Math.round(roi.y2 - roi.y1)})`;
      const tw = ctx.measureText(lbl).width + 14, th = fsR + 10;
      ctx.fillStyle = '#0077b6';
      ctx.fillRect(roi.x1, Math.max(0, roi.y1 - th), tw, th);
      ctx.fillStyle = '#fff';
      ctx.fillText(lbl, roi.x1 + 7, Math.max(fsR, roi.y1 - 4));

      const hs = Math.max(6, board.width / 165);
      ctx.fillStyle = '#38bdf8'; ctx.strokeStyle = '#fff'; ctx.lineWidth = 2;
      [[roi.x1, roi.y1], [roi.x2, roi.y1], [roi.x1, roi.y2], [roi.x2, roi.y2]].forEach(([cx, cy]) => {
        ctx.fillRect(cx - hs, cy - hs, hs * 2, hs * 2);
        ctx.strokeRect(cx - hs, cy - hs, hs * 2, hs * 2);
      });
      ctx.restore();
    }

    const fs = Math.max(14, Math.round(board.width / 66));
    ctx.font = `700 ${fs}px "Segoe UI", system-ui, sans-serif`;

    const lista = tempRect ? [...state.areas, tempRect] : state.areas;
    const curFrameRef = Number(state.refFrame || 0);
    lista.forEach((a, idx) => {
      const sel = (!tempRect && idx === state.selectedArea);
      const isDyn = esAoiDinamicaJS(a);
      const outOfRange = isDyn && ((a.start_frame != null && curFrameRef < a.start_frame) || (a.end_frame != null && curFrameRef > a.end_frame));
      ctx.save();
      if (outOfRange) {
        ctx.setLineDash([8, 6]);
        ctx.globalAlpha = 0.45;
      }
      ctx.strokeStyle = sel ? '#f59e0b' : (isDyn ? '#38bdf8' : '#14b8a6');
      ctx.fillStyle = sel ? 'rgba(245, 158, 11, 0.22)' : (isDyn ? 'rgba(56, 189, 248, 0.16)' : 'rgba(20, 184, 166, 0.18)');
      ctx.lineWidth = Math.max(2.5, board.width / 420);

      let lx = a.x1, lyRef = a.y1;
      if (a.tipo === 'poly' && a.puntos && a.puntos.length >= 3) {
        ctx.beginPath();
        ctx.moveTo(a.puntos[0][0], a.puntos[0][1]);
        for (let k = 1; k < a.puntos.length; k++) ctx.lineTo(a.puntos[k][0], a.puntos[k][1]);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        lx = a.puntos[0][0]; lyRef = a.puntos[0][1];

        if (sel) {
          const hs = Math.max(6, board.width / 160);
          ctx.setLineDash([]);
          const isLockedPoly = Array.isArray(a.keyframes) && a.keyframes.length > 0;
          a.puntos.forEach(([vx, vy], vIdx) => {
            ctx.fillStyle = '#fff'; ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 2;
            ctx.beginPath(); ctx.arc(vx, vy, isLockedPoly ? hs * 1.25 : hs, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
            if (isLockedPoly) {
              ctx.fillStyle = '#0f172a';
              ctx.font = `700 ${Math.max(10, Math.round(hs * 1.25))}px "Segoe UI", sans-serif`;
              ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
              ctx.fillText(String(vIdx + 1), vx, vy + 0.5);
              ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
              ctx.font = `700 ${fs}px "Segoe UI", system-ui, sans-serif`;
            }
          });
        }
      } else {
        ctx.fillRect(a.x1, a.y1, a.x2 - a.x1, a.y2 - a.y1);
        ctx.strokeRect(a.x1, a.y1, a.x2 - a.x1, a.y2 - a.y1);
        if (sel && !tempRect) {
          const hs = Math.max(6, board.width / 160);
          ctx.setLineDash([]);
          ctx.fillStyle = '#fff'; ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 2;
          [[a.x1, a.y1], [a.x2, a.y1], [a.x1, a.y2], [a.x2, a.y2]].forEach(([cx, cy]) => {
            ctx.fillRect(cx - hs, cy - hs, hs * 2, hs * 2);
            ctx.strokeRect(cx - hs, cy - hs, hs * 2, hs * 2);
          });
        }
      }

      const kfCount = Array.isArray(a.keyframes) ? a.keyframes.length : 0;
      const lblTxt = kfCount ? `${a.nombre} [${kfCount} KF${outOfRange ? ' · inactiva' : ''}]` : a.nombre;
      const tw = ctx.measureText(lblTxt).width + 12, th = fs + 10;
      const ly = lyRef >= th ? lyRef - th : lyRef;
      ctx.fillStyle = sel ? '#b45309' : (isDyn ? '#0369a1' : '#0f5149');
      ctx.fillRect(lx, ly, tw, th);
      ctx.fillStyle = '#fff';
      ctx.fillText(lblTxt, lx + 6, ly + fs + 1);
      ctx.restore();
    });

    if (polyDraft.length) {
      ctx.save();
      ctx.strokeStyle = '#facc15';
      ctx.fillStyle = 'rgba(250, 204, 21, 0.16)';
      ctx.lineWidth = Math.max(2.5, board.width / 420);
      ctx.beginPath();
      ctx.moveTo(polyDraft[0][0], polyDraft[0][1]);
      for (let i = 1; i < polyDraft.length; i++) ctx.lineTo(polyDraft[i][0], polyDraft[i][1]);
      if (mouseBoardPt) ctx.lineTo(mouseBoardPt[0], mouseBoardPt[1]);
      ctx.stroke();

      const hs = Math.max(6, board.width / 160);
      polyDraft.forEach(([vx, vy], vi) => {
        ctx.beginPath();
        ctx.arc(vx, vy, vi === 0 ? hs * 1.3 : hs, 0, Math.PI * 2);
        ctx.fillStyle = vi === 0 ? '#22c55e' : '#facc15';
        ctx.fill();
        ctx.strokeStyle = '#000'; ctx.lineWidth = 1.5; ctx.stroke();
      });
      ctx.restore();
    }
  }

  function cerrarPoligono() {
    if (polyDraft.length < 3) return;
    const nombre = $('areaName').value.trim();
    if (!nombre || state.areas.some(v => v.nombre === nombre) || ['Fuera de apartados', 'Sin mirada válida', 'Parpadeo'].includes(nombre)) {
      setStatus('Usa un nombre de área único antes de cerrar el polígono.', true);
      return;
    }
    const xs = polyDraft.map(p => p[0]), ys = polyDraft.map(p => p[1]);
    state.areas.push({
      nombre, tipo: 'poly', puntos: polyDraft.map(p => [p[0], p[1]]),
      x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys),
    });
    state.selectedArea = state.areas.length - 1;
    state.dirty = true;
    polyDraft = [];
    $('finishPolyBtn').hidden = true;
    $('areaName').value = 'Área ' + (state.areas.length + 1);
    pintar(); renderAoiList(); actualizarRoiBadge();
    setStatus(`Polígono "${nombre}" creado.`);
  }
  $('finishPolyBtn').onclick = cerrarPoligono;

  board.onpointerdown = e => {
    if (!state.foto) return;
    board.setPointerCapture(e.pointerId);
    if (bTool === 'pan' || e.button === 1 || e.button === 2) {
      bPanning = true; bPanStart = [e.clientX - bPanX, e.clientY - bPanY];
      board.style.cursor = 'grabbing'; return;
    }
    const [x, y] = posBoard(e);

    if (bTool === 'roi') {
      if (state.roiCrop) {
        const rc = hitCorner(x, y, state.roiCrop);
        if (rc) { dragMode = 'resize-roi'; dragCorner = rc; return; }
        if (x >= state.roiCrop.x1 && x <= state.roiCrop.x2 && y >= state.roiCrop.y1 && y <= state.roiCrop.y2) {
          dragMode = 'move-roi';
          dragOffset = { dx: x - state.roiCrop.x1, dy: y - state.roiCrop.y1, w: state.roiCrop.x2 - state.roiCrop.x1, h: state.roiCrop.y2 - state.roiCrop.y1 };
          return;
        }
      }
      dragMode = 'draw-roi'; anchor = [x, y];
      return;
    }

    if (bTool === 'poly') {
      if (polyDraft.length >= 3 && Math.hypot(x - polyDraft[0][0], y - polyDraft[0][1]) <= handleRadius() * 1.4) {
        cerrarPoligono();
        return;
      }
      if (!polyDraft.length && state.selectedArea >= 0 && state.areas[state.selectedArea]?.tipo === 'poly') {
        const vi = hitPolyVertex(x, y, state.areas[state.selectedArea]);
        if (vi >= 0) { dragMode = 'move-vertex'; dragCorner = vi; return; }
      }
      polyDraft.push([x, y]);
      $('finishPolyBtn').hidden = polyDraft.length < 3;
      pintar();
      return;
    }

    for (let i = state.areas.length - 1; i >= 0; i--) {
      const a = state.areas[i];
      if (a.tipo === 'poly') {
        const vi = hitPolyVertex(x, y, a);
        if (vi >= 0) { state.selectedArea = i; dragMode = 'move-vertex'; dragCorner = vi; pintar(); renderAoiList(); return; }
      } else {
        const c = hitCorner(x, y, a);
        if (c) { state.selectedArea = i; dragMode = 'resize'; dragCorner = c; pintar(); renderAoiList(); return; }
      }
    }
    for (let i = state.areas.length - 1; i >= 0; i--) {
      const a = state.areas[i];
      const hit = a.tipo === 'poly' ? puntoEnPoligonoJS(x, y, a.puntos) : (x >= a.x1 && x <= a.x2 && y >= a.y1 && y <= a.y2);
      if (hit) {
        state.selectedArea = i; dragMode = 'move';
        dragOffset = {
          dx: x - a.x1, dy: y - a.y1, w: a.x2 - a.x1, h: a.y2 - a.y1,
          origX: x, origY: y, origPts: a.puntos ? a.puntos.map(p => [p[0], p[1]]) : null,
        };
        pintar(); renderAoiList(); return;
      }
    }
    state.selectedArea = -1; dragMode = 'draw'; anchor = [x, y];
    pintar(); renderAoiList();
  };

  board.ondblclick = () => {
    if (bTool === 'poly' && polyDraft.length >= 3) cerrarPoligono();
  };

  board.onpointermove = e => {
    if (!state.foto) return;
    if (bPanning) {
      bPanX = e.clientX - bPanStart[0]; bPanY = e.clientY - bPanStart[1];
      aplicarZoomBoard(); return;
    }
    const [x, y] = posBoard(e);
    mouseBoardPt = [x, y];
    $('boardCoord').textContent = `px: (${x}, ${y})`;

    if (bTool === 'poly' && polyDraft.length) { pintar(); return; }

    if (!dragMode) {
      if (bTool === 'pan') { board.style.cursor = 'grab'; return; }
      let cur = 'crosshair';
      if (bTool === 'roi' && state.roiCrop) {
        const rc = hitCorner(x, y, state.roiCrop);
        if (rc) cur = (rc === 'nw' || rc === 'se') ? 'nwse-resize' : 'nesw-resize';
        else if (x >= state.roiCrop.x1 && x <= state.roiCrop.x2 && y >= state.roiCrop.y1 && y <= state.roiCrop.y2) cur = 'move';
      } else {
        for (let i = state.areas.length - 1; i >= 0; i--) {
          const a = state.areas[i];
          if (a.tipo === 'poly') {
            if (hitPolyVertex(x, y, a) >= 0) { cur = 'pointer'; break; }
            if (puntoEnPoligonoJS(x, y, a.puntos)) { cur = 'move'; break; }
          } else {
            const c = hitCorner(x, y, a);
            if (c) { cur = (c === 'nw' || c === 'se') ? 'nwse-resize' : 'nesw-resize'; break; }
            if (x >= a.x1 && x <= a.x2 && y >= a.y1 && y <= a.y2) { cur = 'move'; break; }
          }
        }
      }
      board.style.cursor = cur;
      return;
    }

    if (dragMode === 'draw-roi') {
      pintar(null, { x1: Math.min(x, anchor[0]), x2: Math.max(x, anchor[0]), y1: Math.min(y, anchor[1]), y2: Math.max(y, anchor[1]) });
    } else if (dragMode === 'move-roi' && state.roiCrop) {
      const nx1 = Math.min(board.width - 1 - dragOffset.w, Math.max(0, x - dragOffset.dx));
      const ny1 = Math.min(board.height - 1 - dragOffset.h, Math.max(0, y - dragOffset.dy));
      state.roiCrop = { x1: nx1, y1: ny1, x2: nx1 + dragOffset.w, y2: ny1 + dragOffset.h };
      state.dirty = true; pintar(); actualizarRoiBadge();
    } else if (dragMode === 'resize-roi' && state.roiCrop) {
      const r = state.roiCrop, minS = 20;
      if (dragCorner.includes('w')) r.x1 = Math.min(r.x2 - minS, Math.max(0, x));
      if (dragCorner.includes('e')) r.x2 = Math.max(r.x1 + minS, Math.min(board.width - 1, x));
      if (dragCorner.includes('n')) r.y1 = Math.min(r.y2 - minS, Math.max(0, y));
      if (dragCorner.includes('s')) r.y2 = Math.max(r.y1 + minS, Math.min(board.height - 1, y));
      state.dirty = true; pintar(); actualizarRoiBadge();
    } else if (dragMode === 'draw') {
      pintar({ nombre: $('areaName').value.trim() || 'Nueva área', tipo: 'rect', x1: Math.min(x, anchor[0]), x2: Math.max(x, anchor[0]), y1: Math.min(y, anchor[1]), y2: Math.max(y, anchor[1]) });
    } else if (dragMode === 'move' && state.selectedArea >= 0) {
      const a = state.areas[state.selectedArea];
      if (a.tipo === 'poly' && dragOffset.origPts) {
        const dx = x - dragOffset.origX, dy = y - dragOffset.origY;
        a.puntos = dragOffset.origPts.map(([px, py]) => [
          Math.min(board.width - 1, Math.max(0, px + dx)),
          Math.min(board.height - 1, Math.max(0, py + dy)),
        ]);
        recalcPolyBbox(a);
      } else {
        const nx1 = Math.min(board.width - 1 - dragOffset.w, Math.max(0, x - dragOffset.dx));
        const ny1 = Math.min(board.height - 1 - dragOffset.h, Math.max(0, y - dragOffset.dy));
        a.x1 = nx1; a.y1 = ny1; a.x2 = nx1 + dragOffset.w; a.y2 = ny1 + dragOffset.h;
      }
      state.dirty = true; pintar();
    } else if (dragMode === 'resize' && state.selectedArea >= 0) {
      const a = state.areas[state.selectedArea], minS = 8;
      if (dragCorner.includes('w')) a.x1 = Math.min(a.x2 - minS, Math.max(0, x));
      if (dragCorner.includes('e')) a.x2 = Math.max(a.x1 + minS, Math.min(board.width - 1, x));
      if (dragCorner.includes('n')) a.y1 = Math.min(a.y2 - minS, Math.max(0, y));
      if (dragCorner.includes('s')) a.y2 = Math.max(a.y1 + minS, Math.min(board.height - 1, y));
      state.dirty = true; pintar();
    } else if (dragMode === 'move-vertex' && state.selectedArea >= 0) {
      const a = state.areas[state.selectedArea];
      a.puntos[dragCorner] = [x, y];
      recalcPolyBbox(a);
      state.dirty = true; pintar();
    }
  };

  board.onpointerup = e => {
    if (bPanning) { bPanning = false; board.style.cursor = bTool === 'pan' ? 'grab' : 'crosshair'; return; }
    if (!dragMode) return;
    const [x, y] = posBoard(e);
    if (dragMode === 'draw-roi' && anchor) {
      const rect = { x1: Math.min(x, anchor[0]), x2: Math.max(x, anchor[0]), y1: Math.min(y, anchor[1]), y2: Math.max(y, anchor[1]) };
      if (rect.x2 - rect.x1 >= 20 && rect.y2 - rect.y1 >= 20) {
        state.roiCrop = rect;
        state.dirty = true;
        actualizarRoiBadge();
        setStatus(`Marco de recorte (ROI) definido: ${Math.round(rect.x2 - rect.x1)}×${Math.round(rect.y2 - rect.y1)} px.`);
      }
    } else if (dragMode === 'draw' && anchor) {
      const nombre = $('areaName').value.trim();
      const rect = { nombre, tipo: 'rect', x1: Math.min(x, anchor[0]), x2: Math.max(x, anchor[0]), y1: Math.min(y, anchor[1]), y2: Math.max(y, anchor[1]) };
      if (rect.x2 - rect.x1 >= 6 && rect.y2 - rect.y1 >= 6) {
        if (!nombre || state.areas.some(v => v.nombre === nombre) || ['Fuera de apartados', 'Sin mirada válida', 'Parpadeo'].includes(nombre)) {
          setStatus('Usa un nombre de área único antes de dibujar.', true);
        } else {
          state.areas.push(rect); state.selectedArea = state.areas.length - 1; state.dirty = true;
          $('areaName').value = 'Área ' + (state.areas.length + 1);
          actualizarRoiBadge();
        }
      }
    } else if (['move', 'resize', 'move-vertex'].includes(dragMode) && state.selectedArea >= 0) {
      const a = state.areas[state.selectedArea];
      if (a && Array.isArray(a.keyframes) && a.keyframes.length > 0) {
        upsertKeyframeEnFrame(a, state.refFrame ?? frameActual());
      }
    }
    dragMode = null; dragCorner = null; anchor = null;
    pintar(); renderAoiList();
  };
  board.onpointercancel = () => { bPanning = false; dragMode = null; anchor = null; pintar(); };

  function renderAoiList() {
    const el = $('aoiList'); el.replaceChildren();
    $('aoiCountLbl').textContent = state.areas.length;
    state.areas.forEach((a, i) => {
      const row = document.createElement('div');
      row.className = 'aoi-item' + (i === state.selectedArea ? ' selected' : '');
      row.onclick = () => { state.selectedArea = i; pintar(); renderAoiList(); };

      const chip = document.createElement('span');
      chip.className = 'type-chip';
      const kfN = Array.isArray(a.keyframes) ? a.keyframes.length : 0;
      chip.textContent = (a.tipo === 'poly' ? `POLY ${a.puntos?.length || 0}` : 'RECT') + (kfN ? ` · ${kfN}KF` : (a.start_frame != null || a.end_frame != null ? ' · T' : ''));

      const inp = document.createElement('input');
      inp.type = 'text'; inp.value = a.nombre; inp.onclick = e => e.stopPropagation();
      inp.onchange = () => {
        const nv = inp.value.trim();
        if (!nv || state.areas.some((v, idx) => idx !== i && v.nombre === nv)) {
          inp.value = a.nombre; return setStatus('Nombre duplicado o vacío.', true);
        }
        a.nombre = nv; state.dirty = true; pintar();
      };

      const del = document.createElement('button');
      del.type = 'button'; del.className = 'btn-sm btn-danger'; del.textContent = '×';
      del.onclick = e => {
        e.stopPropagation(); state.areas.splice(i, 1);
        if (state.selectedArea === i) state.selectedArea = -1;
        else if (state.selectedArea > i) state.selectedArea--;
        state.dirty = true; pintar(); renderAoiList(); actualizarRoiBadge();
      };
      row.append(chip, inp, del);
      el.append(row);
    });
    renderAoiDynPanel();
  }

  function renderAoiDynPanel() {
    const panel = $('aoiDynPanel');
    if (!panel) return;
    const a = state.areas[state.selectedArea];
    panel.hidden = !a;
    if (!a) return;

    const kfs = Array.isArray(a.keyframes) ? a.keyframes : [];
    const polyLockTxt = (a.tipo === 'poly' && kfs.length) ? ` · ${a.puntos?.length || 0}v fijos` : '';
    $('aoiDynBadge').textContent = kfs.length
      ? `${kfs.length} KF${polyLockTxt}`
      : (a.start_frame != null || a.end_frame != null ? 'Rango temporal' : 'Estática');
    $('aoiStartFrame').value = a.start_frame != null ? String(Math.round(a.start_frame)) : '';
    $('aoiEndFrame').value = a.end_frame != null ? String(Math.round(a.end_frame)) : '';

    const list = $('aoiKfList');
    list.replaceChildren();
    if (!kfs.length) {
      list.innerHTML = '<span class="muted" style="font-size:11px">Captura otro fotograma, mueve/redimensiona la AOI y pulsa + Keyframe.</span>';
      return;
    }
    kfs.forEach((kf, ki) => {
      const chip = document.createElement('div');
      chip.className = 'row';
      chip.style.gap = '2px';
      const jump = document.createElement('button');
      jump.type = 'button'; jump.className = 'btn-sm';
      jump.textContent = `F:${Math.round(kf.frame)}`;
      jump.title = 'Saltar video y capturar este fotograma';
      jump.onclick = () => {
        if (movie.readyState >= 2) {
          irAFotograma(kf.frame);
          movie.addEventListener('seeked', () => capturarFrame(), { once: true });
        } else {
          state.refFrame = Math.round(kf.frame);
          sincronizarAoisAlFrame(state.refFrame);
          pintar();
        }
      };
      const rm = document.createElement('button');
      rm.type = 'button'; rm.className = 'btn-sm btn-ghost';
      rm.textContent = '×';
      rm.onclick = () => {
        a.keyframes.splice(ki, 1);
        if (!a.keyframes.length) delete a.keyframes;
        state.dirty = true;
        renderAoiList(); pintar();
      };
      chip.append(jump, rm);
      list.append(chip);
    });
  }

  $('aoiStartFrame').onchange = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    const v = $('aoiStartFrame').value.trim();
    if (v === '') delete a.start_frame;
    else a.start_frame = Math.max(0, Math.round(Number(v)));
    state.dirty = true; renderAoiList(); pintar();
  };
  $('aoiEndFrame').onchange = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    const v = $('aoiEndFrame').value.trim();
    if (v === '') delete a.end_frame;
    else a.end_frame = Math.max(0, Math.round(Number(v)));
    state.dirty = true; renderAoiList(); pintar();
  };
  $('aoiSetStartHereBtn').onclick = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    a.start_frame = Math.max(0, Math.round(state.refFrame ?? frameActual()));
    state.dirty = true; renderAoiList(); pintar();
  };
  $('aoiSetEndHereBtn').onclick = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    a.end_frame = Math.max(0, Math.round(state.refFrame ?? frameActual()));
    state.dirty = true; renderAoiList(); pintar();
  };
  $('aoiAddKfBtn').onclick = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    const f = Math.max(0, Math.round(state.refFrame ?? frameActual()));
    upsertKeyframeEnFrame(a, f);
    state.dirty = true;
    renderAoiList(); pintar();
    setStatus(`Keyframe guardado en Frame #${f} para AOI "${a.nombre}" (${a.keyframes.length} keyframes).`);
  };
  $('aoiClearKfBtn').onclick = () => {
    const a = state.areas[state.selectedArea]; if (!a) return;
    delete a.keyframes; delete a.start_frame; delete a.end_frame;
    state.dirty = true;
    renderAoiList(); pintar();
    setStatus(`AOI "${a.nombre}" restaurada a estática.`);
  };

  $('undoArea').onclick = () => {
    if (polyDraft.length) { polyDraft.pop(); $('finishPolyBtn').hidden = polyDraft.length < 3; pintar(); return; }
    if (state.areas.length) { state.areas.pop(); state.selectedArea = -1; state.dirty = true; pintar(); renderAoiList(); actualizarRoiBadge(); }
  };
  $('clearRoiBtn').onclick = () => { state.roiCrop = null; state.dirty = true; pintar(); actualizarRoiBadge(); };
  $('clearAreas').onclick = () => { state.areas = []; polyDraft = []; state.selectedArea = -1; state.dirty = true; pintar(); renderAoiList(); actualizarRoiBadge(); };

  // Plantillas AOI + ROI (.json)
  $('exportTpl').onclick = () => {
    const lista = state.areas.length ? state.areas : (state.bloques[0]?.apartados || []);
    const roi = state.roiCrop || state.bloques[0]?.recorte || null;
    if (!lista.length && !roi) return setStatus('Dibuja al menos un AOI o un marco ROI para exportar.', true);
    const tpl = {
      version: 3,
      referencia_ancho: board.width || movie.videoWidth || 1920,
      referencia_alto: board.height || movie.videoHeight || 1080,
      recorte: roi,
      apartados: lista,
    };
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(tpl, null, 2)], { type: 'application/json' }));
    a.download = 'plantilla_aoi_neurolab.json'; a.click();
    setStatus('Plantilla AOI/ROI descargada (.json).');
  };
  $('importTplBtn').onclick = () => $('importTplInput').click();
  $('importTplInput').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {
      const tpl = JSON.parse(await f.text());
      if (!Array.isArray(tpl.apartados)) throw Error('Formato de plantilla inválido.');
      if (!state.foto && movie.readyState >= 2) capturarFrame();
      const w = board.width || movie.videoWidth || 1920, h = board.height || movie.videoHeight || 1080;
      const sx = w / (tpl.referencia_ancho || w), sy = h / (tpl.referencia_alto || h);
      state.areas = tpl.apartados.map(a => {
        const extra = {};
        if (a.start_frame != null) extra.start_frame = Number(a.start_frame);
        if (a.end_frame != null) extra.end_frame = Number(a.end_frame);
        if (Array.isArray(a.keyframes) && a.keyframes.length) {
          extra.keyframes = a.keyframes.map(k => {
            if (a.tipo === 'poly' && Array.isArray(k.puntos)) {
              const pts = k.puntos.map(p => [Math.round(p[0] * sx), Math.round(p[1] * sy)]);
              const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
              return { frame: Number(k.frame), puntos: pts, x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys) };
            }
            return { frame: Number(k.frame), x1: Math.round(k.x1 * sx), x2: Math.round(k.x2 * sx), y1: Math.round(k.y1 * sy), y2: Math.round(k.y2 * sy) };
          });
        }
        if (a.tipo === 'poly' && Array.isArray(a.puntos)) {
          const pts = a.puntos.map(p => [Math.round(p[0] * sx), Math.round(p[1] * sy)]);
          const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
          return { nombre: String(a.nombre), tipo: 'poly', puntos: pts, x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys), ...extra };
        }
        return { nombre: String(a.nombre), tipo: 'rect', x1: Math.round(a.x1 * sx), x2: Math.round(a.x2 * sx), y1: Math.round(a.y1 * sy), y2: Math.round(a.y2 * sy), ...extra };
      });
      if (tpl.recorte) {
        state.roiCrop = {
          x1: Math.round(tpl.recorte.x1 * sx), x2: Math.round(tpl.recorte.x2 * sx),
          y1: Math.round(tpl.recorte.y1 * sy), y2: Math.round(tpl.recorte.y2 * sy),
        };
      }
      state.selectedArea = -1; state.dirty = true;
      switchCaptureSubtab('editor');
      pintar(); renderAoiList(); actualizarRoiBadge();
      setStatus(`Plantilla importada (${state.areas.length} áreas escaladas a ${w}×${h}).`);
    } catch (err) { setStatus(err.message, true); }
    e.target.value = '';
  };

  // ==================== CRUD DE BLOQUES ====================
  function renderListaBloques() {
    const el = $('lista'); el.replaceChildren();
    $('blockCountLbl').textContent = state.bloques.length;
    state.bloques.forEach((b, i) => {
      const li = document.createElement('li');
      li.className = 'block-item' + (i === state.editingBlockIdx ? ' editing' : '');
      const info = document.createElement('div');
      const recTag = b.recorte ? ' · ROI' : '';
      info.innerHTML = `<strong>${escapeHtml(b.nombre)}</strong><div class="muted mono">F:${b.frame_inicio}–${b.frame_fin} · ${b.apartados.length} AOI${recTag}</div>`;
      const btns = document.createElement('div');
      btns.className = 'row';
      btns.style.gap = '4px';

      const editBtn = document.createElement('button');
      editBtn.type = 'button'; editBtn.className = 'btn-sm'; editBtn.textContent = 'Editar';
      editBtn.onclick = () => cargarBloqueParaEdicion(i);

      const del = document.createElement('button');
      del.type = 'button'; del.className = 'btn-sm btn-danger'; del.textContent = '×';
      del.onclick = () => {
        if (state.editingBlockIdx === i) cancelarEdicionBloque();
        else if (state.editingBlockIdx > i) state.editingBlockIdx--;
        state.bloques.splice(i, 1);
        renderListaBloques(); renderTimeline();
      };
      btns.append(editBtn, del);
      li.append(info, btns);
      el.append(li);
    });
  }

  async function cargarBloqueParaEdicion(idx) {
    const b = state.bloques[idx];
    if (!b) return;
    state.editingBlockIdx = idx;
    $('blockFormTitle').textContent = `Editando: ${b.nombre}`;
    $('cancelEditBlockBtn').hidden = false;
    $('add').textContent = 'Actualizar bloque';
    $('nombre').value = b.nombre;
    $('fStart').value = b.frame_inicio;
    $('fEnd').value = b.frame_fin;
    $('start').value = Number(b.t_ini).toFixed(3);
    $('end').value = Number(b.t_fin).toFixed(3);
    $('cropToAoi').checked = b.recortar_aoi !== false;
    $('filterMetricsToCrop').checked = !!b.filtrar_metricas_recorte;
    state.roiCrop = b.recorte ? { ...b.recorte } : null;
    state.areas = clonarAreas(b.apartados);
    state.selectedArea = -1;
    state.dirty = false;
    if (b.imagen) {
      await cargarDataUrlEnBoard(b.imagen);
      switchCaptureSubtab('editor');
    } else if (movie.readyState >= 2) {
      irAFotograma(b.frame_inicio);
    }
    renderListaBloques(); renderAoiList(); actualizarRoiBadge(); pintar();
    setStatus(`Editando "${b.nombre}". Ajusta tiempos, ROI o AOIs y pulsa Actualizar bloque.`);
  }

  function cancelarEdicionBloque() {
    state.editingBlockIdx = -1;
    $('blockFormTitle').textContent = 'Bloque actual';
    $('cancelEditBlockBtn').hidden = true;
    $('add').textContent = 'Guardar bloque';
    $('nombre').value = 'Bloque ' + (state.bloques.length + 1);
    resetEditor();
    renderListaBloques();
  }
  $('cancelEditBlockBtn').onclick = cancelarEdicionBloque;

  function construirBloqueActual() {
    const dur = duracionActual(), fps = getFPS();
    const s = $('start').valueAsNumber, t = $('end').valueAsNumber;
    const fi = Math.max(0, Math.round($('fStart').valueAsNumber || 0));
    const ff = Math.max(fi, Math.round($('fEnd').valueAsNumber || 0));
    if (!Number.isFinite(s) || !Number.isFinite(t) || !(s >= 0 && t > s && (!dur || t <= dur + 0.15))) {
      throw Error('Revisa el rango de fotogramas / segundos del bloque.');
    }
    let imgData = null;
    if (state.foto) imgData = state.foto.toDataURL('image/jpeg', 0.85);
    else if (movie.readyState >= 2) { capturarFrame(); imgData = state.foto.toDataURL('image/jpeg', 0.85); }
    return {
      nombre: $('nombre').value.trim() || 'Grabación',
      frame_inicio: fi, frame_fin: ff, fps, t_ini: s, t_fin: t,
      recorte: state.roiCrop ? { ...state.roiCrop } : null,
      recortar_aoi: $('cropToAoi').checked,
      filtrar_metricas_recorte: $('filterMetricsToCrop').checked,
      apartados: clonarAreas(state.areas),
      imagen: imgData,
    };
  }

  $('add').onclick = () => {
    try {
      const bloque = construirBloqueActual();
      if (state.editingBlockIdx >= 0) {
        state.bloques[state.editingBlockIdx] = bloque;
        setStatus(`Bloque "${bloque.nombre}" actualizado.`);
        cancelarEdicionBloque();
      } else {
        state.bloques.push(bloque);
        resetEditor();
        $('nombre').value = 'Bloque ' + (state.bloques.length + 1);
        setStatus(`Bloque "${bloque.nombre}" guardado.`);
      }
      renderListaBloques(); renderTimeline();
    } catch (e) { setStatus(e.message, true); }
  };

  // ==================== EJECUCIÓN DEL ANÁLISIS ====================
  async function ejecutarAnalisisIndividual(plan) {
    $('run').disabled = true; $('quickRun').disabled = true;
    try {
      const sid = await subirSensoresASesion();
      const { params, modo_ivt } = leerParametros();
      const ancho = movie.videoWidth || state.metaInfo?.ancho_meta || 1920;
      const alto = movie.videoHeight || state.metaInfo?.alto_meta || 1080;

      const xdf_offset_s = Number($('xdfOffsetInput')?.value) || 0;
      setStatus('Calculando fijaciones, sacadas, transiciones, parpadeos, mapa de calor y PDF...');
      const res = await (await api(sid + '/analizar', 'POST', JSON.stringify({
        bloques: plan, ancho, alto, params, modo_ivt, xdf_offset_s,
      }))).json();

      setStatus('Análisis completado. Abriendo vista de Resultados.');
      await window.Studio.abrirInformeEnEstudio(res.report_id, res.data_url, res.url, res.excel, res.pdf);
    } catch (e) { setStatus(e.message, true); }
    finally { $('run').disabled = false; $('quickRun').disabled = false; }
  }

  $('quickRun').onclick = () => {
    try {
      const dur = duracionActual(), fps = getFPS();
      if (!state.files.gaze) throw Error('Primero carga una grabación (al menos gazedata).');
      if (!dur) throw Error('Esperando duración del video o sensores.');
      let imgData = null;
      if (state.foto) imgData = state.foto.toDataURL('image/jpeg', 0.85);
      else if (movie.readyState >= 2) { capturarFrame(); imgData = state.foto.toDataURL('image/jpeg', 0.85); }
      const plan = [{
        nombre: 'Grabación completa',
        frame_inicio: 0, frame_fin: Math.max(0, Math.round(dur * fps) - 1),
        fps, t_ini: 0, t_fin: dur,
        recorte: state.roiCrop ? { ...state.roiCrop } : null,
        recortar_aoi: $('cropToAoi').checked,
        filtrar_metricas_recorte: $('filterMetricsToCrop').checked,
        apartados: clonarAreas(state.areas),
        imagen: imgData,
      }];
      ejecutarAnalisisIndividual(plan);
    } catch (e) { setStatus(e.message, true); }
  };

  $('run').onclick = () => {
    try {
      if (state.editingBlockIdx >= 0) {
        state.bloques[state.editingBlockIdx] = construirBloqueActual();
        cancelarEdicionBloque();
      }
      const plan = state.bloques.length ? state.bloques : [construirBloqueActual()];
      ejecutarAnalisisIndividual(plan);
    } catch (e) { setStatus(e.message, true); }
  };
})();

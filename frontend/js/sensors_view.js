/* ==========================================================================
   sensors_view.js — Vista 2: Verificación Clínica de Sensores (v3.1)
   - Cerebro 3D Clínico (Calidad / Actividad / Anatomía) para EEG 12ch y 32ch
   - Mano 2D limpia + valores en vivo para Bitbrain Ring (sin 3D innecesario)
   - Fix integral 32 canales: respeto al cambio de montaje, filtrado de seq,
     auto-salto de página Ch 1–12 / 13–24 / 25–32 al clicar electrodo 3D
   - Osciloscopio HiDPI 4K a altura completa
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  const POS_1010 = {
    Fp1: [110, 66],  Fpz: [140, 60],  Fp2: [170, 66],
    AF7: [80, 80],   AF3: [112, 86],  AF4: [168, 86],  AF8: [200, 80],
    F7:  [66, 102],  F3:  [104, 106], Fz:  [140, 104], F4:  [176, 106], F8:  [214, 102],
    FC5: [74, 126],  FC1: [116, 126], FC2: [164, 126], FC6: [206, 126],
    T7:  [50, 146],  C3:  [96, 146],  Cz:  [140, 146], C4:  [184, 146], T8:  [230, 146],
    CP5: [74, 168],  CP1: [116, 168], CP2: [164, 168], CP6: [206, 168],
    P7:  [66, 192],  P3:  [104, 188], Pz:  [140, 190], P4:  [176, 188], P8:  [214, 192],
    PO7: [80, 212],  POz: [140, 212], PO8: [200, 212],
    O1:  [108, 228], Oz:  [140, 232], O2:  [172, 228],
  };

  const MONTAGE_12 = ['AF7', 'Fp1', 'Fp2', 'AF8', 'F3', 'F4', 'P3', 'P4', 'PO7', 'O1', 'O2', 'PO8'];
  const MONTAGE_32 = [
    'Fp1', 'Fpz', 'Fp2', 'AF3', 'AF4', 'F7', 'F3', 'Fz', 'F4', 'F8',
    'FC5', 'FC1', 'FC2', 'FC6', 'T7', 'C3', 'Cz', 'C4', 'T8', 'CP5',
    'CP1', 'CP2', 'CP6', 'P7', 'P3', 'Pz', 'P4', 'P8', 'POz', 'O1', 'Oz', 'O2',
  ];

  const scopeCanvas = $('liveScopeCanvas');
  const scopeWrap = $('scopeCanvasWrap');
  const sctx = scopeCanvas ? scopeCanvas.getContext('2d', { alpha: false }) : null;

  let activeScopeUid = null;
  let lastAutoStreamUid = null;
  let latestMonitor = null;
  let wavePollTimer = null;
  let selectedChName = null;
  let prefer2DForEeg = true;
  let scopeLightMode = false;
  let scopePaused = false;
  let pollInFlight = false;
  let lastPollWall = performance.now();
  let scopeRafId = null;

  let scopeW = 640;
  let scopeH = 540;
  let scopeDpr = 2;
  let hoverPt = null;

  // ---- Motor 3D Clínico (solo para EEG) ----
  let brain3d = null;
  const b3dCanvas = $('brain3dCanvas');
  const b3dLabels = $('brain3dLabels');
  const b3dStage = $('brain3dStage');

  function ensureBrain3D() {
    if (brain3d || !b3dCanvas || !window.NeuroBrain3D) return brain3d;
    try {
      brain3d = new window.NeuroBrain3D(b3dCanvas, b3dLabels);
      brain3d.onSelectChannel = (idx, chName) => {
        selectedChName = idx != null ? String(chName || '').toLowerCase() : null;
        // Auto-saltar a la página correcta del osciloscopio en montajes 32ch
        const activeMon = getActiveMon();
        if (idx != null && activeMon && activeMon.modality === 'eeg') {
          const eegWaves = filterEegChannels(activeMon.waves || []);
          const foundIdx = eegWaves.findIndex(w => normCh(w.label) === selectedChName);
          const targetIdx = foundIdx >= 0 ? foundIdx : idx;
          if (eegWaves.length > 12) {
            const page = Math.floor(targetIdx / 12) * 12;
            $('scopePageSel').value = String(Math.min(24, page));
          }
        }
        drawScope();
      };
      if (typeof ResizeObserver !== 'undefined' && b3dStage) {
        new ResizeObserver(() => brain3d?.resize()).observe(b3dStage);
      }
      window.addEventListener('resize', () => brain3d?.resize());
    } catch (err) {
      console.warn('Error inicializando WebGL 3D:', err);
      brain3d = null;
    }
    return brain3d;
  }

  // ---- Controles minimalistas del Dock 3D ----
  const dock = $('brain3dDock');
  if (dock) {
    dock.querySelectorAll('[data-bmode]').forEach(btn => {
      btn.onclick = () => {
        dock.querySelectorAll('[data-bmode]').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        ensureBrain3D()?.setMode(Number(btn.dataset.bmode || 0));
      };
    });
  }
  if ($('v3dLabels')) {
    $('v3dLabels').onclick = () => {
      const b = ensureBrain3D();
      if (!b) return;
      const next = !b.showLabels;
      b.setShowLabels(next);
      $('v3dLabels').classList.toggle('active', next);
    };
  }
  if ($('v3dOrbit')) {
    $('v3dOrbit').onclick = () => {
      const b = ensureBrain3D();
      if (!b) return;
      const next = !b.autoOrbit;
      b.setAutoOrbit(next);
      $('v3dOrbit').classList.toggle('active', next);
    };
  }
  if ($('v3dReset')) $('v3dReset').onclick = () => ensureBrain3D()?.resetCamera();

  if ($('toggle2dBtn')) {
    $('toggle2dBtn').onclick = () => {
      prefer2DForEeg = true;
      renderAnatomyStage();
    };
  }
  if ($('backTo3dBtn')) {
    $('backTo3dBtn').onclick = () => {
      prefer2DForEeg = false;
      renderAnatomyStage();
      ensureBrain3D()?.start();
      requestAnimationFrame(() => brain3d?.resize());
    };
  }

  // ---- Utilidades de canal y filtrado de sequenceNumber ----
  function normCh(lbl) {
    return String(lbl || '').replace(/^eeg[_-]?/i, '').trim().toLowerCase();
  }
  function isAuxChannel(lbl) {
    const low = normCh(lbl);
    return low === 'sequencenumber' || low === 'seq' || low === 'sequence';
  }
  function filterEegChannels(list) {
    return (list || []).filter(item => !isAuxChannel(item?.label));
  }

  function syncCanvasSize() {
    if (!scopeCanvas || !sctx) return false;
    const host = scopeWrap || scopeCanvas.parentElement;
    if (!host) return false;
    const rect = host.getBoundingClientRect();
    const cssW = Math.max(280, Math.floor(rect.width));
    const cssH = Math.max(220, Math.floor(rect.height));
    const dpr = Math.min(Math.max(window.devicePixelRatio || 1, 2), 4);
    const physW = Math.round(cssW * dpr);
    const physH = Math.round(cssH * dpr);

    if (scopeCanvas.width !== physW || scopeCanvas.height !== physH || scopeDpr !== dpr) {
      scopeCanvas.width = physW;
      scopeCanvas.height = physH;
      scopeW = cssW;
      scopeH = cssH;
      scopeDpr = dpr;
      sctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if ($('scopeResBadge')) $('scopeResBadge').textContent = `${physW}×${physH}`;
      return true;
    }
    return false;
  }

  if (typeof ResizeObserver !== 'undefined' && scopeWrap) {
    new ResizeObserver(() => { if (syncCanvasSize()) drawScope(); }).observe(scopeWrap);
  }
  window.addEventListener('resize', () => { if (syncCanvasSize()) drawScope(); });

  if (scopeCanvas) {
    scopeCanvas.addEventListener('mousemove', e => {
      const r = scopeCanvas.getBoundingClientRect();
      hoverPt = { x: e.clientX - r.left, y: e.clientY - r.top };
      drawScope();
    });
    scopeCanvas.addEventListener('mouseleave', () => {
      hoverPt = null;
      if ($('scopeCursorReadout')) $('scopeCursorReadout').textContent = 'Ventana 7.0 s';
      drawScope();
    });
  }

  function qualHex(st) {
    if (st === 'ok') return '#22c55e';
    if (st === 'warn') return '#f59e0b';
    if (st === 'bad') return '#ef4444';
    if (st === 'saturated') return '#475569';
    return '#64748b';
  }

  function calcStats(vals) {
    let mean = 0;
    const n = vals.length;
    for (let i = 0; i < n; i++) mean += vals[i];
    mean /= n;
    let sumSq = 0, maxDev = 0;
    for (let i = 0; i < n; i++) {
      const d = vals[i] - mean;
      sumSq += d * d;
      const ad = Math.abs(d);
      if (ad > maxDev) maxDev = ad;
    }
    return { mean, maxDev, rms: Math.sqrt(sumSq / n), last: vals[n - 1] };
  }

  function getActiveMon() {
    const monitors = latestMonitor?.monitors || [];
    return monitors.find(m => m.stream_uid === activeScopeUid) || monitors[0] || null;
  }

  function getDevicePrefix(streamName) {
    return String(streamName || '')
      .replace(/_(eeg|imu|imu_left|imu_right|exg|photodiode|din|dio|dout|signal|gaze|ppg|analog)$/i, '')
      .toLowerCase();
  }

  function getSiblingAuxMonitors(activeMon) {
    if (!activeMon) return [];
    const pref = getDevicePrefix(activeMon.stream_name);
    if (!pref) return [];
    const monitors = latestMonitor?.monitors || [];
    return monitors.filter(m =>
      m.stream_uid !== activeMon.stream_uid &&
      getDevicePrefix(m.stream_name) === pref &&
      ['imu', 'exg', 'photodiode', 'digital'].includes(m.modality)
    );
  }

  // ---- Estado visual: Cerebro 3D (EEG) vs Mano 2D limpia (Ring) ----
  function renderAnatomyStage() {
    const profile = $('headsetProfileSel').value;
    const expectedMontage = profile === 'bitbrain_12' ? MONTAGE_12 : MONTAGE_32;
    const activeMon = getActiveMon();
    const isRing = !!(activeMon && activeMon.modality === 'ring');

    // Conmutar limpiamente entre: Ring 2D | EEG 3D | EEG 2D opcional
    if ($('ring2dStage')) $('ring2dStage').hidden = !isRing;
    if ($('brain3dStage')) $('brain3dStage').hidden = isRing || prefer2DForEeg;
    if ($('head2dStage')) $('head2dStage').hidden = isRing || !prefer2DForEeg;

    ['headsetProfileSel', 'vfOrderSel'].forEach(id => {
      const el = $(id);
      if (el) el.hidden = isRing;
    });

    // Mostrar paginación Ch 1-12 / 13-24 / 25-32 si el perfil es 32ch o el stream tiene >12 canales EEG
    const eegCount = activeMon && activeMon.modality === 'eeg'
      ? filterEegChannels(activeMon.waves || []).length
      : (profile === 'bitbrain_32' ? 32 : 12);
    if ($('scopePageSel')) {
      $('scopePageSel').hidden = isRing || (profile === 'bitbrain_12' && eegCount <= 12);
    }

    // ---- MODO ANILLO BIOMÉTRICO (2D limpio sin 3D) ----
    if (isRing) {
      brain3d?.stop();
      const q = activeMon.quality || [];
      const waves = activeMon.waves || [];
      if ($('ringPadGsr1')) $('ringPadGsr1').setAttribute('fill', qualHex(q[0]?.status));
      if ($('ringPadGsr2')) $('ringPadGsr2').setAttribute('fill', qualHex(q[0]?.status));
      if ($('ringPadBvp')) $('ringPadBvp').setAttribute('fill', qualHex(q[1]?.status));

      const lastVal = idx => {
        const v = waves[idx]?.values;
        return (v && v.length) ? v[v.length - 1] : null;
      };
      const gsr = lastVal(0), bvp = lastVal(1), ax = lastVal(2), ay = lastVal(3), az = lastVal(4);
      if ($('ringValGsr')) $('ringValGsr').textContent = gsr != null ? `${gsr.toFixed(2)} µS` : '— µS';
      if ($('ringValBvp')) $('ringValBvp').textContent = bvp != null ? `${bvp.toFixed(1)} µV` : '— µV';
      if ($('ringValAcc')) {
        const mag = (ax != null && ay != null && az != null) ? Math.hypot(ax, ay, az) : null;
        $('ringValAcc').textContent = mag != null ? `${mag.toFixed(2)} g` : '— g';
      }

      $('monStreamLabel').textContent = `${activeMon.stream_name} · ${activeMon.live_hz} Hz`;
      $('impSummaryBadge').textContent = `Anillo · ${activeMon.live_hz} Hz`;
      $('impSummaryBadge').className = 'badge ok';
      return;
    }

    // ---- MODO EEG (12ch o 32ch): actualizar Cerebro 3D y mapa 2D ----
    if (!prefer2DForEeg && window.Studio.state.currentView === 'checking') {
      const b = ensureBrain3D();
      b?.start();
      b?.updateFromMonitor(activeMon, expectedMontage);
    } else {
      brain3d?.stop();
    }

    // Actualizar mapa SVG 2D (por si el usuario alterna a vista 2D)
    const layer = $('headElectrodesLayer');
    if (layer) {
      const ns = 'http://www.w3.org/2000/svg';
      const arcsLayer = $('diademArcsLayer');
      if (arcsLayer) {
        arcsLayer.replaceChildren();
        if (profile === 'bitbrain_12') {
          const arcStyle = 'fill:none;stroke:#93c5fd;stroke-width:5.5;stroke-linecap:round;opacity:0.85';
          [
            'M 80 80 Q 140 54 200 80',
            'M 104 106 Q 140 100 176 106',
            'M 104 188 Q 140 194 176 188',
            'M 80 212 Q 140 240 200 212',
            'M 80 80 Q 64 146 80 212',
            'M 200 80 Q 216 146 200 212',
          ].forEach(dStr => {
            const p = document.createElementNS(ns, 'path');
            p.setAttribute('d', dStr);
            p.setAttribute('style', arcStyle);
            arcsLayer.appendChild(p);
          });
        }
      }

      const qMap = new Map();
      if (activeMon && activeMon.modality === 'eeg' && Array.isArray(activeMon.quality)) {
        filterEegChannels(activeMon.quality).forEach(q => qMap.set(normCh(q.label), q));
      }

      layer.replaceChildren();
      let nOk = 0, nBad = 0, nMatch = 0;

      if (profile === 'bitbrain_12') {
        const gRef = document.createElementNS(ns, 'g');
        const addNode = (cx, cy, txt) => {
          const c = document.createElementNS(ns, 'circle');
          c.setAttribute('cx', String(cx)); c.setAttribute('cy', String(cy)); c.setAttribute('r', '8.2');
          c.setAttribute('fill', '#6b7280'); c.setAttribute('stroke', '#ffffff'); c.setAttribute('stroke-width', '1.2');
          const t = document.createElementNS(ns, 'text');
          t.setAttribute('x', String(cx)); t.setAttribute('y', String(cy + 2.3)); t.setAttribute('text-anchor', 'middle');
          t.setAttribute('font-size', '5.8'); t.setAttribute('fill', '#ffffff'); t.setAttribute('font-weight', '700'); t.textContent = txt;
          gRef.append(c, t);
        };
        addNode(140, 60, 'GND');
        addNode(34, 146, 'REF');
        layer.appendChild(gRef);
      }

      expectedMontage.forEach((ch, idx) => {
        const pt = POS_1010[ch];
        if (!pt) return;
        const [cx, cy] = pt;
        const q = qMap.get(ch.toLowerCase());
        const isSel = selectedChName && ch.toLowerCase() === selectedChName;

        let fill = '#6b7280', stroke = '#ffffff', txtFill = '#ffffff', tip = `${idx + 1} · ${ch}: Sin medición`;
        if (q) {
          nMatch++;
          if (q.status === 'ok')             { nOk++; fill = '#22c55e'; stroke = '#ffffff'; txtFill = '#ffffff'; tip = `${idx + 1} · ${ch}: Óptima (${q.rms_uv} µV)`; }
          else if (q.status === 'warn')      { fill = '#eab308'; stroke = '#ffffff'; txtFill = '#111827'; tip = `${idx + 1} · ${ch}: Aceptable (${q.rms_uv} µV)`; }
          else if (q.status === 'saturated') { nBad++; fill = '#1e3a5f'; stroke = '#ffffff'; txtFill = '#ffffff'; tip = `${idx + 1} · ${ch}: Saturada`; }
          else if (q.status === 'bad')       { nBad++; fill = '#ef4444'; stroke = '#ffffff'; txtFill = '#ffffff'; tip = `${idx + 1} · ${ch}: Mala (${q.rms_uv} µV)`; }
        }
        if (isSel) { stroke = '#0f52ba'; }

        const g = document.createElementNS(ns, 'g');
        g.style.cursor = 'pointer';
        g.onclick = () => {
          selectedChName = isSel ? null : ch.toLowerCase();
          if (expectedMontage.length > 12 && !isSel) {
            $('scopePageSel').value = String(Math.min(24, Math.floor(idx / 12) * 12));
          }
          renderAnatomyStage();
          drawScope();
        };
        const title = document.createElementNS(ns, 'title');
        title.textContent = tip;
        g.appendChild(title);

        const circ = document.createElementNS(ns, 'circle');
        circ.setAttribute('cx', String(cx)); circ.setAttribute('cy', String(cy));
        circ.setAttribute('r', profile === 'bitbrain_12' ? '10.8' : '8.8');
        circ.setAttribute('fill', fill);
        circ.setAttribute('stroke', stroke);
        circ.setAttribute('stroke-width', isSel ? '2.4' : '1.4');

        const txt = document.createElementNS(ns, 'text');
        txt.setAttribute('x', String(cx)); txt.setAttribute('y', String(cy + 3.1));
        txt.setAttribute('text-anchor', 'middle');
        txt.setAttribute('font-size', profile === 'bitbrain_12' ? '8.4' : '6.6');
        txt.setAttribute('font-weight', '700');
        txt.setAttribute('fill', txtFill);
        txt.textContent = profile === 'bitbrain_12' ? String(idx + 1) : ch;

        g.append(circ, txt);
        layer.appendChild(g);
      });

      const badge = $('impSummaryBadge');
      const lbl = $('monStreamLabel');
      if (!activeMon) {
        badge.textContent = 'Desconectado';
        badge.className = 'badge';
        lbl.textContent = profile === 'bitbrain_12' ? 'Diadema 12 ch · En espera' : 'Gorro Versatile 32 ch · En espera';
      } else {
        lbl.textContent = `${activeMon.stream_name} · ${activeMon.live_hz} Hz`;
        if (nMatch === 0) { badge.textContent = 'Activo'; badge.className = 'badge primary'; }
        else if (nBad > 0) { badge.textContent = `${nOk}/${nMatch} OK · ${nBad} revisar`; badge.className = 'badge warn'; }
        else { badge.textContent = `${nOk}/${expectedMontage.length} canales OK`; badge.className = 'badge ok'; }
      }
    }
  }

  // Cambio manual de montaje (12ch <-> 32ch): SIEMPRE se respeta sin ser pisado por pollLiveWaves
  $('headsetProfileSel').onchange = () => {
    selectedChName = null;
    $('scopePageSel').value = '0';
    renderAnatomyStage();
    drawScope();
  };

  function renderCheckingDeviceList() {
    const box = $('chkDeviceList');
    if (!box) return;
    if ($('chkPartBadge')) $('chkPartBadge').textContent = $('recPart')?.value.trim() || 'P001';

    const knownStreams = window.Studio.knownStreams ? window.Studio.knownStreams() : [];
    const monitoredUids = window.Studio.monitoredUids ? window.Studio.monitoredUids() : new Set();
    const numeric = knownStreams.filter(s => s.channel_format !== 'string' && !String(s.name || '').toLowerCase().endsWith('_quality'));

    if (!numeric.length) {
      box.innerHTML = '<span class="muted">Sin streams LSL activos</span>';
      return;
    }

    box.replaceChildren();
    numeric.forEach(st => {
      const isMon = monitoredUids.has(st.uid);
      const isSel = activeScopeUid === st.uid;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'dev-chip' + (isSel ? ' active' : '');
      const srTxt = st.nominal_srate ? `${st.nominal_srate} Hz` : 'LSL';
      btn.innerHTML = `
        <span class="dot-live ${isMon ? 'on' : ''}"></span>
        <span>${escapeHtml(st.name)}</span>
        <small>${srTxt}</small>
      `;
      btn.onclick = async () => {
        selectedChName = null;
        if (!monitoredUids.has(st.uid)) {
          await toggleMonitorStream(st.uid);
        } else {
          activeScopeUid = st.uid;
          autoSelectMontageOnce(getActiveMon());
          renderCheckingDeviceList();
          renderAnatomyStage();
          drawScope();
        }
      };
      box.append(btn);
    });
  }

  // Solo auto-detecta 12ch vs 32ch la primera vez que se cambia de stream (no en cada poll!)
  function autoSelectMontageOnce(activeMon) {
    if (!activeMon || activeMon.modality !== 'eeg') return;
    if (activeMon.stream_uid === lastAutoStreamUid) return;
    lastAutoStreamUid = activeMon.stream_uid;
    const nEeg = filterEegChannels(activeMon.waves || []).length || activeMon.channel_count || 12;
    if (nEeg >= 24) $('headsetProfileSel').value = 'bitbrain_32';
    else if (nEeg <= 13) $('headsetProfileSel').value = 'bitbrain_12';
    $('scopePageSel').value = '0';
  }

  // ---- Grilla calibrada subpíxel y trazos suaves HiDPI 4K ----
  function drawCalibratedGrid(x0, y0, w, h, secTotal = 7) {
    sctx.strokeStyle = 'rgba(255, 255, 255, 0.032)';
    sctx.lineWidth = 1;
    const minorSteps = secTotal * 4;
    sctx.beginPath();
    for (let i = 1; i < minorSteps; i++) {
      if (i % 4 === 0) continue;
      const gx = Math.round(x0 + (i / minorSteps) * w) + 0.5;
      sctx.moveTo(gx, y0); sctx.lineTo(gx, y0 + h);
    }
    sctx.stroke();

    sctx.strokeStyle = 'rgba(255, 255, 255, 0.085)';
    sctx.beginPath();
    for (let g = 0; g <= secTotal; g++) {
      const gx = Math.round(x0 + (g / secTotal) * w) + 0.5;
      sctx.moveTo(gx, y0); sctx.lineTo(gx, y0 + h);
    }
    sctx.stroke();
  }

  function drawSmoothTrace(pts, color, lineWidth, glowBlur, fillBaseY, fillGradTop) {
    if (pts.length < 2) return;
    sctx.save();
    sctx.lineJoin = 'round';
    sctx.lineCap = 'round';

    if (fillBaseY != null && fillGradTop) {
      const grad = sctx.createLinearGradient(0, fillBaseY - 95, 0, fillBaseY);
      grad.addColorStop(0, fillGradTop);
      grad.addColorStop(1, 'rgba(11, 15, 21, 0)');
      sctx.beginPath();
      sctx.moveTo(pts[0][0], fillBaseY);
      for (let i = 0; i < pts.length; i++) sctx.lineTo(pts[i][0], pts[i][1]);
      sctx.lineTo(pts[pts.length - 1][0], fillBaseY);
      sctx.closePath();
      sctx.fillStyle = grad;
      sctx.fill();
    }

    sctx.strokeStyle = color;
    sctx.lineWidth = lineWidth;
    if (glowBlur > 0) {
      sctx.shadowColor = color;
      sctx.shadowBlur = glowBlur;
    }
    sctx.beginPath();
    sctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length - 1; i++) {
      const xc = (pts[i][0] + pts[i + 1][0]) * 0.5;
      const yc = (pts[i][1] + pts[i + 1][1]) * 0.5;
      sctx.quadraticCurveTo(pts[i][0], pts[i][1], xc, yc);
    }
    const last = pts[pts.length - 1];
    sctx.lineTo(last[0], last[1]);
    sctx.stroke();
    sctx.restore();
  }

  /**
   * Traza una serie calibrada en modo Barrido Clínico (estacionario tipo SennsLite con barra blanca
   * vertical y brecha de borrado) o en modo Desplazar, respetando la ventana exacta de tiempo (5/7/10 s).
   */
  function drawClinicalSeries(vals, dispFs, visTotal, winSec, isSweep, leftPad, plotW, mapYFn, color, lineWidth) {
    if (!vals || vals.length < 2) return null;
    const fs = Math.max(4, Number(dispFs) || 64);
    const nWin = Math.max(16, Math.round(fs * winSec));
    const slice = vals.length > nWin ? vals.slice(vals.length - nWin) : vals;
    const len = slice.length;

    if (!isSweep || !visTotal || visTotal < 2) {
      // Modo Desplazar (alineado a la derecha sobre la ventana exacta de winSec segundos)
      const pts = new Array(len);
      const startSlot = nWin - len;
      for (let i = 0; i < len; i++) {
        const x = leftPad + ((startSlot + i) / Math.max(1, nWin - 1)) * plotW;
        pts[i] = [x, mapYFn(slice[i])];
      }
      drawSmoothTrace(pts, color, lineWidth, 0, null, null);
      return { pts, cursorX: null, nWin, startSlot };
    }

    // Modo Barrido Clínico: cada muestra ocupa su slot fijo [0..nWin-1] en el eje 0..winSec
    // Interpolación suave del cursor blanco a 60 FPS entre polls (sin pausas ni tirones)
    const elapsedPollS = scopePaused ? 0 : Math.min(0.09, Math.max(0, (performance.now() - lastPollWall) / 1000.0));
    const smoothTotal = visTotal + elapsedPollS * fs;
    const firstGlobal = visTotal - len;
    const cursorSlotF = (((smoothTotal - 1) % nWin) + nWin) % nWin;
    const cursorSlot = Math.floor(cursorSlotF);
    const gapSlots = Math.max(2, Math.round(nWin * 0.022));
    const slotVals = new Array(nWin).fill(null);

    for (let i = 0; i < len; i++) {
      const slot = (((firstGlobal + i) % nWin) + nWin) % nWin;
      // Dejar una pequeña brecha limpia delante del cursor de barrido
      const ahead = ((slot - cursorSlot) + nWin) % nWin;
      if (ahead > 0 && ahead <= gapSlots) continue;
      slotVals[slot] = slice[i];
    }

    // Dibujar segmentos contiguos sin cruzar la pantalla en el salto de wrap
    let seg = [];
    for (let s = 0; s < nWin; s++) {
      if (slotVals[s] !== null) {
        const x = leftPad + (s / Math.max(1, nWin - 1)) * plotW;
        seg.push([x, mapYFn(slotVals[s])]);
      } else if (seg.length >= 2) {
        drawSmoothTrace(seg, color, lineWidth, 0, null, null);
        seg = [];
      } else {
        seg = [];
      }
    }
    if (seg.length >= 2) drawSmoothTrace(seg, color, lineWidth, 0, null, null);

    const cursorX = leftPad + (cursorSlotF / Math.max(1, nWin - 1)) * plotW;
    return { slotVals, cursorX, nWin };
  }

  function drawScope() {
    if (!sctx || !scopeCanvas) return;
    syncCanvasSize();
    sctx.setTransform(scopeDpr, 0, 0, scopeDpr, 0, 0);

    const W = scopeW;
    const H = scopeH;
    const light = scopeLightMode;
    const pal = light
      ? {
          bg: '#ffffff', panel: '#ffffff', border: '#cbd5e1', mid: '#e5e7eb',
          label: '#334155', labelSel: '#0f52ba', muted: '#475569', rms: '#475569',
          selBg: 'rgba(15, 82, 186, 0.08)', stripe: 'rgba(15, 23, 42, 0.018)',
          traceDef: '#b45309', traceSel: '#0f52ba', traceBad: '#dc2626', dotHover: '#0f172a',
        }
      : {
          bg: '#1c1f24', panel: '#262626', border: '#3a3d42', mid: 'rgba(255,255,255,0.08)',
          label: '#d1d5db', labelSel: '#ffffff', muted: '#9ca3af', rms: '#9ca3af',
          selBg: 'rgba(59, 130, 246, 0.14)', stripe: 'rgba(255, 255, 255, 0.012)',
          traceDef: '#e6b16a', traceSel: '#60a5fa', traceBad: '#f87171', dotHover: '#ffffff',
        };

    sctx.fillStyle = pal.bg;
    sctx.fillRect(0, 0, W, H);

    const activeMon = getActiveMon();
    if (!activeMon || !activeMon.waves?.length) {
      drawCalibratedGrid(20, 12, W - 40, H - 32, 7);
      sctx.fillStyle = pal.label;
      sctx.font = '500 13px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText('Selecciona un dispositivo activo en la barra superior para ver sus señales', W / 2, H / 2 - 6);
      sctx.fillStyle = pal.muted;
      sctx.font = '11.5px "Cascadia Code", Consolas, monospace';
      sctx.fillText('Diadema 12 ch · Gorro Versatile 32 ch · Anillo Biométrico (GSR / BVP / ACC)', W / 2, H / 2 + 14);
      sctx.textAlign = 'left';
      return;
    }

    const gain = Number($('scopeGainSel').value) || 1;
    const winSec = Number($('scopeTimebaseSel')?.value) || 7;
    const isSweep = ($('scopeModeSel')?.value || 'sweep') === 'sweep';
    const leftPad = 86;
    const rightPad = 78;
    const bottomAxis = 26;
    const plotW = Math.max(120, W - leftPad - rightPad);

    const hoverInPlot = hoverPt && hoverPt.x >= leftPad && hoverPt.x <= leftPad + plotW;
    const hoverFrac = hoverInPlot ? (hoverPt.x - leftPad) / plotW : null;
    const hoverSec = hoverFrac != null ? hoverFrac * winSec : null;
    const cursorEl = $('scopeCursorReadout');
    if (!hoverInPlot && cursorEl) {
      cursorEl.textContent = `${scopePaused ? 'PAUSADO · ' : ''}${winSec.toFixed(1)} s · ${isSweep ? 'Barrido' : 'Desplazar'}`;
    }

    // ---- MODO ANILLO BIOMÉTRICO (3 subpaneles apilados GSR / BVP / ACC) ----
    if (activeMon.modality === 'ring') {
      const panels = [
        { title: 'GSR', unit: 'µS', scale: '20 µS', indices: [0], colors: ['#38bdf8'], fills: ['rgba(56,189,248,0.16)'] },
        { title: 'BVP', unit: 'µV', scale: '250 µV', indices: [1], colors: ['#fb7185'], fills: ['rgba(251,113,133,0.15)'] },
        { title: 'ACC', unit: 'g', scale: '8 G', indices: [2, 3, 4], colors: ['#34d399', '#2dd4bf', '#a7f3d0'], fills: [null, null, null] },
      ];
      const topM = 10, gap = 10;
      const panelH = Math.max(60, (H - topM - bottomAxis - gap * 2) / 3);
      const summary = [];

      panels.forEach((p, pi) => {
        const top = topM + pi * (panelH + gap);
        sctx.fillStyle = pal.panel;
        sctx.fillRect(leftPad, top, plotW, panelH);
        sctx.strokeStyle = pal.border;
        sctx.lineWidth = 1;
        sctx.strokeRect(Math.round(leftPad) + 0.5, Math.round(top) + 0.5, Math.round(plotW), Math.round(panelH));
        drawCalibratedGrid(leftPad, top, plotW, panelH, winSec);

        const midY = Math.round(top + panelH / 2) + 0.5;
        sctx.strokeStyle = pal.mid;
        sctx.beginPath(); sctx.moveTo(leftPad, midY); sctx.lineTo(leftPad + plotW, midY); sctx.stroke();

        sctx.fillStyle = p.colors[0];
        sctx.font = '600 11px "Cascadia Code", Consolas, monospace';
        sctx.fillText(p.title, 14, top + 18);

        let lastValStr = '';
        let sweepCursorX = null;
        p.indices.forEach((ci, subIdx) => {
          const ch = activeMon.waves[ci];
          const q = (activeMon.quality || [])[ci];
          const dotY = top + (panelH / (p.indices.length + 1)) * (subIdx + 1);
          sctx.beginPath();
          sctx.arc(58, dotY, 6, 0, Math.PI * 2);
          sctx.fillStyle = qualHex(q?.status);
          sctx.fill();

          if (!ch || !ch.values || ch.values.length < 2) return;
          const vals = ch.values;
          const st = calcStats(vals);
          const norm = Math.max(st.maxDev, 1e-6);
          const amp = (panelH / (p.indices.length === 1 ? 2.35 : 4.0)) * gain;
          const mapY = v => dotY - Math.max(-panelH * 0.45, Math.min(panelH * 0.45, ((v - st.mean) / norm) * amp));

          const tr = drawClinicalSeries(
            vals, activeMon.disp_fs || 32, activeMon.vis_samples_total || vals.length,
            winSec, isSweep, leftPad, plotW, mapY,
            p.colors[subIdx % p.colors.length], p.indices.length === 1 ? 1.35 : 1.15
          );
          if (tr?.cursorX != null) sweepCursorX = tr.cursorX;
          if (subIdx === 0) lastValStr = `${st.last.toFixed(2)} ${p.unit}`;
        });
        if (sweepCursorX != null) {
          const sx = Math.round(sweepCursorX) + 0.5;
          sctx.strokeStyle = light ? 'rgba(15, 23, 42, 0.75)' : 'rgba(255, 255, 255, 0.85)';
          sctx.lineWidth = 1.2;
          sctx.beginPath(); sctx.moveTo(sx, top); sctx.lineTo(sx, top + panelH); sctx.stroke();
        }

        sctx.fillStyle = '#edf2f7';
        sctx.font = '600 10.5px "Cascadia Code", Consolas, monospace';
        if (lastValStr) sctx.fillText(lastValStr, leftPad + plotW + 8, top + 18);
        sctx.fillStyle = '#76879c';
        sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
        sctx.fillText(p.scale, leftPad + plotW + 8, top + panelH - 8);
      });

      if (hoverInPlot) {
        const cx = Math.round(hoverPt.x) + 0.5;
        sctx.strokeStyle = 'rgba(88, 166, 255, 0.55)';
        sctx.setLineDash([3, 3]);
        sctx.beginPath(); sctx.moveTo(cx, topM); sctx.lineTo(cx, H - bottomAxis); sctx.stroke();
        sctx.setLineDash([]);
        if (cursorEl) cursorEl.textContent = `t = ${hoverSec.toFixed(2)}s · ${summary.join(' · ')}`;
      }
      sctx.fillStyle = '#76879c';
      sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
      for (let g = 0; g <= 7; g++) {
        const gx = leftPad + (g / 7) * plotW;
        sctx.fillText(`${g}s`, g === 7 ? gx - 14 : gx - 5, H - 6);
      }
      return;
    }

    // ---- MODO EYE TRACKING TOBII PRO (Mirada X/Y · Pupila · Validez) ----
    if (activeMon.modality === 'gaze') {
      const ws = activeMon.waves || [];
      const is9ch = ws.length >= 8;
      const panels = is9ch
        ? [
            { title: 'MIRADA', unit: 'norm', scale: '0–1', indices: [0, 1], colors: ['#38bdf8', '#818cf8'] },
            { title: 'PUPILA', unit: 'mm', scale: '2–8 mm', indices: [4, 5], colors: ['#f59e0b', '#fbbf24'] },
            { title: 'VALIDEZ', unit: 'ok', scale: '0–1', indices: [6, 7], colors: ['#22c55e', '#34d399'] },
          ]
        : [
            { title: 'MIRADA', unit: 'norm', scale: '0–1', indices: [0, 1], colors: ['#38bdf8', '#818cf8'] },
            { title: 'PUPILA', unit: 'mm', scale: '2–8 mm', indices: [2, 3], colors: ['#f59e0b', '#fbbf24'] },
            { title: 'VALIDEZ', unit: 'ok', scale: '0–1', indices: [4, 5], colors: ['#22c55e', '#34d399'] },
          ];
      const topM = 10, gap = 10;
      const panelH = Math.max(60, (H - topM - bottomAxis - gap * 2) / 3);
      panels.forEach((p, pi) => {
        const top = topM + pi * (panelH + gap);
        sctx.fillStyle = pal.panel;
        sctx.fillRect(leftPad, top, plotW, panelH);
        sctx.strokeStyle = pal.border;
        sctx.lineWidth = 1;
        sctx.strokeRect(Math.round(leftPad) + 0.5, Math.round(top) + 0.5, Math.round(plotW), Math.round(panelH));
        drawCalibratedGrid(leftPad, top, plotW, panelH, 7);

        sctx.fillStyle = p.colors[0];
        sctx.font = '600 10.5px "Cascadia Code", Consolas, monospace';
        sctx.fillText(p.title, 12, top + 18);
        let lastStr = '';
        p.indices.forEach((ci, subIdx) => {
          const ch = ws[ci];
          if (!ch || !ch.values || ch.values.length < 2) return;
          const vals = ch.values;
          const pts = new Array(vals.length);
          for (let i = 0; i < vals.length; i++) {
            const x = leftPad + (i / (vals.length - 1)) * plotW;
            let frac = 0.5;
            if (p.title === 'PUPILA') frac = Math.max(0, Math.min(1, (vals[i] - 1.5) / 6.5));
            else frac = Math.max(0, Math.min(1, vals[i]));
            pts[i] = [x, top + panelH - 8 - frac * (panelH - 16)];
          }
          drawSmoothTrace(pts, p.colors[subIdx % p.colors.length], 1.25, 0, null, null);
          if (subIdx === 0) lastStr = `${vals[vals.length - 1].toFixed(2)} ${p.unit}`;
        });
        sctx.fillStyle = pal.label;
        sctx.font = '600 10px "Cascadia Code", Consolas, monospace';
        if (lastStr) sctx.fillText(lastStr, leftPad + plotW + 8, top + 18);
        sctx.fillStyle = pal.muted;
        sctx.fillText(p.scale, leftPad + plotW + 8, top + panelH - 8);
      });
      sctx.fillStyle = pal.muted;
      sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
      for (let g = 0; g <= 7; g++) {
        const gx = leftPad + (g / 7) * plotW;
        sctx.fillText(`${g}s`, g === 7 ? gx - 14 : gx - 5, H - 4);
      }
      return;
    }

    // ---- MODO IMU INDEPENDIENTE (ACC · GYR · MAG 9 ejes) ----
    if (activeMon.modality === 'imu') {
      const ws = filterEegChannels(activeMon.waves || []);
      const panels = [
        { title: 'ACC', unit: 'g', scale: '±4 G', halfRange: 4.0, indices: [0, 1, 2], colors: ['#34d399', '#2dd4bf', '#a7f3d0'] },
        { title: 'GYR', unit: '°/s', scale: '±250 °/s', halfRange: 250.0, indices: [3, 4, 5], colors: ['#38bdf8', '#60a5fa', '#93c5fd'] },
        { title: 'MAG', unit: 'µT', scale: '±100 µT', halfRange: 100.0, indices: [6, 7, 8], colors: ['#c084fc', '#a855f7', '#e9d5ff'] },
      ].filter(p => p.indices.some(i => i < ws.length));
      const topM = 10, gap = 10;
      const panelH = Math.max(60, (H - topM - bottomAxis - gap * Math.max(0, panels.length - 1)) / Math.max(1, panels.length));
      panels.forEach((p, pi) => {
        const top = topM + pi * (panelH + gap);
        sctx.fillStyle = pal.panel;
        sctx.fillRect(leftPad, top, plotW, panelH);
        sctx.strokeStyle = pal.border;
        sctx.lineWidth = 1;
        sctx.strokeRect(Math.round(leftPad) + 0.5, Math.round(top) + 0.5, Math.round(plotW), Math.round(panelH));
        drawCalibratedGrid(leftPad, top, plotW, panelH, 7);
        const midY = top + panelH * 0.5;
        sctx.strokeStyle = pal.mid;
        sctx.beginPath(); sctx.moveTo(leftPad, Math.round(midY) + 0.5); sctx.lineTo(leftPad + plotW, Math.round(midY) + 0.5); sctx.stroke();
        sctx.fillStyle = p.colors[0];
        sctx.font = '600 10.5px "Cascadia Code", Consolas, monospace';
        sctx.fillText(p.title, 14, top + 18);
        p.indices.forEach((ci, subIdx) => {
          const ch = ws[ci];
          if (!ch || !ch.values || ch.values.length < 2) return;
          const vals = ch.values;
          const st = calcStats(vals);
          const pts = new Array(vals.length);
          for (let i = 0; i < vals.length; i++) {
            const x = leftPad + (i / (vals.length - 1)) * plotW;
            const normY = Math.max(-1, Math.min(1, (vals[i] - st.mean) / (p.halfRange / Math.max(gain, 0.25))));
            pts[i] = [x, midY - normY * (panelH * 0.44)];
          }
          drawSmoothTrace(pts, p.colors[subIdx % p.colors.length], 1.15, 0, null, null);
        });
        sctx.fillStyle = pal.muted;
        sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
        sctx.fillText(p.scale, leftPad + plotW + 8, top + panelH - 8);
      });
      sctx.fillStyle = pal.muted;
      sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
      for (let g = 0; g <= 7; g++) {
        const gx = leftPad + (g / 7) * plotW;
        sctx.fillText(`${g}s`, g === 7 ? gx - 14 : gx - 5, H - 4);
      }
      return;
    }

    // ---- MODO EEG MULTICANAL + PANELES AUXILIARES APILADOS (IMU · ExG · Fotodiodo · TTL) ----
    const eegWaves = filterEegChannels(activeMon.waves || []);
    const eegQuals = filterEegChannels(activeMon.quality || []);
    const pageStart = eegWaves.length > 12 ? (Number($('scopePageSel').value) || 0) : 0;
    const slice = eegWaves.slice(pageStart, pageStart + 12);
    const qualSlice = eegQuals.slice(pageStart, pageStart + 12);
    const auxMons = activeMon.modality === 'eeg' ? getSiblingAuxMonitors(activeMon) : [];

    if (!slice.length) {
      sctx.fillStyle = '#94a3b8';
      sctx.font = '13px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText(`Este stream tiene ${eegWaves.length} canal(es). Cambia la página a "Ch 1–12".`, W / 2, H / 2);
      sctx.textAlign = 'left';
      return;
    }

    const plotTop = 8;
    const auxGap = 8;
    const auxRowH = auxMons.length ? Math.min(72, Math.max(52, Math.floor((H - plotTop - bottomAxis) * 0.22 / auxMons.length))) : 0;
    const auxTotalH = auxMons.length ? auxMons.length * (auxRowH + auxGap) : 0;
    const plotH = Math.max(180, H - plotTop - bottomAxis - auxTotalH);
    const rowH = plotH / slice.length;

    sctx.fillStyle = pal.panel;
    sctx.fillRect(leftPad, plotTop, plotW, plotH);
    sctx.strokeStyle = pal.border;
    sctx.lineWidth = 1;
    sctx.strokeRect(Math.round(leftPad) + 0.5, Math.round(plotTop) + 0.5, Math.round(plotW), Math.round(plotH));
    drawCalibratedGrid(leftPad, plotTop, plotW, plotH, winSec);

    // Regla inferior calibrada 0..winSec s con marcas mayores y menores
    const axisY = Math.round(plotTop + plotH + auxTotalH) + 0.5;
    sctx.strokeStyle = pal.muted;
    sctx.lineWidth = 1;
    sctx.beginPath();
    sctx.moveTo(leftPad, axisY + 3);
    sctx.lineTo(leftPad + plotW, axisY + 3);
    const totalTicks = winSec * 4;
    for (let tTick = 0; tTick <= totalTicks; tTick++) {
      const tx = Math.round(leftPad + (tTick / totalTicks) * plotW) + 0.5;
      const isMajor = (tTick % 4 === 0);
      sctx.moveTo(tx, axisY + 3);
      sctx.lineTo(tx, axisY + (isMajor ? 8 : 6));
    }
    sctx.stroke();

    sctx.fillStyle = pal.muted;
    sctx.font = '500 10px "Cascadia Code", Consolas, monospace';
    for (let g = 0; g <= winSec; g++) {
      const gx = leftPad + (g / winSec) * plotW;
      sctx.fillText(String(g), g === winSec ? gx - 8 : gx - 3, H - 4);
    }

    // Escala calibrada fija en µV (sin auto-normalización engañosa por canal):
    // A ganancia 1x, cada fila representa 120 µV pico-a-pico (±60 µV).
    const fullScaleUv = 120.0 / Math.max(gain, 0.1);
    const halfScaleUv = fullScaleUv * 0.5;
    let hoverInfo = '';
    let eegSweepX = null;

    slice.forEach((ch, idx) => {
      const absIdx = pageStart + idx;
      const chKey = normCh(ch.label);
      const isSel = selectedChName && chKey === selectedChName;
      const rowTop = plotTop + rowH * idx;
      const cy = rowTop + rowH * 0.5;
      const q = qualSlice[idx];

      if (isSel) {
        sctx.fillStyle = pal.selBg;
        sctx.fillRect(leftPad + 1, rowTop, plotW - 2, rowH);
      } else if (idx % 2 === 1) {
        sctx.fillStyle = pal.stripe;
        sctx.fillRect(leftPad + 1, rowTop, plotW - 2, rowH);
      }

      const baseY = Math.round(cy) + 0.5;
      sctx.strokeStyle = pal.mid;
      sctx.lineWidth = 1;
      sctx.beginPath(); sctx.moveTo(leftPad, baseY); sctx.lineTo(leftPad + plotW, baseY); sctx.stroke();

      // Insignia circular numerada de calidad (1..12) + nombre 10-10 alineados con el canal
      const badgeR = Math.min(8.5, rowH * 0.32);
      sctx.beginPath();
      sctx.arc(19, cy, badgeR, 0, Math.PI * 2);
      sctx.fillStyle = qualHex(q?.status);
      sctx.fill();
      sctx.fillStyle = q?.status === 'warn' ? '#111827' : '#ffffff';
      sctx.font = '700 9.5px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText(String(absIdx + 1), 19, cy + 3.2);
      sctx.textAlign = 'left';

      const chName = String(ch.label || `Ch${absIdx + 1}`).slice(0, 5);
      sctx.fillStyle = isSel ? pal.labelSel : pal.label;
      sctx.font = (isSel ? '700 ' : '600 ') + '10.5px "Cascadia Code", Consolas, monospace';
      sctx.fillText(chName, 34, cy + 3.5);

      const vals = ch.values || [];
      if (vals.length < 2) return;

      const st = calcStats(vals);
      const mapY = v => {
        const uv = v - st.mean;
        const normY = Math.max(-1.0, Math.min(1.0, uv / halfScaleUv));
        return cy - normY * (rowH * 0.48);
      };

      const traceColor = isSel ? pal.traceSel : (q?.status === 'saturated' ? '#94a3b8' : (q?.status === 'bad' ? pal.traceBad : pal.traceDef));
      const tr = drawClinicalSeries(
        vals, activeMon.disp_fs || 128, activeMon.vis_samples_total || vals.length,
        winSec, isSweep, leftPad, plotW, mapY, traceColor, isSel ? 1.5 : 1.05
      );
      if (tr?.cursorX != null) eegSweepX = tr.cursorX;

      const rmsVal = q?.rms_uv != null ? Number(q.rms_uv) : st.rms;
      sctx.fillStyle = q?.status === 'bad' ? pal.traceBad : (isSel ? pal.labelSel : pal.rms);
      sctx.font = '500 9.5px "Cascadia Code", Consolas, monospace';
      sctx.fillText(`${rmsVal.toFixed(1)} µV`, leftPad + plotW + 8, cy + 3.2);

      if (hoverInPlot && hoverPt.y >= rowTop && hoverPt.y <= rowTop + rowH && tr) {
        const slot = Math.min(tr.nWin - 1, Math.max(0, Math.round(hoverFrac * (tr.nWin - 1))));
        const hv = tr.slotVals ? tr.slotVals[slot] : (tr.pts && slot >= (tr.startSlot || 0) ? vals[vals.length - tr.pts.length + (slot - (tr.startSlot || 0))] : null);
        if (hv != null) {
          const hx = leftPad + (slot / Math.max(1, tr.nWin - 1)) * plotW;
          const hy = mapY(hv);
          sctx.beginPath(); sctx.arc(hx, hy, 2.8, 0, Math.PI * 2);
          sctx.fillStyle = pal.dotHover; sctx.fill();
          hoverInfo = `${chName}: ${(hv - st.mean).toFixed(1)} µV`;
        }
      }
    });

    // Barra blanca vertical de barrido clínico (exactamente como SennsLite)
    if (eegSweepX != null) {
      const sx = Math.round(eegSweepX) + 0.5;
      sctx.strokeStyle = light ? 'rgba(15, 23, 42, 0.78)' : 'rgba(255, 255, 255, 0.88)';
      sctx.lineWidth = 1.25;
      sctx.beginPath(); sctx.moveTo(sx, plotTop); sctx.lineTo(sx, plotTop + plotH); sctx.stroke();
    }

    if (hoverInPlot) {
      const cx = Math.round(hoverPt.x) + 0.5;
      sctx.strokeStyle = 'rgba(88, 166, 255, 0.55)';
      sctx.setLineDash([3, 3]);
      sctx.beginPath(); sctx.moveTo(cx, plotTop); sctx.lineTo(cx, plotTop + plotH); sctx.stroke();
      sctx.setLineDash([]);
      if (cursorEl) cursorEl.textContent = `t = ${hoverSec.toFixed(2)}s${hoverInfo ? ' · ' + hoverInfo : ''}`;
    }

    // Barra vertical de calibración clínica EEG en el borde derecho del panel EEG
    const calX = leftPad + plotW + 64;
    const calBot = plotTop + plotH - 4;
    const calTop = Math.max(plotTop + 12, calBot - rowH);
    sctx.strokeStyle = pal.muted;
    sctx.lineWidth = 1.1;
    sctx.beginPath();
    sctx.moveTo(calX, calTop); sctx.lineTo(calX, calBot);
    sctx.moveTo(calX - 3, calTop); sctx.lineTo(calX + 3, calTop);
    sctx.moveTo(calX - 3, calBot); sctx.lineTo(calX + 3, calBot);
    sctx.stroke();
    sctx.fillStyle = pal.muted;
    sctx.font = '600 9.5px "Cascadia Code", Consolas, monospace';
    sctx.fillText(`${Math.round(fullScaleUv)} µV`, leftPad + plotW + 8, calBot - 2);

    // ---- PANELES AUXILIARES APILADOS DEBAJO DEL EEG (IMU Movimiento · ExG · Fotodiodo · TTL) ----
    auxMons.forEach((amon, aIdx) => {
      const aTop = plotTop + plotH + auxGap + aIdx * (auxRowH + auxGap);
      sctx.fillStyle = pal.panel;
      sctx.fillRect(leftPad, aTop, plotW, auxRowH);
      sctx.strokeStyle = pal.border;
      sctx.lineWidth = 1;
      sctx.strokeRect(Math.round(leftPad) + 0.5, Math.round(aTop) + 0.5, Math.round(plotW), Math.round(auxRowH));
      drawCalibratedGrid(leftPad, aTop, plotW, auxRowH, 7);

      const midY = aTop + auxRowH * 0.5;
      sctx.strokeStyle = pal.mid;
      sctx.beginPath(); sctx.moveTo(leftPad, Math.round(midY) + 0.5); sctx.lineTo(leftPad + plotW, Math.round(midY) + 0.5); sctx.stroke();

      const aw = filterEegChannels(amon.waves || []);
      const isImu = amon.modality === 'imu';
      const title = isImu ? 'IMU MOV.' : (amon.modality === 'exg' ? 'ExG' : (amon.modality === 'photodiode' ? 'FOTOD.' : 'TTL'));
      const scaleTxt = isImu ? 'ACC/GYR' : (amon.modality === 'digital' ? '0–1 TTL' : '500 µV');
      const colors = isImu ? ['#34d399', '#2dd4bf', '#a7f3d0', '#38bdf8', '#60a5fa', '#93c5fd'] : ['#a78bfa', '#f59e0b', '#34d399'];

      sctx.fillStyle = colors[0];
      sctx.font = '700 9.5px "Cascadia Code", Consolas, monospace';
      sctx.fillText(title, 12, aTop + 16);
      sctx.fillStyle = pal.muted;
      sctx.font = '500 9px "Cascadia Code", Consolas, monospace';
      sctx.fillText(isImu ? 'Cabeza' : `${amon.live_hz || amon.srate || 0} Hz`, 12, aTop + 30);

      const maxPlotCh = isImu ? Math.min(6, aw.length) : Math.min(3, aw.length);
      let auxSweepX = null;
      for (let ci = 0; ci < maxPlotCh; ci++) {
        const vals = aw[ci]?.values;
        if (!vals || vals.length < 2) continue;
        const st = calcStats(vals);
        const halfR = isImu ? (ci < 3 ? 1.5 : 150.0) : (amon.modality === 'digital' ? 1.2 : 250.0);
        const mapAuxY = v => midY - Math.max(-1, Math.min(1, (v - st.mean) / halfR)) * (auxRowH * 0.42);
        const tr = drawClinicalSeries(
          vals, amon.disp_fs || 32, amon.vis_samples_total || vals.length,
          winSec, isSweep, leftPad, plotW, mapAuxY, colors[ci % colors.length], 1.05
        );
        if (tr?.cursorX != null) auxSweepX = tr.cursorX;
      }
      if (auxSweepX != null) {
        const sx = Math.round(auxSweepX) + 0.5;
        sctx.strokeStyle = light ? 'rgba(15, 23, 42, 0.78)' : 'rgba(255, 255, 255, 0.88)';
        sctx.lineWidth = 1.2;
        sctx.beginPath(); sctx.moveTo(sx, aTop); sctx.lineTo(sx, aTop + auxRowH); sctx.stroke();
      }

      // Indicador en vivo a la derecha (ej. movimiento en G o pico)
      sctx.fillStyle = pal.muted;
      sctx.font = '600 9.5px "Cascadia Code", Consolas, monospace';
      sctx.fillText(scaleTxt, leftPad + plotW + 8, aTop + auxRowH - 8);
      if (isImu && aw.length >= 3 && aw[0]?.values?.length) {
        const lx = aw[0].values[aw[0].values.length - 1];
        const ly = aw[1].values[aw[1].values.length - 1];
        const lz = aw[2].values[aw[2].values.length - 1];
        const dynG = Math.abs(Math.hypot(lx, ly, lz) - 1.0);
        sctx.fillStyle = dynG > 0.25 ? '#ef4444' : '#34d399';
        sctx.fillText(`${dynG.toFixed(2)} g`, leftPad + plotW + 8, aTop + 16);
      }
    });
  }

  async function pollLiveWaves() {
    if (scopePaused || pollInFlight) return;
    pollInFlight = true;
    try {
      const data = await (await api('api/lsl/live-waves')).json();
      latestMonitor = data;
      lastPollWall = performance.now();
      const uids = new Set((data.monitors || []).map(m => m.stream_uid));
      window.Studio.setMonitoredUids?.(uids);
      $('stopMonitorBtn').hidden = !data.connected;

      const mons = data.monitors || [];
      if (mons.length && (!activeScopeUid || !mons.some(m => m.stream_uid === activeScopeUid))) {
        activeScopeUid = mons[0].stream_uid;
      }

      autoSelectMontageOnce(getActiveMon());
      renderCheckingDeviceList();
      renderAnatomyStage();
      drawScope();
    } catch {} finally {
      pollInFlight = false;
    }
  }

  async function toggleMonitorStream(uid) {
    const monitoredUids = window.Studio.monitoredUids ? window.Studio.monitoredUids() : new Set();
    try {
      if (monitoredUids.has(uid)) {
        const res = await (await api('api/lsl/monitor/stop', 'POST', JSON.stringify({ uid }))).json();
        latestMonitor = res;
        window.Studio.setMonitoredUids?.(new Set((res.monitors || []).map(m => m.stream_uid)));
      } else {
        const res = await (await api('api/lsl/monitor/start', 'POST', JSON.stringify({ uid, exclusive: false }))).json();
        latestMonitor = res;
        window.Studio.setMonitoredUids?.(new Set((res.monitors || []).map(m => m.stream_uid)));
        activeScopeUid = uid;

        // Auto-conectar señales auxiliares hermanas del mismo dispositivo (ej. IMU movimiento, Fotodiodo, ExG)
        const known = window.Studio.knownStreams ? window.Studio.knownStreams() : [];
        const mainMeta = known.find(s => s.uid === uid);
        if (mainMeta && ['eeg', 'gaze'].includes(mainMeta.modality)) {
          const pref = getDevicePrefix(mainMeta.name);
          const siblings = known.filter(s =>
            s.uid !== uid &&
            getDevicePrefix(s.name) === pref &&
            ['imu', 'exg', 'photodiode', 'digital'].includes(s.modality)
          );
          for (const sib of siblings) {
            try {
              const r2 = await (await api('api/lsl/monitor/start', 'POST', JSON.stringify({ uid: sib.uid, exclusive: false }))).json();
              latestMonitor = r2;
              window.Studio.setMonitoredUids?.(new Set((r2.monitors || []).map(m => m.stream_uid)));
            } catch {}
          }
        }
      }
      $('stopMonitorBtn').hidden = !latestMonitor.connected;
      autoSelectMontageOnce(getActiveMon());
      renderCheckingDeviceList();
      renderAnatomyStage();
      drawScope();
    } catch {}
  }
  window.Studio.toggleMonitorStream = toggleMonitorStream;

  $('stopMonitorBtn').onclick = async () => {
    try {
      const res = await (await api('api/lsl/monitor/stop', 'POST', '{}')).json();
      latestMonitor = res;
      window.Studio.setMonitoredUids?.(new Set());
      activeScopeUid = null;
      lastAutoStreamUid = null;
      selectedChName = null;
      $('stopMonitorBtn').hidden = true;
      renderCheckingDeviceList();
      renderAnatomyStage();
      drawScope();
    } catch {}
  };

  async function aplicarFiltrosVisuales() {
    const notchVal = Number($('vfNotchSel').value || 0);
    const passVal = $('vfPassSel').value || 'none';
    const orderVal = $('vfOrderSel').value || 'sensor';
    try {
      await api('api/lsl/visual-filters', 'POST', JSON.stringify({
        enabled: true,
        notch_enabled: notchVal > 0,
        notch_hz: notchVal > 0 ? notchVal : 60,
        pass_enabled: passVal !== 'none',
        pass_mode: passVal,
        low_hz: 1.0,
        high_hz: 30.0,
        channel_order: orderVal,
      }));
    } catch {}
  }

  ['vfNotchSel', 'vfPassSel', 'vfOrderSel'].forEach(id => { $(id).onchange = aplicarFiltrosVisuales; });
  ['scopePageSel', 'scopeGainSel', 'scopeTimebaseSel', 'scopeModeSel'].forEach(id => {
    if ($(id)) $(id).onchange = drawScope;
  });
  if ($('scopePauseBtn')) {
    $('scopePauseBtn').onclick = () => {
      scopePaused = !scopePaused;
      $('scopePauseBtn').textContent = scopePaused ? 'Reanudar' : 'Pausar';
      $('scopePauseBtn').classList.toggle('btn-primary', scopePaused);
      drawScope();
    };
  }
  if ($('scopeBgToggleBtn')) {
    $('scopeBgToggleBtn').onclick = () => {
      scopeLightMode = !scopeLightMode;
      $('scopePane')?.classList.toggle('scope-light', scopeLightMode);
      $('scopeBgToggleBtn').textContent = scopeLightMode ? 'Lienzo: Claro' : 'Lienzo: Oscuro';
      drawScope();
    };
  }

  window.Studio.onVisualFiltersLoaded = vf => {
    if (!vf) return;
    $('vfNotchSel').value = vf.notch_enabled ? String(Math.round(vf.notch_hz || 60)) : '0';
    $('vfPassSel').value = vf.pass_enabled ? (vf.pass_mode || 'bandpass') : 'none';
    $('vfOrderSel').value = vf.channel_order || 'sensor';
  };

  $('chkRefreshBtn').onclick = () => window.Studio.refrescarStreamsLsl?.();
  $('backToDevicesBtn').onclick = () => switchView('devices');
  $('goRecordingBtn').onclick = () => switchView('recorder');

  function startScopeRafLoop() {
    if (scopeRafId) return;
    const step = () => {
      if (window.Studio.state.currentView !== 'checking') {
        scopeRafId = null;
        return;
      }
      if (!scopePaused && latestMonitor?.monitors?.length) {
        drawScope();
      }
      scopeRafId = requestAnimationFrame(step);
    };
    scopeRafId = requestAnimationFrame(step);
  }

  window.Studio.renderCheckingDeviceList = renderCheckingDeviceList;
  window.Studio.onEnterChecking = async () => {
    if (!wavePollTimer) {
      wavePollTimer = setInterval(() => {
        if (window.Studio.state.currentView !== 'checking') {
          brain3d?.stop();
          return;
        }
        const m = window.Studio.monitoredUids ? window.Studio.monitoredUids() : new Set();
        if (m.size > 0) pollLiveWaves();
      }, 45);
    }
    startScopeRafLoop();
    requestAnimationFrame(() => {
      brain3d?.resize();
      syncCanvasSize();
      drawScope();
    });
    await window.Studio.refrescarStreamsLsl?.();
    renderCheckingDeviceList();
    renderAnatomyStage();
    await pollLiveWaves();
  };
})();

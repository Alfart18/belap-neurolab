/* ==========================================================================
   recorder.js — Adquisición real BELAP (liblsl 1.18 + Adaptadores + Multipanel)
   SIN datos simulados · Montaje oficial Bitbrain Diadem 12ch y Versatile 32ch
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  // Coordenadas topográficas 10-10 sobre cabeza SVG (centro 140,142 · radio 104)
  // Incluye posiciones exactas de Bitbrain Diadem (AF7, Fp1, Fp2, AF8, F3, F4, P3, P4, PO7, O1, O2, PO8)
  // y Bitbrain Versatile EEG 32 canales (Fp1..O2)
  const POS_1010 = {
    Fp1: [110, 62],  Fpz: [140, 56],  Fp2: [170, 62],
    AF7: [80, 76],   AF3: [112, 82],  AF4: [168, 82],  AF8: [200, 76],
    F7:  [66, 98],   F3:  [104, 102], Fz:  [140, 100], F4:  [176, 102], F8:  [214, 98],
    FC5: [74, 122],  FC1: [116, 122], FC2: [164, 122], FC6: [206, 122],
    T7:  [50, 142],  C3:  [96, 142],  Cz:  [140, 142], C4:  [184, 142], T8:  [230, 142],
    CP5: [74, 164],  CP1: [116, 164], CP2: [164, 164], CP6: [206, 164],
    P7:  [66, 188],  P3:  [104, 184], Pz:  [140, 186], P4:  [176, 184], P8:  [214, 188],
    PO7: [80, 208],  POz: [140, 208], PO8: [200, 208],
    O1:  [108, 224], Oz:  [140, 228], O2:  [172, 224],
  };

  // Montaje oficial verificado Bitbrain Diadem 12 canales (REF=A1, GND/DRL=Fpz)
  const MONTAGE_12 = ['AF7', 'Fp1', 'Fp2', 'AF8', 'F3', 'F4', 'P3', 'P4', 'PO7', 'O1', 'O2', 'PO8'];
  // Montaje exacto Bitbrain Versatile EEG 32 canales
  const MONTAGE_32 = [
    'Fp1', 'Fpz', 'Fp2', 'AF3', 'AF4', 'F7', 'F3', 'Fz', 'F4', 'F8',
    'FC5', 'FC1', 'FC2', 'FC6', 'T7', 'C3', 'Cz', 'C4', 'T8', 'CP5',
    'CP1', 'CP2', 'CP6', 'P7', 'P3', 'Pz', 'P4', 'P8', 'POz', 'O1', 'Oz', 'O2',
  ];

  const TRACE_COLORS = [
    '#0077b6', '#0284c7', '#0f766e', '#2563eb', '#4f46e5', '#0369a1',
    '#1d4ed8', '#0d9488', '#334155', '#0891b2', '#b45309', '#be185d',
  ];

  let knownStreams = [];
  let selectedUids = new Set();
  let isRecording = false;
  let lastRecordedFile = null;
  let monitoredUids = new Set();
  let activeScopeUid = null;
  let latestMonitor = null;
  let statusPollTimer = null;
  let wavePollTimer = null;
  let hwScannedOnce = false;

  const scopeCanvas = $('liveScopeCanvas');
  const sctx = scopeCanvas ? scopeCanvas.getContext('2d') : null;

  function setRecStatus(msg, isErr = false) {
    const el = $('recStatusBar');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function fmtSize(bytes) {
    if (!bytes) return '0 KB';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
  }

  function fmtTimer(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = s - m * 60;
    return `${String(m).padStart(2, '0')}:${rem < 10 ? '0' : ''}${rem.toFixed(1)}`;
  }

  function actualizarPreviewBids() {
    const slug = (v, fb) => (v || '').trim().replace(/[^A-Za-z0-9_-]+/g, '') || fb;
    const ext = $('recCompress').checked ? '.xdfz' : '.xdf';
    const name = `sub-${slug($('recPart').value, 'P001')}_ses-${slug($('recSes').value, 'S001')}_task-${slug($('recTask').value, 'Default')}_run-${slug($('recRun').value, '001')}${ext}`;
    $('recPreviewName').textContent = name;
  }
  ['recPart', 'recSes', 'recTask', 'recRun', 'recCompress'].forEach(id => {
    $(id).oninput = actualizarPreviewBids;
    $(id).onchange = actualizarPreviewBids;
  });

  // ==================== TARJETAS DE ADAPTADORES BELAP ====================
  function renderAdaptersStrip(adaptersList) {
    const wrap = $('adapterStatusStrip');
    if (!wrap || !Array.isArray(adaptersList)) return;
    const stateLabel = { disconnected: 'Desconectado', ready: 'Listo (LSL)', acquiring: 'Adquiriendo', error: 'Error' };
    const stateCls = { disconnected: '', ready: 'q-ok', acquiring: 'q-ok', error: 'q-bad' };
    wrap.innerHTML = adaptersList.map(ad => {
      const sdkNote = ad.adapter_id === 'bitbrain'
        ? (ad.c_sdk_detected ? 'C SDK + LSL' : 'Vía LSL (SennsLite)')
        : (ad.py_sdk_installed || ad.c_dll_detected ? 'Tobii SDK + TSV' : 'Puente LSL / TSV');
      const uniqueModels = [...new Set((ad.devices || []).map(d => d.model_name || d.stream_name))];
      const devTxt = uniqueModels.length > 0
        ? uniqueModels.join(' · ')
        : stateLabel[ad.state] || ad.state;
      return `
        <div class="kpi-card ${stateCls[ad.state] || ''}">
          <span>${escapeHtml(ad.vendor)} · ${escapeHtml(sdkNote)}</span>
          <strong style="font-size:13.5px">${escapeHtml(devTxt)}</strong>
        </div>
      `;
    }).join('');
  }

  async function cargarEstadoAdaptadores() {
    try {
      const res = await (await api('api/adapters/status')).json();
      renderAdaptersStrip(res.adapters || []);
    } catch {}
  }

  // ==================== MAPA TOPOGRÁFICO OFICIAL 12CH DIADEM / 32CH VERSATILE ====================
  function renderHeadMap() {
    const layer = $('headElectrodesLayer');
    if (!layer) return;
    const profile = $('headsetProfileSel').value;
    const chList = profile === 'bitbrain_12' ? MONTAGE_12 : MONTAGE_32;

    const monitors = latestMonitor?.monitors || [];
    const eegMon = monitors.find(m => m.modality === 'eeg') || (latestMonitor?.connected ? latestMonitor : null);

    const qualityMap = new Map();
    if (eegMon && Array.isArray(eegMon.quality)) {
      eegMon.quality.forEach(q => {
        const clean = String(q.label || '').replace(/^eeg_/i, '').trim().toLowerCase();
        qualityMap.set(clean, q);
      });
    }

    const ns = 'http://www.w3.org/2000/svg';
    const activeMon = (latestMonitor?.monitors || []).find(m => m.stream_uid === activeScopeUid) || (latestMonitor?.monitors || [])[0];
    const isRingActive = activeMon && activeMon.modality === 'ring';

    const headSvg = $('headMapSvg');
    const handSvg = $('ringHandSvg');
    if (headSvg) headSvg.hidden = !!isRingActive;
    if (handSvg) handSvg.hidden = !isRingActive;

    const qualColor = (st) => {
      if (st === 'ok') return '#10b981';
      if (st === 'warn') return '#f59e0b';
      if (st === 'bad') return '#ef4444';
      if (st === 'saturated') return '#1e293b';
      return '#94a3b8';
    };

    if (isRingActive) {
      const q = activeMon.quality || [];
      const gsrC = qualColor(q[0]?.status);
      const bvpC = qualColor(q[1]?.status);
      if ($('ringPadGsr1')) $('ringPadGsr1').setAttribute('fill', gsrC);
      if ($('ringPadGsr2')) $('ringPadGsr2').setAttribute('fill', gsrC);
      if ($('ringPadBvp')) $('ringPadBvp').setAttribute('fill', bvpC);
      $('monStreamLabel').textContent = `${activeMon.stream_name} · Bitbrain Ring (32 Hz)`;
      $('impSummaryBadge').textContent = `${activeMon.live_hz} Hz · Activo`;
      $('impSummaryBadge').className = 'badge ok';
      return;
    }

    const arcsLayer = $('diademArcsLayer');
    if (arcsLayer) {
      arcsLayer.replaceChildren();
      if (profile === 'bitbrain_12') {
        const arcStyle = 'fill:none;stroke:#93c5fd;stroke-width:6.5;stroke-linecap:round;opacity:0.85';
        const paths = [
          'M 80 76 Q 140 50 200 76',
          'M 104 102 Q 140 96 176 102',
          'M 104 184 Q 140 190 176 184',
          'M 80 208 Q 140 236 200 208',
          'M 80 76 Q 64 142 80 208',
          'M 200 76 Q 216 142 200 208',
        ];
        paths.forEach(dStr => {
          const p = document.createElementNS(ns, 'path');
          p.setAttribute('d', dStr);
          p.setAttribute('style', arcStyle);
          arcsLayer.appendChild(p);
        });
      }
    }

    layer.replaceChildren();
    let nOk = 0, nBad = 0, nMatched = 0;

    if (profile === 'bitbrain_12') {
      const gRef = document.createElementNS(ns, 'g');
      const cGnd = document.createElementNS(ns, 'circle');
      cGnd.setAttribute('cx', '140'); cGnd.setAttribute('cy', '56'); cGnd.setAttribute('r', '8.2');
      cGnd.setAttribute('fill', '#64748b'); cGnd.setAttribute('stroke', '#475569');
      const tGnd = document.createElementNS(ns, 'text');
      tGnd.setAttribute('x', '140'); tGnd.setAttribute('y', '58.5'); tGnd.setAttribute('text-anchor', 'middle');
      tGnd.setAttribute('font-size', '6.2'); tGnd.setAttribute('fill', '#ffffff'); tGnd.setAttribute('font-weight', '600'); tGnd.textContent = 'GND';
      const cRef = document.createElementNS(ns, 'circle');
      cRef.setAttribute('cx', '36'); cRef.setAttribute('cy', '142'); cRef.setAttribute('r', '8.2');
      cRef.setAttribute('fill', '#64748b'); cRef.setAttribute('stroke', '#475569');
      const tRef = document.createElementNS(ns, 'text');
      tRef.setAttribute('x', '36'); tRef.setAttribute('y', '144.5'); tRef.setAttribute('text-anchor', 'middle');
      tRef.setAttribute('font-size', '6.2'); tRef.setAttribute('fill', '#ffffff'); tRef.setAttribute('font-weight', '600'); tRef.textContent = 'REF';
      gRef.append(cGnd, tGnd, cRef, tRef);
      layer.appendChild(gRef);
    }

    chList.forEach(ch => {
      const pt = POS_1010[ch];
      if (!pt) return;
      const [cx, cy] = pt;
      const q = qualityMap.get(ch.toLowerCase());

      let fill = '#f1f5f9', stroke = '#94a3b8', txtFill = '#334155', tip = `${ch}: Desconectado`;
      if (q) {
        nMatched++;
        if (q.status === 'ok') {
          nOk++; fill = '#dcfce7'; stroke = '#15803d'; txtFill = '#14532d';
          tip = `${ch}: Óptima (nivel 1 · ${q.rms_uv} µV RMS)`;
        } else if (q.status === 'warn') {
          fill = '#fef3c7'; stroke = '#d97706'; txtFill = '#78350f';
          tip = `${ch}: Aceptable / ruido moderado (nivel 2 · ${q.rms_uv} µV RMS)`;
        } else if (q.status === 'saturated') {
          nBad++; fill = '#334155'; stroke = '#0f172a'; txtFill = '#f8fafc';
          tip = `${ch}: Señal saturada (nivel 4 · ${q.rms_uv} µV RMS)`;
        } else if (q.status === 'bad') {
          nBad++; fill = '#fee2e2'; stroke = '#dc2626'; txtFill = '#7f1d1d';
          tip = `${ch}: Mala / plana (nivel 3 · ${q.rms_uv != null ? q.rms_uv + ' µV' : 'NaN'})`;
        } else {
          tip = `${ch}: Sin medición aún (nivel 0)`;
        }
      }

      const g = document.createElementNS(ns, 'g');
      const title = document.createElementNS(ns, 'title');
      title.textContent = tip;
      g.appendChild(title);

      const r = profile === 'bitbrain_12' ? 12.2 : 9.6;
      const circ = document.createElementNS(ns, 'circle');
      circ.setAttribute('cx', String(cx));
      circ.setAttribute('cy', String(cy));
      circ.setAttribute('r', String(r));
      circ.setAttribute('fill', fill);
      circ.setAttribute('stroke', stroke);
      circ.setAttribute('stroke-width', '1.6');

      const txt = document.createElementNS(ns, 'text');
      txt.setAttribute('x', String(cx));
      txt.setAttribute('y', String(cy + 3));
      txt.setAttribute('text-anchor', 'middle');
      txt.setAttribute('font-size', profile === 'bitbrain_12' ? '8.3' : '7.0');
      txt.setAttribute('font-weight', '600');
      txt.setAttribute('fill', txtFill);
      txt.textContent = ch;

      g.appendChild(circ);
      g.appendChild(txt);
      layer.appendChild(g);
    });

    const badge = $('impSummaryBadge');
    const lbl = $('monStreamLabel');
    if (!eegMon) {
      badge.textContent = 'Desconectado';
      badge.className = 'badge';
      lbl.textContent = profile === 'bitbrain_12' ? 'Diadem: REF A1 · GND Fpz' : 'Versatile 32ch · Sin stream';
    } else {
      lbl.textContent = `${eegMon.stream_name} · Calidad RMS µV`;
      if (nMatched === 0) {
        badge.textContent = 'Stream activo (sin mapeo 10-10)';
        badge.className = 'badge primary';
      } else if (nBad > 0) {
        badge.textContent = `${nOk}/${nMatched} OK · ${nBad} revisar`;
        badge.className = 'badge warn';
      } else {
        badge.textContent = `${nOk}/${nMatched} canales OK`;
        badge.className = 'badge ok';
      }
    }
  }
  $('headsetProfileSel').onchange = renderHeadMap;

  // ==================== MONITOR MULTIPANEL SIMULTÁNEO (HASTA 3 STREAMS) ====================
  function renderMultiMonitorBar() {
    const monitors = latestMonitor?.monitors || [];
    const sumEl = $('multiMonitorSummary');
    const selEl = $('scopeStreamSel');
    if (!monitors.length) {
      sumEl.hidden = true;
      selEl.hidden = true;
      activeScopeUid = null;
      return;
    }

    if (!activeScopeUid || !monitors.some(m => m.stream_uid === activeScopeUid)) {
      activeScopeUid = monitors[0].stream_uid;
    }

    selEl.hidden = monitors.length <= 1;
    const curVal = activeScopeUid;
    selEl.replaceChildren();
    monitors.forEach(m => {
      selEl.add(new Option(`${m.stream_name} (${m.channel_count} ch · ${m.live_hz} Hz)`, m.stream_uid));
    });
    selEl.value = curVal;

    sumEl.hidden = false;
    sumEl.replaceChildren();
    monitors.forEach(m => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'btn-sm' + (m.stream_uid === activeScopeUid ? ' btn-primary' : '');
      const gapTag = m.gap_count > 0 ? ` · ${m.gap_count} huecos` : '';
      const staleTag = m.stale ? ' · SIN DATOS' : '';
      chip.textContent = `${m.stream_name}: ${m.live_hz} Hz (${m.samples_total})${gapTag}${staleTag}`;
      chip.onclick = () => {
        activeScopeUid = m.stream_uid;
        selEl.value = m.stream_uid;
        renderCheckingDeviceList();
        renderMultiMonitorBar();
        renderHeadMap();
        drawScope();
      };
      sumEl.append(chip);
    });
  }

  $('scopeStreamSel').onchange = () => {
    activeScopeUid = $('scopeStreamSel').value;
    renderCheckingDeviceList();
    renderMultiMonitorBar();
    renderHeadMap();
    drawScope();
  };

  function renderCheckingDeviceList() {
    const box = $('chkDeviceList');
    if (!box) return;
    if ($('chkPartBadge')) $('chkPartBadge').textContent = $('recPart')?.value.trim() || 'P001';
    const numericStreams = knownStreams.filter(s => s.channel_format !== 'string' && !String(s.name || '').toLowerCase().endsWith('_quality'));
    if (!numericStreams.length) {
      box.innerHTML = '<div class="muted" style="font-size:12px;padding:8px 2px">No hay streams LSL activos. Enciende tu equipo (o activa el Simulador en Paso 1) y pulsa <strong>Buscar LSL</strong>.</div>';
      return;
    }
    box.replaceChildren();
    numericStreams.forEach(st => {
      const isMon = monitoredUids.has(st.uid);
      const isSel = activeScopeUid === st.uid;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'senns-dev-row' + (isSel ? ' active' : '');
      const srTxt = st.nominal_srate ? `${st.nominal_srate} Hz` : 'LSL';
      btn.innerHTML = `
        <div style="min-width:0">
          <strong style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(st.name)}</strong>
          <small>${escapeHtml(st.model_name || st.type)} · ${srTxt}</small>
        </div>
        <span class="badge ${isMon ? 'ok' : ''}">${isMon ? 'En vivo' : 'Ver'}</span>
      `;
      btn.onclick = async () => {
        if (!monitoredUids.has(st.uid)) {
          await toggleMonitorStream(st.uid);
        } else {
          activeScopeUid = st.uid;
          renderCheckingDeviceList();
          renderMultiMonitorBar();
          renderHeadMap();
          drawScope();
        }
      };
      box.append(btn);
    });
  }

  function drawScope() {
    if (!sctx || !scopeCanvas) return;
    const W = scopeCanvas.width, H = scopeCanvas.height;
    sctx.clearRect(0, 0, W, H);
    sctx.fillStyle = '#262626';
    sctx.fillRect(0, 0, W, H);

    const monitors = latestMonitor?.monitors || [];
    const activeMon = monitors.find(m => m.stream_uid === activeScopeUid) || monitors[0];

    if (!activeMon || !activeMon.waves?.length) {
      sctx.fillStyle = '#e2e8f0';
      sctx.font = '500 14px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText('Selecciona un dispositivo en el panel izquierdo para ver su señal clínica en vivo', W / 2, H / 2 - 8);
      sctx.fillStyle = '#94a3b8';
      sctx.font = '12px "Segoe UI", system-ui, sans-serif';
      sctx.fillText('Bitbrain Diadem (12 ch) · Bitbrain Versatile (32 ch) · Bitbrain Ring (GSR / BVP / ACC) · Tobii Pro', W / 2, H / 2 + 16);
      sctx.textAlign = 'left';
      return;
    }

    const qualHex = (st) => {
      if (st === 'ok') return '#10b981';
      if (st === 'warn') return '#f59e0b';
      if (st === 'bad') return '#ef4444';
      if (st === 'saturated') return '#1e293b';
      return '#71717a';
    };

    const gain = Number($('scopeGainSel').value) || 1;
    const leftPad = 86;
    const rightPad = 56;
    const bottomAxis = 22;
    const plotW = W - leftPad - rightPad;

    // ---- MODO BITBRAIN RING (3 paneles oscuros apilados: GSR cyan, BVP coral, ACC mint) ----
    if (activeMon.modality === 'ring') {
      const panels = [
        { title: 'GSR', scale: '20 uS', indices: [0], colors: ['#38bdf8'] },
        { title: 'BVP', scale: '250 uV', indices: [1], colors: ['#fb7185'] },
        { title: 'ACC', scale: '8 G', indices: [2, 3, 4], colors: ['#34d399', '#2dd4bf', '#6ee7b7'] },
      ];
      const gap = 12;
      const usableH = H - bottomAxis - gap * 2 - 12;
      const panelH = usableH / 3;

      panels.forEach((p, pi) => {
        const top = 6 + pi * (panelH + gap);
        // Fondo oscuro del subpanel
        sctx.fillStyle = '#1f2124';
        sctx.fillRect(leftPad, top, plotW, panelH);
        sctx.strokeStyle = '#3f3f46';
        sctx.lineWidth = 1;
        sctx.strokeRect(leftPad, top, plotW, panelH);

        // Cuadrícula vertical (0..7 s)
        sctx.strokeStyle = 'rgba(255,255,255,0.06)';
        for (let g = 1; g < 7; g++) {
          const gx = leftPad + (g / 7) * plotW;
          sctx.beginPath(); sctx.moveTo(gx, top); sctx.lineTo(gx, top + panelH); sctx.stroke();
        }
        // Línea central
        sctx.strokeStyle = 'rgba(255,255,255,0.16)';
        sctx.beginPath(); sctx.moveTo(leftPad, top + panelH / 2); sctx.lineTo(leftPad + plotW, top + panelH / 2); sctx.stroke();

        // Etiqueta y círculos de calidad a la izquierda
        sctx.fillStyle = '#cbd5e1';
        sctx.font = '600 11px "Segoe UI", sans-serif';
        sctx.fillText(p.title, 10, top + 16);

        p.indices.forEach((ci, subIdx) => {
          const ch = activeMon.waves[ci];
          const q = (activeMon.quality || [])[ci];
          const dotY = top + (panelH / (p.indices.length + 1)) * (subIdx + 1);
          sctx.beginPath();
          sctx.arc(62, dotY, 8.5, 0, Math.PI * 2);
          sctx.fillStyle = qualHex(q?.status);
          sctx.fill();
          sctx.fillStyle = '#ffffff';
          sctx.font = '700 9.5px "Segoe UI", sans-serif';
          sctx.textAlign = 'center';
          sctx.fillText(String(subIdx + 1), 62, dotY + 3.5);
          sctx.textAlign = 'left';

          if (!ch || !ch.values || ch.values.length < 2) return;
          const vals = ch.values;
          let mean = 0;
          for (let i = 0; i < vals.length; i++) mean += vals[i];
          mean /= vals.length;
          let maxDev = 0;
          for (let i = 0; i < vals.length; i++) maxDev = Math.max(maxDev, Math.abs(vals[i] - mean));
          const norm = Math.max(maxDev, 1e-6);
          const subCy = p.indices.length === 1 ? (top + panelH / 2) : (top + (panelH / (p.indices.length + 1)) * (subIdx + 1));
          const amp = (panelH / (p.indices.length === 1 ? 2.5 : 4.2)) * gain;

          sctx.strokeStyle = p.colors[subIdx % p.colors.length];
          sctx.lineWidth = 1.4;
          sctx.beginPath();
          for (let i = 0; i < vals.length; i++) {
            const x = leftPad + (i / (vals.length - 1)) * plotW;
            const y = subCy - Math.max(-panelH * 0.46, Math.min(panelH * 0.46, ((vals[i] - mean) / norm) * amp));
            if (i === 0) sctx.moveTo(x, y); else sctx.lineTo(x, y);
          }
          sctx.stroke();
        });

        // Escala derecha estilo SennsLite
        const bx = leftPad + plotW + 10;
        sctx.strokeStyle = '#94a3b8';
        sctx.lineWidth = 1.2;
        sctx.beginPath();
        sctx.moveTo(bx, top + 14); sctx.lineTo(bx, top + panelH - 14);
        sctx.moveTo(bx - 3, top + 14); sctx.lineTo(bx + 3, top + 14);
        sctx.moveTo(bx - 3, top + panelH - 14); sctx.lineTo(bx + 3, top + panelH - 14);
        sctx.stroke();
        sctx.fillStyle = '#cbd5e1';
        sctx.font = '600 10px Consolas, monospace';
        sctx.fillText(p.scale, bx + 6, top + panelH / 2 + 4);
      });

      // Eje inferior 0..7 s
      sctx.fillStyle = '#94a3b8';
      sctx.font = '10.5px Consolas, monospace';
      for (let g = 0; g <= 7; g++) {
        const gx = leftPad + (g / 7) * plotW;
        sctx.fillText(`${g}s`, gx - 6, H - 6);
      }
      return;
    }

    // ---- MODO EEG / GENÉRICO (Osciloscopio clínico oscuro estilo SennsLite) ----
    const pageStart = activeMon.waves.length > 12 ? (Number($('scopePageSel').value) || 0) : 0;
    const slice = activeMon.waves.slice(pageStart, pageStart + 12);
    const qualSlice = (activeMon.quality || []).slice(pageStart, pageStart + 12);
    if (!slice.length) {
      sctx.fillStyle = '#cbd5e1';
      sctx.font = '13px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText(`Este stream tiene ${activeMon.waves.length} canal(es). Selecciona "Ch 1–12".`, W / 2, H / 2);
      sctx.textAlign = 'left';
      return;
    }

    const plotTop = 8;
    const plotH = H - plotTop - bottomAxis;
    const rowH = plotH / slice.length;

    // Cuadrícula vertical 0..7 s
    sctx.strokeStyle = 'rgba(255,255,255,0.06)';
    sctx.lineWidth = 1;
    for (let g = 0; g <= 7; g++) {
      const gx = leftPad + (g / 7) * plotW;
      sctx.beginPath(); sctx.moveTo(gx, plotTop); sctx.lineTo(gx, plotTop + plotH); sctx.stroke();
      sctx.fillStyle = '#94a3b8';
      sctx.font = '10.5px Consolas, monospace';
      sctx.fillText(`${g}s`, gx - 5, H - 6);
    }

    slice.forEach((ch, idx) => {
      const cy = plotTop + rowH * (idx + 0.5);
      const q = qualSlice[idx];

      // Línea base tenue por canal
      sctx.strokeStyle = 'rgba(255,255,255,0.08)';
      sctx.lineWidth = 0.8;
      sctx.beginPath(); sctx.moveTo(leftPad, cy); sctx.lineTo(leftPad + plotW, cy); sctx.stroke();

      // Círculo numerado de calidad a la izquierda (paridad SennsLite)
      sctx.beginPath();
      sctx.arc(20, cy, 9.5, 0, Math.PI * 2);
      sctx.fillStyle = qualHex(q?.status);
      sctx.fill();
      sctx.fillStyle = '#ffffff';
      sctx.font = '700 9.5px "Segoe UI", sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText(String(pageStart + idx + 1), 20, cy + 3.2);
      sctx.textAlign = 'left';

      // Etiqueta de electrodo
      sctx.fillStyle = '#e2e8f0';
      sctx.font = '600 11px Consolas, monospace';
      sctx.fillText(String(ch.label || `Ch${pageStart + idx + 1}`).slice(0, 6), 36, cy + 4);

      const vals = ch.values || [];
      if (vals.length < 2) return;

      let mean = 0;
      for (let i = 0; i < vals.length; i++) mean += vals[i];
      mean /= vals.length;
      let maxDev = 0;
      for (let i = 0; i < vals.length; i++) maxDev = Math.max(maxDev, Math.abs(vals[i] - mean));
      const norm = Math.max(maxDev, 25.0);
      const amp = (rowH * 0.44) * gain;

      sctx.strokeStyle = q?.status === 'saturated' ? '#94a3b8' : '#f5b971';
      sctx.lineWidth = 1.25;
      sctx.beginPath();
      for (let i = 0; i < vals.length; i++) {
        const x = leftPad + (i / (vals.length - 1)) * plotW;
        const y = cy - Math.max(-rowH * 0.48, Math.min(rowH * 0.48, ((vals[i] - mean) / norm) * amp));
        if (i === 0) sctx.moveTo(x, y);
        else sctx.lineTo(x, y);
      }
      sctx.stroke();
    });

    // Barra de escala derecha 120 uV (estilo SennsLite)
    const bx = leftPad + plotW + 10;
    const by1 = plotTop + plotH - 42;
    const by2 = plotTop + plotH - 8;
    sctx.strokeStyle = '#cbd5e1';
    sctx.lineWidth = 1.3;
    sctx.beginPath();
    sctx.moveTo(bx, by1); sctx.lineTo(bx, by2);
    sctx.moveTo(bx - 3, by1); sctx.lineTo(bx + 3, by1);
    sctx.moveTo(bx - 3, by2); sctx.lineTo(bx + 3, by2);
    sctx.stroke();
    sctx.fillStyle = '#cbd5e1';
    sctx.font = '600 10px Consolas, monospace';
    sctx.fillText('120uV', bx + 5, (by1 + by2) / 2 + 3);
  }
  $('scopePageSel').onchange = drawScope;
  $('scopeGainSel').onchange = drawScope;

  async function pollLiveWaves() {
    try {
      const data = await (await api('api/lsl/live-waves')).json();
      latestMonitor = data;
      monitoredUids = new Set((data.monitors || []).map(m => m.stream_uid));
      $('stopMonitorBtn').hidden = !data.connected;

      const eegMon = (data.monitors || []).find(m => m.modality === 'eeg');
      if (eegMon) {
        if (eegMon.channel_count === 12 && $('headsetProfileSel').value !== 'bitbrain_12') {
          $('headsetProfileSel').value = 'bitbrain_12';
        } else if (eegMon.channel_count >= 28 && $('headsetProfileSel').value !== 'bitbrain_32') {
          $('headsetProfileSel').value = 'bitbrain_32';
        }
      }
      renderCheckingDeviceList();
      renderMultiMonitorBar();
      renderHeadMap();
      drawScope();
    } catch {}
  }

  async function toggleMonitorStream(uid) {
    try {
      if (monitoredUids.has(uid)) {
        const res = await (await api('api/lsl/monitor/stop', 'POST', JSON.stringify({ uid }))).json();
        latestMonitor = res;
        monitoredUids = new Set((res.monitors || []).map(m => m.stream_uid));
      } else {
        setRecStatus('Conectando monitor de señal en tiempo real...');
        const res = await (await api('api/lsl/monitor/start', 'POST', JSON.stringify({ uid, exclusive: false }))).json();
        latestMonitor = res;
        monitoredUids = new Set((res.monitors || []).map(m => m.stream_uid));
        activeScopeUid = uid;
        setRecStatus(`Monitor activo (${monitoredUids.size}/3 streams simultáneos).`);
      }
      $('stopMonitorBtn').hidden = !latestMonitor.connected;
      renderStreams();
      renderCheckingDeviceList();
      renderMultiMonitorBar();
      renderHeadMap();
      drawScope();
    } catch (err) {
      setRecStatus('No se pudo conectar el monitor: ' + err.message, true);
    }
  }

  $('stopMonitorBtn').onclick = async () => {
    try {
      await api('api/lsl/monitor/stop', 'POST', '{}');
      latestMonitor = { connected: false, waves: [], quality: [], monitors: [] };
      monitoredUids.clear();
      activeScopeUid = null;
      $('stopMonitorBtn').hidden = true;
      renderStreams();
      renderCheckingDeviceList();
      renderMultiMonitorBar();
      renderHeadMap();
      drawScope();
      setRecStatus('Monitores de señal detenidos.');
    } catch (err) {
      setRecStatus(err.message, true);
    }
  };

  // ==================== AUDITORÍA DE SINCRONIZACIÓN XDF ====================
  function mostrarAuditoriaSync(audit) {
    const box = $('syncAuditBox');
    if (!box || !audit) return;
    box.hidden = false;
    $('syncAuditFileLbl').textContent = `${audit.file_name} · ${audit.duration_s} s · Solapamiento multimodal: ${audit.overlap_pct}% (${audit.overlap_s} s)`;
    const badge = $('syncAuditOverallBadge');
    const lblMap = { ok: 'Integridad OK', warn: 'Revisar advertencias', bad: 'Pérdida / Desfase' };
    badge.textContent = lblMap[audit.overall_status] || audit.overall_status;
    badge.className = 'badge ' + (audit.overall_status === 'ok' ? 'ok' : (audit.overall_status === 'warn' ? 'warn' : 'bad'));

    const warnEl = $('syncAuditWarnings');
    if (audit.warnings?.length) {
      warnEl.innerHTML = audit.warnings.map(w =>
        `<div class="status-bar" style="margin:0 0 6px;border-left-color:var(--warn);background:var(--warn-bg);color:var(--warn)">${escapeHtml(w)}</div>`
      ).join('');
    } else {
      warnEl.innerHTML = '<div class="muted">Sin pérdidas de muestras significativas ni advertencias temporales.</div>';
    }

    const rows = (audit.streams || []).map(s => `
      <tr>
        <td><strong>${escapeHtml(s.name)}</strong></td>
        <td>${escapeHtml(s.type)}</td>
        <td class="mono">${s.nominal_srate_hz || 'Irreg.'} / ${s.effective_srate_hz} Hz</td>
        <td class="mono">${s.samples}</td>
        <td class="mono">${s.gap_count} (${s.dropped_samples_est} est.)</td>
        <td class="mono">${s.jitter_p95_ms} ms</td>
        <td class="mono">${s.clock_offsets}</td>
        <td><span class="badge ${s.status === 'ok' ? 'ok' : (s.status === 'warn' ? 'warn' : 'bad')}">${escapeHtml(s.status.toUpperCase())}</span></td>
      </tr>
    `).join('');
    $('syncAuditTableWrap').innerHTML = `
      <table class="data-tbl">
        <thead><tr><th>Stream</th><th>Tipo</th><th>Hz Nom / Ef</th><th>Muestras</th><th>Huecos / Pérdidas</th><th>Jitter P95</th><th>ClockOffset</th><th>Estado</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    `;
  }
  $('closeSyncAuditBtn').onclick = () => { $('syncAuditBox').hidden = true; };

  async function auditarGrabacion(fileName) {
    try {
      setRecStatus(`Auditando integridad temporal y deriva de reloj de '${fileName}'...`);
      const aud = await (await api('api/sync/audit', 'POST', JSON.stringify({ source: 'recording', file_name: fileName }))).json();
      mostrarAuditoriaSync(aud);
      setRecStatus(`Auditoría completada: ${aud.file_name} (${aud.overall_status.toUpperCase()} · solapamiento ${aud.overlap_pct}%).`);
    } catch (err) {
      setRecStatus('Error en auditoría de sincronización: ' + err.message, true);
    }
  }
  window.Studio.auditarSyncGrabacion = auditarGrabacion;

  // ==================== STREAMS LSL REALES ====================
  function renderStreams(activeStats = []) {
    const list = $('lslStreamList');
    if (!list) return;
    if (!knownStreams.length) {
      list.innerHTML = `
        <div class="empty-state">
          No se detectaron streams LSL activos en la red local.<br>
          Inicia la emisión LSL desde <strong>Bitbrain SennsLite</strong> (Diadem 12ch / Versatile 32ch / Ring) o tu puente <strong>Tobii Pro Spark</strong> y pulsa <strong>Buscar streams LSL</strong>.
        </div>
      `;
      return;
    }

    const statsMap = new Map(activeStats.map(s => [s.uid, s]));
    list.replaceChildren();
    knownStreams.forEach(st => {
      const checked = selectedUids.has(st.uid);
      const live = statsMap.get(st.uid);
      const isMon = monitoredUids.has(st.uid);
      const row = document.createElement('div');
      row.className = 'stream-row' + (checked ? ' selected' : '');

      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = checked;
      cb.disabled = isRecording;
      cb.onchange = () => {
        if (cb.checked) selectedUids.add(st.uid);
        else selectedUids.delete(st.uid);
        row.classList.toggle('selected', cb.checked);
      };

      const info = document.createElement('div');
      info.style.minWidth = '0';
      const srTxt = st.nominal_srate ? `${st.nominal_srate} Hz` : 'Irregular';
      const gapNote = live && live.gap_count > 0 ? ` · <span style="color:var(--danger)">${live.gap_count} huecos</span>` : '';
      info.innerHTML = `
        <div class="row" style="gap:6px">
          <strong style="font-size:13px">${escapeHtml(st.name)}</strong>
          <span class="badge primary">${escapeHtml(st.model_name || st.type || 'LSL')}</span>
          ${isMon ? '<span class="badge ok">En monitor</span>' : ''}
        </div>
        <div class="muted mono" style="font-size:11.5px;margin-top:2px">
          ${st.channel_count} ch · ${srTxt} · ${escapeHtml(st.channel_format)} · ${escapeHtml(st.hostname || 'local')}
          ${live ? ` · <strong>${live.samples.toLocaleString()} muestras (${live.live_hz} Hz)</strong>${gapNote}` : ''}
        </div>
      `;

      const monBtn = document.createElement('button');
      monBtn.type = 'button';
      monBtn.className = 'btn-sm' + (isMon ? ' btn-primary' : '');
      monBtn.textContent = isMon ? 'Quitar monitor' : 'Monitorear';
      monBtn.disabled = st.channel_format === 'string';
      monBtn.onclick = () => toggleMonitorStream(st.uid);

      const badge = document.createElement('span');
      badge.className = live ? 'badge bad' : 'badge ok';
      badge.textContent = live ? 'Grabando' : 'Disponible';

      row.append(cb, info, monBtn, badge);
      list.append(row);
    });
  }

  function aplicarEstadoLsl(st) {
    isRecording = !!st.recording;
    if (Array.isArray(st.monitor_uids)) {
      monitoredUids = new Set(st.monitor_uids);
    }

    const eng = $('lslEngineBadge');
    if (st.liblsl_available) {
      const maj = Math.floor((st.liblsl_version || 118) / 100);
      const min = (st.liblsl_version || 118) % 100;
      eng.textContent = `liblsl ${maj}.${min} activo`;
      eng.className = 'badge ok';
    } else {
      eng.textContent = 'liblsl no disponible';
      eng.className = 'badge bad';
    }

    if (Array.isArray(st.streams)) {
      const prevIds = new Set(knownStreams.map(s => s.uid));
      knownStreams = st.streams;
      knownStreams.forEach(s => {
        if (!prevIds.has(s.uid)) selectedUids.add(s.uid);
      });
      const currIds = new Set(knownStreams.map(s => s.uid));
      [...selectedUids].forEach(u => { if (!currIds.has(u)) selectedUids.delete(u); });
    }

    $('recBanner').classList.toggle('is-recording', isRecording);
    $('recStateLbl').textContent = isRecording ? 'Estado de grabación · Grabando XDF' : 'Estado de grabación · En espera';
    $('recTimer').textContent = fmtTimer(st.elapsed_s);
    $('recActiveFile').textContent = isRecording ? st.file_name : (lastRecordedFile || '—');
    $('recFileSize').textContent = fmtSize(st.size_bytes);
    $('recMarkerCount').textContent = String(st.marker_count || 0);

    $('recStartBtn').hidden = isRecording;
    $('recStopBtn').hidden = !isRecording;
    $('railRecDot').hidden = !isRecording;
    $('topRecPill').hidden = !isRecording;

    document.querySelectorAll('.rec-quick-mk').forEach(b => { b.disabled = !isRecording; });
    $('recCustomMarker').disabled = !isRecording;
    $('recSendMarkerBtn').disabled = !isRecording;

    const feed = $('recMarkerFeed');
    feed.replaceChildren();
    (st.recent_markers || []).forEach(m => {
      const sp = document.createElement('span');
      sp.className = 'marker-chip';
      sp.textContent = `[${Number(m.t_rel).toFixed(1)}s] ${m.label}`;
      feed.append(sp);
    });

    renderStreams(st.active_stats || []);
    renderCheckingDeviceList();
  }

  async function refrescarStreamsLsl() {
    const btn = $('recRefreshBtn');
    btn.disabled = true;
    try {
      setRecStatus('Buscando streams LSL reales y consultando adaptadores BELAP...');
      const res = await (await api('api/lsl/refresh', 'POST', JSON.stringify({ timeout: 0.9 }))).json();
      aplicarEstadoLsl(res.status);
      if (res.adapters) renderAdaptersStrip(res.adapters);
      const n = (res.streams || []).length;
      setRecStatus(
        n > 0
          ? `Se detectaron ${n} stream(s) LSL reales en red.`
          : 'Escaneo finalizado: 0 streams LSL activos. Inicia la emisión desde tus equipos y vuelve a buscar.'
      );
    } catch (err) {
      setRecStatus('Error buscando streams LSL: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  async function cargarGrabaciones() {
    const list = $('recFileList');
    try {
      const res = await (await api('api/lsl/recordings')).json();
      const items = res.items || [];
      if (!items.length) {
        list.innerHTML = '<div class="empty-state" style="padding:14px">Sin grabaciones XDF guardadas todavía.</div>';
        return;
      }
      list.replaceChildren();
      items.forEach(rec => {
        const item = document.createElement('div');
        item.className = 'rec-file-item';
        item.innerHTML = `
          <div class="row" style="justify-content:space-between">
            <strong class="mono" style="font-size:12px;word-break:break-all">${escapeHtml(rec.file_name)}</strong>
          </div>
          <div class="muted mono" style="font-size:11px">${fmtSize(rec.size_bytes)} · ${escapeHtml(rec.modified)}</div>
        `;
        const acts = document.createElement('div');
        acts.className = 'row';

        const btnEeg = document.createElement('button');
        btnEeg.type = 'button'; btnEeg.className = 'btn-sm btn-primary'; btnEeg.textContent = 'EEG';
        btnEeg.onclick = () => window.Studio.analizarEegDesdeGrabacion?.(rec.file_name);

        const btnRing = document.createElement('button');
        btnRing.type = 'button'; btnRing.className = 'btn-sm'; btnRing.textContent = 'Ring';
        btnRing.onclick = () => window.Studio.analizarRingDesdeGrabacion?.(rec.file_name);

        const btnSync = document.createElement('button');
        btnSync.type = 'button'; btnSync.className = 'btn-sm'; btnSync.textContent = 'Sync';
        btnSync.title = 'Auditar sincronización y pérdida de muestras';
        btnSync.onclick = () => auditarGrabacion(rec.file_name);

        const btnRes = document.createElement('button');
        btnRes.type = 'button'; btnRes.className = 'btn-sm'; btnRes.textContent = 'Resultados';
        btnRes.onclick = async () => {
          btnRes.disabled = true;
          try {
            const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: rec.file_name }))).json();
            await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
          } catch (err) {
            setRecStatus('Error abriendo resultados: ' + err.message, true);
          } finally { btnRes.disabled = false; }
        };

        const btnAttach = document.createElement('button');
        btnAttach.type = 'button'; btnAttach.className = 'btn-sm'; btnAttach.textContent = 'Unir Tobii';
        btnAttach.onclick = async () => {
          btnAttach.disabled = true;
          try {
            const out = await (await api('api/lsl/attach', 'POST', JSON.stringify({
              file_name: rec.file_name,
              sid: window.Studio.state.activeSid || '',
            }))).json();
            window.Studio.state.activeSid = out.sid;
            window.Studio.onXdfLoaded(out.summary, out.sync);
            switchView('prep');
          } catch (err) {
            setRecStatus('Error adjuntando XDF: ' + err.message, true);
          } finally { btnAttach.disabled = false; }
        };

        const btnEdf = document.createElement('button');
        btnEdf.type = 'button'; btnEdf.className = 'btn-sm'; btnEdf.textContent = 'EDF+';
        btnEdf.title = 'Exportar en formato EDF+ compatible con SennsLite V2.0';
        btnEdf.onclick = () => window.Studio.exportarFormatoSenns?.(rec.file_name, 'edf', btnEdf);

        const btnCsv = document.createElement('button');
        btnCsv.type = 'button'; btnCsv.className = 'btn-sm'; btnCsv.textContent = 'CSV';
        btnCsv.title = 'Exportar en formato CSV-Full / CSV-Lite + info.json';
        btnCsv.onclick = () => window.Studio.exportarFormatoSenns?.(rec.file_name, '', btnCsv);

        acts.append(btnEeg, btnRing, btnSync, btnEdf, btnCsv, btnRes, btnAttach);
        item.append(acts);
        list.append(item);
      });
    } catch (err) {
      list.innerHTML = `<p class="muted" style="color:var(--danger)">${escapeHtml(err.message)}</p>`;
    }
  }

  // ==================== HARDWARE REAL WINDOWS ====================
  async function escanearHardwareLocal() {
    const btn = $('scanHwBtn');
    btn.disabled = true;
    $('btAdapterBadge').textContent = 'Escaneando...';
    $('btAdapterBadge').className = 'badge';
    try {
      const hw = await (await api('api/hardware/scan')).json();
      const btBadge = $('btAdapterBadge');
      if (hw.bluetooth_adapter && hw.bluetooth_radio_active !== false) {
        btBadge.textContent = 'Adaptador BT activo';
        btBadge.className = 'badge ok';
      } else if (hw.bluetooth_adapter) {
        btBadge.textContent = 'Adaptador BT apagado';
        btBadge.className = 'badge warn';
      } else {
        btBadge.textContent = 'Sin adaptador BT';
        btBadge.className = 'badge warn';
      }

      const procs = hw.helper_processes || {};
      const slBadge = $('sennsliteProcBadge');
      if (slBadge) {
        slBadge.textContent = procs.sennslite_running
          ? 'Bitbrain SennsLite: Activo'
          : 'Bitbrain SennsLite: No ejecutándose';
        slBadge.className = procs.sennslite_running ? 'badge ok' : 'badge warn';
      }
      const tbBadge = $('tobiiProcBadge');
      if (tbBadge) {
        tbBadge.textContent = procs.tobii_manager_running
          ? 'Tobii Manager: Activo'
          : 'Tobii Manager: No ejecutándose';
        tbBadge.className = procs.tobii_manager_running ? 'badge ok' : 'badge';
      }

      const errEl = $('hwScanError');
      if (errEl) {
        if (hw.error) {
          errEl.textContent = 'Aviso de escaneo OS: ' + hw.error;
          errEl.hidden = false;
        } else {
          errEl.textContent = '';
          errEl.hidden = true;
        }
      }

      const btList = $('btDeviceList');
      const btDevs = hw.bluetooth_devices || [];
      if (!btDevs.length) {
        btList.innerHTML = '<div class="device-item"><span class="muted">No se detectaron adaptadores ni dispositivos Bluetooth activos en Windows.</span></div>';
      } else {
        btList.replaceChildren();
        btDevs.forEach(d => {
          const el = document.createElement('div');
          el.className = 'device-item';
          const cls = d.status === 'Conectado' || d.status === 'OK'
            ? 'badge ok'
            : (d.category === 'Bitbrain' || d.status === 'Emparejado' ? 'badge primary' : 'badge');
          el.innerHTML = `
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${escapeHtml(d.name)}">${escapeHtml(d.name)}</span>
            <span class="${cls}">${escapeHtml(d.category)} · ${escapeHtml(d.status)}</span>
          `;
          btList.append(el);
        });
      }

      const comList = $('comPortList');
      const ports = hw.serial_ports || [];
      const tobiiUsb = hw.tobii_usb_devices || [];
      comList.replaceChildren();
      tobiiUsb.forEach(t => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(t.name)}</span><span class="badge primary">Tobii USB · ${escapeHtml(t.status)}</span>`;
        comList.append(el);
      });
      ports.forEach(p => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(p.name)}</span><span class="badge ${p.status === 'OK' ? 'ok' : ''}">${escapeHtml(p.status)}</span>`;
        comList.append(el);
      });
      if (!ports.length && !tobiiUsb.length) {
        comList.innerHTML = '<div class="device-item"><span class="muted">Sin puertos COM ni dispositivos USB Tobii conectados.</span></div>';
      }
      hwScannedOnce = true;
    } catch (err) {
      $('btAdapterBadge').textContent = 'Error';
      $('btAdapterBadge').className = 'badge bad';
      setRecStatus('Error escaneando hardware Windows: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  $('scanHwBtn').onclick = escanearHardwareLocal;

  $('checkTobiiIpBtn').onclick = async () => {
    const btn = $('checkTobiiIpBtn');
    const host = $('tobiiIpInput').value.trim() || '192.168.75.51';
    btn.disabled = true;
    $('tobiiNetStatus').textContent = `Consultando http://${host}/rest/system ...`;
    try {
      const res = await (await api('api/hardware/tobii-check', 'POST', JSON.stringify({ host }))).json();
      if (res.connected) {
        $('tobiiNetStatus').innerHTML = `<span class="badge ok">Tobii Pro Glasses 3 conectado en ${escapeHtml(res.host)}</span>`;
      } else {
        $('tobiiNetStatus').textContent = `Sin respuesta de Tobii Pro Glasses 3 en ${host}.`;
      }
    } catch (err) {
      $('tobiiNetStatus').textContent = 'Error consultando Tobii G3: ' + err.message;
    } finally {
      btn.disabled = false;
    }
  };

  // ==================== CONTROLES DE GRABACIÓN Y MARCADORES ====================
  $('recRefreshBtn').onclick = refrescarStreamsLsl;
  $('recRefreshFilesBtn').onclick = cargarGrabaciones;
  $('recSelectAllBtn').onclick = () => { knownStreams.forEach(s => selectedUids.add(s.uid)); renderStreams(); };
  $('recSelectNoneBtn').onclick = () => { selectedUids.clear(); renderStreams(); };

  $('recStartBtn').onclick = async () => {
    const uids = [...selectedUids];
    if (!uids.length) {
      return setRecStatus('Selecciona al menos un stream LSL real activo antes de iniciar la grabación.', true);
    }
    $('recStartBtn').disabled = true;
    try {
      const st = await (await api('api/lsl/start', 'POST', JSON.stringify({
        stream_uids: uids,
        participant: $('recPart').value.trim() || 'P001',
        session: $('recSes').value.trim() || 'S001',
        task: $('recTask').value.trim() || 'Default',
        run: $('recRun').value.trim() || '001',
        compress: $('recCompress').checked,
      }))).json();
      lastRecordedFile = st.file_name;
      $('recQuickEegBtn').hidden = true;
      $('recQuickAnalyzeBtn').hidden = true;
      aplicarEstadoLsl(st);
      setRecStatus(`Grabación XDF iniciada: ${st.file_name}`);
    } catch (err) {
      setRecStatus('No se pudo iniciar la grabación: ' + err.message, true);
    } finally {
      $('recStartBtn').disabled = false;
    }
  };

  $('recStopBtn').onclick = async () => {
    $('recStopBtn').disabled = true;
    try {
      const res = await (await api('api/lsl/stop', 'POST', '{}')).json();
      lastRecordedFile = res.file_name;
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
      await cargarGrabaciones();
      if (res.sync_audit) mostrarAuditoriaSync(res.sync_audit);
      $('recQuickEegBtn').hidden = !lastRecordedFile;
      $('recQuickAnalyzeBtn').hidden = !lastRecordedFile;
      setRecStatus(`Grabación finalizada y registrada en SQLite: ${res.file_name} (${fmtSize(res.size_bytes)}).`);
    } catch (err) {
      setRecStatus('Error deteniendo grabación: ' + err.message, true);
    } finally {
      $('recStopBtn').disabled = false;
    }
  };

  $('recQuickEegBtn').onclick = () => {
    if (lastRecordedFile) window.Studio.analizarEegDesdeGrabacion?.(lastRecordedFile);
  };
  $('recQuickAnalyzeBtn').onclick = async () => {
    if (!lastRecordedFile) return;
    $('recQuickAnalyzeBtn').disabled = true;
    try {
      const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: lastRecordedFile }))).json();
      await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
    } catch (err) {
      setRecStatus('Error analizando grabación: ' + err.message, true);
    } finally { $('recQuickAnalyzeBtn').disabled = false; }
  };

  async function enviarMarcador(label) {
    const clean = (label || '').trim();
    if (!clean || !isRecording) return;
    try {
      await api('api/lsl/marker', 'POST', JSON.stringify({ label: clean }));
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
    } catch (err) {
      setRecStatus('Error registrando marcador: ' + err.message, true);
    }
  }

  document.querySelectorAll('.rec-quick-mk').forEach(btn => { btn.onclick = () => enviarMarcador(btn.dataset.mk); });
  $('recSendMarkerBtn').onclick = () => { enviarMarcador($('recCustomMarker').value); $('recCustomMarker').value = ''; };
  $('recCustomMarker').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); $('recSendMarkerBtn').click(); }
  });

  function iniciarPolling() {
    if (!statusPollTimer) {
      statusPollTimer = setInterval(async () => {
        const v = window.Studio.state.currentView;
        if (v !== 'recorder' && v !== 'checking' && v !== 'devices' && !isRecording) return;
        try {
          const st = await (await api('api/lsl/status')).json();
          aplicarEstadoLsl(st);
        } catch {}
      }, 1000);
    }
    if (!wavePollTimer) {
      wavePollTimer = setInterval(() => {
        if (window.Studio.state.currentView !== 'checking') return;
        if (monitoredUids.size > 0) pollLiveWaves();
      }, 220);
    }
  }

  $('goCheckingBtn').onclick = () => switchView('checking');
  $('backToDevicesBtn').onclick = () => switchView('devices');
  $('goRecordingBtn').onclick = () => switchView('recorder');
  $('chkRefreshBtn').onclick = refrescarStreamsLsl;

  window.Studio.refrescarStreamsLsl = refrescarStreamsLsl;
  window.Studio.enviarMarcador = enviarMarcador;
  window.Studio.isRecording = () => isRecording;
  window.Studio.setRecStatus = setRecStatus;

  window.Studio.onEnterDevices = async () => {
    iniciarPolling();
    try {
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
    } catch {}
    await cargarEstadoAdaptadores();
    if (!hwScannedOnce) escanearHardwareLocal();
  };

  window.Studio.onEnterChecking = async () => {
    iniciarPolling();
    try {
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
    } catch {}
    renderCheckingDeviceList();
    renderHeadMap();
    drawScope();
    await pollLiveWaves();
  };

  window.Studio.onEnterRecorder = async () => {
    actualizarPreviewBids();
    iniciarPolling();
    try {
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
    } catch {}
    await cargarGrabaciones();
  };
})();

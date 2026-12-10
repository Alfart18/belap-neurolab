/* ==========================================================================
   sensors_view.js — Vista 2: Verificación de Sensores (Estándar Clínico)
   - Osciloscopio oscuro #262626 (EEG ámbar 120uV / Ring 3 canales GSR·BVP·ACC)
   - Ilustraciones SVG originales BELAP (Diadema 12ch / Gorro 32ch / Mano Ring)
   - Filtros visuales no destructivos (grabación cruda)
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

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

  const MONTAGE_12 = ['AF7', 'Fp1', 'Fp2', 'AF8', 'F3', 'F4', 'P3', 'P4', 'PO7', 'O1', 'O2', 'PO8'];
  const MONTAGE_32 = [
    'Fp1', 'Fpz', 'Fp2', 'AF3', 'AF4', 'F7', 'F3', 'Fz', 'F4', 'F8',
    'FC5', 'FC1', 'FC2', 'FC6', 'T7', 'C3', 'Cz', 'C4', 'T8', 'CP5',
    'CP1', 'CP2', 'CP6', 'P7', 'P3', 'Pz', 'P4', 'P8', 'POz', 'O1', 'Oz', 'O2',
  ];

  const scopeCanvas = $('liveScopeCanvas');
  const sctx = scopeCanvas ? scopeCanvas.getContext('2d') : null;

  let activeScopeUid = null;
  let latestMonitor = null;
  let wavePollTimer = null;

  function qualHex(st) {
    if (st === 'ok') return '#10b981';
    if (st === 'warn') return '#f59e0b';
    if (st === 'bad') return '#ef4444';
    if (st === 'saturated') return '#1e293b';
    return '#71717a';
  }

  function renderAnatomyStage() {
    const profile = $('headsetProfileSel').value;
    const chList = profile === 'bitbrain_12' ? MONTAGE_12 : MONTAGE_32;
    const layer = $('headElectrodesLayer');
    if (!layer) return;

    const monitors = latestMonitor?.monitors || [];
    const activeMon = monitors.find(m => m.stream_uid === activeScopeUid) || monitors[0];
    const isRing = activeMon && activeMon.modality === 'ring';

    const headSvg = $('headMapSvg');
    const ringSvg = $('ringHandSvg');
    if (headSvg) {
      headSvg.toggleAttribute('hidden', !!isRing);
      headSvg.style.display = isRing ? 'none' : 'block';
    }
    if (ringSvg) {
      ringSvg.toggleAttribute('hidden', !isRing);
      ringSvg.style.display = isRing ? 'block' : 'none';
    }
    ['headsetProfileSel', 'vfOrderSel', 'scopePageSel'].forEach(id => {
      const el = $(id);
      if (el) el.hidden = !!isRing;
    });

    if (isRing) {
      const q = activeMon.quality || [];
      if ($('ringPadGsr1')) $('ringPadGsr1').setAttribute('fill', qualHex(q[0]?.status));
      if ($('ringPadGsr2')) $('ringPadGsr2').setAttribute('fill', qualHex(q[0]?.status));
      if ($('ringPadBvp')) $('ringPadBvp').setAttribute('fill', qualHex(q[1]?.status));
      $('monStreamLabel').textContent = `${activeMon.stream_name} · Anillo Biométrico (${activeMon.live_hz} Hz)`;
      $('impSummaryBadge').textContent = `${activeMon.live_hz} Hz · En vivo`;
      $('impSummaryBadge').className = 'badge ok';
      return;
    }

    const ns = 'http://www.w3.org/2000/svg';
    const arcsLayer = $('diademArcsLayer');
    if (arcsLayer) {
      arcsLayer.replaceChildren();
      if (profile === 'bitbrain_12') {
        const arcStyle = 'fill:none;stroke:#93c5fd;stroke-width:6.5;stroke-linecap:round;opacity:0.88';
        [
          'M 80 76 Q 140 50 200 76',
          'M 104 102 Q 140 96 176 102',
          'M 104 184 Q 140 190 176 184',
          'M 80 208 Q 140 236 200 208',
          'M 80 76 Q 64 142 80 208',
          'M 200 76 Q 216 142 200 208',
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
      activeMon.quality.forEach(q => {
        qMap.set(String(q.label || '').replace(/^eeg_/i, '').trim().toLowerCase(), q);
      });
    }

    layer.replaceChildren();
    let nOk = 0, nBad = 0, nMatch = 0;

    if (profile === 'bitbrain_12') {
      const gRef = document.createElementNS(ns, 'g');
      const addNode = (cx, cy, txt) => {
        const c = document.createElementNS(ns, 'circle');
        c.setAttribute('cx', String(cx)); c.setAttribute('cy', String(cy)); c.setAttribute('r', '8.2');
        c.setAttribute('fill', '#64748b'); c.setAttribute('stroke', '#475569');
        const t = document.createElementNS(ns, 'text');
        t.setAttribute('x', String(cx)); t.setAttribute('y', String(cy + 2.5)); t.setAttribute('text-anchor', 'middle');
        t.setAttribute('font-size', '6.2'); t.setAttribute('fill', '#ffffff'); t.setAttribute('font-weight', '600'); t.textContent = txt;
        gRef.append(c, t);
      };
      addNode(140, 56, 'GND');
      addNode(36, 142, 'REF');
      layer.appendChild(gRef);
    }

    chList.forEach(ch => {
      const pt = POS_1010[ch];
      if (!pt) return;
      const [cx, cy] = pt;
      const q = qMap.get(ch.toLowerCase());

      let fill = '#f1f5f9', stroke = '#94a3b8', txtFill = '#334155', tip = `${ch}: Desconectado`;
      if (q) {
        nMatch++;
        if (q.status === 'ok') {
          nOk++; fill = '#dcfce7'; stroke = '#15803d'; txtFill = '#14532d';
          tip = `${ch}: Muy buena (${q.rms_uv} µV RMS)`;
        } else if (q.status === 'warn') {
          fill = '#fef3c7'; stroke = '#d97706'; txtFill = '#78350f';
          tip = `${ch}: Aceptable (${q.rms_uv} µV RMS)`;
        } else if (q.status === 'saturated') {
          nBad++; fill = '#334155'; stroke = '#0f172a'; txtFill = '#f8fafc';
          tip = `${ch}: Saturada (${q.rms_uv} µV RMS)`;
        } else if (q.status === 'bad') {
          nBad++; fill = '#fee2e2'; stroke = '#dc2626'; txtFill = '#7f1d1d';
          tip = `${ch}: Mala / plana (${q.rms_uv != null ? q.rms_uv + ' µV' : 'NaN'})`;
        }
      }

      const g = document.createElementNS(ns, 'g');
      const title = document.createElementNS(ns, 'title');
      title.textContent = tip;
      g.appendChild(title);

      const circ = document.createElementNS(ns, 'circle');
      circ.setAttribute('cx', String(cx));
      circ.setAttribute('cy', String(cy));
      circ.setAttribute('r', profile === 'bitbrain_12' ? '12.2' : '9.6');
      circ.setAttribute('fill', fill);
      circ.setAttribute('stroke', stroke);
      circ.setAttribute('stroke-width', '1.6');

      const txt = document.createElementNS(ns, 'text');
      txt.setAttribute('x', String(cx));
      txt.setAttribute('y', String(cy + 3));
      txt.setAttribute('text-anchor', 'middle');
      txt.setAttribute('font-size', profile === 'bitbrain_12' ? '8.2' : '7.0');
      txt.setAttribute('font-weight', '600');
      txt.setAttribute('fill', txtFill);
      txt.textContent = ch;

      g.append(circ, txt);
      layer.appendChild(g);
    });

    const badge = $('impSummaryBadge');
    const lbl = $('monStreamLabel');
    if (!activeMon) {
      badge.textContent = 'Desconectado';
      badge.className = 'badge';
      lbl.textContent = profile === 'bitbrain_12' ? 'Diadema 12ch · Sin stream activo' : 'Gorro 32ch · Sin stream activo';
    } else {
      lbl.textContent = `${activeMon.stream_name} (${activeMon.live_hz} Hz)`;
      if (nMatch === 0) {
        badge.textContent = 'Stream activo';
        badge.className = 'badge primary';
      } else if (nBad > 0) {
        badge.textContent = `${nOk}/${nMatch} OK · ${nBad} revisar`;
        badge.className = 'badge warn';
      } else {
        badge.textContent = `${nOk}/${nMatch} canales OK`;
        badge.className = 'badge ok';
      }
    }
  }
  $('headsetProfileSel').onchange = renderAnatomyStage;

  function renderCheckingDeviceList() {
    const box = $('chkDeviceList');
    if (!box) return;
    if ($('chkPartBadge')) $('chkPartBadge').textContent = $('recPart')?.value.trim() || 'P001';

    const knownStreams = window.Studio.knownStreams ? window.Studio.knownStreams() : [];
    const monitoredUids = window.Studio.monitoredUids ? window.Studio.monitoredUids() : new Set();
    const numeric = knownStreams.filter(s => s.channel_format !== 'string' && !String(s.name || '').toLowerCase().endsWith('_quality'));

    if (!numeric.length) {
      box.innerHTML = '<div class="empty-state" style="padding:14px;font-size:12px">No hay streams LSL activos. Inicia tu equipo o el Simulador y pulsa <strong>Buscar LSL</strong>.</div>';
      return;
    }

    box.replaceChildren();
    numeric.forEach(st => {
      const isMon = monitoredUids.has(st.uid);
      const isSel = activeScopeUid === st.uid;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'dev-sidebar-row' + (isSel ? ' active' : '');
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
          renderAnatomyStage();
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
      sctx.fillStyle = '#f1f5f9';
      sctx.font = '500 14px "Segoe UI", system-ui, sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText('Selecciona un dispositivo en el panel izquierdo para ver su señal en tiempo real', W / 2, H / 2 - 8);
      sctx.fillStyle = '#94a3b8';
      sctx.font = '12px "Segoe UI", system-ui, sans-serif';
      sctx.fillText('Diadema 12 ch · Gorro 32 ch · Anillo Biométrico (GSR / BVP / ACC) · Tobii Pro', W / 2, H / 2 + 16);
      sctx.textAlign = 'left';
      return;
    }

    const gain = Number($('scopeGainSel').value) || 1;
    const leftPad = 86;
    const rightPad = 56;
    const bottomAxis = 22;
    const plotW = W - leftPad - rightPad;

    // ---- MODO ANILLO BIOMÉTRICO (3 subpaneles apilados GSR / BVP / ACC) ----
    if (activeMon.modality === 'ring') {
      const panels = [
        { title: 'GSR', scale: '20 uS', indices: [0], colors: ['#38bdf8'] },
        { title: 'BVP', scale: '250 uV', indices: [1], colors: ['#fb7185'] },
        { title: 'ACC', scale: '8 G', indices: [2, 3, 4], colors: ['#34d399', '#2dd4bf', '#6ee7b7'] },
      ];
      const gap = 12;
      const panelH = (H - bottomAxis - gap * 2 - 12) / 3;

      panels.forEach((p, pi) => {
        const top = 6 + pi * (panelH + gap);
        sctx.fillStyle = '#1f2124';
        sctx.fillRect(leftPad, top, plotW, panelH);
        sctx.strokeStyle = '#3f3f46';
        sctx.lineWidth = 1;
        sctx.strokeRect(leftPad, top, plotW, panelH);

        sctx.strokeStyle = 'rgba(255,255,255,0.06)';
        for (let g = 1; g < 7; g++) {
          const gx = leftPad + (g / 7) * plotW;
          sctx.beginPath(); sctx.moveTo(gx, top); sctx.lineTo(gx, top + panelH); sctx.stroke();
        }
        sctx.strokeStyle = 'rgba(255,255,255,0.16)';
        sctx.beginPath(); sctx.moveTo(leftPad, top + panelH / 2); sctx.lineTo(leftPad + plotW, top + panelH / 2); sctx.stroke();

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
          const amp = (panelH / (p.indices.length === 1 ? 2.5 : 4.2)) * gain;

          sctx.strokeStyle = p.colors[subIdx % p.colors.length];
          sctx.lineWidth = 1.4;
          sctx.beginPath();
          for (let i = 0; i < vals.length; i++) {
            const x = leftPad + (i / (vals.length - 1)) * plotW;
            const y = dotY - Math.max(-panelH * 0.46, Math.min(panelH * 0.46, ((vals[i] - mean) / norm) * amp));
            if (i === 0) sctx.moveTo(x, y); else sctx.lineTo(x, y);
          }
          sctx.stroke();
        });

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

      sctx.fillStyle = '#94a3b8';
      sctx.font = '10.5px Consolas, monospace';
      for (let g = 0; g <= 7; g++) {
        const gx = leftPad + (g / 7) * plotW;
        sctx.fillText(`${g}s`, gx - 6, H - 6);
      }
      return;
    }

    // ---- MODO EEG / GENÉRICO ----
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

      sctx.strokeStyle = 'rgba(255,255,255,0.08)';
      sctx.lineWidth = 0.8;
      sctx.beginPath(); sctx.moveTo(leftPad, cy); sctx.lineTo(leftPad + plotW, cy); sctx.stroke();

      sctx.beginPath();
      sctx.arc(20, cy, 9.5, 0, Math.PI * 2);
      sctx.fillStyle = qualHex(q?.status);
      sctx.fill();
      sctx.fillStyle = '#ffffff';
      sctx.font = '700 9.5px "Segoe UI", sans-serif';
      sctx.textAlign = 'center';
      sctx.fillText(String(pageStart + idx + 1), 20, cy + 3.2);
      sctx.textAlign = 'left';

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
        if (i === 0) sctx.moveTo(x, y); else sctx.lineTo(x, y);
      }
      sctx.stroke();
    });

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

  async function pollLiveWaves() {
    try {
      const data = await (await api('api/lsl/live-waves')).json();
      latestMonitor = data;
      const uids = new Set((data.monitors || []).map(m => m.stream_uid));
      window.Studio.setMonitoredUids?.(uids);
      $('stopMonitorBtn').hidden = !data.connected;

      const mons = data.monitors || [];
      if (mons.length && (!activeScopeUid || !mons.some(m => m.stream_uid === activeScopeUid))) {
        activeScopeUid = mons[0].stream_uid;
      }

      const activeMon = mons.find(m => m.stream_uid === activeScopeUid) || mons[0];
      if (activeMon && activeMon.modality === 'eeg') {
        if (activeMon.channel_count === 12) $('headsetProfileSel').value = 'bitbrain_12';
        else if (activeMon.channel_count >= 28) $('headsetProfileSel').value = 'bitbrain_32';
      }

      renderCheckingDeviceList();
      renderAnatomyStage();
      drawScope();
    } catch {}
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
      }
      $('stopMonitorBtn').hidden = !latestMonitor.connected;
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
  ['scopePageSel', 'scopeGainSel'].forEach(id => { $(id).onchange = drawScope; });

  window.Studio.onVisualFiltersLoaded = vf => {
    if (!vf) return;
    $('vfNotchSel').value = vf.notch_enabled ? String(Math.round(vf.notch_hz || 60)) : '0';
    $('vfPassSel').value = vf.pass_enabled ? (vf.pass_mode || 'bandpass') : 'none';
    $('vfOrderSel').value = vf.channel_order || 'sensor';
  };

  $('chkRefreshBtn').onclick = () => window.Studio.refrescarStreamsLsl?.();
  $('backToDevicesBtn').onclick = () => switchView('devices');
  $('goRecordingBtn').onclick = () => switchView('recorder');

  window.Studio.renderCheckingDeviceList = renderCheckingDeviceList;
  window.Studio.onEnterChecking = async () => {
    if (!wavePollTimer) {
      wavePollTimer = setInterval(() => {
        if (window.Studio.state.currentView !== 'checking') return;
        const m = window.Studio.monitoredUids ? window.Studio.monitoredUids() : new Set();
        if (m.size > 0) pollLiveWaves();
      }, 220);
    }
    await window.Studio.refrescarStreamsLsl?.();
    renderCheckingDeviceList();
    renderAnatomyStage();
    await pollLiveWaves();
  };
})();

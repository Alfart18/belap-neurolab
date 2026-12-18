/* ==========================================================================
   eeg_module.js — Módulo nativo de Análisis EEG (Preprocesamiento · PSD · ERP N200/P300)
   Integra los algoritmos del laboratorio (Bitbrain 32 ch y Diadema 12 ch)
   con gráficos clínicos claros (plotly_white)
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView, getPlotlyTheme } = window.Studio;

  let currentSource = null; // 'upload' | 'recording'
  let currentFileName = null;
  let lastResult = null;
  let lastTimeline = null;
  let activeTab = 'psd';

  const PLOT_CFG = { responsive: true, displaylogo: false };
  const ERP_COLORS = ['#0077b6', '#dc2626', '#15803d', '#d97706', '#7c3aed', '#0891b2'];

  function setEegStatus(msg, isErr = false) {
    const el = $('eegStatus');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function renderTableHtml(cols, rows) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="border:none">Sin registros para mostrar en esta tabla.</div>';
    }
    const th = cols.map(c => `<th>${escapeHtml(c.label || c.key)}</th>`).join('');
    const tb = rows.map(r => {
      const tds = cols.map(c => {
        const v = r[c.key];
        const txt = c.fmt ? c.fmt(v) : (v === null || v === undefined ? '—' : String(v));
        return `<td>${escapeHtml(txt)}</td>`;
      }).join('');
      return `<tr>${tds}</tr>`;
    }).join('');
    return `<table class="data-tbl"><thead><tr>${th}</tr></thead><tbody>${tb}</tbody></table>`;
  }

  async function cargarListaGrabacionesEeg() {
    try {
      const res = await (await api('api/lsl/recordings')).json();
      const sel = $('eegRecSelect');
      const prev = sel.value;
      sel.replaceChildren(new Option('— Seleccionar grabación local —', ''));
      (res.items || []).forEach(it => {
        sel.add(new Option(`${it.file_name} (${it.modified})`, it.file_name));
      });
      if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
    } catch {}
  }

  async function subirArchivoEeg(f) {
    if (!f) return;
    try {
      setEegStatus(`Cargando archivo '${f.name}'...`);
      const r = await fetch('api/eeg/upload', {
        method: 'PUT',
        headers: { 'X-File-Name': f.name },
        body: f,
      });
      if (!r.ok) throw Error(await r.text());
      const out = await r.json();
      currentSource = 'upload';
      currentFileName = out.upload_id;
      $('eegSelectedFileLbl').textContent = out.file_name;
      $('eegRecSelect').value = '';
      setEegStatus(`Archivo '${out.file_name}' listo. Ajusta parámetros si lo deseas y pulsa Ejecutar.`);
    } catch (err) {
      setEegStatus('Error subiendo archivo EEG: ' + err.message, true);
    }
  }

  $('eegPickFileBtn').onclick = () => $('eegFileInput').click();

  $('eegFileInput').onchange = async e => {
    await subirArchivoEeg(e.target.files[0]);
    e.target.value = '';
  };

  const eegDropCard = $('eegDropCard');
  if (eegDropCard) {
    eegDropCard.ondragover = e => { e.preventDefault(); eegDropCard.style.outline = '2px dashed var(--primary)'; };
    eegDropCard.ondragleave = () => { eegDropCard.style.outline = ''; };
    eegDropCard.ondrop = async e => {
      e.preventDefault();
      eegDropCard.style.outline = '';
      const f = e.dataTransfer?.files?.[0];
      if (f) await subirArchivoEeg(f);
    };
  }

  $('eegRecSelect').onchange = () => {
    const val = $('eegRecSelect').value;
    if (!val) return;
    currentSource = 'recording';
    currentFileName = val;
    $('eegSelectedFileLbl').textContent = val;
    setEegStatus(`Grabación '${val}' seleccionada.`);
  };

  // ==================== EJECUCIÓN DEL PIPELINE EEG ====================
  async function ejecutarAnalisisEeg() {
    if (!currentFileName || !currentSource) {
      return setEegStatus('Selecciona primero un archivo .xdf / .edf o una grabación local.', true);
    }
    const btn = $('eegRunBtn');
    btn.disabled = true;
    try {
      setEegStatus('Ejecutando preprocesamiento (0.1–30 Hz, notch, remuestreo, CAR), PSD y ERP N200/P300...');
      const rawPat = $('eegErpPatterns').value.trim();
      const erpPatterns = rawPat ? rawPat.split(',').map(s => s.trim()).filter(Boolean) : null;

      const payload = {
        source: currentSource,
        file_name: currentFileName,
        l_freq: Number($('eegLFreq').value) || 0.1,
        h_freq: Number($('eegHFreq').value) || 30.0,
        notch_hz: Number($('eegNotch').value) || 0.0,
        resample_hz: Number($('eegResample').value) || 0.0,
        avg_ref: $('eegAvgRef').checked,
        erp_reject_uv: Number($('eegReject').value) || 100.0,
        erp_patterns: erpPatterns,
      };
      const res = await (await api('api/eeg/analyze', 'POST', JSON.stringify(payload))).json();
      lastResult = res;
      lastTimeline = null;
      lastFixLocked = null;

      $('eegEmpty').hidden = true;
      $('eegResultsWrap').hidden = false;

      if (res.excel_url) {
        $('eegDownloadExcel').href = res.excel_url;
        $('eegDownloadExcel').hidden = false;
      }

      renderResumenEeg(res);
      poblarSelectorCanalesPsd(res);
      renderTablasEeg(res);
      cambiarSubtabEeg(activeTab);

      setEegStatus(
        `Análisis completado: ${res.meta.montaje} · ${res.meta.n_channels} ch · ${res.meta.sfreq_proc} Hz · ${res.meta.n_events} eventos.`
      );
    } catch (err) {
      setEegStatus('Error en análisis EEG: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }
  $('eegRunBtn').onclick = ejecutarAnalisisEeg;

  function renderResumenEeg(res) {
    const m = res.meta;
    const totalEnsayos = (res.erp?.conditions || []).reduce((acc, c) => acc + (c.n_ensayos || 0), 0);
    const faaTxt = m.faa ? `${m.faa.faa_log} (${m.faa.pair})` : 'No disponible';
    const kpis = [
      { lbl: 'Montaje detectado', val: m.montaje },
      { lbl: 'Canales limpios', val: `${m.n_channels}${m.bad_channels?.length ? ` (${m.bad_channels.length} malos)` : ''}` },
      { lbl: 'Frecuencia', val: `${m.sfreq_raw} → ${m.sfreq_proc} Hz` },
      { lbl: 'Segmentos artefacto', val: `${m.artifact_segments_pct ?? 0}% (${m.bad_segments_count ?? 0}/${m.total_segments_1s ?? 0})` },
      { lbl: 'Asimetría Alpha (FAA)', val: faaTxt },
      { lbl: 'Ensayos ERP', val: `${totalEnsayos} (${m.n_events} ev.)` },
    ];
    $('eegKpiStrip').innerHTML = kpis.map(k =>
      `<div class="kpi-card"><span>${escapeHtml(k.lbl)}</span><strong style="font-size:13.5px">${escapeHtml(k.val)}</strong></div>`
    ).join('');

    const warn = $('eegRoiWarning');
    if (warn) {
      const msg = res.erp?.roi_warning || '';
      warn.hidden = !msg;
      warn.textContent = msg;
    }
  }

  function poblarSelectorCanalesPsd(res) {
    const sel = $('psdChSel');
    sel.replaceChildren(new Option('Todos los canales + Promedio', 'all'));
    (res.meta.channels || []).forEach((ch, idx) => {
      sel.add(new Option(ch, String(idx)));
    });
    const regSel = $('spectroRegionSel');
    if (regSel && res.advanced?.spectrogram?.regions) {
      regSel.replaceChildren();
      res.advanced.spectrogram.regions.forEach(r => {
        regSel.add(new Option(r === 'Global' ? 'Global (todos los canales buenos)' : `Lóbulo ${r}`, r));
      });
    }
  }

  function renderTablasEeg(res) {
    // Tabla de bandas PSD por canal
    const colsBandas = [
      { key: 'Canal' },
      { key: 'Estado' },
      { key: 'RMS_uV', label: 'RMS (µV)' },
      { key: 'Delta_rel_pct', label: 'Delta (%)' },
      { key: 'Theta_rel_pct', label: 'Theta (%)' },
      { key: 'Alpha_rel_pct', label: 'Alpha (%)' },
      { key: 'Beta_rel_pct', label: 'Beta (%)' },
      { key: 'Delta_abs', label: 'Delta (µV²/Hz)' },
      { key: 'Theta_abs', label: 'Theta (µV²/Hz)' },
      { key: 'Alpha_abs', label: 'Alpha (µV²/Hz)' },
      { key: 'Beta_abs', label: 'Beta (µV²/Hz)' },
    ];
    $('eegBandsTableWrap').innerHTML = renderTableHtml(colsBandas, res.psd?.bandas || []);

    // Tabla de PSD por condición / evento
    const colsCond = [
      { key: 'Condicion', label: 'Condición / Evento' },
      { key: 'Ventanas', label: 'Ventanas (2 s)' },
      { key: 'Delta_rel_pct', label: 'Delta (%)' },
      { key: 'Theta_rel_pct', label: 'Theta (%)' },
      { key: 'Alpha_rel_pct', label: 'Alpha (%)' },
      { key: 'Beta_rel_pct', label: 'Beta (%)' },
    ];
    if ($('eegCondPsdWrap')) {
      $('eegCondPsdWrap').innerHTML = renderTableHtml(colsCond, res.psd?.by_condition || []);
    }

    // Tabla de métricas ERP N200, P300 y LPP
    const colsErp = [
      { key: 'condicion', label: 'Condición / Patrón' },
      { key: 'n_ensayos', label: 'Ensayos válidos' },
      { key: 'rechazados', label: 'Rechazados' },
      { key: 'N200_Amp_uV', label: 'N200 Amp (µV)' },
      { key: 'N200_Lat_ms', label: 'N200 Lat (ms)' },
      { key: 'P300_Amp_uV', label: 'P300 Amp (µV)' },
      { key: 'P300_Lat_ms', label: 'P300 Lat (ms)' },
      { key: 'LPP_Amp_uV', label: 'LPP 400–800 (µV)' },
    ];
    $('eegErpTableWrap').innerHTML = renderTableHtml(colsErp, res.erp?.conditions || []);

    // Tabla de eventos
    const colsEv = [
      { key: 'onset_s', label: 'Tiempo (s)' },
      { key: 'label', label: 'Etiqueta / Marcador' },
      { key: 'stream', label: 'Stream' },
    ];
    $('eegEventsTableWrap').innerHTML = renderTableHtml(colsEv, res.eventos || []);
  }

  // ==================== GRÁFICOS PLOTLY CLÍNICOS (THEME-AWARE) ====================
  function renderPsdChart() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const psd = lastResult.psd;
    const chNames = lastResult.meta.channels || [];
    const mode = $('psdModeSel').value;
    const chVal = $('psdChSel').value;
    const freqs = psd.freqs || [];
    if (!freqs.length) return;

    const isAbs = mode === 'abs';
    const perCh = isAbs ? psd.per_channel_abs : psd.per_channel_rel;
    const meanArr = isAbs ? psd.mean_abs : psd.mean_rel;
    const traces = [];

    if (chVal === 'all') {
      perCh.forEach((arr, i) => {
        traces.push({
          x: freqs, y: arr, mode: 'lines', name: chNames[i] || `Ch${i + 1}`,
          line: { color: thPlot.isDark ? 'rgba(148, 163, 184, 0.30)' : 'rgba(100, 116, 139, 0.30)', width: 1 },
          hovertemplate: `<b>${chNames[i] || `Ch${i + 1}`}</b><br>%{x:.2f} Hz: %{y:.3f}<extra></extra>`,
          showlegend: false,
        });
      });
      traces.push({
        x: freqs, y: meanArr, mode: 'lines', name: `Promedio (${chNames.length} ch)`,
        line: { color: thPlot.isDark ? '#38bdf8' : '#0077b6', width: 2.6 },
        hovertemplate: '<b>Promedio</b><br>%{x:.2f} Hz: %{y:.3f}<extra></extra>',
      });
    } else {
      const idx = Number(chVal);
      const name = chNames[idx] || `Ch${idx + 1}`;
      traces.push({
        x: freqs, y: perCh[idx] || [], mode: 'lines', name,
        line: { color: thPlot.isDark ? '#38bdf8' : '#0077b6', width: 2.4 },
        fill: 'tozeroy', fillcolor: thPlot.isDark ? 'rgba(56, 189, 248, 0.12)' : 'rgba(0, 119, 182, 0.08)',
      });
      traces.push({
        x: freqs, y: meanArr, mode: 'lines', name: 'Promedio global',
        line: { color: '#94a3b8', width: 1.5, dash: 'dot' },
      });
    }

    const shapes = [
      { type: 'rect', xref: 'x', yref: 'paper', x0: 0.5, x1: 4, y0: 0, y1: 1, fillcolor: 'rgba(148,163,184,0.07)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 4, x1: 8, y0: 0, y1: 1, fillcolor: 'rgba(2,132,199,0.06)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 8, x1: 13, y0: 0, y1: 1, fillcolor: 'rgba(21,128,61,0.07)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 13, x1: 30, y0: 0, y1: 1, fillcolor: 'rgba(217,119,6,0.05)', line: { width: 0 } },
    ];
    const annotations = [
      { x: 2.2, y: 1.04, xref: 'x', yref: 'paper', text: 'Delta', showarrow: false, font: { size: 11, color: thPlot.mutedcolor } },
      { x: 6.0, y: 1.04, xref: 'x', yref: 'paper', text: 'Theta', showarrow: false, font: { size: 11, color: '#0284c7' } },
      { x: 10.5, y: 1.04, xref: 'x', yref: 'paper', text: 'Alpha', showarrow: false, font: { size: 11, color: '#16a34a' } },
      { x: 21.5, y: 1.04, xref: 'x', yref: 'paper', text: 'Beta', showarrow: false, font: { size: 11, color: '#d97706' } },
    ];

    Plotly.newPlot('eegPsdPlot', traces, {
      ...thPlot.base,
      height: 390,
      margin: { t: 36, b: 48, l: 66, r: 22 },
      xaxis: { title: 'Frecuencia (Hz)', range: [0.5, Math.min(30, freqs[freqs.length - 1] || 30)], gridcolor: thPlot.gridcolor },
      yaxis: isAbs
        ? { title: 'Densidad espectral (µV²/Hz · log)', type: 'log', dtick: 1, exponentformat: 'power', showexponent: 'all', gridcolor: thPlot.gridcolor }
        : { title: 'Potencia relativa (%)', type: 'linear', gridcolor: thPlot.gridcolor },
      legend: { orientation: 'h', y: -0.18 },
      shapes,
      annotations,
    }, PLOT_CFG);
  }
  $('psdModeSel').onchange = renderPsdChart;
  $('psdChSel').onchange = renderPsdChart;

  // ==================== NUEVAS VISUALIZACIONES CEREBRALES AVANZADAS ====================
  function renderTopomapAndLobes() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const adv = lastResult.advanced || {};
    const topo = adv.topomap || {};
    const metric = $('topoBandSel')?.value || 'Alpha';
    const grid = topo.grids?.[metric];
    const elecs = topo.electrodes || [];

    if (grid && grid.length && elecs.length >= 3) {
      const unitLbl = metric === 'Engagement' ? 'β/(α+θ)' : '%';
      const headLineColor = thPlot.isDark ? '#CBD5E1' : '#334155';
      const shapes = [
        // Contorno cabeza
        { type: 'circle', xref: 'x', yref: 'y', x0: -1.0, y0: -1.0, x1: 1.0, y1: 1.0, line: { color: headLineColor, width: 2.2 } },
        // Nariz (triángulo superior)
        { type: 'path', xref: 'x', yref: 'y', path: 'M -0.11 0.99 L 0 1.13 L 0.11 0.99', line: { color: headLineColor, width: 2.2 } },
        // Oreja izquierda y derecha
        { type: 'path', xref: 'x', yref: 'y', path: 'M -1.0 0.14 Q -1.12 0 -1.0 -0.14', line: { color: headLineColor, width: 2 } },
        { type: 'path', xref: 'x', yref: 'y', path: 'M 1.0 0.14 Q 1.12 0 1.0 -0.14', line: { color: headLineColor, width: 2 } },
      ];
      Plotly.newPlot('eegTopomapPlot', [
        {
          type: 'contour',
          x: topo.gx, y: topo.gy, z: grid,
          colorscale: 'Jet',
          contours: { coloring: 'heatmap', showlines: true, ncontours: 12 },
          line: { width: 0.6, color: 'rgba(15,23,42,0.25)' },
          colorbar: { title: `${metric} (${unitLbl})`, thickness: 14, len: 0.85 },
          hoverinfo: 'skip',
        },
        {
          type: 'scatter', mode: 'markers+text',
          x: elecs.map(e => e.x), y: elecs.map(e => e.y),
          text: elecs.map(e => e.label),
          textposition: 'top center',
          textfont: { size: 10.5, color: '#ffffff', family: '"Segoe UI", sans-serif' },
          marker: {
            size: 8,
            color: elecs.map(e => e.status === 'OK' ? '#0f172a' : '#ef4444'),
            line: { color: '#ffffff', width: 1.8 },
          },
          customdata: elecs.map(e => [e[metric], e.status]),
          hovertemplate: `<b>%{text}</b><br>${metric}: %{customdata[0]} ${unitLbl}<br>Estado: %{customdata[1]}<extra></extra>`,
          showlegend: false,
        },
      ], {
        ...thPlot.base,
        height: 395,
        margin: { t: 18, b: 18, l: 18, r: 58 },
        xaxis: { range: [-1.22, 1.22], visible: false, scaleanchor: 'y', scaleratio: 1 },
        yaxis: { range: [-1.18, 1.22], visible: false },
        shapes,
      }, PLOT_CFG);
    } else {
      $('eegTopomapPlot').innerHTML = '<div class="empty-state">Se requieren al menos 3 electrodos con coordenadas 10-10 estándar para interpolar el mapa topográfico 2D.</div>';
    }

    // Radar Espectral por Lóbulos
    const lobes = adv.lobe_profile || [];
    if (lobes.length) {
      const thetaCats = ['Delta<br>0.5–4 Hz', 'Theta<br>4–8 Hz', 'Alpha<br>8–13 Hz', 'Beta<br>13–30 Hz', 'Delta<br>0.5–4 Hz'];
      const lobeColors = ['#0f52ba', '#15803d', '#d97706', '#7c3aed', '#0891b2'];
      const radarTraces = lobes.map((lb, idx) => {
        const vals = [lb.Delta, lb.Theta, lb.Alpha, lb.Beta, lb.Delta];
        return {
          type: 'scatterpolar',
          r: vals,
          theta: thetaCats,
          fill: 'toself',
          name: `${lb.lobe} (${lb.channels.length} ch)`,
          line: { color: lobeColors[idx % lobeColors.length], width: 2 },
          opacity: 0.72,
        };
      });
      Plotly.newPlot('eegLobeRadarPlot', radarTraces, {
        ...thPlot.base,
        height: 395,
        margin: { t: 38, b: 52, l: 64, r: 64 },
        polar: {
          bgcolor: thPlot.base.plot_bgcolor,
          radialaxis: { visible: true, gridcolor: thPlot.gridcolor, ticksuffix: '%' },
          angularaxis: { gridcolor: thPlot.gridcolor },
        },
        legend: { orientation: 'h', y: -0.15 },
      }, PLOT_CFG);
    } else {
      $('eegLobeRadarPlot').innerHTML = '<div class="empty-state">Sin datos suficientes por lóbulos cerebrales.</div>';
    }

    // Mapa Topográfico Diferencial (Estímulo − Baseline)
    const dtopo = adv.diff_topomap || {};
    const dgrid = dtopo.grids?.[metric];
    const delecs = dtopo.electrodes || [];
    if ($('topoDiffSubtitle') && dtopo.label) {
      $('topoDiffSubtitle').textContent = `${dtopo.label} · Banda: ${metric} (rojo = aumento, azul = supresión)`;
    }
    if ($('eegDiffTopomapPlot')) {
      if (dgrid && dgrid.length && delecs.length >= 3) {
        const flatV = dgrid.flat().filter(v => v !== null && Number.isFinite(v));
        const maxAbs = Math.max(0.5, ...flatV.map(v => Math.abs(v)));
        const headLineColor = thPlot.isDark ? '#CBD5E1' : '#334155';
        const dShapes = [
          { type: 'circle', xref: 'x', yref: 'y', x0: -1.0, y0: -1.0, x1: 1.0, y1: 1.0, line: { color: headLineColor, width: 2.2 } },
          { type: 'path', xref: 'x', yref: 'y', path: 'M -0.11 0.99 L 0 1.13 L 0.11 0.99', line: { color: headLineColor, width: 2.2 } },
          { type: 'path', xref: 'x', yref: 'y', path: 'M -1.0 0.14 Q -1.12 0 -1.0 -0.14', line: { color: headLineColor, width: 2 } },
          { type: 'path', xref: 'x', yref: 'y', path: 'M 1.0 0.14 Q 1.12 0 1.0 -0.14', line: { color: headLineColor, width: 2 } },
        ];
        Plotly.newPlot('eegDiffTopomapPlot', [
          {
            type: 'contour',
            x: dtopo.gx, y: dtopo.gy, z: dgrid,
            zmin: -maxAbs, zmax: maxAbs,
            colorscale: 'RdBu', reversescale: true,
            contours: { coloring: 'heatmap', showlines: true, ncontours: 12 },
            line: { width: 0.6, color: 'rgba(15,23,42,0.25)' },
            colorbar: { title: `Δ ${metric}`, thickness: 14, len: 0.85 },
            hoverinfo: 'skip',
          },
          {
            type: 'scatter', mode: 'markers+text',
            x: delecs.map(e => e.x), y: delecs.map(e => e.y),
            text: delecs.map(e => e.label),
            textposition: 'top center',
            textfont: { size: 10.5, color: thPlot.isDark ? '#ffffff' : '#0f172a' },
            marker: { size: 7.5, color: '#0f172a', line: { color: '#ffffff', width: 1.6 } },
            customdata: delecs.map(e => e[metric]),
            hovertemplate: `<b>%{text}</b><br>Δ ${metric}: %{customdata:+.2f}<extra></extra>`,
            showlegend: false,
          },
        ], {
          ...thPlot.base,
          height: 380,
          margin: { t: 18, b: 18, l: 18, r: 58 },
          xaxis: { range: [-1.22, 1.22], visible: false, scaleanchor: 'y', scaleratio: 1 },
          yaxis: { range: [-1.18, 1.22], visible: false },
          shapes: dShapes,
        }, PLOT_CFG);
      } else {
        $('eegDiffTopomapPlot').innerHTML = '<div class="empty-state">Grabación insuficiente para calcular el mapa topográfico diferencial.</div>';
      }
    }

    // Barras Apiladas 100% por Electrodo
    const bandas = lastResult.psd?.bandas || [];
    if (bandas.length) {
      const chs = bandas.map(b => b.Canal);
      Plotly.newPlot('eegChannelBandsBarPlot', [
        { type: 'bar', name: 'Delta (0.5–4 Hz)', x: chs, y: bandas.map(b => b.Delta_rel_pct), marker: { color: '#64748b' } },
        { type: 'bar', name: 'Theta (4–8 Hz)', x: chs, y: bandas.map(b => b.Theta_rel_pct), marker: { color: '#0284c7' } },
        { type: 'bar', name: 'Alpha (8–13 Hz)', x: chs, y: bandas.map(b => b.Alpha_rel_pct), marker: { color: '#16a34a' } },
        { type: 'bar', name: 'Beta (13–30 Hz)', x: chs, y: bandas.map(b => b.Beta_rel_pct), marker: { color: '#d97706' } },
      ], {
        ...thPlot.base,
        barmode: 'stack',
        height: 310,
        margin: { t: 22, b: 50, l: 54, r: 18 },
        xaxis: { title: 'Electrodo (10-10)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Composición espectral (%)', range: [0, 100], gridcolor: thPlot.gridcolor },
        legend: { orientation: 'h', y: 1.14 },
      }, PLOT_CFG);
    }
  }
  if ($('topoBandSel')) $('topoBandSel').onchange = renderTopomapAndLobes;

  function renderSpectrogramAndEvolution() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const adv = lastResult.advanced || {};
    const spec = adv.spectrogram || {};
    const reg = $('spectroRegionSel')?.value || 'Global';
    const zMat = spec.z_db?.[reg] || spec.z_db?.Global || [];
    const times = spec.times_s || [];
    const freqs = spec.freqs_hz || [];

    if (times.length && freqs.length && zMat.length) {
      const shapes = [
        { type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: 4, y1: 4, line: { color: 'rgba(255,255,255,0.65)', dash: 'dot', width: 1.1 } },
        { type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: 8, y1: 8, line: { color: 'rgba(255,255,255,0.65)', dash: 'dot', width: 1.1 } },
        { type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: 13, y1: 13, line: { color: 'rgba(255,255,255,0.65)', dash: 'dot', width: 1.1 } },
      ];
      const annotations = [
        { xref: 'paper', yref: 'y', x: 0.99, y: 2.2, xanchor: 'right', text: 'Delta', showarrow: false, font: { size: 10, color: '#ffffff' }, bgcolor: 'rgba(15,23,42,0.55)' },
        { xref: 'paper', yref: 'y', x: 0.99, y: 6.0, xanchor: 'right', text: 'Theta', showarrow: false, font: { size: 10, color: '#ffffff' }, bgcolor: 'rgba(15,23,42,0.55)' },
        { xref: 'paper', yref: 'y', x: 0.99, y: 10.5, xanchor: 'right', text: 'Alpha', showarrow: false, font: { size: 10, color: '#ffffff' }, bgcolor: 'rgba(15,23,42,0.55)' },
        { xref: 'paper', yref: 'y', x: 0.99, y: 21.0, xanchor: 'right', text: 'Beta', showarrow: false, font: { size: 10, color: '#ffffff' }, bgcolor: 'rgba(15,23,42,0.55)' },
      ];
      // Superponer hasta 12 marcadores de eventos relevantes
      (lastResult.eventos || []).slice(0, 12).forEach((ev, idx) => {
        if (ev.onset_s >= times[0] && ev.onset_s <= times[times.length - 1]) {
          shapes.push({
            type: 'line', xref: 'x', yref: 'paper',
            x0: ev.onset_s, x1: ev.onset_s, y0: 0, y1: 1,
            line: { color: '#f87171', dash: 'dash', width: 1.2 },
          });
          annotations.push({
            x: ev.onset_s, y: 1.03 - (idx % 2) * 0.04, xref: 'x', yref: 'paper',
            text: String(ev.label).slice(0, 16),
            showarrow: false, font: { size: 9.5, color: thPlot.isDark ? '#fca5a5' : '#b91c1c' },
          });
        }
      });

      Plotly.newPlot('eegSpectroPlot', [{
        type: 'heatmap',
        x: times, y: freqs, z: zMat,
        colorscale: 'Viridis',
        colorbar: { title: 'dB (µV²/Hz)', thickness: 14 },
        hovertemplate: 't = %{x:.2f} s<br>f = %{y:.1f} Hz<br>Potencia = <b>%{z:.1f} dB</b><extra></extra>',
      }], {
        ...thPlot.base,
        height: 400,
        margin: { t: 56, b: 48, l: 60, r: 22 },
        xaxis: { title: 'Tiempo de sesión (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Frecuencia (Hz)', range: [0.5, 30], gridcolor: thPlot.gridcolor },
        shapes,
        annotations,
      }, PLOT_CFG);
    } else {
      $('eegSpectroPlot').innerHTML = '<div class="empty-state">Grabación demasiado corta para generar el espectrograma tiempo-frecuencia (mínimo 2 s).</div>';
    }

    // Evolución de bandas (%)
    const evo = adv.band_evolution || {};
    const evoT = evo.times_s || [];
    const ser = evo.series || {};
    if (evoT.length) {
      const mode = $('bandEvoModeSel')?.value || 'stacked';
      const isStack = mode === 'stacked';
      const defs = [
        { k: 'Delta', c: '#64748b' },
        { k: 'Theta', c: '#0284c7' },
        { k: 'Alpha', c: '#16a34a' },
        { k: 'Beta', c: '#d97706' },
      ];
      const traces = defs.map(d => ({
        x: evoT,
        y: ser[d.k] || [],
        mode: 'lines',
        name: d.k,
        line: { color: d.c, width: isStack ? 1.2 : 2.1 },
        stackgroup: isStack ? 'one' : undefined,
      }));
      Plotly.newPlot('eegBandEvoPlot', traces, {
        ...thPlot.base,
        height: 315,
        margin: { t: 24, b: 46, l: 58, r: 18 },
        xaxis: { title: 'Tiempo de sesión (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Potencia relativa (%)', range: isStack ? [0, 100] : undefined, gridcolor: thPlot.gridcolor },
        legend: { orientation: 'h', y: 1.14 },
      }, PLOT_CFG);
    }

    // Carga Cognitiva (θ Frontal / α Parietal) y Relajación (α / β)
    if ($('eegCogLoadPlot') && evoT.length && evo.cognitive_load?.length) {
      Plotly.newPlot('eegCogLoadPlot', [
        { x: evoT, y: evo.cognitive_load, mode: 'lines+markers', name: 'Carga Cognitiva (θ/α)', line: { color: '#7c3aed', width: 2 }, marker: { size: 3.5 } },
        { x: evoT, y: evo.relaxation_ratio, mode: 'lines+markers', name: 'Relajación (α/β)', yaxis: 'y2', line: { color: '#16a34a', width: 2 }, marker: { size: 3.5 } },
      ], {
        ...thPlot.base,
        height: 300,
        margin: { t: 24, b: 44, l: 54, r: 54 },
        xaxis: { title: 'Tiempo de sesión (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Carga (θ/α)', gridcolor: thPlot.gridcolor },
        yaxis2: { title: 'Relajación (α/β)', overlaying: 'y', side: 'right', showgrid: false },
        legend: { orientation: 'h', y: 1.15 },
      }, PLOT_CFG);
    }

    // ERD / ERS (%) ligado a eventos
    const erd = adv.erd_ers || {};
    if ($('eegErdPlot')) {
      if (erd.n_events > 0 && erd.alpha_pct?.length) {
        if ($('eegErdSubtitle')) {
          $('eegErdSubtitle').textContent = `Promedio de ${erd.n_events} evento(s) · Negativo = ERD (activación/atención) · Positivo = ERS (sincronización)`;
        }
        Plotly.newPlot('eegErdPlot', [
          { x: erd.times_s, y: erd.alpha_pct, mode: 'lines+markers', name: 'Alpha ERD/ERS (%)', line: { color: '#16a34a', width: 2.2 }, marker: { size: 4 } },
          { x: erd.times_s, y: erd.theta_pct, mode: 'lines+markers', name: 'Theta ERD/ERS (%)', line: { color: '#0284c7', width: 2.2 }, marker: { size: 4 } },
        ], {
          ...thPlot.base,
          height: 300,
          margin: { t: 24, b: 44, l: 56, r: 16 },
          xaxis: { title: 'Tiempo respecto al evento (s)', gridcolor: thPlot.gridcolor },
          yaxis: { title: 'Cambio respecto a pre-evento (%)', gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
          shapes: [{ type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: '#dc2626', dash: 'dash', width: 1.3 } }],
          legend: { orientation: 'h', y: 1.15 },
        }, PLOT_CFG);
      } else {
        $('eegErdPlot').innerHTML = '<div class="empty-state">Se requieren marcadores de eventos con al menos 1 s previo y 4 s posteriores para calcular ERD/ERS (%).</div>';
      }
    }
  }
  if ($('spectroRegionSel')) $('spectroRegionSel').onchange = renderSpectrogramAndEvolution;
  if ($('bandEvoModeSel')) $('bandEvoModeSel').onchange = renderSpectrogramAndEvolution;

  function renderConnectivityMatrix() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const conn = lastResult.advanced?.connectivity || {};
    const chs = conn.channels || [];
    const band = $('connBandSel')?.value || 'global';
    const z = conn[band] || [];
    if (!chs.length || !z.length) {
      $('eegConnectPlot').innerHTML = '<div class="empty-state">Se requieren al menos 2 canales EEG para calcular la matriz de conectividad funcional.</div>';
      return;
    }
    const showText = chs.length <= 16;
    Plotly.newPlot('eegConnectPlot', [{
      type: 'heatmap',
      x: chs, y: chs, z,
      zmin: -1, zmax: 1,
      colorscale: 'RdBu',
      reversescale: true,
      text: showText ? z.map(row => row.map(v => v.toFixed(2))) : undefined,
      texttemplate: showText ? '%{text}' : undefined,
      textfont: { size: 10 },
      colorbar: { title: 'Correlación r', thickness: 14 },
      hovertemplate: '<b>%{y} ↔ %{x}</b><br>r = <b>%{z:.3f}</b><extra></extra>',
    }], {
      ...thPlot.base,
      height: Math.max(460, chs.length * 24 + 120),
      margin: { t: 22, b: 70, l: 70, r: 24 },
      xaxis: { tickangle: -45, gridcolor: thPlot.gridcolor },
      yaxis: { autorange: 'reversed', gridcolor: thPlot.gridcolor },
    }, PLOT_CFG);
  }
  if ($('connBandSel')) $('connBandSel').onchange = renderConnectivityMatrix;

  function renderErpCharts() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const erp = lastResult.erp || {};
    const times = erp.times_ms || [];
    const conds = erp.conditions || [];

    $('erpN2Title').textContent = `N200 (200–350 ms) · ROI: ${(erp.roi_n200 || []).join(', ') || '—'}`;
    $('erpP3Title').textContent = `P300 (300–600 ms) · ROI: ${(erp.roi_p300 || []).join(', ') || '—'}`;

    if (!conds.length) {
      $('eegErpN2Plot').innerHTML = '<div class="empty-state">No hubo suficientes ensayos ERP válidos con los marcadores del archivo.</div>';
      $('eegErpP3Plot').innerHTML = '<div class="empty-state">Asegúrate de tener marcadores dentro del registro o ajusta el patrón ERP.</div>';
      return;
    }

    const tracesN2 = conds.map((c, i) => ({
      x: times, y: c.curve_n200, mode: 'lines',
      name: `${c.condicion} (n=${c.n_ensayos})`,
      line: { color: ERP_COLORS[i % ERP_COLORS.length], width: 2.1 },
    }));
    const tracesP3 = conds.map((c, i) => ({
      x: times, y: c.curve_p300, mode: 'lines',
      name: `${c.condicion} (n=${c.n_ensayos})`,
      line: { color: ERP_COLORS[i % ERP_COLORS.length], width: 2.1 },
    }));

    const mkLayout = (winStart, winEnd, fillClr) => ({
      ...thPlot.base,
      height: 330,
      margin: { t: 20, b: 46, l: 56, r: 18 },
      xaxis: { title: 'Tiempo respecto al estímulo (ms)', gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
      yaxis: { title: 'Amplitud (µV)', gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
      legend: { orientation: 'h', y: -0.22 },
      shapes: [
        { type: 'rect', xref: 'x', yref: 'paper', x0: winStart, x1: winEnd, y0: 0, y1: 1, fillcolor: fillClr, line: { width: 0 } },
        { type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: thPlot.zerolinecolor, dash: 'dash', width: 1.2 } },
      ],
    });

    Plotly.newPlot('eegErpN2Plot', tracesN2, mkLayout(200, 350, 'rgba(220, 38, 38, 0.10)'), PLOT_CFG);
    Plotly.newPlot('eegErpP3Plot', tracesP3, mkLayout(300, 600, 'rgba(0, 119, 182, 0.10)'), PLOT_CFG);
  }

  function renderSignalChart() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const sp = lastResult.signal_preview;
    if (!sp || !sp.channels?.length) return;

    const chs = sp.channels;
    const stds = chs.map(c => {
      const vals = c.y || [];
      if (!vals.length) return 10;
      const m = vals.reduce((a, b) => a + b, 0) / vals.length;
      const v = vals.reduce((a, b) => a + (b - m) ** 2, 0) / vals.length;
      return Math.sqrt(v) || 10;
    });
    const medStd = stds.sort((a, b) => a - b)[Math.floor(stds.length / 2)] || 15;
    const spacing = Math.max(25, medStd * 5.0);

    const traces = [];
    const tickvals = [];
    const ticktext = [];
    chs.forEach((c, idx) => {
      const offset = (chs.length - 1 - idx) * spacing;
      tickvals.push(offset);
      ticktext.push(c.label);
      traces.push({
        x: sp.t,
        y: (c.y || []).map(v => v + offset),
        mode: 'lines',
        name: c.label,
        line: { color: thPlot.isDark ? '#38bdf8' : '#0077b6', width: 1.15 },
        showlegend: false,
        hovertemplate: `<b>${c.label}</b><br>%{x:.2f} s<extra></extra>`,
      });
    });

    Plotly.newPlot('eegSignalPlot', traces, {
      ...thPlot.base,
      height: Math.max(420, chs.length * 38 + 80),
      margin: { t: 18, b: 46, l: 64, r: 18 },
      xaxis: { title: 'Tiempo (s)', gridcolor: thPlot.gridcolor },
      yaxis: { tickvals, ticktext, gridcolor: thPlot.gridcolor, zeroline: false },
    }, PLOT_CFG);
  }

  function renderPupilChart() {
    if (!lastResult || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const p = lastResult.pupil;
    if (!p || !p.t?.length) {
      $('eegPupilPlot').innerHTML = '<div class="empty-state">Este archivo XDF no contiene un stream de pupilometría.</div>';
      return;
    }
    Plotly.newPlot('eegPupilPlot', [{
      x: p.t, y: p.mean_series, mode: 'lines', name: 'Pupila media limpia',
      line: { color: thPlot.isDark ? '#38bdf8' : '#0077b6', width: 1.8 },
      fill: 'tozeroy', fillcolor: thPlot.isDark ? 'rgba(56, 189, 248, 0.12)' : 'rgba(0, 119, 182, 0.08)',
    }], {
      ...thPlot.base,
      height: 310,
      margin: { t: 22, b: 44, l: 54, r: 16 },
      xaxis: { title: 'Tiempo (s)', gridcolor: thPlot.gridcolor },
      yaxis: { title: 'Diámetro pupilar (mm)', gridcolor: thPlot.gridcolor },
      annotations: [{
        xref: 'paper', yref: 'paper', x: 0.99, y: 0.96, xanchor: 'right',
        text: `Media: ${p.mean_mm} ± ${p.std_mm} mm (${p.srate} Hz)`,
        showarrow: false, font: { size: 11, color: thPlot.mutedcolor },
      }],
    }, PLOT_CFG);
  }

  // ==================== EVOLUCIÓN TEMPORAL MULTIMODAL (FASE 4) ====================
  async function cargarEvolucionTemporal(force = false) {
    if (!currentFileName || !currentSource) return;
    if (lastTimeline && !force) {
      renderTimelineChart();
      return;
    }
    const bar = $('eegTlMetaBar');
    const btn = $('eegTlRunBtn');
    if (btn) btn.disabled = true;
    if (bar) { bar.classList.remove('err'); bar.textContent = 'Calculando ventanas deslizantes (FAA · Engagement · Theta Frontal · Ring SCR)...'; }
    try {
      const payload = {
        source: currentSource,
        file_name: currentFileName,
        window_s: Number($('eegTlWinIn')?.value) || 2.0,
        step_s: Number($('eegTlStepIn')?.value) || 0.5,
        l_freq: Number($('eegLFreq')?.value) || 0.1,
        h_freq: Number($('eegHFreq')?.value) || 30.0,
        notch_hz: Number($('eegNotch')?.value) || 60.0,
        resample_hz: Number($('eegResample')?.value) || 128.0,
        avg_ref: $('eegAvgRef') ? $('eegAvgRef').checked : true,
      };
      const tl = await (await api('api/eeg/timeline', 'POST', JSON.stringify(payload))).json();
      lastTimeline = tl;

      const sel = $('eegTlCommSel');
      sel.replaceChildren();
      (tl.commercials || []).forEach((c, idx) => {
        sel.add(new Option(`${c.commercial_id} (${c.duration_s} s · ${c.n_windows} vent.)`, String(idx)));
      });
      if (tl.csv_url) { $('eegTlCsvLink').href = tl.csv_url; $('eegTlCsvLink').hidden = false; }
      if (tl.excel_url) { $('eegTlXlsxLink').href = tl.excel_url; $('eegTlXlsxLink').hidden = false; }

      const m = tl.meta || {};
      const baseTxt = m.has_baseline && m.baseline
        ? `Baseline: ${m.baseline.marker} (${m.baseline.duration_s} s, columnas normalizadas activas)`
        : 'Baseline: no detectado';
      if (bar) {
        bar.textContent = `Ventana ${m.window_s} s / Paso ${m.step_s} s (Δf=${m.spectral_resolution_hz ?? 0.5} Hz) · FAA: ${(m.faa_pairs_available || []).join(', ') || 'ninguno'} · ${baseTxt} · Ring EDA: ${m.has_ring_eda ? 'Sincronizado (' + m.ring_stream + ')' : 'No presente'}.`;
      }
      renderTimelineChart();
    } catch (err) {
      if (bar) { bar.classList.add('err'); bar.textContent = 'Error calculando evolución temporal: ' + err.message; }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderTimelineChart() {
    if (!lastTimeline || !window.Plotly) return;
    const comms = lastTimeline.commercials || [];
    const idx = Math.max(0, Math.min(comms.length - 1, Number($('eegTlCommSel')?.value || 0)));
    const comm = comms[idx];
    if (!comm || !comm.rows?.length) {
      $('eegTlPlot').innerHTML = '<div class="empty-state">No hay suficientes muestras para calcular ventanas deslizantes en este segmento.</div>';
      $('eegTlEventsWrap').innerHTML = '';
      return;
    }

    const rows = comm.rows;
    const xT = rows.map(r => r.t_center_s);
    const traces = [];

    // Pista 1: Asimetría Alfa Frontal (FAA)
    const faaSeries = [
      { key: 'faa_F4_F3', name: 'FAA F4-F3', color: '#0077b6', dash: 'solid' },
      { key: 'faa_Fp2_Fp1', name: 'FAA Fp2-Fp1', color: '#0284c7', dash: 'dot' },
      { key: 'faa_AF8_AF7', name: 'FAA AF8-AF7', color: '#0ea5e9', dash: 'dash' },
    ];
    let hasFaa = false;
    faaSeries.forEach(s => {
      if (rows.some(r => r[s.key] !== null && r[s.key] !== undefined)) {
        hasFaa = true;
        traces.push({
          x: xT, y: rows.map(r => r[s.key]),
          mode: 'lines+markers', name: s.name,
          xaxis: 'x', yaxis: 'y',
          line: { color: s.color, width: 2, dash: s.dash },
          marker: { size: 4 },
        });
      }
    });
    if (!hasFaa) {
      traces.push({ x: xT, y: xT.map(() => null), mode: 'lines', name: 'FAA (sin par frontal)', xaxis: 'x', yaxis: 'y' });
    }

    // Pista 2: Índice de Engagement β / (α + θ)
    traces.push({
      x: xT, y: rows.map(r => r.engagement),
      mode: 'lines+markers', name: 'Engagement β/(α+θ)',
      xaxis: 'x', yaxis: 'y2',
      line: { color: '#15803d', width: 2.2 },
      marker: { size: 4 },
      fill: 'tozeroy', fillcolor: 'rgba(21, 128, 61, 0.08)',
    });

    // Pista 3: Potencia Theta Frontal (4–8 Hz)
    traces.push({
      x: xT, y: rows.map(r => r.frontal_theta_rel_pct),
      mode: 'lines+markers', name: 'Theta Frontal (%)',
      xaxis: 'x', yaxis: 'y3',
      line: { color: '#7c3aed', width: 2.2 },
      marker: { size: 4 },
      fill: 'tozeroy', fillcolor: 'rgba(124, 58, 237, 0.08)',
    });

    // Pista 4: Señal fásica GSR (SCR µS) del Bitbrain Ring
    if (comm.ring_trace && comm.ring_trace.t_rel_s?.length) {
      traces.push({
        x: comm.ring_trace.t_rel_s, y: comm.ring_trace.scr_phasic_uS,
        mode: 'lines', name: 'Ring SCR fásica (µS)',
        xaxis: 'x', yaxis: 'y4',
        line: { color: '#d97706', width: 2.0 },
        fill: 'tozeroy', fillcolor: 'rgba(217, 119, 6, 0.12)',
      });
    } else {
      traces.push({
        x: xT, y: rows.map(r => r.scr_phasic_uS),
        mode: 'lines', name: 'Ring SCR (no presente)',
        xaxis: 'x', yaxis: 'y4',
        line: { color: '#94a3b8', width: 1.5, dash: 'dot' },
      });
    }

    // Líneas verticales etiquetadas con sub-eventos + sombreado fisiológico SCR [+1 s, +5 s]
    const shapes = [];
    const annotations = [];
    const thPlot = getPlotlyTheme();
    (comm.sub_events || []).forEach((ev, eIdx) => {
      shapes.push({
        type: 'line', xref: 'x', yref: 'paper',
        x0: ev.t_rel_s, x1: ev.t_rel_s, y0: 0, y1: 1,
        line: { color: '#dc2626', width: 1.4, dash: 'dash' },
      });
      // Ventana fisiológica SCR (+1 s a +5 s) en la pista 4 (domain [0.00, 0.21])
      shapes.push({
        type: 'rect', xref: 'x', yref: 'paper',
        x0: ev.scr_win_start_s, x1: ev.scr_win_end_s, y0: 0.0, y1: 0.21,
        fillcolor: 'rgba(245, 158, 11, 0.16)', line: { width: 0 },
      });
      annotations.push({
        x: ev.t_rel_s, y: 1.02 - (eIdx % 2) * 0.04,
        xref: 'x', yref: 'paper',
        text: `<b>${ev.label}</b> (${ev.t_rel_s.toFixed(1)}s)`,
        showarrow: false,
        font: { size: 10.5, color: thPlot.isDark ? '#fca5a5' : '#b91c1c' },
        bgcolor: thPlot.annotBg,
        bordercolor: 'rgba(220,38,38,0.35)',
        borderwidth: 1,
      });
    });

    Plotly.newPlot('eegTlPlot', traces, {
      ...thPlot.base,
      height: 700,
      margin: { t: 46, b: 48, l: 74, r: 22 },
      legend: { orientation: 'h', y: -0.09 },
      xaxis: {
        title: `Tiempo relativo desde STIM_START|${comm.commercial_id} (s)`,
        range: [0, Math.max(comm.duration_s, xT[xT.length - 1] || 1)],
        gridcolor: thPlot.gridcolor,
        zeroline: true,
      },
      yaxis:  { domain: [0.78, 1.00], title: 'FAA (log)', gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
      yaxis2: { domain: [0.52, 0.73], title: 'Engagement', gridcolor: thPlot.gridcolor },
      yaxis3: { domain: [0.26, 0.47], title: 'Theta Fr. (%)', gridcolor: thPlot.gridcolor },
      yaxis4: { domain: [0.00, 0.21], title: 'SCR (µS)', gridcolor: thPlot.gridcolor, zeroline: true },
      shapes,
      annotations,
    }, PLOT_CFG);

    const colsEv = [
      { key: 't_rel_s', label: 't relativo (s)' },
      { key: 'label', label: 'Sub-evento comercial' },
      { key: 'scr_win_start_s', label: 'Ventana SCR inicio (+1 s)' },
      { key: 'scr_win_end_s', label: 'Ventana SCR fin (+5 s)' },
    ];
    $('eegTlEventsWrap').innerHTML = renderTableHtml(colsEv, comm.sub_events || []);
  }

  $('eegTlRunBtn').onclick = () => cargarEvolucionTemporal(true);
  $('eegTlCommSel').onchange = renderTimelineChart;

  let lastFixLocked = null;

  async function cargarFusionFixationLocked(force = false) {
    if (!currentFileName || !currentSource) return;
    if (lastFixLocked && !force) {
      renderFixationLocked(lastFixLocked);
      return;
    }
    const st = $('eegFixStatus');
    if (st) { st.classList.remove('err'); st.textContent = 'Ejecutando fusión Fixation-Locked (Tobii Ojo + EEG + Bitbrain Ring por AOI)...'; }
    try {
      const res = await (await api('api/fusion/fixation-locked', 'POST', JSON.stringify({
        source: currentSource,
        file_name: currentFileName,
        l_freq: Number($('eegLFreq')?.value) || 0.5,
        h_freq: Number($('eegHFreq')?.value) || 30.0,
        notch_hz: Number($('eegNotch')?.value) || 60.0,
      }))).json();
      lastFixLocked = res;
      renderFixationLocked(res);
    } catch (err) {
      if (st) { st.classList.add('err'); st.textContent = 'Error en fusión Fixation-Locked: ' + err.message; }
    }
  }

  function renderFixationLocked(res) {
    const st = $('eegFixStatus');
    if (!res || !res.available || !res.by_aoi?.length) {
      if (st) { st.classList.remove('err'); st.textContent = res?.message || 'Sin stream de mirada Tobii en este archivo XDF.'; }
      if ($('eegFixPlot')) $('eegFixPlot').innerHTML = `<div class="empty-state">${escapeHtml(res?.message || 'Sin fijaciones Tobii en este XDF.')}</div>`;
      if ($('eegFixTableWrap')) $('eegFixTableWrap').innerHTML = '';
      return;
    }
    if (st) {
      st.classList.remove('err');
      st.textContent = `Fusión completada: ${res.n_fixations} fijaciones oculares cruzadas con EEG y Ring en ${res.by_aoi.length} área(s) de interés.`;
    }
    const thPlot = getPlotlyTheme();
    const aois = res.by_aoi.map(r => r.AOI);
    Plotly.newPlot('eegFixPlot', [
      { type: 'bar', name: 'Engagement β/(α+θ)', x: aois, y: res.by_aoi.map(r => r.engagement_mean), marker: { color: '#15803d' } },
      { type: 'bar', name: 'Theta Frontal (%)', x: aois, y: res.by_aoi.map(r => r.theta_frontal_mean), yaxis: 'y2', marker: { color: '#7c3aed' }, opacity: 0.85 },
    ], {
      ...thPlot.base,
      barmode: 'group',
      height: 340,
      margin: { t: 24, b: 56, l: 56, r: 56 },
      xaxis: { title: 'Área de Interés (AOI)', gridcolor: thPlot.gridcolor },
      yaxis: { title: 'Engagement β/(α+θ)', gridcolor: thPlot.gridcolor },
      yaxis2: { title: 'Theta Frontal (%)', overlaying: 'y', side: 'right', showgrid: false },
      legend: { orientation: 'h', y: 1.14 },
    }, PLOT_CFG);

    $('eegFixTableWrap').innerHTML = renderTableHtml([
      { key: 'AOI' },
      { key: 'n_fijaciones', label: 'Fijaciones' },
      { key: 'duracion_media_ms', label: 'Dur. media (ms)' },
      { key: 'faa_mean', label: 'FAA media' },
      { key: 'engagement_mean', label: 'Engagement' },
      { key: 'theta_frontal_mean', label: 'Theta Fr. (%)' },
      { key: 'alpha_mean', label: 'Alpha (%)' },
      { key: 'scr_peak_mean_uS', label: 'SCR pico (µS)' },
    ], res.by_aoi);
  }
  if ($('eegFixRunBtn')) $('eegFixRunBtn').onclick = () => cargarFusionFixationLocked(true);

  function cambiarSubtabEeg(tab) {
    activeTab = tab;
    $('eegSubtabs').querySelectorAll('button').forEach(b => {
      b.classList.toggle('active', b.dataset.eegtab === tab);
    });
    document.querySelectorAll('.eeg-pane').forEach(p => {
      p.hidden = (p.id !== 'eeg-pane-' + tab);
    });
    if (!lastResult) return;
    if (tab === 'psd') renderPsdChart();
    else if (tab === 'topomap') renderTopomapAndLobes();
    else if (tab === 'spectro') renderSpectrogramAndEvolution();
    else if (tab === 'connect') renderConnectivityMatrix();
    else if (tab === 'fixlocked') cargarFusionFixationLocked(false);
    else if (tab === 'erp') renderErpCharts();
    else if (tab === 'timeline') cargarEvolucionTemporal(false);
    else if (tab === 'signal') renderSignalChart();
    else if (tab === 'events') renderPupilChart();
  }

  window.addEventListener('belap:themechange', () => {
    if (lastResult && !$('view-eeg').hidden) cambiarSubtabEeg(activeTab);
  });

  $('eegSubtabs').querySelectorAll('button').forEach(btn => {
    btn.onclick = () => cambiarSubtabEeg(btn.dataset.eegtab);
  });

  window.Studio.onEnterEeg = () => {
    cargarListaGrabacionesEeg();
    if (lastResult) {
      setTimeout(() => cambiarSubtabEeg(activeTab), 40);
    }
  };

  window.Studio.analizarEegDesdeGrabacion = async fileName => {
    switchView('eeg');
    await cargarListaGrabacionesEeg();
    currentSource = 'recording';
    currentFileName = fileName;
    $('eegSelectedFileLbl').textContent = fileName;
    $('eegRecSelect').value = fileName;
    await ejecutarAnalisisEeg();
  };
})();

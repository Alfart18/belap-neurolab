/* ==========================================================================
   eeg_module.js — Módulo nativo de Análisis EEG (Preprocesamiento · PSD · ERP N200/P300)
   Integra los algoritmos del laboratorio (Bitbrain 32 ch y Diadema 12 ch)
   con gráficos clínicos claros (plotly_white)
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  let currentSource = null; // 'upload' | 'recording'
  let currentFileName = null;
  let lastResult = null;
  let lastTimeline = null;
  let activeTab = 'psd';

  const PLOT_LAYOUT_BASE = {
    template: 'plotly_white',
    paper_bgcolor: '#ffffff',
    plot_bgcolor: '#fafbfc',
    font: { family: '"Segoe UI", system-ui, sans-serif', color: '#0f172a', size: 12 },
  };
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

    // Tabla de métricas ERP N200 y P300
    const colsErp = [
      { key: 'condicion', label: 'Condición / Patrón' },
      { key: 'n_ensayos', label: 'Ensayos válidos' },
      { key: 'rechazados', label: 'Rechazados' },
      { key: 'N200_Amp_uV', label: 'N200 Amp (µV)' },
      { key: 'N200_Lat_ms', label: 'N200 Lat (ms)' },
      { key: 'P300_Amp_uV', label: 'P300 Amp (µV)' },
      { key: 'P300_Lat_ms', label: 'P300 Lat (ms)' },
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

  // ==================== GRÁFICOS PLOTLY CLÍNICOS (LIGHT THEME) ====================
  function renderPsdChart() {
    if (!lastResult || !window.Plotly) return;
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
          line: { color: 'rgba(100, 116, 139, 0.30)', width: 1 },
          hovertemplate: `<b>${chNames[i] || `Ch${i + 1}`}</b><br>%{x:.2f} Hz: %{y:.3f}<extra></extra>`,
          showlegend: false,
        });
      });
      traces.push({
        x: freqs, y: meanArr, mode: 'lines', name: `Promedio (${chNames.length} ch)`,
        line: { color: '#0077b6', width: 2.6 },
        hovertemplate: '<b>Promedio</b><br>%{x:.2f} Hz: %{y:.3f}<extra></extra>',
      });
    } else {
      const idx = Number(chVal);
      const name = chNames[idx] || `Ch${idx + 1}`;
      traces.push({
        x: freqs, y: perCh[idx] || [], mode: 'lines', name,
        line: { color: '#0077b6', width: 2.4 },
        fill: 'tozeroy', fillcolor: 'rgba(0, 119, 182, 0.08)',
      });
      traces.push({
        x: freqs, y: meanArr, mode: 'lines', name: 'Promedio global',
        line: { color: '#94a3b8', width: 1.5, dash: 'dot' },
      });
    }

    const shapes = [
      { type: 'rect', xref: 'x', yref: 'paper', x0: 0.5, x1: 4, y0: 0, y1: 1, fillcolor: 'rgba(148,163,184,0.06)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 4, x1: 8, y0: 0, y1: 1, fillcolor: 'rgba(2,132,199,0.05)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 8, x1: 13, y0: 0, y1: 1, fillcolor: 'rgba(21,128,61,0.06)', line: { width: 0 } },
      { type: 'rect', xref: 'x', yref: 'paper', x0: 13, x1: 30, y0: 0, y1: 1, fillcolor: 'rgba(217,119,6,0.04)', line: { width: 0 } },
    ];
    const annotations = [
      { x: 2.2, y: 1.04, xref: 'x', yref: 'paper', text: 'Delta', showarrow: false, font: { size: 11, color: '#64748b' } },
      { x: 6.0, y: 1.04, xref: 'x', yref: 'paper', text: 'Theta', showarrow: false, font: { size: 11, color: '#0284c7' } },
      { x: 10.5, y: 1.04, xref: 'x', yref: 'paper', text: 'Alpha', showarrow: false, font: { size: 11, color: '#15803d' } },
      { x: 21.5, y: 1.04, xref: 'x', yref: 'paper', text: 'Beta', showarrow: false, font: { size: 11, color: '#b45309' } },
    ];

    Plotly.newPlot('eegPsdPlot', traces, {
      ...PLOT_LAYOUT_BASE,
      height: 390,
      margin: { t: 36, b: 48, l: 64, r: 22 },
      xaxis: { title: 'Frecuencia (Hz)', range: [0.5, Math.min(30, freqs[freqs.length - 1] || 30)], gridcolor: '#e2e8f0' },
      yaxis: {
        title: isAbs ? 'Densidad espectral (µV²/Hz · log)' : 'Potencia relativa (%)',
        type: isAbs ? 'log' : 'linear',
        gridcolor: '#e2e8f0',
      },
      legend: { orientation: 'h', y: -0.18 },
      shapes,
      annotations,
    }, PLOT_CFG);
  }
  $('psdModeSel').onchange = renderPsdChart;
  $('psdChSel').onchange = renderPsdChart;

  function renderErpCharts() {
    if (!lastResult || !window.Plotly) return;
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
      ...PLOT_LAYOUT_BASE,
      height: 330,
      margin: { t: 20, b: 46, l: 56, r: 18 },
      xaxis: { title: 'Tiempo respecto al estímulo (ms)', gridcolor: '#e2e8f0', zeroline: true, zerolinecolor: '#475569' },
      yaxis: { title: 'Amplitud (µV)', gridcolor: '#e2e8f0', zeroline: true, zerolinecolor: '#cbd5e1' },
      legend: { orientation: 'h', y: -0.22 },
      shapes: [
        { type: 'rect', xref: 'x', yref: 'paper', x0: winStart, x1: winEnd, y0: 0, y1: 1, fillcolor: fillClr, line: { width: 0 } },
        { type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: '#334155', dash: 'dash', width: 1.2 } },
      ],
    });

    Plotly.newPlot('eegErpN2Plot', tracesN2, mkLayout(200, 350, 'rgba(220, 38, 38, 0.08)'), PLOT_CFG);
    Plotly.newPlot('eegErpP3Plot', tracesP3, mkLayout(300, 600, 'rgba(0, 119, 182, 0.08)'), PLOT_CFG);
  }

  function renderSignalChart() {
    if (!lastResult || !window.Plotly) return;
    const sp = lastResult.signal_preview;
    if (!sp || !sp.channels?.length) return;

    const chs = sp.channels;
    // Calcular separación vertical proporcional a la amplitud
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
        line: { color: '#0077b6', width: 1.15 },
        showlegend: false,
        hovertemplate: `<b>${c.label}</b><br>%{x:.2f} s<extra></extra>`,
      });
    });

    Plotly.newPlot('eegSignalPlot', traces, {
      ...PLOT_LAYOUT_BASE,
      height: Math.max(420, chs.length * 38 + 80),
      margin: { t: 18, b: 46, l: 64, r: 18 },
      xaxis: { title: 'Tiempo (s)', gridcolor: '#e2e8f0' },
      yaxis: { tickvals, ticktext, gridcolor: '#f1f5f9', zeroline: false },
    }, PLOT_CFG);
  }

  function renderPupilChart() {
    if (!lastResult || !window.Plotly) return;
    const p = lastResult.pupil;
    if (!p || !p.t?.length) {
      $('eegPupilPlot').innerHTML = '<div class="empty-state">Este archivo XDF no contiene un stream de pupilometría.</div>';
      return;
    }
    Plotly.newPlot('eegPupilPlot', [{
      x: p.t, y: p.mean_series, mode: 'lines', name: 'Pupila media limpia',
      line: { color: '#0077b6', width: 1.8 },
      fill: 'tozeroy', fillcolor: 'rgba(0, 119, 182, 0.08)',
    }], {
      ...PLOT_LAYOUT_BASE,
      height: 310,
      margin: { t: 22, b: 44, l: 54, r: 16 },
      xaxis: { title: 'Tiempo (s)', gridcolor: '#e2e8f0' },
      yaxis: { title: 'Diámetro pupilar (mm)', gridcolor: '#e2e8f0' },
      annotations: [{
        xref: 'paper', yref: 'paper', x: 0.99, y: 0.96, xanchor: 'right',
        text: `Media: ${p.mean_mm} ± ${p.std_mm} mm (${p.srate} Hz)`,
        showarrow: false, font: { size: 11, color: '#334155' },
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
        font: { size: 10.5, color: '#b91c1c' },
        bgcolor: 'rgba(255,255,255,0.88)',
        bordercolor: 'rgba(220,38,38,0.35)',
        borderwidth: 1,
      });
    });

    Plotly.newPlot('eegTlPlot', traces, {
      ...PLOT_LAYOUT_BASE,
      height: 700,
      margin: { t: 46, b: 48, l: 74, r: 22 },
      legend: { orientation: 'h', y: -0.09 },
      xaxis: {
        title: `Tiempo relativo desde STIM_START|${comm.commercial_id} (s)`,
        range: [0, Math.max(comm.duration_s, xT[xT.length - 1] || 1)],
        gridcolor: '#e2e8f0',
        zeroline: true,
      },
      yaxis:  { domain: [0.78, 1.00], title: 'FAA (log)', gridcolor: '#e2e8f0', zeroline: true, zerolinecolor: '#64748b' },
      yaxis2: { domain: [0.52, 0.73], title: 'Engagement', gridcolor: '#e2e8f0' },
      yaxis3: { domain: [0.26, 0.47], title: 'Theta Fr. (%)', gridcolor: '#e2e8f0' },
      yaxis4: { domain: [0.00, 0.21], title: 'SCR (µS)', gridcolor: '#e2e8f0', zeroline: true },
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
    else if (tab === 'erp') renderErpCharts();
    else if (tab === 'timeline') cargarEvolucionTemporal(false);
    else if (tab === 'signal') renderSignalChart();
    else if (tab === 'events') renderPupilChart();
  }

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

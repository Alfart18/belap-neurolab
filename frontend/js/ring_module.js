/* ==========================================================================
   ring_module.js — Módulo dedicado de Bitbrain Ring (EDA · BVP/PPG · ACC 32 Hz)
   Gráficos clínicos claros (plotly_white) + respuestas SCR (+1..+5 s) + Excel
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView, getPlotlyTheme } = window.Studio;

  let currentSource = null;
  let currentFileName = null;
  let lastResult = null;

  const PLOT_CFG = { responsive: true, displaylogo: false };

  function setRingStatus(msg, isErr = false) {
    const el = $('ringStatus');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function renderTbl(cols, rows) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="border:none">Sin registros detectados en esta sección.</div>';
    }
    const th = cols.map(c => `<th>${escapeHtml(c.label || c.key)}</th>`).join('');
    const tb = rows.map(r => `<tr>${cols.map(c => {
      const v = r[c.key];
      const txt = v === null || v === undefined ? '—' : (typeof v === 'boolean' ? (v ? 'Sí' : 'No') : String(v));
      return `<td>${escapeHtml(txt)}</td>`;
    }).join('')}</tr>`).join('');
    return `<table class="data-tbl"><thead><tr>${th}</tr></thead><tbody>${tb}</tbody></table>`;
  }

  async function cargarGrabacionesRing() {
    try {
      const res = await (await api('api/lsl/recordings')).json();
      const sel = $('ringRecSelect');
      const prev = sel.value;
      sel.replaceChildren(new Option('— Seleccionar grabación local —', ''));
      (res.items || []).forEach(it => sel.add(new Option(`${it.file_name} (${it.modified})`, it.file_name)));
      if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
    } catch {}
  }

  $('ringPickFileBtn').onclick = () => $('ringFileInput').click();
  $('ringFileInput').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {
      setRingStatus(`Cargando archivo '${f.name}'...`);
      const r = await fetch('api/ring/upload', { method: 'PUT', headers: { 'X-File-Name': f.name }, body: f });
      if (!r.ok) throw Error(await r.text());
      const out = await r.json();
      currentSource = 'upload';
      currentFileName = out.upload_id;
      $('ringSelectedFileLbl').textContent = out.file_name;
      $('ringRecSelect').value = '';
      setRingStatus(`Archivo '${out.file_name}' listo para análisis de Bitbrain Ring.`);
    } catch (err) {
      setRingStatus('Error cargando XDF: ' + err.message, true);
    }
    e.target.value = '';
  };

  $('ringRecSelect').onchange = () => {
    const val = $('ringRecSelect').value;
    if (!val) return;
    currentSource = 'recording';
    currentFileName = val;
    $('ringSelectedFileLbl').textContent = val;
    setRingStatus(`Grabación '${val}' seleccionada.`);
  };

  async function ejecutarAnalisisRing() {
    if (!currentSource || !currentFileName) {
      return setRingStatus('Selecciona primero un archivo .xdf o una grabación local.', true);
    }
    const btn = $('ringRunBtn');
    btn.disabled = true;
    try {
      setRingStatus('Procesando señal Bitbrain Ring (EDA SCL/SCR, BVP/HR y acelerómetro ±4G)...');
      const res = await (await api('api/ring/analyze', 'POST', JSON.stringify({
        source: currentSource,
        file_name: currentFileName,
        scr_thresh_uS: Number($('ringScrThresh').value) || 0.03,
        motion_thresh_g: Number($('ringMotionThresh').value) || 0.25,
      }))).json();
      lastResult = res;

      $('ringEmpty').hidden = true;
      $('ringResultsWrap').hidden = false;
      if (res.excel_url) {
        $('ringDownloadExcel').href = res.excel_url;
        $('ringDownloadExcel').hidden = false;
      }

      renderRingResults(res);
      setRingStatus(`Análisis Bitbrain Ring completado: ${res.meta.stream_name} (${res.meta.srate_hz} Hz · ${res.meta.duration_s} s).`);
    } catch (err) {
      setRingStatus('Error en análisis Ring: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }
  $('ringRunBtn').onclick = ejecutarAnalisisRing;

  function renderRingResults(res) {
    const edaS = res.eda?.summary || {};
    const bvpS = res.bvp?.summary || {};
    const kpis = [
      { lbl: 'Frecuencia', val: `${res.meta.srate_hz} Hz (${res.meta.duration_s} s)` },
      { lbl: 'SCL Tónica media', val: edaS.scl_mean_uS != null ? `${edaS.scl_mean_uS} µS` : '—' },
      { lbl: 'Picos SCR válidos', val: edaS.scr_peaks_valid != null ? `${edaS.scr_peaks_valid} (${edaS.scr_rate_per_min}/min)` : '—' },
      { lbl: 'Amplitud SCR media', val: edaS.scr_mean_amp_uS != null ? `${edaS.scr_mean_amp_uS} µS` : '—' },
      { lbl: 'Frec. cardíaca (HR)', val: bvpS.hr_mean_bpm != null ? `${bvpS.hr_mean_bpm} ± ${bvpS.hr_std_bpm} bpm` : '—' },
      { lbl: 'Movimiento mano (ACC)', val: res.acc?.available ? `${res.acc.motion_pct}%` : 'Sin ACC' },
    ];
    $('ringKpiStrip').innerHTML = kpis.map(k =>
      `<div class="kpi-card"><span>${escapeHtml(k.lbl)}</span><strong style="font-size:14px">${escapeHtml(k.val)}</strong></div>`
    ).join('');

    const hrvW = $('ringHrvWarning');
    const warnMsg = bvpS.hrv_warning || '';
    hrvW.hidden = !warnMsg;
    hrvW.textContent = warnMsg;

    // Tablas
    $('ringEventTableWrap').innerHTML = renderTbl([
      { key: 'Evento' }, { key: 'Inicio_s', label: 't (s)' }, { key: 'SCR_detectado', label: 'SCR' },
      { key: 'SCR_amp_max_uS', label: 'Amp (µS)' }, { key: 'SCR_latencia_s', label: 'Lat (s)' },
      { key: 'HR_media_0_5s_bpm', label: 'HR 0–5s (bpm)' },
    ], res.event_responses || []);

    $('ringScrTableWrap').innerHTML = renderTbl([
      { key: 'onset_s', label: 'Inicio (s)' }, { key: 'peak_s', label: 'Pico (s)' },
      { key: 'amplitude_uS', label: 'Amp (µS)' }, { key: 'rise_time_s', label: 'Subida (s)' },
      { key: 'artefacto_movimiento', label: 'Mov.' },
    ], res.eda?.peaks || []);

    if (!window.Plotly) return;
    const thPlot = getPlotlyTheme();

    // Gráfico EDA (Total, SCL tónica, SCR fásica y picos)
    if (res.eda?.t?.length) {
      const pks = (res.eda.peaks || []).filter(p => !p.artefacto_movimiento);
      Plotly.newPlot('ringEdaPlot', [
        { x: res.eda.t, y: res.eda.eda_clean, mode: 'lines', name: 'EDA limpia (µS)', line: { color: '#0077b6', width: 1.8 } },
        { x: res.eda.t, y: res.eda.scl, mode: 'lines', name: 'SCL tónica (µS)', line: { color: '#64748b', width: 1.5, dash: 'dash' } },
        { x: res.eda.t, y: res.eda.scr, mode: 'lines', name: 'SCR fásica (µS)', yaxis: 'y2', line: { color: '#15803d', width: 1.3 } },
        {
          x: pks.map(p => p.peak_s), y: pks.map(p => p.amplitude_uS),
          mode: 'markers', name: 'Picos SCR', yaxis: 'y2',
          marker: { color: '#dc2626', size: 7, symbol: 'triangle-up' },
        },
      ], {
        ...thPlot.base,
        height: 310, margin: { t: 24, b: 44, l: 58, r: 58 },
        xaxis: { title: 'Tiempo (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'EDA / SCL (µS)', gridcolor: thPlot.gridcolor },
        yaxis2: { title: 'SCR fásica (µS)', overlaying: 'y', side: 'right', showgrid: false },
        legend: { orientation: 'h', y: 1.14 },
      }, PLOT_CFG);
    } else {
      $('ringEdaPlot').innerHTML = '<div class="empty-state">Este stream no contiene canal EDA/GSR.</div>';
    }

    // Gráfico BVP / HR
    if (res.bvp?.t?.length) {
      const bts = res.bvp.beats || [];
      Plotly.newPlot('ringBvpPlot', [
        { x: res.bvp.t, y: res.bvp.bvp_clean, mode: 'lines', name: 'BVP filtrada (0.5–4 Hz)', line: { color: '#dc2626', width: 1.2 } },
        { x: bts.map(b => b.t_s), y: bts.map(b => b.hr_bpm), mode: 'lines+markers', name: 'HR instantánea (bpm)', yaxis: 'y2', line: { color: '#0077b6', width: 1.8 }, marker: { size: 4 } },
      ], {
        ...thPlot.base,
        height: 280, margin: { t: 24, b: 44, l: 54, r: 54 },
        xaxis: { title: 'Tiempo (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'BVP (u.a.)', gridcolor: thPlot.gridcolor },
        yaxis2: { title: 'HR (bpm)', overlaying: 'y', side: 'right', showgrid: false },
        legend: { orientation: 'h', y: 1.15 },
      }, PLOT_CFG);
    } else {
      $('ringBvpPlot').innerHTML = '<div class="empty-state">Este stream no contiene canal BVP/PPG.</div>';
    }

    // Gráfico Acelerómetro
    if (res.acc?.available && res.acc.t?.length) {
      const th = Number($('ringMotionThresh').value) || 0.25;
      Plotly.newPlot('ringAccPlot', [{
        x: res.acc.t, y: res.acc.dyn_g, mode: 'lines', name: 'Aceleración dinámica (G)',
        line: { color: '#d97706', width: 1.5 }, fill: 'tozeroy', fillcolor: 'rgba(217,119,6,0.08)',
      }], {
        ...thPlot.base,
        height: 280, margin: { t: 24, b: 44, l: 54, r: 16 },
        xaxis: { title: 'Tiempo (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Desviación dinámica (G)', gridcolor: thPlot.gridcolor },
        shapes: [{ type: 'line', xref: 'paper', x0: 0, x1: 1, y0: th, y1: th, line: { color: '#dc2626', dash: 'dash', width: 1.3 } }],
      }, PLOT_CFG);
    } else {
      $('ringAccPlot').innerHTML = '<div class="empty-state">Este stream no incluye canales de acelerómetro 3 ejes.</div>';
    }

    // Gráfico Respuesta Cardíaca Fásica (Δ HR bpm -2 s a +6 s)
    const phr = res.bvp?.phasic_hr;
    if ($('ringPhasicHrPlot')) {
      if (phr && phr.delta_bpm?.length) {
        if ($('ringPhasicHrSub')) {
          $('ringPhasicHrSub').textContent = `Promedio de ${phr.n_events} evento(s) · Negativo = desaceleración orientadora · Positivo = activación`;
        }
        Plotly.newPlot('ringPhasicHrPlot', [{
          x: phr.times_s, y: phr.delta_bpm, mode: 'lines+markers', name: 'Δ HR (bpm)',
          line: { color: '#0f52ba', width: 2.2 }, marker: { size: 5 },
          fill: 'tozeroy', fillcolor: 'rgba(15, 82, 186, 0.10)',
        }], {
          ...thPlot.base,
          height: 270, margin: { t: 22, b: 44, l: 56, r: 16 },
          xaxis: { title: 'Tiempo respecto al evento (s)', gridcolor: thPlot.gridcolor },
          yaxis: { title: 'Δ HR respecto a pre-evento (bpm)', gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
          shapes: [{ type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: '#dc2626', dash: 'dash', width: 1.3 } }],
        }, PLOT_CFG);
      } else {
        $('ringPhasicHrPlot').innerHTML = '<div class="empty-state">Se requieren marcadores de eventos y latidos BVP válidos (−2 s a +6 s) para calcular la respuesta cardíaca fásica.</div>';
      }
    }

    // Gráfico Densidad de Picos SCR por ventana de 5 s
    const dens = res.eda?.density;
    if ($('ringScrDensityPlot')) {
      if (dens && dens.bins_s?.length) {
        Plotly.newPlot('ringScrDensityPlot', [{
          type: 'bar', x: dens.bins_s, y: dens.counts, name: 'Picos SCR válidos',
          marker: { color: '#15803d' },
          customdata: dens.amp_sum_uS,
          hovertemplate: '<b>%{x}</b><br>Picos SCR: %{y}<br>Amplitud acum.: %{customdata} µS<extra></extra>',
        }], {
          ...thPlot.base,
          height: 270, margin: { t: 22, b: 50, l: 54, r: 16 },
          xaxis: { title: 'Ventana de sesión', gridcolor: thPlot.gridcolor },
          yaxis: { title: 'Nº de picos SCR válidos', dtick: 1, gridcolor: thPlot.gridcolor },
        }, PLOT_CFG);
      } else {
        $('ringScrDensityPlot').innerHTML = '<div class="empty-state">Sin datos EDA para densidad de picos SCR.</div>';
      }
    }
  }

  window.addEventListener('belap:themechange', () => {
    if (lastResult && !$('view-ring').hidden) renderRingResults(lastResult);
  });

  window.Studio.onEnterRing = () => {
    cargarGrabacionesRing();
    if (lastResult) setTimeout(() => renderRingResults(lastResult), 40);
  };

  window.Studio.analizarRingDesdeGrabacion = async fileName => {
    switchView('ring');
    await cargarGrabacionesRing();
    currentSource = 'recording';
    currentFileName = fileName;
    $('ringSelectedFileLbl').textContent = fileName;
    $('ringRecSelect').value = fileName;
    await ejecutarAnalisisRing();
  };
})();

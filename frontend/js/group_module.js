/* ==========================================================================
   group_module.js — Consolidador Multi-Participante (Grand Average ± SEM)
   Estadística Inferencial Comercial A vs B y Tabla Maestra para R / SPSS / JASP
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, getPlotlyTheme } = window.Studio;

  let groupFiles = [];
  let selectedFiles = new Set();
  let lastGroupRes = null;

  const PLOT_CFG = { responsive: true, displaylogo: false };
  const SERIES_COLORS = ['#0f52ba', '#dc2626', '#15803d', '#d97706', '#7c3aed', '#0891b2'];

  function setGrpStatus(msg, isErr = false) {
    const el = $('grpStatus');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function renderTbl(cols, rows) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="border:none">Sin registros para mostrar en esta tabla.</div>';
    }
    const th = cols.map(c => `<th>${escapeHtml(c.label || c.key)}</th>`).join('');
    const tb = rows.map(r => `<tr>${cols.map(c => {
      const v = r[c.key];
      const txt = c.fmt ? c.fmt(v) : (v === null || v === undefined || v === '' ? '—' : String(v));
      return `<td>${escapeHtml(txt)}</td>`;
    }).join('')}</tr>`).join('');
    return `<table class="data-tbl"><thead><tr>${th}</tr></thead><tbody>${tb}</tbody></table>`;
  }

  function renderChecklist() {
    const wrap = $('grpFileChecklist');
    if (!wrap) return;
    if (!groupFiles.length) {
      wrap.innerHTML = '<div class="empty-state" style="padding:12px">No hay grabaciones .xdf locales todavía.</div>';
      return;
    }
    wrap.replaceChildren();
    groupFiles.forEach(it => {
      const row = document.createElement('label');
      row.className = 'aoi-item';
      row.style.cursor = 'pointer';
      const checked = selectedFiles.has(it.file_name);
      row.innerHTML = `
        <span class="row" style="gap:7px;min-width:0;flex:1">
          <input type="checkbox" ${checked ? 'checked' : ''} style="width:auto">
          <span class="mono" style="font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${escapeHtml(it.file_name)}">${escapeHtml(it.file_name)}</span>
        </span>
      `;
      const cb = row.querySelector('input');
      cb.onchange = () => {
        if (cb.checked) selectedFiles.add(it.file_name);
        else selectedFiles.delete(it.file_name);
      };
      wrap.append(row);
    });
  }

  async function cargarGrabacionesGrupo() {
    try {
      const res = await (await api('api/lsl/recordings')).json();
      groupFiles = res.items || [];
      if (!selectedFiles.size && groupFiles.length) {
        groupFiles.forEach(it => selectedFiles.add(it.file_name));
      }
      renderChecklist();
    } catch (err) {
      setGrpStatus('Error cargando lista de grabaciones: ' + err.message, true);
    }
  }

  async function ejecutarAnalisisGrupal() {
    const fnames = [...selectedFiles];
    if (!fnames.length) {
      return setGrpStatus('Marca al menos una grabación .xdf en el panel lateral.', true);
    }
    const btn = $('grpRunBtn');
    btn.disabled = true;
    setGrpStatus(`Consolidando ${fnames.length} grabación(es) .xdf y calculando Grand Average ± SEM...`);
    try {
      const res = await (await api('api/group/analyze', 'POST', JSON.stringify({
        file_names: fnames,
        window_s: Number($('grpWinIn')?.value) || 2.0,
        step_s: Number($('grpStepIn')?.value) || 0.5,
      }))).json();
      lastGroupRes = res;

      $('grpEmpty').hidden = true;
      $('grpResultsWrap').hidden = false;
      if (res.csv_url) { $('grpCsvLink').href = res.csv_url; $('grpCsvLink').hidden = false; }
      if (res.excel_url) { $('grpXlsxLink').href = res.excel_url; $('grpXlsxLink').hidden = false; }

      renderGroupResults(res);
      const m = res.meta || {};
      setGrpStatus(`Consolidado: ${m.n_participants} participante(s) · ${m.commercial_ids?.length || 0} comercial(es) · ${res.master_rows_count} filas maestras.`);
    } catch (err) {
      setGrpStatus('Error en análisis grupal: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  function hexToRgba(hex, alpha) {
    const h = hex.replace('#', '');
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function renderGroupCharts() {
    if (!lastGroupRes || !window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const metricKey = $('grpMetricSel')?.value || 'faa_F4_F3';
    const gaMap = lastGroupRes.grand_average || {};
    const cids = Object.keys(gaMap);
    const traces = [];
    let metricLbl = metricKey;

    cids.forEach((cid, idx) => {
      const entry = gaMap[cid];
      const m = entry.metrics?.[metricKey];
      if (!m || !entry.times_s?.length) return;
      metricLbl = m.label || metricKey;
      const clr = SERIES_COLORS[idx % SERIES_COLORS.length];
      const xs = [];
      const ys = [];
      const yHi = [];
      const yLo = [];
      entry.times_s.forEach((tv, i) => {
        if (m.mean[i] !== null && m.mean[i] !== undefined) {
          xs.push(tv);
          ys.push(m.mean[i]);
          const sem = m.sem[i] || 0;
          yHi.push(m.mean[i] + sem);
          yLo.push(m.mean[i] - sem);
        }
      });
      if (!xs.length) return;
      // Banda ±SEM sombreada
      traces.push({
        x: [...xs, ...xs.slice().reverse()],
        y: [...yHi, ...yLo.slice().reverse()],
        fill: 'toself',
        fillcolor: hexToRgba(clr, 0.14),
        line: { width: 0 },
        hoverinfo: 'skip',
        showlegend: false,
      });
      traces.push({
        x: xs, y: ys,
        mode: 'lines+markers',
        name: `${cid} (N=${entry.n_participants})`,
        line: { color: clr, width: 2.3 },
        marker: { size: 4.5 },
      });
    });

    if (traces.length) {
      Plotly.newPlot('grpGrandAvgPlot', traces, {
        ...thPlot.base,
        height: 390,
        margin: { t: 24, b: 48, l: 64, r: 20 },
        xaxis: { title: 'Tiempo desde STIM_START (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: metricLbl, gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
        legend: { orientation: 'h', y: 1.12 },
      }, PLOT_CFG);
    } else {
      $('grpGrandAvgPlot').innerHTML = '<div class="empty-state">No hay valores válidos de esta métrica en los archivos seleccionados.</div>';
    }

    // Gráfico de barras comparativo por comercial (Media ± SEM)
    const sumKeyMap = {
      faa_F4_F3: 'faa_mean',
      engagement: 'engagement_mean',
      frontal_theta_rel_pct: 'theta_frontal_mean',
      scr_phasic_uS: 'scr_phasic_mean_uS',
    };
    const sk = sumKeyMap[metricKey] || 'engagement_mean';
    const ps = lastGroupRes.participant_summary || [];
    const barX = [];
    const barY = [];
    const barErr = [];
    cids.forEach(cid => {
      const vals = ps.filter(r => r.commercial_id === cid && r[sk] !== null && r[sk] !== undefined).map(r => Number(r[sk]));
      if (!vals.length) return;
      const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
      const sd = vals.length >= 2 ? Math.sqrt(vals.reduce((a, b) => a + (b - mean) ** 2, 0) / (vals.length - 1)) : 0;
      const sem = vals.length >= 2 ? sd / Math.sqrt(vals.length) : 0;
      barX.push(cid);
      barY.push(Number(mean.toFixed(4)));
      barErr.push(Number(sem.toFixed(4)));
    });
    if (barX.length) {
      Plotly.newPlot('grpBarPlot', [{
        type: 'bar',
        x: barX,
        y: barY,
        error_y: { type: 'data', array: barErr, visible: true },
        marker: { color: barX.map((_, i) => SERIES_COLORS[i % SERIES_COLORS.length]) },
      }], {
        ...thPlot.base,
        height: 310,
        margin: { t: 22, b: 56, l: 60, r: 16 },
        xaxis: { gridcolor: thPlot.gridcolor },
        yaxis: { title: metricLbl, gridcolor: thPlot.gridcolor, zeroline: true, zerolinecolor: thPlot.zerolinecolor },
      }, PLOT_CFG);
    } else {
      $('grpBarPlot').innerHTML = '<div class="empty-state">Sin promedios disponibles para esta métrica.</div>';
    }
  }

  function renderGroupResults(res) {
    const m = res.meta || {};
    const kpis = [
      { lbl: 'Participantes (N)', val: String(m.n_participants || 0) },
      { lbl: 'Archivos XDF', val: `${m.n_files_processed}/${m.n_files_requested}` },
      { lbl: 'Comerciales', val: String((m.commercial_ids || []).length) },
      { lbl: 'Filas Maestras', val: Number(res.master_rows_count || 0).toLocaleString() },
      { lbl: 'Tests A vs B', val: String((res.comparisons || []).length) },
    ];
    $('grpKpiStrip').innerHTML = kpis.map(k =>
      `<div class="kpi-card"><span>${escapeHtml(k.lbl)}</span><strong style="font-size:14px">${escapeHtml(k.val)}</strong></div>`
    ).join('');

    renderGroupCharts();

    $('grpStatsTableWrap').innerHTML = renderTbl([
      { key: 'comercial_a', label: 'Comercial A' },
      { key: 'comercial_b', label: 'Comercial B' },
      { key: 'metrica', label: 'Métrica' },
      { key: 'test', label: 'Prueba' },
      { key: 'mean_a', label: 'Media A' },
      { key: 'mean_b', label: 'Media B' },
      { key: 't_stat', label: 't' },
      { key: 'p_value', label: 'p-valor' },
      { key: 'cohens_d', label: "Cohen's d" },
      { key: 'sig', label: 'Sig.' },
    ], res.comparisons || []);

    $('grpPartTableWrap').innerHTML = renderTbl([
      { key: 'participant_id', label: 'Participante' },
      { key: 'age', label: 'Edad' },
      { key: 'sex', label: 'Sexo' },
      { key: 'commercial_id', label: 'Comercial' },
      { key: 'n_windows', label: 'Ventanas' },
      { key: 'faa_mean', label: 'FAA media' },
      { key: 'engagement_mean', label: 'Engagement' },
      { key: 'theta_frontal_mean', label: 'Theta Fr. (%)' },
      { key: 'scr_phasic_mean_uS', label: 'SCR (µS)' },
    ], res.participant_summary || []);
  }

  if ($('grpRefreshBtn')) $('grpRefreshBtn').onclick = cargarGrabacionesGrupo;
  if ($('grpSelectAllBtn')) $('grpSelectAllBtn').onclick = () => { groupFiles.forEach(f => selectedFiles.add(f.file_name)); renderChecklist(); };
  if ($('grpSelectNoneBtn')) $('grpSelectNoneBtn').onclick = () => { selectedFiles.clear(); renderChecklist(); };
  if ($('grpRunBtn')) $('grpRunBtn').onclick = ejecutarAnalisisGrupal;
  if ($('grpMetricSel')) $('grpMetricSel').onchange = renderGroupCharts;

  window.addEventListener('belap:themechange', () => {
    if (lastGroupRes && !$('view-group').hidden) renderGroupCharts();
  });

  window.Studio.onEnterGroup = () => {
    cargarGrabacionesGrupo();
    if (lastGroupRes) setTimeout(renderGroupCharts, 40);
  };
})();

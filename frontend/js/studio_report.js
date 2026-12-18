/* ==========================================================================
   studio_report.js — Estudio de Resultados en modo enfoque claro,
   gráficos Plotly clínicos (plotly_white), Biometría y Comparador A/B
   ========================================================================== */
(() => {
  const { $, api, switchView, escapeHtml, HeatmapRenderer, getPlotlyTheme } = window.Studio;
  const PLOT_CFG = { responsive: true, displaylogo: false };

  let currentReport = null;
  let reportBaseUrl = '';
  let activeMode = 'block';
  let activeBlockIdx = 0;
  let activeSubtab = 'heatmap';
  let selectedFixOrden = null;

  let replayPlaying = false;
  let replayRaf = null;
  let replayLastTs = 0;
  let replayCurSec = 0;

  const mainHm = new HeatmapRenderer($('studioHmCanvas'), {
    tooltipEl: $('hmTooltip'),
    onSelectFixation: f => {
      selectedFixOrden = f ? f.Orden : null;
      resaltarFilaFijacion(selectedFixOrden);
    },
  });
  const cmpHmA = new HeatmapRenderer($('cmpCanvasA'), { tooltipEl: $('hmTooltip') });
  const cmpHmB = new HeatmapRenderer($('cmpCanvasB'), { tooltipEl: $('hmTooltip') });

  function fmt(v, dec = 2, suf = '') {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
    return Number(v).toFixed(dec) + suf;
  }

  function qualityClass(cov) {
    const n = Number(cov);
    if (!Number.isFinite(n)) return '';
    return n >= 85 ? 'q-ok' : (n >= 65 ? 'q-warn' : 'q-bad');
  }

  function renderTable(columns, rows, opts = {}) {
    if (!rows || !rows.length) {
      return '<div class="empty-state" style="border:none">Sin registros disponibles en esta sección.</div>';
    }
    const headers = columns.map(c => `<th>${escapeHtml(c.label || c.key)}</th>`).join('');
    const body = rows.map((r, ri) => {
      const cls = [
        opts.clickable ? 'clickable' : '',
        opts.selectedKey && r[opts.selectedKey] === opts.selectedVal ? 'row-selected' : '',
      ].filter(Boolean).join(' ');
      const dataAttr = opts.rowAttr ? `data-row="${escapeHtml(r[opts.rowAttr])}"` : `data-idx="${ri}"`;
      const tds = columns.map(c => {
        const raw = r[c.key];
        const txt = c.fmt ? c.fmt(raw, r) : (raw === null || raw === undefined ? '—' : (typeof raw === 'number' && !Number.isInteger(raw) ? raw.toFixed(3) : String(raw)));
        const tdCls = c.cls ? ` class="${c.cls(raw, r)}"` : '';
        return `<td${tdCls}>${escapeHtml(txt)}</td>`;
      }).join('');
      return `<tr class="${cls}" ${dataAttr}>${tds}</tr>`;
    }).join('');
    return `<table class="data-tbl"><thead><tr>${headers}</tr></thead><tbody>${body}</tbody></table>`;
  }

  // ==================== APERTURA DE INFORME ====================
  async function abrirInformeEnEstudio(reportId, dataUrl, htmlUrl, excelUrl, pdfUrl) {
    const data = await (await api(dataUrl)).json();
    currentReport = data;
    reportBaseUrl = `informes/${reportId}/`;

    $('navStudio').disabled = false;
    $('studioTitle').textContent = data.titulo || 'Informe de análisis';
    $('studioSubtitle').textContent = data.subtitulo || `${(data.bloques || []).length} bloque(s)`;

    const pdfLink = $('stDownloadPdf');
    const resolvedPdf = pdfUrl || (data.archivos?.pdf ? reportBaseUrl + data.archivos.pdf : null);
    if (resolvedPdf) { pdfLink.href = resolvedPdf; pdfLink.hidden = false; }
    else { pdfLink.hidden = true; }

    const xlLink = $('stDownloadExcel');
    const resolvedXl = excelUrl || (data.archivos?.excel ? reportBaseUrl + data.archivos.excel : null);
    if (resolvedXl) { xlLink.href = resolvedXl; xlLink.hidden = false; }
    else { xlLink.hidden = true; }

    $('stOpenOffline').href = htmlUrl || (reportBaseUrl + (data.archivos?.html || 'index.html'));

    poblarSidebar();
    poblarSelectoresComparador();

    if (data.bloques && data.bloques.length) {
      activeSubtab = (data.tipo === 'xdf') ? 'temporal' : 'heatmap';
      seleccionarBloque(0);
    } else {
      mostrarResumenGeneral();
    }
    switchView('studio');
  }
  window.Studio.abrirInformeEnEstudio = abrirInformeEnEstudio;

  window.Studio.onEnterStudio = () => {
    if (activeMode === 'block' && currentReport?.bloques?.[activeBlockIdx]) {
      setTimeout(() => {
        mainHm.render();
        redimensionarGraficosVisibles();
      }, 40);
    }
  };

  $('toggleSidebarBtn').onclick = () => {
    $('studioSidebar').classList.toggle('collapsed');
    setTimeout(redimensionarGraficosVisibles, 220);
  };

  function poblarSidebar() {
    const nav = $('studioNavList');
    nav.replaceChildren();

    const lblGen = document.createElement('div');
    lblGen.className = 'sb-section-lbl';
    lblGen.textContent = 'Vistas generales';
    nav.append(lblGen);

    const btnOv = document.createElement('button');
    btnOv.type = 'button';
    btnOv.className = 'sb-item';
    btnOv.dataset.nav = 'overview';
    btnOv.innerHTML = '<span>Resumen ejecutivo</span>';
    btnOv.onclick = mostrarResumenGeneral;
    nav.append(btnOv);

    if ((currentReport.bloques || []).length >= 2) {
      const btnCmp = document.createElement('button');
      btnCmp.type = 'button';
      btnCmp.className = 'sb-item';
      btnCmp.dataset.nav = 'compare';
      btnCmp.innerHTML = '<span>Comparar A / B</span>';
      btnCmp.onclick = mostrarComparador;
      nav.append(btnCmp);
    }

    const lblBlk = document.createElement('div');
    lblBlk.className = 'sb-section-lbl';
    lblBlk.textContent = `Bloques analizados (${(currentReport.bloques || []).length})`;
    nav.append(lblBlk);

    (currentReport.bloques || []).forEach((b, i) => {
      const cov = b.resumen?.Cobertura_válida_pct;
      const qCls = qualityClass(cov);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'sb-item';
      btn.dataset.nav = 'block-' + i;
      btn.innerHTML = `
        <div style="min-width:0;overflow:hidden">
          <div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${i + 1}. ${escapeHtml(b.nombre)}</div>
          <span class="sb-item-meta">${fmt(b.resumen?.Duración_s, 1, 's')} · ${b.resumen?.Fijaciones ?? 0} fij · ${fmt(cov, 0, '%')}</span>
        </div>
        <span class="${qCls}"><span class="q-dot" style="margin:0"></span></span>
      `;
      btn.onclick = () => seleccionarBloque(i);
      nav.append(btn);
    });
  }

  function marcarNavActivo(key) {
    $('studioNavList').querySelectorAll('.sb-item').forEach(b => {
      b.classList.toggle('active', b.dataset.nav === key);
    });
  }

  // ==================== VISTA A: RESUMEN EJECUTIVO ====================
  function mostrarResumenGeneral() {
    detenerReplay();
    activeMode = 'overview';
    marcarNavActivo('overview');
    $('studioOverviewPane').hidden = false;
    $('studioBlockPane').hidden = true;
    $('studioComparePane').hidden = true;
    $('activeBlockTitle').textContent = 'Resumen ejecutivo · ' + (currentReport.titulo || '');
    $('activeBlockMeta').textContent = currentReport.subtitulo || '';
    $('studioHeaderActions').innerHTML = '';

    const insights = (currentReport.interpretacion || []).map(l => `<li>${escapeHtml(l)}</li>`).join('');
    const colsTot = currentReport.totales?.length ? Object.keys(currentReport.totales[0]).map(k => ({ key: k })) : [];
    const colsParp = currentReport.parpadeos_totales?.length ? Object.keys(currentReport.parpadeos_totales[0]).map(k => ({ key: k })) : [];

    $('studioOverviewPane').innerHTML = `
      <div class="card" style="margin-bottom:14px">
        <div class="card-head"><h3>Síntesis analítica automática</h3></div>
        <ul class="insight-list">${insights || '<li>Sin conclusiones generadas.</li>'}</ul>
      </div>
      <div class="card" style="margin-bottom:14px">
        <div class="card-head"><h3>Tabla comparativa de bloques</h3></div>
        <div class="table-wrap">${renderTable(colsTot, currentReport.totales)}</div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Resumen global de parpadeos</h3></div>
        <div class="table-wrap">${renderTable(colsParp, currentReport.parpadeos_totales)}</div>
      </div>
    `;
  }

  // ==================== VISTA B: ANÁLISIS FOCALIZADO DE BLOQUE ====================
  function seleccionarBloque(idx) {
    detenerReplay();
    activeMode = 'block';
    activeBlockIdx = idx;
    selectedFixOrden = null;
    marcarNavActivo('block-' + idx);
    $('studioOverviewPane').hidden = true;
    $('studioBlockPane').hidden = false;
    $('studioComparePane').hidden = true;

    const b = currentReport.bloques[idx];
    const r = b.resumen || {};
    const v = b.vista || {};

    $('activeBlockTitle').textContent = b.nombre;
    const recTxt = v.recortado ? `Enfoque recortado (${v.vis_w}×${v.vis_h} px)` : `Escena completa (${v.vis_w}×${v.vis_h} px)`;
    $('activeBlockMeta').textContent = `${recTxt} · Frames ${r.Frame_Inicio}–${r.Frame_Fin} · ${fmt(r.Duración_s, 2, ' s')} · I-VT ${r.Modo_IVT || ''}`;

    const hdr = $('studioHeaderActions');
    hdr.replaceChildren();
    if (currentReport.bloques.length > 1) {
      const prev = document.createElement('button');
      prev.type = 'button'; prev.className = 'btn-sm'; prev.textContent = 'Anterior';
      prev.disabled = idx === 0;
      prev.onclick = () => seleccionarBloque(idx - 1);
      const next = document.createElement('button');
      next.type = 'button'; next.className = 'btn-sm'; next.textContent = 'Siguiente';
      next.disabled = idx >= currentReport.bloques.length - 1;
      next.onclick = () => seleccionarBloque(idx + 1);
      hdr.append(prev, next);
    }

    const covCls = qualityClass(r.Cobertura_válida_pct);
    const kpis = [
      { lbl: 'Duración', val: fmt(r.Duración_s, 2, ' s') },
      { lbl: 'Cobertura válida', val: fmt(r.Cobertura_válida_pct, 1, '%'), cls: covCls },
      { lbl: 'Fijaciones', val: String(r.Fijaciones ?? 0) },
      { lbl: 'Dur. media fij.', val: fmt(r.Dur_media_fij_ms, 0, ' ms') },
      { lbl: 'Parpadeos', val: `${r.Parpadeos ?? 0} (${fmt(r.Parpadeos_por_min, 1)}/m)` },
      { lbl: 'Pupila media', val: fmt(r.Pupila_media_mm, 2, ' mm') },
      { lbl: 'Vel. cabeza', val: fmt(r.Giro_medio_deg_s, 1, ' °/s') },
    ];
    $('blockKpiStrip').innerHTML = kpis.map(k =>
      `<div class="kpi-card ${k.cls || ''}"><span>${k.lbl}</span><strong>${escapeHtml(k.val)}</strong></div>`
    ).join('');

    mainHm.setBlock(b, reportBaseUrl);
    $('downloadServerPngBtn').href = reportBaseUrl + (v.mapa_png_url || '');
    resetearReplay();

    poblarTablasBloque(b);
    cambiarSubtabBloque(activeSubtab);
  }

  function poblarTablasBloque(b) {
    const colsAoi = [
      { key: 'Área' }, { key: 'Mirada_s', label: 'Mirada (s)', fmt: v => fmt(v, 2) },
      { key: 'Bloque_pct', label: '% Bloque', fmt: v => fmt(v, 1, '%') },
      { key: 'TTFF_mirada_s', label: 'TTFF (s)', fmt: v => fmt(v, 2) },
      { key: 'Fijaciones' }, { key: 'Dur_media_fij_ms', label: 'Dur. Fij (ms)', fmt: v => fmt(v, 0) },
      { key: 'Visitas' }, { key: 'Revisitas' }, { key: 'Parpadeos' },
      { key: 'Pupila_mm', label: 'Pupila (mm)', fmt: v => fmt(v, 2) },
      { key: 'Dilatación_Bloque_pct', label: 'Dil. Blq (%)', fmt: v => fmt(v, 1) },
      { key: 'Vel_Cabeza_deg_s', label: 'Cabeza (°/s)', fmt: v => fmt(v, 1) },
    ];
    if (b.areas?.length) {
      Object.keys(b.areas[0]).forEach(k => {
        if (k.startsWith('XDF_')) {
          colsAoi.push({ key: k, label: k.replace(/^XDF_/, 'XDF: '), fmt: v => fmt(v, 3) });
        }
      });
    }
    $('aoiTableWrap').innerHTML = renderTable(colsAoi, b.areas);

    const tr = b.transiciones || { columns: [], rows: [] };
    $('transTableWrap').innerHTML = tr.columns.length
      ? renderTable(tr.columns.map(c => ({ key: c })), tr.rows)
      : '<div class="empty-state" style="border:none">Se requieren al menos dos áreas con fijaciones consecutivas distintas.</div>';

    const colsFix = [
      { key: 'Orden', label: '#' }, { key: 'Inicio_s', label: 'Inicio (s)', fmt: v => fmt(v, 3) },
      { key: 'Duración_s', label: 'Duración (s)', fmt: v => fmt(v, 3) },
      { key: 'Área' }, { key: 'X_px', label: 'X (px)', fmt: v => fmt(v, 0) },
      { key: 'Y_px', label: 'Y (px)', fmt: v => fmt(v, 0) },
      { key: 'Pupila_mm', label: 'Pupila (mm)', fmt: v => fmt(v, 2) },
      { key: 'Profundidad_3D_mm', label: 'Z 3D (mm)', fmt: v => fmt(v, 0) },
    ];
    $('fixTableWrap').innerHTML = renderTable(colsFix, b.fijaciones, { clickable: true, rowAttr: 'Orden' });
    $('fixTableWrap').querySelectorAll('tbody tr').forEach(row => {
      row.onclick = () => {
        const ord = Number(row.dataset.row);
        selectedFixOrden = ord;
        resaltarFilaFijacion(ord);
        mainHm.selectFixation(ord);
        cambiarSubtabBloque('heatmap');
      };
    });

    const colsBlinkSum = Object.keys(b.resumen_parpadeos || {}).map(k => ({ key: k }));
    $('blinkSummaryWrap').innerHTML = renderTable(colsBlinkSum, b.resumen_parpadeos ? [b.resumen_parpadeos] : []);
    const colsBlink = [
      { key: 'ID_Parpadeo', label: '#' }, { key: 'Inicio_s', label: 'Inicio (s)', fmt: v => fmt(v, 3) },
      { key: 'Fin_s', label: 'Fin (s)', fmt: v => fmt(v, 3) },
      { key: 'Duración_ms', label: 'Duración (ms)', fmt: v => fmt(v, 1) },
      { key: 'Área_asociada', label: 'Área asociada' },
    ];
    $('blinkTableWrap').innerHTML = renderTable(colsBlink, b.parpadeos);

    const qRows = Object.entries(b.resumen || {}).map(([k, v]) => ({ Indicador: k, Valor: v }));
    $('qualityTableWrap').innerHTML = renderTable([{ key: 'Indicador' }, { key: 'Valor' }], qRows);
    const colsEv = b.eventos?.length ? Object.keys(b.eventos[0]).map(k => ({ key: k })) : [];
    $('eventsTableWrap').innerHTML = renderTable(colsEv, b.eventos);
  }

  function resaltarFilaFijacion(orden) {
    $('fixTableWrap').querySelectorAll('tbody tr').forEach(tr => {
      tr.classList.toggle('row-selected', Number(tr.dataset.row) === orden);
    });
  }

  function cambiarSubtabBloque(sub) {
    activeSubtab = sub;
    $('blockSubtabs').querySelectorAll('button').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.sub === sub);
    });
    document.querySelectorAll('.sub-pane').forEach(p => {
      p.hidden = (p.id !== 'sub-' + sub);
    });
    const b = currentReport?.bloques?.[activeBlockIdx];
    if (!b) return;
    if (sub === 'heatmap') mainHm.render();
    else if (sub === 'sennsmetrics') renderSennsMetrics(b);
    else if (sub === 'aoi') renderAoiChart(b);
    else if (sub === 'transitions') renderTransitionsChart(b);
    else if (sub === 'temporal') renderTemporalChart(b);
  }

  // ==================== MÉTRICAS OBJETIVAS E ÍNDICES EXPLORATORIOS ====================
  function renderSennsMetrics(b) {
    const sm = b.sennsmetrics;
    const grid = $('smGaugeGrid');
    const notice = $('smScientificNotice');
    const objWrap = $('smObjTableWrap');
    if (!sm || !sm.resumen) {
      if (notice) notice.textContent = 'Sin datos fisiológicos en este bloque.';
      if (objWrap) objWrap.innerHTML = '';
      grid.innerHTML = '<div class="empty-state">Este informe no incluye indicadores fisiológicos calculados.</div>';
      return;
    }
    const r = sm.resumen;
    $('smSourcesBadge').textContent = 'Fuentes: ' + (r.fuentes || []).join(' + ');
    if (notice) {
      notice.textContent = r.aviso_cientifico || 'Índices exploratorios normalizados intra-bloque (no constituyen biomarcadores clínicos validados).';
    }

    // Tabla de métricas fisiológicas objetivas (con unidades físicas)
    const objRows = Object.entries(sm.metricas_objetivas || {}).map(([k, v]) => ({
      Metrica: k,
      Valor: v === null || v === undefined ? '—' : String(v),
    }));
    if (objWrap) {
      objWrap.innerHTML = renderTable([
        { key: 'Metrica', label: 'Variable fisiológica objetiva' },
        { key: 'Valor', label: 'Valor medido' },
      ], objRows);
    }

    const cards = [
      { lbl: 'Activación (Expl.)', raw: r.arousal, val: r.arousal != null ? fmt(r.arousal, 1) : 'Sin sensor', pct: r.arousal, color: '#dc2626', hint: 'Solo EDA/Ring y/o pupila' },
      { lbl: 'Valencia FAA (Expl.)', raw: r.valence, val: r.valence != null ? `${r.valence >= 0 ? '+' : ''}${fmt(r.valence, 1)}` : 'Requiere EEG bilateral', pct: r.valence != null ? (Number(r.valence) + 100) / 2 : 0, color: (r.valence ?? 0) >= 0 ? '#15803d' : '#dc2626', hint: 'Basado en par real F4-F3 / Fp2-Fp1' },
      { lbl: 'Ratio Beta/(α+θ) (Expl.)', raw: r.engagement, val: r.engagement != null ? fmt(r.engagement, 1) : 'Requiere EEG', pct: r.engagement, color: '#0077b6', hint: 'Solo EEG (Pope et al.)' },
      { lbl: 'Carga θ/α + Pupila (Expl.)', raw: r.workload, val: r.workload != null ? fmt(r.workload, 1) : 'Sin sensor', pct: r.workload, color: '#d97706', hint: 'EEG y/o dilatación pupilar' },
      { lbl: 'Índice Theta (Expl.)', raw: r.memorization, val: r.memorization != null ? fmt(r.memorization, 1) : 'Requiere EEG', pct: r.memorization, color: '#7c3aed', hint: 'Solo EEG' },
      { lbl: 'Picos Activación (Expl.)', raw: r.impact, val: r.impact != null ? fmt(r.impact, 1) : 'Sin sensor', pct: r.impact, color: '#be185d', hint: 'Variación fásica sobre mediana' },
    ];
    grid.innerHTML = cards.map(c => `
      <div class="bio-card">
        <div class="bio-card-lbl">${c.lbl}</div>
        <div class="bio-card-val" style="color:${c.raw != null ? c.color : 'var(--muted)'};font-size:${c.raw != null ? '22px' : '15px'}">${escapeHtml(c.val)}</div>
        <div class="bio-bar-track"><div class="bio-bar-fill" style="width:${c.raw != null ? Math.max(4, Math.min(100, Number(c.pct) || 0)) : 0}%;background:${c.color}"></div></div>
        <div class="muted" style="font-size:11px;margin-top:6px">${c.hint}</div>
      </div>
    `).join('');

    const colsSm = [
      { key: 'Área' }, { key: 'Mirada_s', label: 'Mirada (s)', fmt: v => fmt(v, 2) },
      { key: 'Arousal', label: 'Activación', fmt: v => fmt(v, 1) },
      { key: 'Valence', label: 'Valencia', fmt: v => v != null ? ((v >= 0 ? '+' : '') + fmt(v, 1)) : '—' },
      { key: 'Engagement', label: 'Implicación', fmt: v => fmt(v, 1) },
      { key: 'Workload', label: 'Carga Cog.', fmt: v => fmt(v, 1) },
      { key: 'Memorization', label: 'Theta', fmt: v => fmt(v, 1) },
    ];
    $('smAoiTableWrap').innerHTML = renderTable(colsSm, sm.por_aoi);

    if (!window.Plotly) return;

    const pts = [];
    if (sm.por_aoi?.length) {
      sm.por_aoi.forEach(a => {
        if (a.Valence != null && a.Arousal != null) {
          pts.push({ x: a.Valence, y: a.Arousal, name: a.Área, size: Math.max(14, Math.min(34, 12 + a.Mirada_s * 5)) });
        }
      });
    } else if (r.valence != null && r.arousal != null) {
      pts.push({ x: r.valence, y: r.arousal, name: b.nombre, size: 22 });
    }
    const thPlot = getPlotlyTheme();
    if (pts.length) {
      Plotly.newPlot('smCircumplexPlot', [{
        type: 'scatter', mode: 'markers+text',
        x: pts.map(p => p.x), y: pts.map(p => p.y), text: pts.map(p => p.name),
        textposition: 'top center', textfont: { color: thPlot.textcolor, size: 11 },
        marker: {
          size: pts.map(p => p.size),
          color: pts.map(p => p.y),
          colorscale: [[0, '#0077b6'], [0.5, '#d97706'], [1, '#dc2626']],
          line: { color: thPlot.isDark ? '#141B24' : '#ffffff', width: 2 },
        },
        hovertemplate: '<b>%{text}</b><br>Valencia: %{x:.1f}<br>Activación: %{y:.1f}<extra></extra>',
      }], {
        ...thPlot.base,
        height: 325, margin: { t: 20, b: 46, l: 55, r: 20 },
        xaxis: { title: 'Valencia FAA exploratoria (−100 · +100)', range: [-100, 100], zeroline: true, zerolinecolor: thPlot.zerolinecolor, gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Activación exploratoria (0–100)', range: [0, 100], gridcolor: thPlot.gridcolor },
        shapes: [{ type: 'line', x0: -100, x1: 100, y0: 50, y1: 50, line: { color: thPlot.zerolinecolor, dash: 'dot', width: 1.3 } }],
      }, PLOT_CFG);
    } else {
      $('smCircumplexPlot').innerHTML = '<div class="empty-state">Requiere EEG frontal bilateral + EDA/Pupila simultáneos para graficar Valencia × Activación.</div>';
    }

    const tp = sm.temporal || {};
    const tempTraces = [];
    if (tp.arousal?.length) tempTraces.push({ x: tp.s, y: tp.arousal, mode: 'lines', name: 'Activación', line: { color: '#dc2626', width: 2 } });
    if (tp.engagement?.length) tempTraces.push({ x: tp.s, y: tp.engagement, mode: 'lines', name: 'Ratio Beta/(α+θ)', line: { color: '#0077b6', width: 2 } });
    if (tp.workload?.length) tempTraces.push({ x: tp.s, y: tp.workload, mode: 'lines', name: 'Carga θ/α + Pupila', line: { color: '#d97706', width: 1.8 } });
    if (tp.memorization?.length) tempTraces.push({ x: tp.s, y: tp.memorization, mode: 'lines', name: 'Índice Theta', line: { color: '#7c3aed', width: 1.8 } });
    if (tempTraces.length) {
      Plotly.newPlot('smTemporalPlot', tempTraces, {
        ...thPlot.base,
        height: 325, margin: { t: 24, b: 46, l: 50, r: 16 },
        xaxis: { title: 'Tiempo del bloque (s)', gridcolor: thPlot.gridcolor },
        yaxis: { title: 'Índice exploratorio (0–100)', range: [0, 100], gridcolor: thPlot.gridcolor },
        legend: { orientation: 'h', y: 1.12 },
      }, PLOT_CFG);
    } else {
      $('smTemporalPlot').innerHTML = '<div class="empty-state">Sin series fisiológicas suficientes para evolución temporal.</div>';
    }
  }

  $('blockSubtabs').querySelectorAll('button').forEach(btn => {
    btn.onclick = () => cambiarSubtabBloque(btn.dataset.sub);
  });

  function redimensionarGraficosVisibles() {
    if (!window.Plotly) return;
    document.querySelectorAll('.sub-pane:not([hidden]) .js-plotly-plot').forEach(el => {
      try { Plotly.Plots.resize(el); } catch {}
    });
  }
  window.addEventListener('resize', redimensionarGraficosVisibles);

  // ==================== GRÁFICOS PLOTLY CLÍNICOS (THEME-AWARE) ====================
  function renderAoiChart(b) {
    if (!window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const areas = b.areas || [];
    const figData = [{
      type: 'bar', orientation: 'h',
      x: areas.map(a => a.Mirada_s),
      y: areas.map(a => a.Área),
      text: areas.map(a => `${fmt(a.Mirada_s, 2, ' s')} (${fmt(a.Bloque_pct, 1, '%')})`),
      textposition: 'auto',
      marker: { color: areas.map(a => a.Área === 'Fuera de apartados' ? '#94a3b8' : '#0077b6') },
    }];
    Plotly.newPlot('aoiBarPlot', figData, {
      ...thPlot.base,
      height: Math.max(260, 48 * areas.length + 90),
      margin: { t: 20, b: 44, l: 150, r: 30 },
      xaxis: { title: 'Tiempo de mirada (s)', gridcolor: thPlot.gridcolor },
      yaxis: { automargin: true },
    }, PLOT_CFG);
  }

  function renderTransitionsChart(b) {
    if (!window.Plotly) return;
    const thPlot = getPlotlyTheme();
    const tr = b.transiciones;
    const div = $('transPlot');
    if (!tr || !tr.columns || tr.columns.length < 2 || !tr.rows.length) {
      div.innerHTML = ''; div.style.minHeight = '0px'; return;
    }
    div.style.minHeight = '300px';
    const destCols = tr.columns.slice(1);
    const origs = tr.rows.map(r => r[tr.columns[0]]);
    const z = tr.rows.map(r => destCols.map(c => Number(r[c] || 0)));
    Plotly.newPlot(div, [{
      type: 'heatmap', z, x: destCols, y: origs, colorscale: 'Blues',
      text: z.map(row => row.map(v => String(v))),
      texttemplate: '%{text}',
      hovertemplate: 'Origen: %{y}<br>Destino: %{x}<br>Saltos: <b>%{z}</b><extra></extra>',
    }], {
      ...thPlot.base,
      height: Math.max(300, 56 * origs.length + 120),
      margin: { t: 24, b: 60, l: 130, r: 30 },
      xaxis: { title: 'AOI Destino' }, yaxis: { title: 'AOI Origen', autorange: 'reversed' },
    }, PLOT_CFG);
  }

  function renderTemporalChart(b) {
    if (!window.Plotly) return;
    const tp = b.temporal || {};
    const parp = b.parpadeos || [];
    const xdfList = tp.xdf_streams || [];
    const hasGaze = !!(tp.gaze_s?.length);
    const traces = [];
    const panels = [];

    if (hasGaze) {
      panels.push({ title: 'Pupila (mm)' });
      const pIdx = panels.length;
      traces.push(
        { x: tp.gaze_s, y: tp.pup_izq, mode: 'lines', name: 'Pupila Izq', line: { color: '#2563eb', width: 1.4 }, yIdx: pIdx },
        { x: tp.gaze_s, y: tp.pup_der, mode: 'lines', name: 'Pupila Der', line: { color: '#ea580c', width: 1.4 }, yIdx: pIdx },
        { x: tp.gaze_s, y: tp.pup_med, mode: 'lines', name: 'Pupila Media', line: { color: '#0077b6', width: 1.8 }, yIdx: pIdx },
      );
      if (parp.length) {
        const yRef = Number(b.resumen?.Pupila_media_mm) || 3.2;
        traces.push({
          x: parp.map(p => p.Inicio_s), y: parp.map(() => yRef),
          mode: 'markers', name: 'Parpadeos',
          marker: { color: '#dc2626', size: 9, symbol: 'x' },
          text: parp.map(p => `Parpadeo #${p.ID_Parpadeo} (${p.Duración_ms} ms) · ${p.Área_asociada}`),
          hovertemplate: '%{x:.2f} s · %{text}<extra></extra>',
          yIdx: pIdx,
        });
      }
      panels.push({ title: 'AOI' });
      traces.push({ x: tp.gaze_s, y: tp.area, mode: 'markers', name: 'Área vista', marker: { color: '#15803d', size: 3.5 }, yIdx: panels.length });

      if (tp.imu_s?.length) {
        panels.push({ title: 'Cabeza °/s' });
        traces.push({ x: tp.imu_s, y: tp.giro, mode: 'lines', name: 'Cabeza (°/s)', line: { color: '#d97706', width: 1.5 }, yIdx: panels.length });
      }
    }

    const xdfColors = ['#0077b6', '#7c3aed', '#0f766e', '#dc2626', '#d97706', '#2563eb'];
    xdfList.forEach((xs, xi) => {
      panels.push({ title: xs.name.slice(0, 22) });
      traces.push({
        x: xs.s, y: xs.y, mode: 'lines', name: xs.name,
        line: { color: xdfColors[xi % xdfColors.length], width: 1.5 },
        yIdx: panels.length,
      });
    });

    if (tp.ev_s?.length) {
      panels.push({ title: 'Eventos', hideTicks: true });
      traces.push({
        x: tp.ev_s, y: tp.ev_s.map(() => 1), text: tp.ev_lbl,
        mode: 'markers', name: 'Eventos / Markers',
        marker: { color: '#d97706', size: 9, symbol: 'diamond' },
        hovertemplate: '%{x:.2f} s · %{text}<extra></extra>',
        yIdx: panels.length,
      });
    }

    const thPlot = getPlotlyTheme();
    const nRows = Math.max(1, panels.length);
    const gap = 0.045;
    const hEach = (1.0 - gap * (nRows - 1)) / nRows;
    const layout = {
      ...thPlot.base,
      height: Math.max(360, nRows * 175 + 90),
      margin: { t: 36, b: 48, l: 100, r: 24 },
      legend: { orientation: 'h', y: 1.04 },
      xaxis: { title: 'Segundos desde el inicio del bloque', gridcolor: thPlot.gridcolor, anchor: nRows === 1 ? 'y' : ('y' + nRows) },
    };

    panels.forEach((p, idx) => {
      const rowNum = idx + 1;
      const top = 1.0 - idx * (hEach + gap);
      const bot = Math.max(0, top - hEach);
      const yKey = rowNum === 1 ? 'yaxis' : ('yaxis' + rowNum);
      layout[yKey] = {
        title: p.title,
        domain: [bot, top],
        gridcolor: thPlot.gridcolor,
        showticklabels: !p.hideTicks,
      };
    });

    const finalTraces = traces.map(t => {
      const yAxisName = t.yIdx === 1 ? 'y' : ('y' + t.yIdx);
      const copy = { ...t, xaxis: 'x', yaxis: yAxisName };
      delete copy.yIdx;
      return copy;
    });

    const plotDiv = $('temporalPlot');
    Plotly.newPlot(plotDiv, finalTraces, layout, PLOT_CFG);

    plotDiv.on('plotly_click', evData => {
      if (!evData?.points?.length) return;
      const tClick = Number(evData.points[0].x);
      const fixs = b.vista?.fijaciones_vis || [];
      if (!fixs.length || !Number.isFinite(tClick)) return;
      let best = fixs[0], bestDist = Infinity;
      for (const f of fixs) {
        const d = Math.abs(Number(f.Inicio_s) - tClick);
        if (d < bestDist) { bestDist = d; best = f; }
      }
      selectedFixOrden = best.Orden;
      mainHm.selectFixation(best.Orden);
      resaltarFilaFijacion(best.Orden);
      $('temporalHint').textContent = `Instante ${tClick.toFixed(2)} s → Fijación #${best.Orden} (${best.Área}) resaltada en el mapa de calor.`;
    });
  }

  // ==================== CONTROLES EN VIVO DEL MAPA DE CALOR Y REPLAY ====================
  $('hmOpacity').oninput = e => {
    const v = Number(e.target.value);
    $('hmOpacityVal').textContent = v + '%';
    mainHm.updateConfig({ opacity: v / 100 });
  };
  $('hmSigma').oninput = e => {
    const v = Number(e.target.value) / 10;
    $('hmSigmaVal').textContent = v.toFixed(1);
    mainHm.updateConfig({ sigma: v });
  };
  $('hmPalette').onchange = e => mainHm.updateConfig({ palette: e.target.value });

  [
    ['lyrHeat', 'showHeat'], ['lyrPath', 'showPath'], ['lyrFix', 'showFix'],
    ['lyrNums', 'showNums'], ['lyrAoi', 'showAoi'], ['lyrLabels', 'showLabels'],
  ].forEach(([id, prop]) => {
    $(id).onchange = e => mainHm.updateConfig({ [prop]: e.target.checked });
  });

  $('exportCanvasPngBtn').onclick = () => {
    const b = currentReport?.bloques?.[activeBlockIdx];
    const slug = (b?.slug || 'bloque').replace(/[^\w-]/g, '_');
    mainHm.exportPng(`mapa_neurolab_${slug}.png`);
  };

  function detenerReplay() {
    replayPlaying = false;
    if (replayRaf) cancelAnimationFrame(replayRaf);
    replayRaf = null;
    $('replayPlayBtn').textContent = 'Reproducir ruta';
  }

  function resetearReplay() {
    detenerReplay();
    replayCurSec = 0;
    $('replayScrub').value = 1000;
    $('replayTimeLbl').textContent = 'Completo';
    mainHm.setReplayTime(null);
  }

  function tickReplay(ts) {
    if (!replayPlaying) return;
    const b = currentReport?.bloques?.[activeBlockIdx];
    if (!b) return detenerReplay();
    const dur = Math.max(0.2, Number(b.resumen?.Duración_s) || 1);
    const dt = Math.min(0.1, (ts - replayLastTs) / 1000) * (Number($('replaySpeed').value) || 1);
    replayLastTs = ts;
    replayCurSec += dt;
    if (replayCurSec >= dur) {
      replayCurSec = dur;
      $('replayScrub').value = 1000;
      $('replayTimeLbl').textContent = `${dur.toFixed(2)} s`;
      mainHm.setReplayTime(dur);
      detenerReplay();
      return;
    }
    $('replayScrub').value = Math.round((replayCurSec / dur) * 1000);
    $('replayTimeLbl').textContent = `${replayCurSec.toFixed(2)} / ${dur.toFixed(1)} s`;
    mainHm.setReplayTime(replayCurSec);
    replayRaf = requestAnimationFrame(tickReplay);
  }

  $('replayPlayBtn').onclick = () => {
    if (replayPlaying) { detenerReplay(); return; }
    const b = currentReport?.bloques?.[activeBlockIdx];
    if (!b) return;
    const dur = Math.max(0.2, Number(b.resumen?.Duración_s) || 1);
    if (Number($('replayScrub').value) >= 995) replayCurSec = 0;
    else replayCurSec = (Number($('replayScrub').value) / 1000) * dur;
    replayPlaying = true;
    replayLastTs = performance.now();
    $('replayPlayBtn').textContent = 'Pausar';
    replayRaf = requestAnimationFrame(tickReplay);
  };
  $('replayResetBtn').onclick = resetearReplay;
  $('replayScrub').oninput = e => {
    detenerReplay();
    const b = currentReport?.bloques?.[activeBlockIdx];
    if (!b) return;
    const val = Number(e.target.value);
    if (val >= 1000) return resetearReplay();
    const dur = Math.max(0.2, Number(b.resumen?.Duración_s) || 1);
    replayCurSec = (val / 1000) * dur;
    $('replayTimeLbl').textContent = `${replayCurSec.toFixed(2)} / ${dur.toFixed(1)} s`;
    mainHm.setReplayTime(replayCurSec);
  };

  // ==================== VISTA C: COMPARADOR A/B ====================
  function poblarSelectoresComparador() {
    const selA = $('cmpSelectA'), selB = $('cmpSelectB');
    selA.replaceChildren(); selB.replaceChildren();
    (currentReport.bloques || []).forEach((b, i) => {
      selA.add(new Option(`${i + 1}. ${b.nombre}`, String(i)));
      selB.add(new Option(`${i + 1}. ${b.nombre}`, String(i)));
    });
    if ((currentReport.bloques || []).length >= 2) {
      selA.value = '0';
      selB.value = '1';
    }
  }

  function mostrarComparador() {
    detenerReplay();
    activeMode = 'compare';
    marcarNavActivo('compare');
    $('studioOverviewPane').hidden = true;
    $('studioBlockPane').hidden = true;
    $('studioComparePane').hidden = false;
    $('activeBlockTitle').textContent = 'Comparador A / B lado a lado';
    $('activeBlockMeta').textContent = 'Compara dos bloques o participantes con capas sincronizadas y deltas de métricas';
    $('studioHeaderActions').innerHTML = '';
    actualizarComparador();
  }

  function actualizarComparador() {
    const blqs = currentReport?.bloques || [];
    if (blqs.length < 2) return;
    const bA = blqs[Number($('cmpSelectA').value) || 0];
    const bB = blqs[Number($('cmpSelectB').value) || 1];
    if (!bA || !bB) return;

    const cfg = {
      showHeat: $('cmpLyrHeat').checked,
      showPath: $('cmpLyrPath').checked,
      showFix: $('cmpLyrPath').checked,
      showNums: false,
      showAoi: $('cmpLyrAoi').checked,
      showLabels: $('cmpLyrAoi').checked,
      palette: $('cmpPalette').value,
    };

    $('cmpTitleA').textContent = 'A · ' + bA.nombre;
    $('cmpMetaA').textContent = `${fmt(bA.resumen?.Duración_s, 2, 's')} · ${bA.resumen?.Fijaciones ?? 0} fij · ${fmt(bA.resumen?.Cobertura_válida_pct, 1, '%')}`;
    $('cmpTitleB').textContent = 'B · ' + bB.nombre;
    $('cmpMetaB').textContent = `${fmt(bB.resumen?.Duración_s, 2, 's')} · ${bB.resumen?.Fijaciones ?? 0} fij · ${fmt(bB.resumen?.Cobertura_válida_pct, 1, '%')}`;

    cmpHmA.setBlock(bA, reportBaseUrl);
    cmpHmA.updateConfig(cfg);
    cmpHmB.setBlock(bB, reportBaseUrl);
    cmpHmB.updateConfig(cfg);

    const metricas = [
      ['Duración (s)', 'Duración_s', 2],
      ['Cobertura válida (%)', 'Cobertura_válida_pct', 1],
      ['Fijaciones', 'Fijaciones', 0],
      ['Duración media fijación (ms)', 'Dur_media_fij_ms', 0],
      ['Sacadas', 'Sacadas', 0],
      ['Recorrido visual (px)', 'Recorrido_visual_px', 0],
      ['Parpadeos', 'Parpadeos', 0],
      ['Tasa parpadeos (/min)', 'Parpadeos_por_min', 1],
      ['Pupila media (mm)', 'Pupila_media_mm', 2],
      ['Velocidad cabeza (°/s)', 'Giro_medio_deg_s', 1],
    ];
    const rowsM = metricas.map(([lbl, key, dec]) => {
      const va = bA.resumen?.[key], vb = bB.resumen?.[key];
      const d = (va != null && vb != null) ? (Number(vb) - Number(va)) : null;
      return {
        Indicador: lbl,
        A: va != null ? Number(va).toFixed(dec) : '—',
        B: vb != null ? Number(vb).toFixed(dec) : '—',
        Delta: d != null ? ((d > 0 ? '+' : '') + d.toFixed(dec)) : '—',
        _d: d,
      };
    });
    $('cmpMetricsWrap').innerHTML = renderTable([
      { key: 'Indicador' },
      { key: 'A', label: 'A: ' + bA.nombre },
      { key: 'B', label: 'B: ' + bB.nombre },
      { key: 'Delta', label: 'Diferencia (B − A)', cls: (_, r) => r._d > 0 ? 'delta-pos' : (r._d < 0 ? 'delta-neg' : '') },
    ], rowsM);

    const mapA = new Map((bA.areas || []).map(a => [a.Área, a]));
    const mapB = new Map((bB.areas || []).map(a => [a.Área, a]));
    const allNames = [...new Set([...mapA.keys(), ...mapB.keys()])];
    const rowsAoi = allNames.map(nom => {
      const a = mapA.get(nom), b = mapB.get(nom);
      const sA = a ? Number(a.Mirada_s) : 0, sB = b ? Number(b.Mirada_s) : 0;
      const pA = a ? Number(a.Bloque_pct) : 0, pB = b ? Number(b.Bloque_pct) : 0;
      const d = sB - sA;
      return {
        Área: nom,
        A_s: `${sA.toFixed(2)} s (${pA.toFixed(1)}%)`,
        B_s: `${sB.toFixed(2)} s (${pB.toFixed(1)}%)`,
        Delta_s: (d > 0 ? '+' : '') + d.toFixed(2) + ' s',
        _d: d,
      };
    });
    $('cmpAoiWrap').innerHTML = renderTable([
      { key: 'Área' },
      { key: 'A_s', label: 'Mirada A' },
      { key: 'B_s', label: 'Mirada B' },
      { key: 'Delta_s', label: 'Δ Tiempo (B − A)', cls: (_, r) => r._d > 0 ? 'delta-pos' : (r._d < 0 ? 'delta-neg' : '') },
    ], rowsAoi);
  }

  ['cmpSelectA', 'cmpSelectB', 'cmpLyrHeat', 'cmpLyrPath', 'cmpLyrAoi', 'cmpPalette'].forEach(id => {
    $(id).onchange = actualizarComparador;
  });
})();

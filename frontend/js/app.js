/* ==========================================================================
   app.js — Estado global, navegación desktop, carga multimodal, proyectos e historial
   ========================================================================== */
window.Studio = window.Studio || {};

const $ = id => document.getElementById(id);

const AppState = {
  files: { gaze: null, video: null, imu: null, events: null, participant: null, recording: null, xdf: null },
  activeSid: null,
  sensorsDirty: true,
  xdfSummary: null,
  metaInfo: null,
  gazePreview: null,
  eventosPreview: [],
  bloques: [],
  editingBlockIdx: -1,
  areas: [],       // { nombre, tipo: 'rect'|'poly', x1, y1, x2, y2, puntos? }
  roiCrop: null,   // { x1, y1, x2, y2 } | null
  selectedArea: -1,
  foto: null,
  refTime: null,
  refFrame: 0,
  videoUrl: null,
  dirty: false,
  currentView: 'devices',
};
window.Studio.state = AppState;
window.Studio.$ = $;

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, m => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[m]));
}
window.Studio.escapeHtml = escapeHtml;

function setStatus(msg, isErr = false) {
  const el = $('status');
  if (el) {
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }
  const cEl = $('captureStatus');
  if (cEl) {
    cEl.hidden = !msg;
    cEl.textContent = msg;
    cEl.classList.toggle('err', isErr);
  }
}
window.Studio.setStatus = setStatus;

async function api(path, method = 'GET', body = null) {
  const r = await fetch(path, { method, body });
  if (!r.ok) throw Error((await r.text()).slice(0, 500) || ('Error HTTP ' + r.status));
  return r;
}
window.Studio.api = api;

// Keep-alive heartbeat so the local desktop backend never exits prematurely on browser handoff
(() => {
  const ping = () => fetch('api/client/ping', { method: 'POST', keepalive: true }).catch(() => {});
  ping();
  setInterval(ping, 2500);
  const bye = () => {
    try {
      if (navigator.sendBeacon) navigator.sendBeacon('api/client/bye', '{}');
    } catch {}
  };
  window.addEventListener('pagehide', bye);
  window.addEventListener('beforeunload', bye);
})();

// ==================== NAVEGACIÓN PRINCIPAL ====================
const ALL_VIEWS = ['devices', 'checking', 'recorder', 'experiments', 'eeg', 'ring', 'prep', 'capture', 'studio', 'batch', 'studies', 'settings'];
const VIEW_TITLES = {
  devices: ['1. Dispositivos y Estudio', 'Configuración de equipos Bitbrain (15 modelos), Tobii Pro, Bluetooth y simulador'],
  checking: ['2. Verificación de Sensores', 'Calidad de señal en tiempo real (5 niveles) · Osciloscopio clínico · Filtros visuales'],
  recorder: ['3. Grabación XDF y Gestor de Datos', 'Adquisición sincronizada LSL · Marcadores · Exportación XDF / EDF+ / CSV'],
  experiments: ['4. Diseñador de Experimentos', 'Protocolos, estímulos sincronizados (VSync) y escalas SAM'],
  eeg: ['Análisis EEG (Preprocesamiento · PSD · ERP)', 'Filtros 0.1–30 Hz · Calidad canales · PSD global/condición · ERP N200/P300'],
  ring: ['Análisis Bitbrain Ring (EDA · BVP · ACC)', '32 SPS · Descomposición SCL/SCR · Pulso BVP/HR · Artefactos ±4G'],
  prep: ['Carga y Sincronización Multimodal', 'Tobii Pro Spark (TSV/CSV) · Tobii Pro Glasses 3 · Archivos XDF'],
  capture: ['Recorte ROI y Áreas de Interés (AOI)', 'Fotogramas precisos · Marco ROI · Rectángulos y polígonos'],
  studio: ['Resultados, Mapas de Calor y Métricas', 'Enfoque limpio · Scanpath Replay · Comparador A/B'],
  batch: ['Procesamiento por Lotes', 'Múltiples sesiones de participantes Tobii'],
  studies: ['Estudios, Participantes y Sesiones BELAP', 'Repositorio SQLite · Trazabilidad · Exportación CSV (R / SPSS / JASP)'],
  settings: ['Configuración Global', 'Frecuencia de red (50/60 Hz) · Formato CSV-Full/Lite · Atajos de marcadores'],
};

function switchView(viewName) {
  if (!ALL_VIEWS.includes(viewName)) return;
  AppState.currentView = viewName;
  ALL_VIEWS.forEach(v => {
    const el = $('view-' + v);
    if (el) el.hidden = (v !== viewName);
  });
  document.querySelectorAll('.nav-item[data-view]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });
  const [title, pill] = VIEW_TITLES[viewName] || ['BELAP NeuroLab Desktop', ''];
  if ($('topbarTitle')) $('topbarTitle').textContent = title;
  if ($('topbarPill')) $('topbarPill').textContent = pill;

  if (viewName === 'devices' && window.Studio.onEnterDevices) window.Studio.onEnterDevices();
  if (viewName === 'checking' && window.Studio.onEnterChecking) window.Studio.onEnterChecking();
  if (viewName === 'recorder' && window.Studio.onEnterRecorder) window.Studio.onEnterRecorder();
  if (viewName === 'experiments' && window.Studio.onEnterExperiments) window.Studio.onEnterExperiments();
  if (viewName === 'eeg' && window.Studio.onEnterEeg) window.Studio.onEnterEeg();
  if (viewName === 'ring' && window.Studio.onEnterRing) window.Studio.onEnterRing();
  if (viewName === 'capture' && window.Studio.onEnterCapture) window.Studio.onEnterCapture();
  if (viewName === 'studio' && window.Studio.onEnterStudio) window.Studio.onEnterStudio();
  if (viewName === 'studies' && window.Studio.onEnterStudies) window.Studio.onEnterStudies();
}
window.Studio.switchView = switchView;

document.querySelectorAll('.nav-item[data-view]').forEach(btn => {
  btn.addEventListener('click', () => {
    if (btn.disabled) return;
    switchView(btn.dataset.view);
  });
});

if ($('toggleRailBtn')) {
  $('toggleRailBtn').onclick = () => {
    $('leftRail').classList.toggle('compact');
    setTimeout(() => window.dispatchEvent(new Event('resize')), 180);
  };
}

$('goCaptureBtn').onclick = () => switchView('capture');

// ==================== PARÁMETROS CIENTÍFICOS EYE-TRACKING ====================
function getFPS() { return Math.max(1, Number($('fpsInput').value) || 25); }
window.Studio.getFPS = getFPS;

function leerParametros() {
  const params = ['vel', 'minimo', 'salto', 'origen'].map(k => $(k).valueAsNumber);
  if (!params.every(Number.isFinite) || params.slice(0, 3).some(x => x <= 0)) {
    throw Error('Revisa los parámetros numéricos en los ajustes avanzados.');
  }
  return { params, modo_ivt: $('ivtMode').value, fps: getFPS() };
}
window.Studio.leerParametros = leerParametros;

$('ivtMode').onchange = () => {
  if ($('ivtMode').value === 'angular') {
    $('velLabel').textContent = 'Velocidad máx. (°/s)';
    if (Number($('vel').value) > 150) $('vel').value = 30;
  } else {
    $('velLabel').textContent = 'Velocidad máx. (px/s)';
    if (Number($('vel').value) < 100) $('vel').value = 350;
  }
};

// ==================== CLASIFICACIÓN Y CARGA MULTIMODAL ====================
function clasificarArchivo(file) {
  const raw = file.name.toLowerCase();
  if (/\.(xdf|xdfz)$/i.test(raw)) return 'xdf';
  if (/\.(tsv|csv)$/i.test(raw)) return 'gaze';
  const base = raw.replace(/\.(jsonl\.gz|jsonl|gz|json)$/i, '');
  if (base === 'gazedata') return 'gaze';
  if (base === 'imudata') return 'imu';
  if (base === 'eventdata') return 'events';
  if (base === 'participant') return 'participant';
  if (raw === 'recording.g3' || base === 'recording') return 'recording';
  if (/\.(mp4|webm|mov|m4v)$/i.test(raw) || (file.type && file.type.startsWith('video/'))) return 'video';
  return null;
}
window.Studio.clasificarArchivo = clasificarArchivo;

function actualizarBadges() {
  const f = AppState.files;
  $('b-gaze').classList.toggle('ok', !!f.gaze);
  $('b-video').classList.toggle('ok', !!f.video);
  $('b-imu').classList.toggle('ok', !!f.imu);
  $('b-events').classList.toggle('ok', !!f.events);
  $('b-meta').classList.toggle('ok', !!(f.participant || f.recording));
  $('b-xdf').classList.toggle('ok', !!(f.xdf || AppState.xdfSummary));
  const ready = $('sessionReadyBadge');
  if (f.gaze) {
    ready.textContent = (f.xdf || AppState.xdfSummary) ? 'Tobii + XDF' : (f.video ? 'Sesión completa' : 'Solo sensores');
    ready.className = 'badge ok';
  } else if (f.xdf || AppState.xdfSummary) {
    ready.textContent = 'XDF listo';
    ready.className = 'badge ok';
  } else {
    ready.textContent = 'Sin datos';
    ready.className = 'badge';
  }
}

async function asegurarSesion() {
  if (!AppState.activeSid) {
    AppState.activeSid = await (await api('sesion', 'POST', '')).text();
  }
  return AppState.activeSid;
}

async function subirSensoresASesion() {
  if (!AppState.files.gaze) throw Error('Carga al menos el archivo gazedata.');
  if (AppState.activeSid && !AppState.sensorsDirty) return AppState.activeSid;
  const sid = await asegurarSesion();
  const mapa = [
    ['gaze', 'gazedata'], ['imu', 'imudata'], ['events', 'eventdata'],
    ['participant', 'participant'], ['recording', 'recording.g3'],
  ];
  for (const [k, nombre] of mapa) {
    if (AppState.files[k]) await api(sid + '/' + nombre, 'PUT', AppState.files[k]);
  }
  if (AppState.files.xdf) {
    await fetch(sid + '/xdfdata', {
      method: 'PUT',
      headers: { 'X-File-Name': AppState.files.xdf.name },
      body: AppState.files.xdf,
    });
  }
  AppState.sensorsDirty = false;
  return sid;
}
window.Studio.subirSensoresASesion = subirSensoresASesion;

function onXdfLoaded(summary, sync) {
  AppState.xdfSummary = summary;
  actualizarBadges();
  const names = (summary.streams || []).map(s => `${s.name} (${s.type})`).join(', ');
  $('xdfSummaryText').textContent = `${summary.file_name} · ${summary.duration_s} s · ${summary.streams.length} streams: ${names}`;
  $('analyzeXdfOnlyBtn').hidden = false;
  $('xdfSyncRow').hidden = false;
  $('xdfOffsetInput').value = sync ? Number(sync.offset_s || 0) : 0;
  $('xdfSyncDetail').textContent = sync ? sync.detalle : 'Sincronizado por inicio común.';
}
window.Studio.onXdfLoaded = onXdfLoaded;

async function subirYPrevisualizarXdf(file) {
  try {
    setStatus(`Cargando archivo XDF '${file.name}'...`);
    AppState.files.xdf = file;
    const sid = await asegurarSesion();
    const putRes = await fetch(sid + '/xdfdata', {
      method: 'PUT',
      headers: { 'X-File-Name': file.name },
      body: file,
    });
    if (!putRes.ok) throw Error(await putRes.text());
    const data = await (await api(sid + '/xdf-preview', 'POST', '')).json();
    onXdfLoaded(data.summary, data.sync);
    setStatus(`XDF '${file.name}' cargado (${data.summary.streams.length} streams).`);
  } catch (err) {
    setStatus('Error leyendo XDF: ' + err.message, true);
  }
}

async function subirYPrevisualizar() {
  try {
    setStatus('Leyendo sensores Tobii Pro Glasses 3 y evaluando calidad de señal...');
    const sid = await subirSensoresASesion();
    const data = await (await api(sid + '/preview', 'POST', '')).json();
    AppState.metaInfo = data.meta;
    AppState.gazePreview = data.gaze;
    AppState.eventosPreview = data.eventos || [];

    if (data.meta.fps_meta) $('fpsInput').value = data.meta.fps_meta;
    if (data.meta.origen_sugerido > 0 && Number($('origen').value) === 0) {
      $('origen').value = data.meta.origen_sugerido;
    }

    $('metaEmpty').hidden = true;
    $('metaCard').hidden = false;
    $('m-part').textContent = data.meta.participante || data.meta.grabacion || 'Sin nombre';
    $('m-hz').textContent = (data.meta.hz ? data.meta.hz + ' Hz' : '—') + ' · ' + data.meta.muestras.toLocaleString();
    $('m-parp').textContent = `${data.meta.parpadeos_globales} (${data.meta.tasa_parpadeos_global}/min)`;

    const q = Number(data.meta.calidad_global_pct || 0);
    const qb = $('qualityBanner');
    qb.classList.remove('q-ok', 'q-warn', 'q-bad');
    if (q >= 85) { qb.classList.add('q-ok'); $('qualityText').textContent = 'Calidad excelente'; }
    else if (q >= 65) { qb.classList.add('q-warn'); $('qualityText').textContent = 'Calidad aceptable'; }
    else { qb.classList.add('q-bad'); $('qualityText').textContent = 'Calidad baja (revisar calibración)'; }
    $('qualityPct').textContent = q.toFixed(1) + '% válida';

    const ce = data.meta.conteo_eventos || {};
    $('cntExp').textContent = ce.experimento || 0;
    $('cntTtl').textContent = ce.ttl || 0;
    $('cntSys').textContent = ce.sistema || 0;
    if ((ce.experimento || 0) === 0 && (ce.ttl || 0) > 0) $('fltTtl').checked = true;
    $('autoBlocks').hidden = AppState.eventosPreview.length === 0;

    if (window.Studio.onPreviewLoaded) window.Studio.onPreviewLoaded(data.meta);
    setStatus('Sesión lista. Continúa a Recorte ROI y AOIs o ejecuta el análisis rápido.');
  } catch (e) {
    setStatus('Error leyendo sensores: ' + e.message, true);
  }
}

async function ingerirArchivos(fileList) {
  let cambioSensores = false, cambioVideo = false, archivoXdf = null;
  for (const f of fileList) {
    const k = clasificarArchivo(f);
    if (!k) continue;
    AppState.files[k] = f;
    if (k === 'video') cambioVideo = true;
    else if (k === 'xdf') archivoXdf = f;
    else cambioSensores = true;
  }
  actualizarBadges();
  if (cambioVideo && AppState.files.video && window.Studio.cargarVideo) {
    window.Studio.cargarVideo(AppState.files.video);
  }
  if (cambioSensores && AppState.files.gaze) {
    AppState.sensorsDirty = true;
    await subirYPrevisualizar();
  }
  if (archivoXdf) {
    await subirYPrevisualizarXdf(archivoXdf);
  }
}

async function leerEntradasDrop(items) {
  const out = [];
  async function caminar(entry) {
    if (entry.isFile) {
      await new Promise(res => entry.file(f => { out.push(f); res(); }, () => res()));
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      await new Promise(res => {
        const leer = () => reader.readEntries(async entries => {
          if (!entries.length) return res();
          for (const e of entries) await caminar(e);
          leer();
        }, () => res());
        leer();
      });
    }
  }
  const entries = [...items].map(it => it.webkitGetAsEntry && it.webkitGetAsEntry()).filter(Boolean);
  for (const e of entries) await caminar(e);
  return out;
}

const dz = $('dropzone');
dz.ondragover = e => { e.preventDefault(); dz.classList.add('over'); };
dz.ondragleave = () => dz.classList.remove('over');
dz.ondrop = async e => {
  e.preventDefault(); dz.classList.remove('over');
  const files = e.dataTransfer.items ? await leerEntradasDrop(e.dataTransfer.items) : [...e.dataTransfer.files];
  if (files.length) ingerirArchivos(files);
};
$('pickFolderBtn').onclick = e => { e.stopPropagation(); $('folderInput').click(); };
$('pickFilesBtn').onclick = e => { e.stopPropagation(); $('multiInput').click(); };
$('folderInput').onchange = e => ingerirArchivos([...e.target.files]);
$('multiInput').onchange = e => ingerirArchivos([...e.target.files]);
$('pickXdfBtn').onclick = () => $('xdfFileInput').click();
$('xdfFileInput').onchange = e => {
  const f = e.target.files[0];
  if (f) subirYPrevisualizarXdf(f);
  e.target.value = '';
};
$('analyzeXdfOnlyBtn').onclick = async () => {
  const btn = $('analyzeXdfOnlyBtn');
  btn.disabled = true;
  try {
    if (!AppState.activeSid) throw Error('Carga primero un archivo .xdf.');
    setStatus('Analizando streams XDF y preparando vista de resultados...');
    const res = await (await api(AppState.activeSid + '/xdf-analyze', 'POST', '')).json();
    setStatus('Análisis XDF completado.');
    await window.Studio.abrirInformeEnEstudio(res.report_id, res.data_url, res.url, res.excel, res.pdf);
  } catch (err) {
    setStatus('Error analizando XDF: ' + err.message, true);
  } finally { btn.disabled = false; }
};

[['gaze', 'gaze'], ['videoFile', 'video'], ['imu', 'imu'], ['events', 'events']].forEach(([id, k]) => {
  $(id).onchange = async () => {
    const f = $(id).files[0]; if (!f) return;
    AppState.files[k] = f; actualizarBadges();
    if (k === 'video' && window.Studio.cargarVideo) window.Studio.cargarVideo(f);
    else if (AppState.files.gaze) { AppState.sensorsDirty = true; await subirYPrevisualizar(); }
  };
});

// ==================== GUARDAR Y CARGAR PROYECTO (.JSON) ====================
$('saveProjectBtn').onclick = () => {
  try {
    const { params, modo_ivt, fps } = leerParametros();
    const proyecto = {
      formato: 'neurolab_desktop_project',
      version: 4,
      guardado: new Date().toISOString(),
      parametros: { vel: params[0], minimo: params[1], salto: params[2], origen: params[3], modo_ivt, fps },
      recorte_actual: AppState.roiCrop,
      areas_actuales: AppState.areas,
      recortar_aoi: $('cropToAoi').checked,
      filtrar_metricas_recorte: $('filterMetricsToCrop').checked,
      bloques: AppState.bloques.map(b => ({
        nombre: b.nombre, frame_inicio: b.frame_inicio, frame_fin: b.frame_fin,
        fps: b.fps, t_ini: b.t_ini, t_fin: b.t_fin,
        recorte: b.recorte || null,
        recortar_aoi: b.recortar_aoi !== false,
        filtrar_metricas_recorte: !!b.filtrar_metricas_recorte,
        apartados: b.apartados || [],
      })),
    };
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(proyecto, null, 2)], { type: 'application/json' }));
    a.download = 'proyecto_neurolab.json';
    a.click();
    setStatus('Proyecto guardado (proyecto_neurolab.json).');
  } catch (e) { setStatus(e.message, true); }
};

$('loadProjectBtn').onclick = () => $('loadProjectInput').click();
$('loadProjectInput').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try {
    const pr = JSON.parse(await f.text());
    if (pr.parametros) {
      if (pr.parametros.modo_ivt) { $('ivtMode').value = pr.parametros.modo_ivt; $('ivtMode').onchange(); }
      if (pr.parametros.vel != null) $('vel').value = pr.parametros.vel;
      if (pr.parametros.minimo != null) $('minimo').value = pr.parametros.minimo;
      if (pr.parametros.salto != null) $('salto').value = pr.parametros.salto;
      if (pr.parametros.origen != null) $('origen').value = pr.parametros.origen;
      if (pr.parametros.fps != null) $('fpsInput').value = pr.parametros.fps;
    }
    if (typeof pr.recortar_aoi === 'boolean') $('cropToAoi').checked = pr.recortar_aoi;
    if (typeof pr.filtrar_metricas_recorte === 'boolean') $('filterMetricsToCrop').checked = pr.filtrar_metricas_recorte;
    AppState.roiCrop = pr.recorte_actual || null;
    AppState.areas = Array.isArray(pr.areas_actuales) ? pr.areas_actuales : [];
    AppState.bloques = Array.isArray(pr.bloques) ? pr.bloques : [];
    AppState.editingBlockIdx = -1;
    if (window.Studio.syncEditorFromState) window.Studio.syncEditorFromState();
    setStatus(`Proyecto cargado (${AppState.bloques.length} bloque(s) y ${AppState.areas.length} AOI).`);
  } catch (err) {
    setStatus('No se pudo leer el proyecto: ' + err.message, true);
  }
  e.target.value = '';
};

// ==================== HISTORIAL DE INFORMES ====================
async function cargarHistorial() {
  const list = $('historyList');
  list.innerHTML = '<p class="muted">Buscando informes guardados...</p>';
  try {
    const res = await (await api('api/historial')).json();
    const items = res.items || [];
    if (!items.length) {
      list.innerHTML = '<div class="empty-state">Todavía no hay informes guardados en esta carpeta de datos.</div>';
      return;
    }
    list.replaceChildren();
    items.forEach(it => {
      const card = document.createElement('div');
      card.className = 'hist-card';
      const tipoBadge = it.tipo === 'lote' ? '<span class="badge warn">LOTE</span>' : '<span class="badge ok">INDIVIDUAL</span>';
      card.innerHTML = `
        <div class="row" style="justify-content:space-between">
          <strong style="font-size:13px">${escapeHtml(it.titulo)}</strong>
          ${tipoBadge}
        </div>
        <div class="muted">${escapeHtml(it.creado)} · ${it.bloques} bloque(s)${it.subtitulo ? ' · ' + escapeHtml(it.subtitulo) : ''}</div>
      `;
      const actions = document.createElement('div');
      actions.className = 'row';
      if (it.tiene_studio && it.data_url) {
        const openBtn = document.createElement('button');
        openBtn.type = 'button';
        openBtn.className = 'btn-sm btn-primary';
        openBtn.textContent = 'Abrir informe';
        openBtn.onclick = () => {
          $('historyDrawerBackdrop').hidden = true;
          window.Studio.abrirInformeEnEstudio(it.id, it.data_url, it.html, it.excel, it.pdf);
        };
        actions.append(openBtn);
      } else {
        const openHtml = document.createElement('a');
        openHtml.className = 'btn btn-sm';
        openHtml.href = it.html;
        openHtml.target = '_blank';
        openHtml.textContent = 'Abrir HTML';
        actions.append(openHtml);
      }
      if (it.pdf) {
        const aPdf = document.createElement('a');
        aPdf.className = 'btn btn-sm';
        aPdf.href = it.pdf;
        aPdf.download = '';
        aPdf.textContent = 'PDF';
        actions.append(aPdf);
      }
      if (it.excel) {
        const aXl = document.createElement('a');
        aXl.className = 'btn btn-sm';
        aXl.href = it.excel;
        aXl.download = '';
        aXl.textContent = 'Excel';
        actions.append(aXl);
      }
      card.append(actions);
      list.append(card);
    });
  } catch (err) {
    list.innerHTML = `<p class="muted" style="color:var(--danger)">Error cargando historial: ${escapeHtml(err.message)}</p>`;
  }
}

$('openHistoryBtn').onclick = () => { $('historyDrawerBackdrop').hidden = false; cargarHistorial(); };
$('closeHistoryBtn').onclick = () => { $('historyDrawerBackdrop').hidden = true; };
$('refreshHistoryBtn').onclick = cargarHistorial;
$('historyDrawerBackdrop').onclick = e => {
  if (e.target === $('historyDrawerBackdrop')) $('historyDrawerBackdrop').hidden = true;
};

// Inicialización al cargar todos los módulos
window.addEventListener('DOMContentLoaded', () => {
  switchView('devices');
});

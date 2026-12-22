/* ==========================================================================
   core.js — Núcleo de estado, navegación clínica limpia y heartbeat BELAP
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
  areas: [],
  roiCrop: null,
  selectedArea: -1,
  foto: null,
  refTime: null,
  refFrame: 0,
  videoUrl: null,
  dirty: false,
  currentView: 'devices',
  step3Tab: 'live',
  analysisTab: 'manager',
};
window.Studio.state = AppState;
window.Studio.$ = $;

document.addEventListener('DOMContentLoaded', () => {
  try { window.lucide?.createIcons?.(); } catch {}
});

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, m => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[m]));
}
window.Studio.escapeHtml = escapeHtml;

function showToast(msg, type = 'info', durationMs = 3600) {
  if (!msg) return;
  let host = document.getElementById('belapToastHost');
  if (!host) {
    host = document.createElement('div');
    host.id = 'belapToastHost';
    host.className = 'belap-toast-container';
    document.body.appendChild(host);
  }
  const el = document.createElement('div');
  el.className = `belap-toast ${type}`;
  el.textContent = String(msg);
  host.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transition = 'opacity 160ms ease';
    setTimeout(() => el.remove(), 170);
  }, durationMs);
}
window.Studio.toast = showToast;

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
  if (isErr && msg) showToast(msg, 'err', 4500);
}
window.Studio.setStatus = setStatus;

async function api(path, method = 'GET', body = null) {
  const r = await fetch(path, { method, body });
  if (!r.ok) throw Error((await r.text()).slice(0, 500) || ('Error HTTP ' + r.status));
  return r;
}
window.Studio.api = api;

// Keep-alive heartbeat para mantener el motor local sincronizado con la ventana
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

// ==================== GESTIÓN DE TEMA CLARO / OSCURO (CLARO POR DEFECTO) ====================
function getPlotlyTheme() {
  const isDark = (document.documentElement.getAttribute('data-theme') || 'light') === 'dark';
  return {
    isDark,
    gridcolor: isDark ? '#253244' : '#e2e8f0',
    zerolinecolor: isDark ? '#475569' : '#94a3b8',
    textcolor: isDark ? '#E2E8F0' : '#0f172a',
    mutedcolor: isDark ? '#94A3B8' : '#64748b',
    annotBg: isDark ? 'rgba(20, 27, 36, 0.90)' : 'rgba(255, 255, 255, 0.88)',
    base: {
      template: isDark ? 'plotly_dark' : 'plotly_white',
      paper_bgcolor: isDark ? '#141B24' : '#ffffff',
      plot_bgcolor: isDark ? '#0F151E' : '#fafbfc',
      font: {
        family: '"Segoe UI", system-ui, sans-serif',
        color: isDark ? '#E2E8F0' : '#0f172a',
        size: 12,
      },
    },
  };
}
window.Studio.getPlotlyTheme = getPlotlyTheme;

function applyTheme(theme, persist = false) {
  const th = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', th);
  try { localStorage.setItem('belap_theme', th); } catch {}
  const btn = $('themeToggleBtn');
  if (btn) btn.title = th === 'dark' ? 'Cambiar a Tema Claro' : 'Cambiar a Tema Oscuro';
  if ($('themeIconMoon')) $('themeIconMoon').hidden = (th === 'dark');
  if ($('themeIconSun')) $('themeIconSun').hidden = (th !== 'dark');
  const sel = $('cfgThemeSel');
  if (sel) sel.value = th;
  window.dispatchEvent(new CustomEvent('belap:themechange', { detail: { theme: th } }));
  if (persist) {
    api('api/hal/config', 'POST', JSON.stringify({ theme: th })).catch(() => {});
  }
}
window.Studio.applyTheme = applyTheme;

function updateGlobalSimBanner(simList) {
  const list = Array.isArray(simList) ? simList : [];
  const banner = $('globalSimBanner');
  const detail = $('globalSimDetail');
  if (!banner) return;
  banner.hidden = list.length === 0;
  if (detail) {
    detail.textContent = list.length
      ? '· ' + list.map(s => `${s.display_name || s.device_type} (${s.name})`).join(' · ')
      : '';
  }
}
window.Studio.updateGlobalSimBanner = updateGlobalSimBanner;

if ($('themeToggleBtn')) {
  $('themeToggleBtn').onclick = () => {
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    applyTheme(cur === 'dark' ? 'light' : 'dark', true);
  };
}

// ==================== NAVEGACIÓN CLÍNICA DE ESCRITORIO ====================
const TOP_VIEWS = ['devices', 'checking', 'recorder', 'analysis', 'settings', 'simulator'];
const STEP3_SUBVIEWS = {
  live: 'subview-rec-live',
  experiments: 'view-experiments',
};

const ANALYSIS_SUBVIEWS = {
  manager: 'subview-manager',
  eeg: 'view-eeg',
  ring: 'view-ring',
  prep: 'view-prep',
  capture: 'view-capture',
  studio: 'view-studio',
  group: 'view-group',
  batch: 'view-batch',
  studies: 'view-studies',
};

function switchStep3Tab(tabName) {
  if (!STEP3_SUBVIEWS[tabName]) tabName = 'live';
  AppState.step3Tab = tabName;

  Object.entries(STEP3_SUBVIEWS).forEach(([key, domId]) => {
    const el = $(domId);
    if (el) el.hidden = (key !== tabName);
  });

  document.querySelectorAll('#step3Subtabs button[data-s3tab]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.s3tab === tabName);
  });

  if (tabName === 'live' && window.Studio.onEnterRecorder) window.Studio.onEnterRecorder();
  if (tabName === 'experiments' && window.Studio.onEnterExperiments) window.Studio.onEnterExperiments();
}
window.Studio.switchStep3Tab = switchStep3Tab;

function switchAnalysisTab(tabName) {
  if (!ANALYSIS_SUBVIEWS[tabName]) tabName = 'manager';
  AppState.analysisTab = tabName;

  Object.entries(ANALYSIS_SUBVIEWS).forEach(([key, domId]) => {
    const el = $(domId);
    if (el) el.hidden = (key !== tabName);
  });

  document.querySelectorAll('#analysisSubtabs button[data-atab]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.atab === tabName);
  });

  if (tabName === 'manager' && window.Studio.cargarGrabaciones) window.Studio.cargarGrabaciones();
  if (tabName === 'eeg' && window.Studio.onEnterEeg) window.Studio.onEnterEeg();
  if (tabName === 'ring' && window.Studio.onEnterRing) window.Studio.onEnterRing();
  if (tabName === 'capture' && window.Studio.onEnterCapture) window.Studio.onEnterCapture();
  if (tabName === 'studio' && window.Studio.onEnterStudio) window.Studio.onEnterStudio();
  if (tabName === 'group' && window.Studio.onEnterGroup) window.Studio.onEnterGroup();
  if (tabName === 'studies' && window.Studio.onEnterStudies) window.Studio.onEnterStudies();
}
window.Studio.switchAnalysisTab = switchAnalysisTab;

function switchView(viewName) {
  if (viewName === 'experiments') {
    switchView('recorder');
    switchStep3Tab('experiments');
    return;
  }
  if (ANALYSIS_SUBVIEWS[viewName]) {
    switchView('analysis');
    switchAnalysisTab(viewName);
    return;
  }
  if (!TOP_VIEWS.includes(viewName)) return;

  AppState.currentView = viewName;
  TOP_VIEWS.forEach(v => {
    const el = $('view-' + v);
    if (el) el.hidden = (v !== viewName);
  });

  document.querySelectorAll('#topNavPills .nav-pill[data-view]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });

  if (viewName === 'devices' && window.Studio.onEnterDevices) window.Studio.onEnterDevices();
  if (viewName === 'checking' && window.Studio.onEnterChecking) window.Studio.onEnterChecking();
  if (viewName === 'recorder') switchStep3Tab(AppState.step3Tab || 'live');
  if (viewName === 'analysis') switchAnalysisTab(AppState.analysisTab || 'manager');
  if (viewName === 'settings' && window.Studio.onEnterSettings) window.Studio.onEnterSettings();
  if (viewName === 'simulator' && window.Studio.onEnterSimulator) window.Studio.onEnterSimulator();
}
window.Studio.switchView = switchView;

document.querySelectorAll('#topNavPills .nav-pill[data-view]').forEach(btn => {
  btn.addEventListener('click', () => switchView(btn.dataset.view));
});

document.querySelectorAll('#step3Subtabs button[data-s3tab]').forEach(btn => {
  btn.addEventListener('click', () => switchStep3Tab(btn.dataset.s3tab));
});

document.querySelectorAll('#analysisSubtabs button[data-atab]').forEach(btn => {
  btn.addEventListener('click', () => {
    if (!btn.disabled) switchAnalysisTab(btn.dataset.atab);
  });
});

if ($('goCaptureBtn')) $('goCaptureBtn').onclick = () => switchView('capture');

// ==================== PARÁMETROS CIENTÍFICOS EYE-TRACKING ====================
function getFPS() { return Math.max(1, Number($('fpsInput')?.value) || 25); }
window.Studio.getFPS = getFPS;

function leerParametros() {
  const params = ['vel', 'minimo', 'salto', 'origen'].map(k => $(k).valueAsNumber);
  if (!params.every(Number.isFinite) || params.slice(0, 3).some(x => x <= 0)) {
    throw Error('Revisa los parámetros numéricos en los ajustes avanzados.');
  }
  return {
    params,
    modo_ivt: $('ivtModo').value,
    ancho: Math.max(1, Math.round($('resAncho').valueAsNumber || 1920)),
    alto: Math.max(1, Math.round($('resAlto').valueAsNumber || 1080)),
  };
}
window.Studio.leerParametros = leerParametros;

function actualizarBotonesCaptura() {
  const listo = !!(AppState.files.gaze && AppState.files.video);
  const gBtn = $('goCaptureBtn');
  if (gBtn) gBtn.disabled = !listo;
  if ($('fpsHint')) $('fpsHint').textContent = `1 frame = ${(1000 / getFPS()).toFixed(1)} ms`;
  if ($('b-gaze')) $('b-gaze').classList.toggle('ok', !!AppState.files.gaze);
  if ($('b-video')) $('b-video').classList.toggle('ok', !!AppState.files.video);
  if ($('b-imu')) $('b-imu').classList.toggle('ok', !!AppState.files.imu);
  if ($('b-events')) $('b-events').classList.toggle('ok', !!AppState.files.events);
  if ($('b-meta')) $('b-meta').classList.toggle('ok', !!(AppState.files.participant || AppState.files.recording));
  if ($('b-xdf')) $('b-xdf').classList.toggle('ok', !!AppState.files.xdf);
  if ($('analyzeXdfOnlyBtn')) $('analyzeXdfOnlyBtn').hidden = !AppState.files.xdf;
}
window.Studio.actualizarBotonesCaptura = actualizarBotonesCaptura;

// ==================== CARGA DE ARCHIVOS TOBII G3 / SPARK + XDF ====================
const NOMBRE_MAP = {
  gazedata: 'gaze', gaze: 'gaze',
  imudata: 'imu', imu: 'imu',
  eventdata: 'events', events: 'events',
  participant: 'participant',
  'recording.g3': 'recording',
};

function clasificarArchivos(lista) {
  let cambio = false;
  for (const f of lista) {
    const low = f.name.toLowerCase();
    if (low.endsWith('.mp4') || low.includes('scenevideo')) {
      if (AppState.videoUrl) URL.revokeObjectURL(AppState.videoUrl);
      AppState.files.video = f;
      AppState.videoUrl = URL.createObjectURL(f);
      AppState.foto = null;
      AppState.refTime = null;
      AppState.refFrame = 0;
      cambio = true;
    } else if (low.endsWith('.tsv') || low.endsWith('.csv') || low.endsWith('.txt')) {
      AppState.files.gaze = f;
      AppState.sensorsDirty = true;
      cambio = true;
    } else if (low.endsWith('.xdf') || low.endsWith('.xdfz')) {
      AppState.files.xdf = f;
      cambio = true;
    } else if (NOMBRE_MAP[low]) {
      const k = NOMBRE_MAP[low];
      AppState.files[k] = f;
      if (['gaze', 'imu', 'events'].includes(k)) AppState.sensorsDirty = true;
      cambio = true;
    }
  }
  actualizarBotonesCaptura();
  return cambio;
}

async function asegurarSesion() {
  if (!AppState.activeSid) {
    AppState.activeSid = (await (await api('sesion', 'POST', '')).text()).trim();
  }
  return AppState.activeSid;
}
window.Studio.asegurarSesion = asegurarSesion;

async function subirArchivosPendientes() {
  const sid = await asegurarSesion();
  const tareas = [];
  if (AppState.sensorsDirty) {
    const mapa = [['gaze', 'gazedata'], ['imu', 'imudata'], ['events', 'eventdata'], ['participant', 'participant'], ['recording', 'recording.g3']];
    for (const [k, nombre] of mapa) {
      if (AppState.files[k]) {
        tareas.push(api(`${sid}/${nombre}`, 'PUT', AppState.files[k]));
      }
    }
  }
  await Promise.all(tareas);
  AppState.sensorsDirty = false;
}
window.Studio.subirArchivosPendientes = subirArchivosPendientes;

async function procesarXdfAdjunto() {
  if (!AppState.files.xdf) return;
  try {
    const sid = await asegurarSesion();
    await fetch(`${sid}/xdfdata`, {
      method: 'PUT',
      headers: { 'X-File-Name': AppState.files.xdf.name },
      body: AppState.files.xdf,
    });
    const out = await (await api(`${sid}/xdf-preview`, 'POST', '{}')).json();
    onXdfLoaded(out.summary, out.sync);
  } catch (err) {
    if ($('xdfSummaryText')) $('xdfSummaryText').textContent = 'Error leyendo XDF: ' + err.message;
  }
}

function onXdfLoaded(summary, sync) {
  AppState.xdfSummary = summary;
  if ($('b-xdf')) $('b-xdf').classList.add('ok');
  if ($('analyzeXdfOnlyBtn')) $('analyzeXdfOnlyBtn').hidden = false;
  if (summary && $('xdfSummaryText')) {
    const nombres = (summary.streams || []).map(s => `${s.name} (${s.channel_count}ch)`).join(', ');
    $('xdfSummaryText').textContent = `${summary.file_name} · ${summary.duration_s} s · Streams: ${nombres}`;
  }
  if (sync && $('xdfSyncRow')) {
    $('xdfSyncRow').hidden = false;
    $('xdfOffsetInput').value = String(sync.offset_s || 0);
    $('xdfSyncDetail').textContent = sync.message || '';
  }
}
window.Studio.onXdfLoaded = onXdfLoaded;

async function cargarSensoresYVideo() {
  if (!AppState.files.gaze) return setStatus('Falta gazedata / .tsv de Tobii.', true);
  try {
    setStatus('Subiendo y validando sensores...');
    await subirArchivosPendientes();
    const sid = await asegurarSesion();
    const origen = Number($('origen')?.value) || 0;
    const prev = await (await api(`${sid}/preview`, 'POST', JSON.stringify({ origen }))).json();
    AppState.metaInfo = prev.meta || null;
    AppState.gazePreview = prev.gaze || null;
    AppState.eventosPreview = prev.eventos || [];
    if (prev.meta?.ancho && prev.meta?.alto && $('resAncho') && $('resAlto')) {
      $('resAncho').value = prev.meta.ancho;
      $('resAlto').value = prev.meta.alto;
    }
    if (AppState.files.xdf) await procesarXdfAdjunto();
    setStatus(`Sesión lista (${prev.gaze?.total_muestras || 0} muestras · ${(prev.meta?.hz || 0).toFixed(1)} Hz).`);
    actualizarBotonesCaptura();
  } catch (err) {
    setStatus('Error cargando sesión: ' + err.message, true);
  }
}

if ($('pickFolderBtn')) $('pickFolderBtn').onclick = () => $('folderInput').click();
if ($('pickFilesBtn')) $('pickFilesBtn').onclick = () => $('multiInput').click();
if ($('pickXdfBtn')) $('pickXdfBtn').onclick = () => $('xdfFileInput').click();

if ($('folderInput')) $('folderInput').onchange = e => {
  if (clasificarArchivos(e.target.files)) cargarSensoresYVideo();
  e.target.value = '';
};
if ($('multiInput')) $('multiInput').onchange = e => {
  if (clasificarArchivos(e.target.files)) cargarSensoresYVideo();
  e.target.value = '';
};
if ($('xdfFileInput')) $('xdfFileInput').onchange = async e => {
  const f = e.target.files[0];
  if (f) {
    AppState.files.xdf = f;
    await procesarXdfAdjunto();
  }
  e.target.value = '';
};

if ($('analyzeXdfOnlyBtn')) $('analyzeXdfOnlyBtn').onclick = async () => {
  try {
    setStatus('Analizando archivo XDF...');
    const sid = await asegurarSesion();
    const an = await (await api(`${sid}/xdf-analyze`, 'POST', '{}')).json();
    if (window.Studio.abrirInformeEnEstudio) {
      await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
    }
  } catch (err) {
    setStatus('Error analizando XDF: ' + err.message, true);
  }
};

[['f-gaze', 'gaze'], ['f-video', 'video'], ['f-imu', 'imu'], ['f-events', 'events'], ['f-part', 'participant'], ['f-rec', 'recording']].forEach(([id, k]) => {
  const el = $(id);
  if (!el) return;
  el.onchange = () => {
    if (el.files[0]) {
      clasificarArchivos([el.files[0]]);
      if (k === 'gaze' && AppState.files.video) cargarSensoresYVideo();
    }
  };
});

async function leerEntradasDrop(items) {
  const files = [];
  async function walk(entry) {
    if (entry.isFile) {
      await new Promise(res => entry.file(f => { files.push(f); res(); }));
    } else if (entry.isDirectory) {
      const rd = entry.createReader();
      await new Promise(res => {
        const readAll = () => rd.readEntries(async ents => {
          if (!ents.length) return res();
          for (const en of ents) await walk(en);
          readAll();
        });
        readAll();
      });
    }
  }
  for (const it of items) {
    const en = it.webkitGetAsEntry?.();
    if (en) await walk(en);
  }
  return files;
}

const dz = $('dropzone');
if (dz) {
  dz.ondragover = e => { e.preventDefault(); dz.classList.add('over'); };
  dz.ondragleave = () => dz.classList.remove('over');
  dz.ondrop = async e => {
    e.preventDefault();
    dz.classList.remove('over');
    const files = e.dataTransfer.items ? await leerEntradasDrop(e.dataTransfer.items) : [...e.dataTransfer.files];
    if (clasificarArchivos(files)) cargarSensoresYVideo();
  };
}

// ==================== GUARDAR / CARGAR PROYECTO ====================
if ($('saveProjectBtn')) $('saveProjectBtn').onclick = () => {
  const data = {
    version: 3,
    fps: getFPS(),
    ivt: {
      vel: Number($('vel')?.value) || 350,
      minimo: Number($('minimo')?.value) || 100,
      salto: Number($('salto')?.value) || 75,
      origen: Number($('origen')?.value) || 0,
      modo: $('ivtModo')?.value || 'angular',
    },
    resolucion: { ancho: Number($('resAncho')?.value) || 1920, alto: Number($('resAlto')?.value) || 1080 },
    bloques: AppState.bloques,
  };
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'proyecto_belap_neurolab.json';
  a.click();
};
if ($('loadProjectBtn')) $('loadProjectBtn').onclick = () => $('loadProjectInput')?.click();
if ($('loadProjectInput')) $('loadProjectInput').onchange = async e => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    const proj = JSON.parse(await f.text());
    if (proj.bloques) AppState.bloques = proj.bloques;
    if (proj.fps && $('fpsInput')) $('fpsInput').value = proj.fps;
    if (proj.ivt) {
      if ($('vel')) $('vel').value = proj.ivt.vel ?? 350;
      if ($('minimo')) $('minimo').value = proj.ivt.minimo ?? 100;
      if ($('salto')) $('salto').value = proj.ivt.salto ?? 75;
      if ($('origen')) $('origen').value = proj.ivt.origen ?? 0;
      if ($('ivtModo')) $('ivtModo').value = proj.ivt.modo ?? 'angular';
    }
    window.Studio.renderBloques?.();
    window.Studio.syncEditorFromState?.();
    setStatus(`Proyecto '${f.name}' cargado.`);
  } catch (err) {
    setStatus('Error cargando proyecto: ' + err.message, true);
  }
  e.target.value = '';
};

// ==================== HISTORIAL DRAWER ====================
async function cargarHistorial() {
  const list = $('historyList');
  if (!list) return;
  list.innerHTML = '<p class="muted">Cargando historial...</p>';
  try {
    const res = await (await api('api/historial')).json();
    const items = res.items || [];
    if (!items.length) {
      list.innerHTML = '<div class="empty-state">No hay informes guardados todavía.</div>';
      return;
    }
    list.replaceChildren();
    items.forEach(it => {
      const card = document.createElement('div');
      card.className = 'hist-card';
      card.innerHTML = `
        <div class="row" style="justify-content:space-between">
          <strong>${escapeHtml(it.participante || it.id)}</strong>
          <span class="muted mono">${escapeHtml(it.fecha || '')}</span>
        </div>
        <div class="muted">${it.n_bloques} bloque(s) · ${it.n_fijaciones} fijaciones</div>
      `;
      const actions = document.createElement('div');
      actions.className = 'row';
      const openBtn = document.createElement('button');
      openBtn.type = 'button'; openBtn.className = 'btn-sm btn-primary'; openBtn.textContent = 'Abrir aquí';
      openBtn.onclick = async () => {
        $('historyDrawerBackdrop').hidden = true;
        if (window.Studio.abrirInformeEnEstudio) {
          await window.Studio.abrirInformeEnEstudio(it.id, it.data_url, it.html, it.excel, it.pdf);
        }
      };
      actions.append(openBtn);
      if (it.pdf) {
        const aPdf = document.createElement('a');
        aPdf.className = 'btn btn-sm'; aPdf.href = it.pdf; aPdf.download = ''; aPdf.textContent = 'PDF';
        actions.append(aPdf);
      }
      if (it.excel) {
        const aXl = document.createElement('a');
        aXl.className = 'btn btn-sm'; aXl.href = it.excel; aXl.download = ''; aXl.textContent = 'Excel';
        actions.append(aXl);
      }
      card.append(actions);
      list.append(card);
    });
  } catch (err) {
    list.innerHTML = `<p class="muted" style="color:var(--danger)">Error cargando historial: ${escapeHtml(err.message)}</p>`;
  }
}

if ($('openHistoryBtn')) $('openHistoryBtn').onclick = () => { $('historyDrawerBackdrop').hidden = false; cargarHistorial(); };
if ($('closeHistoryBtn')) $('closeHistoryBtn').onclick = () => { $('historyDrawerBackdrop').hidden = true; };
if ($('refreshHistoryBtn')) $('refreshHistoryBtn').onclick = cargarHistorial;
if ($('historyDrawerBackdrop')) $('historyDrawerBackdrop').onclick = e => {
  if (e.target === $('historyDrawerBackdrop')) $('historyDrawerBackdrop').hidden = true;
};

// Auto-descubrimiento LSL ligero en segundo plano (reduce fricción manual)
let bgLslTimer = null;
function startBackgroundLslDiscovery() {
  if (bgLslTimer) return;
  bgLslTimer = setInterval(() => {
    if (document.hidden) return;
    const v = AppState.currentView;
    if (v === 'devices' || v === 'checking' || v === 'recorder') {
      window.Studio.refrescarStreamsLslSilencioso?.();
    }
  }, 4000);
}

window.addEventListener('DOMContentLoaded', () => {
  let initialTheme = 'light';
  try {
    const saved = localStorage.getItem('belap_theme');
    if (saved === 'dark' || saved === 'light') initialTheme = saved;
  } catch {}
  applyTheme(initialTheme, false);
  switchView('devices');
  startBackgroundLslDiscovery();
});

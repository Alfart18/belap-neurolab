/* ==========================================================================
   experiments.js — Diseñador de Experimentos + Reproductor Audiovisual MP4
   Sincronizado con streams LSL reales (liblsl 1.18):
   - Orden secuencial, aleatorio o contrabalanceado (Cuadrado Latino Williams)
   - Lavado neutro automático (washout 5–10 s con cruz de fijación)
   - Precarga de buffer MP4 + audio sincronizado a pantalla completa
   - STIM_START|<video_id> en el primer frame renderizado (requestVideoFrameCallback)
   - SUB_EVENT|<video_id>|<marker> sincronizado con video.currentTime
   - STIM_END|<video_id> al finalizar o avanzar
   ========================================================================== */
(() => {
  const { $, api, escapeHtml } = window.Studio;

  let currentExp = null;
  let selectedBlkIdx = -1;

  // Estado del reproductor a pantalla completa
  let playerActive = false;
  let playerQueue = [];
  let playerIdx = 0;
  let playerTimer = null;
  let playerTickInt = null;
  let playerAutoLslStarted = false;
  let playerRunLog = null;
  let playerActiveVideo = null;
  let playerVfcHandle = null;
  let playerRafHandle = null;
  let playerPreloadCache = new Map();
  let currentStepEnded = false;
  let currentStepStartPerf = 0;
  let currentTrialRecord = null;
  let photodiodeFlashTimer = null;

  function setupPhotodiodeOverlay() {
    const sq = $('plPhotodiodeSquare');
    if (!sq) return;
    const enabled = !!currentExp?.photodiode_enabled;
    sq.hidden = !enabled;
    if (!enabled) return;
    const corner = currentExp?.photodiode_corner || 'top-right';
    const sz = Number(currentExp?.photodiode_size_px || 64);
    sq.style.width = `${sz}px`;
    sq.style.height = `${sz}px`;
    sq.style.background = '#000000';
    sq.style.top = corner.startsWith('top') ? '52px' : 'auto';
    sq.style.bottom = corner.startsWith('bottom') ? '8px' : 'auto';
    sq.style.left = corner.endsWith('left') ? '8px' : 'auto';
    sq.style.right = corner.endsWith('right') ? '8px' : 'auto';
  }

  function flashPhotodiode(ms = 120) {
    const sq = $('plPhotodiodeSquare');
    if (!sq || sq.hidden) return;
    sq.style.background = '#ffffff';
    if (photodiodeFlashTimer) clearTimeout(photodiodeFlashTimer);
    photodiodeFlashTimer = setTimeout(() => {
      if (sq) sq.style.background = '#000000';
    }, ms);
  }

  function setExpStatus(msg, isErr = false) {
    const el = $('expStatusBar');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function parseTimestampSec(raw) {
    if (typeof raw === 'number' && Number.isFinite(raw)) return Math.max(0, raw);
    const s = String(raw || '').trim().toLowerCase().replace(/s$/, '').trim();
    if (!s) return NaN;
    if (s.includes(':')) {
      const parts = s.split(':').map(Number);
      if (parts.some(v => !Number.isFinite(v))) return NaN;
      if (parts.length === 2) return Math.max(0, parts[0] * 60 + parts[1]);
      if (parts.length === 3) return Math.max(0, parts[0] * 3600 + parts[1] * 60 + parts[2]);
      return NaN;
    }
    const v = Number(s.replace(',', '.'));
    return Number.isFinite(v) ? Math.max(0, v) : NaN;
  }

  function formatTimestampSec(sec) {
    const t = Math.max(0, Number(sec) || 0);
    const mins = Math.floor(t / 60);
    const rem = t - mins * 60;
    const whole = Math.floor(rem);
    const ms = Math.round((rem - whole) * 1000);
    return `${String(mins).padStart(2, '0')}:${String(whole).padStart(2, '0')}.${String(ms).padStart(3, '0')}`;
  }

  function sanitizeId(raw, fallback = 'VID') {
    const clean = String(raw || '').trim().replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '');
    return clean.slice(0, 48) || fallback;
  }

  async function cargarBiblioteca() {
    try {
      const res = await (await api('api/experiments')).json();
      const items = res.items || [];
      const lib = $('expLibraryList');
      lib.replaceChildren();

      items.forEach(it => {
        const card = document.createElement('div');
        card.className = 'exp-block-card' + (currentExp?.id === it.id ? ' active' : '');
        card.innerHTML = `
          <div style="min-width:0">
            <strong style="font-size:13px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(it.nombre)}</strong>
            <span class="muted mono">${it.bloques} bloques · ${escapeHtml(it.actualizado)}</span>
          </div>
        `;
        card.onclick = () => abrirExperimento(it.id);
        lib.append(card);
      });

      const runsEl = $('expRunsList');
      const runs = res.runs || [];
      if (!runs.length) {
        runsEl.innerHTML = '<p class="muted">Sin ejecuciones registradas aún.</p>';
      } else {
        runsEl.replaceChildren();
        runs.slice(0, 8).forEach(r => {
          const d = document.createElement('div');
          d.className = 'rec-file-item';
          d.innerHTML = `
            <strong style="font-size:12px">${escapeHtml(r.participant)} · ${escapeHtml(r.experiment_name)}</strong>
            <span class="muted mono" style="font-size:11px">${r.surveys} encuestas${r.xdf_file ? ' · ' + escapeHtml(r.xdf_file) : ''}</span>
          `;
          if (r.xdf_file || r.trials_csv_url) {
            const acts = document.createElement('div');
            acts.className = 'row';
            acts.style.flexWrap = 'wrap';
            if (r.trials_csv_url) {
              const aCsv = document.createElement('a');
              aCsv.className = 'btn btn-sm';
              aCsv.href = r.trials_csv_url;
              aCsv.download = '';
              aCsv.textContent = 'Log CSV';
              acts.append(aCsv);
            }
            if (r.xdf_file) {
              const btnEeg = document.createElement('button');
              btnEeg.type = 'button'; btnEeg.className = 'btn-sm btn-primary';
              btnEeg.textContent = 'Análisis EEG';
              btnEeg.onclick = () => window.Studio.analizarEegDesdeGrabacion?.(r.xdf_file);

              const btnRes = document.createElement('button');
              btnRes.type = 'button'; btnRes.className = 'btn-sm';
              btnRes.textContent = 'Resultados';
              btnRes.onclick = async () => {
                const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: r.xdf_file }))).json();
                await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
              };
              acts.append(btnEeg, btnRes);
            }
            d.append(acts);
          }
          runsEl.append(d);
        });
      }

      if (!currentExp && items.length) {
        await abrirExperimento(items[0].id);
      }
    } catch (err) {
      setExpStatus('Error cargando protocolos: ' + err.message, true);
    }
  }

  async function abrirExperimento(expId) {
    try {
      currentExp = await (await api('api/experiments/' + encodeURIComponent(expId))).json();
      selectedBlkIdx = currentExp.bloques?.length ? 0 : -1;
      $('expNameInput').value = currentExp.nombre || '';
      $('expAutoLsl').checked = currentExp.grabar_lsl_auto !== false;
      const orden = currentExp.orden_estimulos || (currentExp.aleatorizar_estimulos ? 'aleatorio' : 'secuencial');
      $('expOrderSel').value = orden;
      $('expWashoutChk').checked = !!currentExp.washout_enabled;
      $('expWashoutDur').value = Number(currentExp.washout_duracion_s || 7);
      if ($('expPhotodiodeChk')) $('expPhotodiodeChk').checked = !!currentExp.photodiode_enabled;
      if ($('expPhotodiodeCorner')) $('expPhotodiodeCorner').value = currentExp.photodiode_corner || 'top-right';
      renderTimelineExp();
      renderPropiedades();
      $('expLibraryList').querySelectorAll('.exp-block-card').forEach(el => {
        el.classList.toggle('active', el.querySelector('strong')?.textContent === currentExp.nombre);
      });
    } catch (err) {
      setExpStatus('No se pudo abrir protocolo: ' + err.message, true);
    }
  }

  function renderTimelineExp() {
    const tl = $('expBlocksTimeline');
    tl.replaceChildren();
    const blks = currentExp?.bloques || [];
    if (!blks.length) {
      tl.innerHTML = '<div class="empty-state">Añade bloques usando los botones superiores.</div>';
      return;
    }
    blks.forEach((b, i) => {
      const card = document.createElement('div');
      card.className = 'exp-block-card' + (i === selectedBlkIdx ? ' active' : '');
      const durTxt = b.tipo === 'video'
        ? (Number(b.duracion_s) > 0 ? `${b.duracion_s} s (máx)` : 'Hasta fin del video')
        : (Number(b.duracion_s) > 0 ? `${b.duracion_s} s` : 'Manual');
      const subCnt = Array.isArray(b.sub_eventos) ? b.sub_eventos.length : 0;
      const extraTxt = b.tipo === 'video'
        ? ` · ID: ${escapeHtml(b.video_id || b.marker || '—')}${subCnt ? ` · ${subCnt} sub-eventos` : ''}`
        : ` · Marker: ${escapeHtml(b.marker || '—')}`;
      card.innerHTML = `
        <div class="row" style="min-width:0;flex:1">
          <span class="exp-idx">${i + 1}</span>
          <div style="min-width:0">
            <div class="row" style="gap:6px">
              <strong style="font-size:13px">${escapeHtml(b.nombre)}</strong>
              <span class="badge primary">${escapeHtml(b.tipo)}</span>
            </div>
            <div class="muted mono" style="font-size:11px">Duración: ${durTxt}${extraTxt}</div>
          </div>
        </div>
      `;
      const ctrls = document.createElement('div');
      ctrls.className = 'row';
      ctrls.style.gap = '4px';

      const up = document.createElement('button');
      up.type = 'button'; up.className = 'btn-sm'; up.textContent = 'Subir';
      up.disabled = i === 0;
      up.onclick = e => { e.stopPropagation(); moverBloque(i, -1); };

      const dn = document.createElement('button');
      dn.type = 'button'; dn.className = 'btn-sm'; dn.textContent = 'Bajar';
      dn.disabled = i === blks.length - 1;
      dn.onclick = e => { e.stopPropagation(); moverBloque(i, 1); };

      ctrls.append(up, dn);
      card.append(ctrls);
      card.onclick = () => { selectedBlkIdx = i; renderTimelineExp(); renderPropiedades(); };
      tl.append(card);
    });
  }

  function moverBloque(idx, delta) {
    const arr = currentExp.bloques;
    const dst = idx + delta;
    if (dst < 0 || dst >= arr.length) return;
    [arr[idx], arr[dst]] = [arr[dst], arr[idx]];
    selectedBlkIdx = dst;
    renderTimelineExp();
  }

  function renderSubEventosLista(b) {
    const list = $('epSubEventsList');
    list.replaceChildren();
    const subs = Array.isArray(b.sub_eventos) ? b.sub_eventos : [];
    if (!subs.length) {
      list.innerHTML = '<div class="muted" style="font-size:11px;padding:4px 0">Sin sub-eventos (ej. 00:12.400 → BRAND_ONSET).</div>';
      return;
    }
    subs.sort((a, c) => (a.t_s || 0) - (c.t_s || 0));
    subs.forEach((ev, idx) => {
      const row = document.createElement('div');
      row.className = 'aoi-item';
      row.innerHTML = `
        <span class="mono" style="font-size:11px;color:var(--primary)">${escapeHtml(ev.t_label || formatTimestampSec(ev.t_s))}</span>
        <span class="mono" style="font-size:11px;flex:1;overflow:hidden;text-overflow:ellipsis">${escapeHtml(ev.marker)}</span>
      `;
      const del = document.createElement('button');
      del.type = 'button'; del.className = 'btn-sm btn-ghost'; del.textContent = '×';
      del.onclick = () => {
        b.sub_eventos.splice(idx, 1);
        renderSubEventosLista(b);
        renderTimelineExp();
      };
      row.append(del);
      list.append(row);
    });
  }

  function renderPropiedades() {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    $('expPropEmpty').hidden = !!b;
    $('expPropForm').hidden = !b;
    $('expDelBlkBtn').hidden = !b;
    if (!b) return;

    $('epNombre').value = b.nombre || '';
    $('epDuracion').value = Number(b.duracion_s || 0);
    $('epMarker').value = b.marker || '';
    $('epJitterMin').value = b.jitter_min_s != null ? b.jitter_min_s : '';
    $('epJitterMax').value = b.jitter_max_s != null ? b.jitter_max_s : '';
    $('epAllowedKeys').value = b.allowed_keys || '';
    $('epCorrectKey').value = b.correct_key || '';
    $('epAvanzarTecla').checked = b.avanzar_tecla !== false;
    $('epTitulo').value = b.titulo || '';
    $('epTexto').value = b.texto || '';

    const isMedia = (b.tipo === 'imagen' || b.tipo === 'video');
    $('epMediaRow').hidden = !isMedia;
    if (isMedia) $('epMediaName').textContent = b.media_name || 'Sin archivo';

    const isVideo = (b.tipo === 'video');
    $('epVideoRow').hidden = !isVideo;
    if (isVideo) {
      b.video_id = b.video_id || sanitizeId(b.marker || b.nombre, 'VID_' + (selectedBlkIdx + 1));
      if (!Array.isArray(b.sub_eventos)) b.sub_eventos = [];
      $('epVideoId').value = b.video_id;
      $('epSubJsonBox').hidden = true;
      renderSubEventosLista(b);
    }

    const isSurvey = (b.tipo === 'cuestionario');
    $('epSurveyRow').hidden = !isSurvey;
    if (isSurvey) {
      const qs = b.preguntas || [];
      $('epSurveyLines').value = qs.map(q => q.texto).join('\n');
    }

    const is2afc = (b.tipo === 'choice_2afc');
    if ($('ep2afcRow')) {
      $('ep2afcRow').hidden = !is2afc;
      if (is2afc) {
        $('epOptA').value = b.option_a || 'Marca A';
        $('epOptB').value = b.option_b || 'Marca B';
        $('epSwapSides').checked = b.swap_sides !== false;
      }
    }

    const isRecall = (b.tipo === 'recall_form');
    if ($('epRecallRow')) {
      $('epRecallRow').hidden = !isRecall;
      if (isRecall) {
        const items = b.items || [];
        $('epRecallLines').value = items.map(it =>
          it.tipo === 'choice'
            ? `choice | ${it.texto} | ${(it.opciones || []).join(', ')}`
            : `${it.tipo} | ${it.texto}`
        ).join('\n');
      }
    }
  }

  function parseRecallLines(raw) {
    return String(raw || '').split('\n').map(l => l.trim()).filter(Boolean).map((line, i) => {
      const parts = line.split('|').map(s => s.trim());
      const tRaw = (parts[0] || 'texto').toLowerCase();
      const tipo = ['texto', 'slider', 'likert5', 'likert7', 'choice'].includes(tRaw) ? tRaw : 'texto';
      const texto = parts[1] || parts[0] || `Pregunta ${i + 1}`;
      const opciones = tipo === 'choice'
        ? (parts[2] || 'Sí, No').split(',').map(s => s.trim()).filter(Boolean)
        : undefined;
      return { id: `item_${i + 1}`, tipo, texto, opciones };
    });
  }

  function syncPropiedadesABloque() {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    if (!b) return;
    b.nombre = $('epNombre').value.trim() || 'Bloque';
    b.duracion_s = Math.max(0, Number($('epDuracion').value) || 0);
    b.marker = $('epMarker').value.trim();
    const jMin = $('epJitterMin').value === '' ? null : Math.max(0, Number($('epJitterMin').value));
    const jMax = $('epJitterMax').value === '' ? null : Math.max(0, Number($('epJitterMax').value));
    if (jMin !== null && jMax !== null && jMax > jMin) { b.jitter_min_s = jMin; b.jitter_max_s = jMax; }
    else { delete b.jitter_min_s; delete b.jitter_max_s; }
    b.allowed_keys = $('epAllowedKeys').value.trim();
    b.correct_key = $('epCorrectKey').value.trim();
    b.avanzar_tecla = $('epAvanzarTecla').checked;
    b.titulo = $('epTitulo').value;
    b.texto = $('epTexto').value;
    if (b.tipo === 'video') {
      b.video_id = sanitizeId($('epVideoId').value || b.marker || b.nombre, 'VID_' + (selectedBlkIdx + 1));
    }
    if (b.tipo === 'cuestionario') {
      const lines = $('epSurveyLines').value.split('\n').map(l => l.trim()).filter(Boolean);
      b.preguntas = lines.map((txt, i) => ({ id: 'q' + (i + 1), texto: txt, min: 1, max: 9 }));
    }
    if (b.tipo === 'choice_2afc') {
      b.option_a = $('epOptA').value.trim() || 'Marca A';
      b.option_b = $('epOptB').value.trim() || 'Marca B';
      b.swap_sides = $('epSwapSides').checked;
    }
    if (b.tipo === 'recall_form') {
      b.items = parseRecallLines($('epRecallLines').value);
    }
    renderTimelineExp();
  }

  ['epNombre', 'epDuracion', 'epMarker', 'epJitterMin', 'epJitterMax', 'epAllowedKeys', 'epCorrectKey', 'epAvanzarTecla', 'epTitulo', 'epTexto', 'epSurveyLines', 'epVideoId', 'epOptA', 'epOptB', 'epSwapSides', 'epRecallLines'].forEach(id => {
    if (!$(id)) return;
    $(id).oninput = syncPropiedadesABloque;
    $(id).onchange = syncPropiedadesABloque;
  });

  $('epSubAddBtn').onclick = () => {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    if (!b || b.tipo !== 'video') return;
    const tSec = parseTimestampSec($('epSubTimeIn').value);
    const marker = $('epSubMarkerIn').value.trim().replace(/\s+/g, '_').toUpperCase();
    if (!Number.isFinite(tSec) || !marker) {
      return setExpStatus('Ingresa un tiempo válido (ej. 00:12.400) y un nombre de marcador (ej. BRAND_ONSET).', true);
    }
    if (!Array.isArray(b.sub_eventos)) b.sub_eventos = [];
    b.sub_eventos.push({ t_s: Math.round(tSec * 10000) / 10000, t_label: formatTimestampSec(tSec), marker });
    $('epSubTimeIn').value = '';
    $('epSubMarkerIn').value = '';
    renderSubEventosLista(b);
    renderTimelineExp();
    setExpStatus(`Sub-evento ${formatTimestampSec(tSec)} → ${marker} añadido.`);
  };

  $('epSubJsonToggle').onclick = () => {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    const box = $('epSubJsonBox');
    box.hidden = !box.hidden;
    if (!box.hidden && b) {
      $('epSubJsonIn').value = JSON.stringify(
        (b.sub_eventos || []).map(e => ({ t: e.t_label || formatTimestampSec(e.t_s), marker: e.marker })),
        null, 2
      );
    }
  };

  $('epSubJsonApplyBtn').onclick = () => {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    if (!b || b.tipo !== 'video') return;
    const raw = $('epSubJsonIn').value.trim();
    const parsed = [];
    try {
      if (!raw) {
        b.sub_eventos = [];
      } else if (raw.startsWith('[') || raw.startsWith('{')) {
        const arr = JSON.parse(raw);
        (Array.isArray(arr) ? arr : [arr]).forEach(ev => {
          const tSec = parseTimestampSec(ev.t_s ?? ev.t ?? ev.time ?? ev.timestamp);
          const mk = String(ev.marker || ev.label || ev.evento || '').trim().replace(/\s+/g, '_').toUpperCase();
          if (Number.isFinite(tSec) && mk) {
            parsed.push({ t_s: Math.round(tSec * 10000) / 10000, t_label: formatTimestampSec(tSec), marker: mk });
          }
        });
        b.sub_eventos = parsed;
      } else {
        raw.split('\n').forEach(line => {
          const m = line.trim().split(/\s*(?:->|→|=>|,|;|\t|\|)\s*/);
          if (m.length >= 2) {
            const tSec = parseTimestampSec(m[0]);
            const mk = m[1].trim().replace(/\s+/g, '_').toUpperCase();
            if (Number.isFinite(tSec) && mk) {
              parsed.push({ t_s: Math.round(tSec * 10000) / 10000, t_label: formatTimestampSec(tSec), marker: mk });
            }
          }
        });
        b.sub_eventos = parsed;
      }
      $('epSubJsonBox').hidden = true;
      renderSubEventosLista(b);
      renderTimelineExp();
      setExpStatus(`${b.sub_eventos.length} sub-eventos cargados en '${b.nombre}'.`);
    } catch (err) {
      setExpStatus('JSON/formato de sub-eventos inválido: ' + err.message, true);
    }
  };

  $('epUploadMediaBtn').onclick = () => $('epMediaInput').click();
  $('epMediaInput').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const b = currentExp?.bloques?.[selectedBlkIdx];
    if (!b) return;
    try {
      setExpStatus(`Subiendo estímulo '${f.name}'...`);
      const r = await fetch('api/experiments/media', {
        method: 'PUT',
        headers: { 'X-File-Name': f.name },
        body: f,
      });
      if (!r.ok) throw Error(await r.text());
      const res = await r.json();
      b.media_url = res.url;
      b.media_name = f.name;
      $('epMediaName').textContent = f.name;
      if (b.tipo === 'video' && (!b.video_id || b.video_id.startsWith('VID_'))) {
        b.video_id = sanitizeId(f.name.replace(/\.[^.]+$/, ''), 'VID_' + (selectedBlkIdx + 1));
        $('epVideoId').value = b.video_id;
      }
      renderTimelineExp();
      setExpStatus(`Estímulo '${f.name}' adjuntado al bloque.`);
    } catch (err) { setExpStatus(err.message, true); }
    e.target.value = '';
  };

  $('expDelBlkBtn').onclick = () => {
    if (!currentExp || selectedBlkIdx < 0) return;
    currentExp.bloques.splice(selectedBlkIdx, 1);
    selectedBlkIdx = Math.min(selectedBlkIdx, currentExp.bloques.length - 1);
    renderTimelineExp(); renderPropiedades();
  };

  document.querySelectorAll('[data-add-blk]').forEach(btn => {
    btn.onclick = () => {
      if (!currentExp) currentExp = { id: 'nuevo_estudio', nombre: $('expNameInput').value || 'Nuevo protocolo', bloques: [] };
      const tipo = btn.dataset.addBlk;
      const n = currentExp.bloques.length + 1;
      const defaults = {
        instrucciones: { nombre: 'Instrucciones', duracion_s: 0, avanzar_tecla: true, titulo: 'Instrucciones', texto: 'Lee con atención y pulsa Espacio para continuar.', marker: `INSTR_${n}` },
        baseline: { nombre: 'Línea Base', duracion_s: 7, avanzar_tecla: false, titulo: 'Línea Base', texto: 'Mantén la mirada en la cruz central y relájate.', marker: `BASELINE_${n}` },
        imagen: { nombre: `Imagen ${n}`, duracion_s: 6, avanzar_tecla: true, titulo: '', texto: '', marker: `IMG_${n}` },
        video: { nombre: `Comercial ${n}`, duracion_s: 0, avanzar_tecla: false, titulo: '', texto: '', marker: `COM_${n}`, video_id: `COM_${n}`, sub_eventos: [] },
        estimulo_texto: { nombre: `Estímulo ${n}`, duracion_s: 6, avanzar_tecla: true, titulo: `Estímulo ${n}`, texto: 'Contenido visual o pregunta en pantalla.', marker: `STIM_${n}` },
        choice_2afc: {
          nombre: `Comparación 2AFC ${n}`, duracion_s: 0, avanzar_tecla: false,
          titulo: '¿Qué opción prefieres?', texto: 'Elige con clic o teclas A (Izquierda) / L (Derecha).',
          option_a: 'Marca A', option_b: 'Marca B', swap_sides: true, marker: `CHOICE_2AFC_${n}`,
        },
        cuestionario: {
          nombre: `Encuesta SAM ${n}`, duracion_s: 0, avanzar_tecla: false, titulo: 'Evaluación subjetiva',
          preguntas: [
            { id: 'valencia', texto: 'Valencia (1 = Desagradable · 9 = Muy agradable)', min: 1, max: 9 },
            { id: 'activacion', texto: 'Activación emocional (1 = Calmado · 9 = Muy excitado)', min: 1, max: 9 },
          ],
          marker: `SAM_${n}`,
        },
        recall_form: {
          nombre: `Cuestionario Marca ${n}`, duracion_s: 0, avanzar_tecla: false,
          titulo: 'Recordación y Actitud hacia la Marca',
          items: [
            { id: 'item_1', tipo: 'texto', texto: '¿Qué marcas recuerdas haber visto en los comerciales?' },
            { id: 'item_2', tipo: 'slider', texto: '¿Cuánto te gustó el comercial? (0 = Nada · 100 = Muchísimo)' },
            { id: 'item_3', tipo: 'likert5', texto: 'Intención de compra de la marca (1 = Nula · 5 = Muy alta)' },
            { id: 'item_4', tipo: 'choice', texto: '¿Conocías previamente esta marca?', opciones: ['Sí', 'No', 'No estoy seguro'] },
          ],
          marker: `RECALL_${n}`,
        },
      };
      currentExp.bloques.push({ id: 'blk_' + Date.now(), tipo, ...(defaults[tipo] || defaults.estimulo_texto) });
      selectedBlkIdx = currentExp.bloques.length - 1;
      renderTimelineExp(); renderPropiedades();
    };
  });

  $('expNewBtn').onclick = () => {
    currentExp = {
      id: 'estudio_' + Date.now(),
      nombre: 'Nuevo Protocolo Audiovisual',
      descripcion: '',
      orden_estimulos: 'contrabalanceado',
      aleatorizar_estimulos: false,
      washout_enabled: true,
      washout_duracion_s: 7,
      grabar_lsl_auto: true,
      bloques: [],
    };
    selectedBlkIdx = -1;
    $('expNameInput').value = currentExp.nombre;
    $('expAutoLsl').checked = true;
    $('expOrderSel').value = 'contrabalanceado';
    $('expWashoutChk').checked = true;
    $('expWashoutDur').value = 7;
    renderTimelineExp(); renderPropiedades();
    setExpStatus('Nuevo protocolo creado. Añade comerciales .mp4 y pulsa Guardar.');
  };

  async function guardarExperimentoActual() {
    if (!currentExp) return;
    currentExp.nombre = $('expNameInput').value.trim() || 'Protocolo de Estudio';
    currentExp.grabar_lsl_auto = $('expAutoLsl').checked;
    currentExp.orden_estimulos = $('expOrderSel').value || 'secuencial';
    currentExp.aleatorizar_estimulos = currentExp.orden_estimulos === 'aleatorio';
    currentExp.washout_enabled = $('expWashoutChk').checked;
    currentExp.washout_duracion_s = Math.max(1, Number($('expWashoutDur').value) || 7);
    currentExp.photodiode_enabled = !!$('expPhotodiodeChk')?.checked;
    currentExp.photodiode_corner = $('expPhotodiodeCorner')?.value || 'top-right';
    const res = await (await api('api/experiments/save', 'POST', JSON.stringify(currentExp))).json();
    currentExp = res.experiment;
    setExpStatus(`Protocolo '${currentExp.nombre}' guardado.`);
    await cargarBiblioteca();
  }
  $('expSaveBtn').onclick = () => guardarExperimentoActual().catch(e => setExpStatus(e.message, true));

  if ($('expImportCsvBtn') && $('expCsvInput')) {
    $('expImportCsvBtn').onclick = () => $('expCsvInput').click();
    $('expCsvInput').onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      try {
        const csv_text = await f.text();
        const res = await (await api('api/experiments/import-conditions', 'POST', JSON.stringify({ csv_text }))).json();
        if (!currentExp) currentExp = { id: 'estudio_csv_' + Date.now(), nombre: f.name.replace(/\.[^.]+$/, ''), bloques: [] };
        currentExp.bloques = [...(currentExp.bloques || []), ...(res.bloques || [])];
        selectedBlkIdx = currentExp.bloques.length - 1;
        renderTimelineExp();
        renderPropiedades();
        setExpStatus(`Importados ${res.count} bloque(s) desde '${f.name}' (Conditions File estilo PsychoPy).`);
      } catch (err) {
        setExpStatus('Error importando CSV de condiciones: ' + err.message, true);
      }
      e.target.value = '';
    };
  }

  // ==================== PRECARGA Y REPRODUCTOR AUDIOVISUAL ====================
  async function inyectarMarkerSeguro(label) {
    if (!playerAutoLslStarted || !label) return;
    try { await api('api/lsl/marker', 'POST', JSON.stringify({ label })); } catch {}
  }

  function precargarVideoUrl(url) {
    if (!url) return Promise.resolve(null);
    if (playerPreloadCache.has(url)) return Promise.resolve(playerPreloadCache.get(url));
    return new Promise(resolve => {
      const vid = document.createElement('video');
      vid.className = 'player-stim-vid';
      vid.preload = 'auto';
      vid.playsInline = true;
      vid.muted = false;
      vid.controls = false;
      vid.src = url;
      const done = () => {
        vid.oncanplaythrough = null;
        vid.onloadeddata = null;
        vid.onerror = null;
        playerPreloadCache.set(url, vid);
        resolve(vid);
      };
      vid.oncanplaythrough = done;
      vid.onloadeddata = () => setTimeout(done, 80);
      vid.onerror = () => resolve(null);
      vid.load();
      setTimeout(done, 2500);
    });
  }

  function limpiarVideoActivo() {
    if (playerActiveVideo) {
      if (playerVfcHandle != null && typeof playerActiveVideo.cancelVideoFrameCallback === 'function') {
        try { playerActiveVideo.cancelVideoFrameCallback(playerVfcHandle); } catch {}
      }
      try { playerActiveVideo.pause(); } catch {}
      playerActiveVideo.onended = null;
      playerActiveVideo.ontimeupdate = null;
      playerActiveVideo = null;
    }
    if (playerRafHandle != null) {
      cancelAnimationFrame(playerRafHandle);
      playerRafHandle = null;
    }
    playerVfcHandle = null;
  }

  function limpiarTimersPlayer() {
    if (playerTimer) { clearTimeout(playerTimer); playerTimer = null; }
    if (playerTickInt) { clearInterval(playerTickInt); playerTickInt = null; }
    limpiarVideoActivo();
  }

  function emitirFinBloqueActual() {
    if (currentStepEnded) return;
    currentStepEnded = true;
    const cur = playerQueue[playerIdx];
    if (!cur) return;
    const tPerf = Math.round(performance.now() * 100) / 100;
    if (cur.tipo === 'video') {
      const vidId = sanitizeId(cur.video_id || cur.marker || cur.nombre, `VID_${playerIdx + 1}`);
      playerRunLog.events.push({ step: playerIdx + 1, block: cur.nombre, marker: `STIM_END|${vidId}`, t_perf_ms: tPerf, t_iso: new Date().toISOString() });
      inyectarMarkerSeguro(`STIM_END|${vidId}`);
    } else if (cur.tipo === 'washout') {
      inyectarMarkerSeguro(`WASHOUT_END|${cur.marker || cur.id}`);
    } else {
      inyectarMarkerSeguro(`BLOCK_END:${cur.marker || cur.nombre}`);
    }
  }

  async function iniciarExperimento() {
    if (!currentExp || !currentExp.bloques?.length) {
      return setExpStatus('Añade al menos un bloque antes de ejecutar el experimento.', true);
    }
    await guardarExperimentoActual();
    const part = $('expRunPartInput').value.trim() || 'P001';

    // Planificar secuencia en backend (Cuadrado Latino Williams + Lavado neutro)
    setExpStatus('Preparando secuencia y precargando estímulos...');
    const planRes = await (await api('api/experiments/plan', 'POST', JSON.stringify({
      experiment: currentExp,
      participant: part,
    }))).json();
    const blks = planRes.queue || currentExp.bloques.map(b => ({ ...b }));

    // Precargar el primer video disponible para minimizar latencia de arranque
    playerPreloadCache.clear();
    const firstVid = blks.find(b => b.tipo === 'video' && b.media_url);
    if (firstVid) await precargarVideoUrl(firstVid.media_url);

    playerAutoLslStarted = false;
    if (currentExp.grabar_lsl_auto) {
      try {
        const st = await (await api('api/lsl/status')).json();
        if (!st.recording && st.streams?.length) {
          await api('api/lsl/start', 'POST', JSON.stringify({
            stream_uids: st.streams.map(s => s.uid),
            participant: part,
            session: 'S001',
            task: currentExp.id,
            run: '001',
            compress: false,
          }));
          playerAutoLslStarted = true;
        } else if (st.recording) {
          playerAutoLslStarted = true;
        }
      } catch {}
    }

    playerActive = true;
    playerQueue = blks;
    playerIdx = 0;
    playerRunLog = {
      experiment_id: currentExp.id,
      experiment_name: currentExp.nombre,
      participant: part,
      order_mode: currentExp.orden_estimulos || 'secuencial',
      washout_enabled: !!currentExp.washout_enabled,
      started_at: new Date().toISOString(),
      events: [],
      surveys: [],
      trials: [],
      xdf_file: null,
    };

    $('plExpTitle').textContent = `${currentExp.nombre} · ${part}`;
    $('plRecBadge').hidden = !playerAutoLslStarted;
    setupPhotodiodeOverlay();
    $('expPlayerOverlay').hidden = false;
    try { await document.documentElement.requestFullscreen?.(); } catch {}
    await inyectarMarkerSeguro('EXP_START:' + currentExp.id);
    mostrarPasoPlayer(0);
  }

  async function mostrarPasoPlayer(idx) {
    limpiarTimersPlayer();
    if (!playerActive) return;
    if (idx >= playerQueue.length) {
      return finalizarExperimento(false);
    }
    playerIdx = idx;
    currentStepEnded = false;
    currentStepStartPerf = performance.now();
    const b = playerQueue[idx];
    currentTrialRecord = {
      trial_idx: idx + 1,
      block_id: b.id || `blk_${idx + 1}`,
      block_type: b.tipo,
      nombre: b.nombre || '',
      marker: b.marker || `BLK_${idx + 1}`,
      duration_planned_s: Number(b.duracion_s || 0),
      jitter_s: b.jitter_applied_s ?? '',
      key_pressed: '',
      rt_ms: '',
      correct: '',
      choice_selected: '',
      sides_swapped: b.sides_swapped ?? '',
      answers: null,
      started_at: new Date().toISOString(),
    };
    playerRunLog.trials.push(currentTrialRecord);
    $('plStepBadge').textContent = `${idx + 1} / ${playerQueue.length} · ${b.nombre}`;
    $('plCountdown').textContent = '';
    const mk = b.marker || `BLK_${idx + 1}`;
    const stage = $('plStage');
    stage.replaceChildren();

    // Precargar el siguiente video de la cola en segundo plano
    const nextVid = playerQueue.slice(idx + 1).find(x => x.tipo === 'video' && x.media_url);
    if (nextVid) precargarVideoUrl(nextVid.media_url);

    if (b.tipo === 'baseline' || b.tipo === 'washout') {
      stage.innerHTML = `
        <div class="player-cross">+</div>
        <p class="muted" style="margin-top:24px;font-size:15px">${escapeHtml(b.texto || 'Mantén la mirada en la cruz central.')}</p>
      `;
      requestAnimationFrame(() => {
        const tag = b.tipo === 'washout' ? `WASHOUT_START|${mk}` : `BLOCK_START:${mk}`;
        playerRunLog.events.push({ step: idx + 1, block: b.nombre, marker: tag, t_perf_ms: Math.round(performance.now() * 100) / 100, t_iso: new Date().toISOString() });
        inyectarMarkerSeguro(tag);
      });
    } else if (b.tipo === 'imagen') {
      if (b.media_url) {
        stage.innerHTML = `<img class="player-stim-img" src="${b.media_url}" alt="${escapeHtml(b.nombre)}">`;
      } else {
        stage.innerHTML = `<div class="sam-box"><h2>${escapeHtml(b.titulo || b.nombre)}</h2><p class="muted">Sin imagen cargada en este bloque.</p></div>`;
      }
      requestAnimationFrame(() => {
        playerRunLog.events.push({ step: idx + 1, block: b.nombre, marker: `BLOCK_START:${mk}`, t_perf_ms: Math.round(performance.now() * 100) / 100, t_iso: new Date().toISOString() });
        inyectarMarkerSeguro(`BLOCK_START:${mk}`);
      });
    } else if (b.tipo === 'video') {
      const vidId = sanitizeId(b.video_id || b.marker || b.nombre, `VID_${idx + 1}`);
      if (b.media_url) {
        let vid = playerPreloadCache.get(b.media_url);
        if (vid) {
          playerPreloadCache.delete(b.media_url);
          try { vid.currentTime = 0; } catch {}
        } else {
          vid = document.createElement('video');
          vid.className = 'player-stim-vid';
          vid.src = b.media_url;
          vid.preload = 'auto';
          vid.playsInline = true;
        }
        vid.muted = false;
        vid.controls = false;
        vid.style.width = '100%';
        vid.style.height = '100%';
        vid.style.maxWidth = '100vw';
        vid.style.maxHeight = 'calc(100vh - 52px)';
        vid.style.objectFit = 'contain';
        vid.style.background = '#000';
        stage.append(vid);
        playerActiveVideo = vid;

        const subEvs = (Array.isArray(b.sub_eventos) ? b.sub_eventos : [])
          .map(e => ({ t_s: Number(e.t_s || 0), marker: String(e.marker || '').trim(), fired: false }))
          .filter(e => e.marker)
          .sort((a, c) => a.t_s - c.t_s);

        let stimStarted = false;
        const fireStimStart = (mediaTime = 0) => {
          if (stimStarted || !playerActive) return;
          stimStarted = true;
          const tPerf = Math.round(performance.now() * 100) / 100;
          playerRunLog.events.push({
            step: idx + 1, block: b.nombre, video_id: vidId,
            marker: `STIM_START|${vidId}`, media_time_s: Math.round(mediaTime * 10000) / 10000,
            t_perf_ms: tPerf, t_iso: new Date().toISOString(),
          });
          flashPhotodiode(120);
          inyectarMarkerSeguro(`STIM_START|${vidId}`);
        };

        const checkSubEvents = (curT) => {
          for (const ev of subEvs) {
            if (!ev.fired && curT >= ev.t_s) {
              ev.fired = true;
              const driftMs = Math.round((curT - ev.t_s) * 10000) / 10;
              const fullMk = `SUB_EVENT|${vidId}|${ev.marker}`;
              playerRunLog.events.push({
                step: idx + 1, block: b.nombre, video_id: vidId,
                marker: fullMk, target_s: ev.t_s, actual_video_s: Math.round(curT * 10000) / 10000,
                drift_ms: driftMs, t_perf_ms: Math.round(performance.now() * 100) / 100,
                t_iso: new Date().toISOString(),
              });
              flashPhotodiode(100);
              inyectarMarkerSeguro(fullMk);
            }
          }
          if (Number.isFinite(vid.duration) && vid.duration > 0) {
            $('plCountdown').textContent = `${Math.max(0, Math.ceil(vid.duration - curT))} s`;
          }
        };

        if (typeof vid.requestVideoFrameCallback === 'function') {
          const onVideoFrame = (_now, meta) => {
            if (!playerActive || playerActiveVideo !== vid) return;
            const mt = Number.isFinite(meta?.mediaTime) ? meta.mediaTime : vid.currentTime;
            if (!stimStarted) fireStimStart(mt);
            checkSubEvents(mt);
            if (!vid.ended && !vid.paused) {
              playerVfcHandle = vid.requestVideoFrameCallback(onVideoFrame);
            }
          };
          playerVfcHandle = vid.requestVideoFrameCallback(onVideoFrame);
        } else {
          vid.addEventListener('playing', () => {
            requestAnimationFrame(() => fireStimStart(vid.currentTime));
            const loop = () => {
              if (!playerActive || playerActiveVideo !== vid || vid.ended) return;
              checkSubEvents(vid.currentTime);
              playerRafHandle = requestAnimationFrame(loop);
            };
            playerRafHandle = requestAnimationFrame(loop);
          }, { once: true });
        }

        vid.onended = () => {
          if (!playerActive || playerActiveVideo !== vid) return;
          checkSubEvents(vid.duration || vid.currentTime);
          avanzarPasoPlayer();
        };

        try {
          await vid.play();
        } catch {
          // Si el navegador bloquea autoplay con audio, mostrar botón de desbloqueo inmediato
          const btn = document.createElement('button');
          btn.type = 'button'; btn.className = 'btn-primary';
          btn.style.position = 'absolute'; btn.style.padding = '12px 24px';
          btn.textContent = 'Iniciar reproducción con audio';
          btn.onclick = () => { btn.remove(); vid.play().catch(() => {}); };
          stage.append(btn);
        }
      } else {
        stage.innerHTML = `<div class="sam-box"><h2>${escapeHtml(b.nombre)}</h2><p class="muted">Sin video .mp4 cargado en este bloque.</p></div>`;
        requestAnimationFrame(() => {
          inyectarMarkerSeguro(`STIM_START|${vidId}`);
        });
      }
    } else if (b.tipo === 'cuestionario') {
      const box = document.createElement('div');
      box.className = 'sam-box';
      box.innerHTML = `<h2 style="margin:0 0 14px">${escapeHtml(b.titulo || b.nombre)}</h2>`;
      const answers = {};
      (b.preguntas || []).forEach(q => {
        const qDiv = document.createElement('div');
        qDiv.style.marginBottom = '16px';
        qDiv.innerHTML = `<div style="font-weight:600;margin-bottom:6px">${escapeHtml(q.texto)}</div>`;
        const scale = document.createElement('div');
        scale.className = 'sam-scale';
        for (let v = (q.min || 1); v <= (q.max || 9); v++) {
          const bt = document.createElement('button');
          bt.type = 'button'; bt.className = 'sam-btn'; bt.textContent = String(v);
          bt.onclick = () => {
            answers[q.id] = v;
            scale.querySelectorAll('.sam-btn').forEach(x => x.classList.toggle('selected', x === bt));
          };
          scale.append(bt);
        }
        qDiv.append(scale);
        box.append(qDiv);
      });
      const cont = document.createElement('button');
      cont.type = 'button'; cont.className = 'btn-primary';
      cont.style.width = '100%'; cont.style.padding = '10px';
      cont.textContent = 'Guardar respuestas y continuar';
      cont.onclick = async () => {
        if (currentTrialRecord) {
          currentTrialRecord.rt_ms = Math.round((performance.now() - currentStepStartPerf) * 10) / 10;
          currentTrialRecord.answers = answers;
        }
        playerRunLog.surveys.push({ block: b.nombre, answers, t_iso: new Date().toISOString() });
        await inyectarMarkerSeguro(`SURVEY:${mk}:${JSON.stringify(answers)}`);
        avanzarPasoPlayer();
      };
      box.append(cont);
      stage.append(box);
      requestAnimationFrame(() => inyectarMarkerSeguro(`BLOCK_START:${mk}`));
    } else if (b.tipo === 'choice_2afc') {
      const swapped = !!b.sides_swapped;
      const leftOpt = swapped ? (b.option_b || 'Marca B') : (b.option_a || 'Marca A');
      const rightOpt = swapped ? (b.option_a || 'Marca A') : (b.option_b || 'Marca B');
      const box = document.createElement('div');
      box.style.width = 'min(820px, 92vw)';
      box.style.textAlign = 'center';
      box.innerHTML = `
        <h2 style="margin:0 0 8px;font-size:26px;color:#f1f5f9">${escapeHtml(b.titulo || b.nombre)}</h2>
        <p style="margin:0 0 24px;color:#94a3b8;font-size:15px">${escapeHtml(b.texto || 'Elige una opción con clic o teclas A (Izquierda) / L (Derecha)')}</p>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:24px">
          <button type="button" id="pl2afcLeft" style="padding:40px 24px;font-size:22px;font-weight:700;background:#18212e;color:#f8fafc;border:2px solid #334155;border-radius:8px;cursor:pointer">
            <div style="font-size:12px;color:#60a5fa;margin-bottom:10px;font-family:monospace">[ A / ← ] IZQUIERDA</div>
            ${escapeHtml(leftOpt)}
          </button>
          <button type="button" id="pl2afcRight" style="padding:40px 24px;font-size:22px;font-weight:700;background:#18212e;color:#f8fafc;border:2px solid #334155;border-radius:8px;cursor:pointer">
            <div style="font-size:12px;color:#60a5fa;margin-bottom:10px;font-family:monospace">[ L / → ] DERECHA</div>
            ${escapeHtml(rightOpt)}
          </button>
        </div>
      `;
      const pick = async (side, chosenLabel, keyTag) => {
        const rtMs = Math.round((performance.now() - currentStepStartPerf) * 10) / 10;
        if (currentTrialRecord) {
          currentTrialRecord.key_pressed = keyTag;
          currentTrialRecord.rt_ms = rtMs;
          currentTrialRecord.choice_selected = chosenLabel;
          if (b.correct_key) {
            currentTrialRecord.correct = keyTag.toUpperCase() === String(b.correct_key).trim().toUpperCase();
          }
        }
        await inyectarMarkerSeguro(`RESP|2AFC|${side}|${sanitizeId(chosenLabel, side)}|${rtMs}ms`);
        avanzarPasoPlayer();
      };
      stage.append(box);
      box.querySelector('#pl2afcLeft').onclick = () => pick('LEFT', leftOpt, 'A');
      box.querySelector('#pl2afcRight').onclick = () => pick('RIGHT', rightOpt, 'L');
      b._pick2afc = pick;
      b._leftOpt = leftOpt;
      b._rightOpt = rightOpt;
      requestAnimationFrame(() => {
        flashPhotodiode(120);
        inyectarMarkerSeguro(`STIM_START|${mk}`);
      });
    } else if (b.tipo === 'recall_form') {
      const box = document.createElement('div');
      box.className = 'sam-box';
      box.style.width = 'min(680px, 94vw)';
      box.innerHTML = `<h2 style="margin:0 0 14px">${escapeHtml(b.titulo || b.nombre)}</h2>`;
      const answers = {};
      const items = Array.isArray(b.items) ? b.items : [];
      items.forEach(it => {
        const qDiv = document.createElement('div');
        qDiv.style.marginBottom = '16px';
        qDiv.innerHTML = `<div style="font-weight:600;margin-bottom:6px">${escapeHtml(it.texto)}</div>`;
        if (it.tipo === 'texto') {
          const ta = document.createElement('textarea');
          ta.rows = 3;
          ta.style.background = '#0f172a';
          ta.style.color = '#f8fafc';
          ta.style.border = '1px solid #334155';
          ta.placeholder = 'Escribe tu respuesta libre aquí...';
          ta.oninput = () => { answers[it.id] = ta.value.trim(); };
          qDiv.append(ta);
        } else if (it.tipo === 'slider') {
          const row = document.createElement('div');
          row.className = 'row';
          const rng = document.createElement('input');
          rng.type = 'range'; rng.min = '0'; rng.max = '100'; rng.value = '50'; rng.style.flex = '1';
          const valLbl = document.createElement('span');
          valLbl.className = 'mono'; valLbl.style.minWidth = '42px'; valLbl.textContent = '50';
          answers[it.id] = 50;
          rng.oninput = () => { valLbl.textContent = rng.value; answers[it.id] = Number(rng.value); };
          row.append(rng, valLbl);
          qDiv.append(row);
        } else if (it.tipo === 'likert5' || it.tipo === 'likert7') {
          const maxV = it.tipo === 'likert7' ? 7 : 5;
          const sc = document.createElement('div');
          sc.className = 'sam-scale';
          for (let v = 1; v <= maxV; v++) {
            const bt = document.createElement('button');
            bt.type = 'button'; bt.className = 'sam-btn'; bt.textContent = String(v);
            bt.onclick = () => {
              answers[it.id] = v;
              sc.querySelectorAll('.sam-btn').forEach(x => x.classList.toggle('selected', x === bt));
            };
            sc.append(bt);
          }
          qDiv.append(sc);
        } else if (it.tipo === 'choice') {
          const sc = document.createElement('div');
          sc.className = 'sam-scale';
          (it.opciones || ['Sí', 'No']).forEach(op => {
            const bt = document.createElement('button');
            bt.type = 'button'; bt.className = 'sam-btn'; bt.style.width = 'auto'; bt.style.padding = '0 14px';
            bt.textContent = op;
            bt.onclick = () => {
              answers[it.id] = op;
              sc.querySelectorAll('.sam-btn').forEach(x => x.classList.toggle('selected', x === bt));
            };
            sc.append(bt);
          });
          qDiv.append(sc);
        }
        box.append(qDiv);
      });
      const cont = document.createElement('button');
      cont.type = 'button'; cont.className = 'btn-primary';
      cont.style.width = '100%'; cont.style.padding = '10px';
      cont.textContent = 'Guardar cuestionario y continuar';
      cont.onclick = async () => {
        if (currentTrialRecord) {
          currentTrialRecord.rt_ms = Math.round((performance.now() - currentStepStartPerf) * 10) / 10;
          currentTrialRecord.answers = answers;
        }
        playerRunLog.surveys.push({ block: b.nombre, answers, t_iso: new Date().toISOString() });
        await inyectarMarkerSeguro(`RECALL:${mk}`);
        avanzarPasoPlayer();
      };
      box.append(cont);
      stage.append(box);
      requestAnimationFrame(() => inyectarMarkerSeguro(`BLOCK_START:${mk}`));
    } else {
      const box = document.createElement('div');
      box.style.maxWidth = '700px';
      box.innerHTML = `
        <h1 style="font-size:30px;margin:0 0 14px;color:var(--ink)">${escapeHtml(b.titulo || b.nombre)}</h1>
        <p style="font-size:17px;color:var(--ink-secondary);line-height:1.6">${escapeHtml(b.texto || '')}</p>
      `;
      if (b.avanzar_tecla || !Number(b.duracion_s)) {
        const btn = document.createElement('button');
        btn.type = 'button'; btn.className = 'btn-primary';
        btn.style.marginTop = '22px'; btn.style.padding = '10px 24px'; btn.style.fontSize = '14px';
        btn.textContent = 'Continuar (Espacio)';
        btn.onclick = avanzarPasoPlayer;
        box.append(btn);
      }
      stage.append(box);
      requestAnimationFrame(() => {
        playerRunLog.events.push({ step: idx + 1, block: b.nombre, marker: `BLOCK_START:${mk}`, t_perf_ms: Math.round(performance.now() * 100) / 100, t_iso: new Date().toISOString() });
        inyectarMarkerSeguro(`BLOCK_START:${mk}`);
      });
    }

    const dur = Number(b.duracion_s) || 0;
    if (dur > 0 && !['cuestionario', 'recall_form'].includes(b.tipo)) {
      let rem = dur;
      $('plCountdown').textContent = `${rem.toFixed(0)} s`;
      playerTickInt = setInterval(() => {
        rem = Math.max(0, rem - 0.5);
        $('plCountdown').textContent = `${Math.ceil(rem)} s`;
      }, 500);
      playerTimer = setTimeout(() => avanzarPasoPlayer(), dur * 1000);
    }
  }

  async function avanzarPasoPlayer() {
    if (!playerActive) return;
    emitirFinBloqueActual();
    mostrarPasoPlayer(playerIdx + 1);
  }

  async function finalizarExperimento(aborted = false) {
    if (!playerActive) return;
    emitirFinBloqueActual();
    limpiarTimersPlayer();
    playerActive = false;
    playerPreloadCache.clear();
    if (document.fullscreenElement) {
      try { await document.exitFullscreen(); } catch {}
    }

    let recordedFile = null;
    if (playerAutoLslStarted) {
      await inyectarMarkerSeguro(aborted ? 'EXP_ABORT' : 'EXP_END');
      try {
        const stopRes = await (await api('api/lsl/stop', 'POST', '{}')).json();
        recordedFile = stopRes.file_name;
      } catch {}
    }

    playerRunLog.finished_at = new Date().toISOString();
    playerRunLog.aborted = aborted;
    playerRunLog.xdf_file = recordedFile;
    let runSaveRes = null;
    try { runSaveRes = await (await api('api/experiments/run-log', 'POST', JSON.stringify(playerRunLog))).json(); } catch {}
    const trialsCsvUrl = runSaveRes?.trials_csv_url || '';

    const stage = $('plStage');
    stage.innerHTML = `
      <div class="sam-box" style="text-align:center">
        <h2 style="margin:0 0 8px">${aborted ? 'Experimento detenido' : 'Experimento completado'}</h2>
        <p class="muted">${recordedFile ? `Grabación XDF guardada: <code>${escapeHtml(recordedFile)}</code>` : 'Registro de ensayos, RT y encuestas guardado.'}</p>
        <div class="row" style="justify-content:center;flex-wrap:wrap;margin-top:18px">
          ${trialsCsvUrl ? `<a class="btn" href="${escapeHtml(trialsCsvUrl)}" download style="padding:9px 16px">Descargar Log CSV (PsychoPy)</a>` : ''}
          ${recordedFile ? '<button type="button" id="plEegNowBtn" class="btn-primary" style="padding:9px 16px">Abrir en Análisis EEG</button>' : ''}
          ${recordedFile ? '<button type="button" id="plAnalyzeNowBtn" style="padding:9px 16px">Abrir en Resultados</button>' : ''}
          <button type="button" id="plCloseBtn" style="padding:9px 16px">Volver al Diseñador</button>
        </div>
      </div>
    `;
    $('plCloseBtn').onclick = () => { $('expPlayerOverlay').hidden = true; cargarBiblioteca(); };
    if (recordedFile && $('plEegNowBtn')) {
      $('plEegNowBtn').onclick = () => {
        $('expPlayerOverlay').hidden = true;
        window.Studio.analizarEegDesdeGrabacion?.(recordedFile);
      };
    }
    if (recordedFile && $('plAnalyzeNowBtn')) {
      $('plAnalyzeNowBtn').onclick = async () => {
        $('plAnalyzeNowBtn').disabled = true;
        $('expPlayerOverlay').hidden = true;
        const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: recordedFile }))).json();
        await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
      };
    }
  }

  $('expRunBtn').onclick = () => iniciarExperimento().catch(e => setExpStatus(e.message, true));
  $('plAbortBtn').onclick = () => finalizarExperimento(true);

  document.addEventListener('keydown', e => {
    if (!playerActive) return;
    if (e.key === 'Escape') { e.preventDefault(); finalizarExperimento(true); return; }
    const cur = playerQueue[playerIdx];
    if (!cur) return;

    // Atajos de teclado para Comparación 2AFC (A / ArrowLeft = Izq, L / ArrowRight = Der)
    if (cur.tipo === 'choice_2afc' && cur._pick2afc) {
      const k = e.key.toLowerCase();
      if (k === 'a' || e.key === 'ArrowLeft') { e.preventDefault(); cur._pick2afc('LEFT', cur._leftOpt, 'A'); return; }
      if (k === 'l' || e.key === 'ArrowRight') { e.preventDefault(); cur._pick2afc('RIGHT', cur._rightOpt, 'L'); return; }
    }

    // Captura de Teclas Permitidas + RT en ms (estilo PsychoPy)
    if (cur.allowed_keys && !['cuestionario', 'recall_form', 'washout'].includes(cur.tipo)) {
      const allowed = String(cur.allowed_keys).split(/[,;\s]+/).map(s => s.trim().toLowerCase()).filter(Boolean);
      const pressed = e.key.toLowerCase();
      if (allowed.includes(pressed)) {
        e.preventDefault();
        const rtMs = Math.round((performance.now() - currentStepStartPerf) * 10) / 10;
        if (currentTrialRecord) {
          currentTrialRecord.key_pressed = e.key.toUpperCase();
          currentTrialRecord.rt_ms = rtMs;
          if (cur.correct_key) {
            currentTrialRecord.correct = pressed === String(cur.correct_key).trim().toLowerCase();
          }
        }
        inyectarMarkerSeguro(`RESP|${e.key.toUpperCase()}|${rtMs}ms`);
        avanzarPasoPlayer();
        return;
      }
    }

    if (e.key === ' ') {
      if (!['cuestionario', 'recall_form', 'choice_2afc', 'washout'].includes(cur.tipo) && cur.avanzar_tecla !== false) {
        e.preventDefault();
        if (currentTrialRecord && !currentTrialRecord.rt_ms) {
          currentTrialRecord.key_pressed = 'SPACE';
          currentTrialRecord.rt_ms = Math.round((performance.now() - currentStepStartPerf) * 10) / 10;
        }
        avanzarPasoPlayer();
      }
    }
  });

  window.Studio.onEnterExperiments = cargarBiblioteca;
})();

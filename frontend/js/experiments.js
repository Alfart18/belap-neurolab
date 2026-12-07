/* ==========================================================================
   experiments.js — Diseñador de Experimentos + Reproductor a Pantalla Completa
   Sincronizado con streams LSL reales (liblsl 1.18) cuando hay equipos activos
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

  function setExpStatus(msg, isErr = false) {
    const el = $('expStatusBar');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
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
          if (r.xdf_file) {
            const acts = document.createElement('div');
            acts.className = 'row';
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
      $('expRandomize').checked = !!currentExp.aleatorizar_estimulos;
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
      const durTxt = Number(b.duracion_s) > 0 ? `${b.duracion_s} s` : 'Manual';
      card.innerHTML = `
        <div class="row" style="min-width:0;flex:1">
          <span class="exp-idx">${i + 1}</span>
          <div style="min-width:0">
            <div class="row" style="gap:6px">
              <strong style="font-size:13px">${escapeHtml(b.nombre)}</strong>
              <span class="badge primary">${escapeHtml(b.tipo)}</span>
            </div>
            <div class="muted mono" style="font-size:11px">Duración: ${durTxt} · Marker: ${escapeHtml(b.marker || '—')}</div>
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

  function renderPropiedades() {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    $('expPropEmpty').hidden = !!b;
    $('expPropForm').hidden = !b;
    $('expDelBlkBtn').hidden = !b;
    if (!b) return;

    $('epNombre').value = b.nombre || '';
    $('epDuracion').value = Number(b.duracion_s || 0);
    $('epMarker').value = b.marker || '';
    $('epAvanzarTecla').checked = b.avanzar_tecla !== false;
    $('epTitulo').value = b.titulo || '';
    $('epTexto').value = b.texto || '';

    const isMedia = (b.tipo === 'imagen' || b.tipo === 'video');
    $('epMediaRow').hidden = !isMedia;
    if (isMedia) $('epMediaName').textContent = b.media_name || 'Sin archivo';

    const isSurvey = (b.tipo === 'cuestionario');
    $('epSurveyRow').hidden = !isSurvey;
    if (isSurvey) {
      const qs = b.preguntas || [];
      $('epSurveyLines').value = qs.map(q => q.texto).join('\n');
    }
  }

  function syncPropiedadesABloque() {
    const b = currentExp?.bloques?.[selectedBlkIdx];
    if (!b) return;
    b.nombre = $('epNombre').value.trim() || 'Bloque';
    b.duracion_s = Math.max(0, Number($('epDuracion').value) || 0);
    b.marker = $('epMarker').value.trim();
    b.avanzar_tecla = $('epAvanzarTecla').checked;
    b.titulo = $('epTitulo').value;
    b.texto = $('epTexto').value;
    if (b.tipo === 'cuestionario') {
      const lines = $('epSurveyLines').value.split('\n').map(l => l.trim()).filter(Boolean);
      b.preguntas = lines.map((txt, i) => ({ id: 'q' + (i + 1), texto: txt, min: 1, max: 9 }));
    }
    renderTimelineExp();
  }

  ['epNombre', 'epDuracion', 'epMarker', 'epAvanzarTecla', 'epTitulo', 'epTexto', 'epSurveyLines'].forEach(id => {
    $(id).oninput = syncPropiedadesABloque;
    $(id).onchange = syncPropiedadesABloque;
  });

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
        baseline: { nombre: 'Línea Base', duracion_s: 5, avanzar_tecla: false, titulo: 'Línea Base', texto: 'Mantén la mirada en la cruz central y relájate.', marker: `BASELINE_${n}` },
        imagen: { nombre: `Imagen ${n}`, duracion_s: 6, avanzar_tecla: true, titulo: '', texto: '', marker: `IMG_${n}` },
        video: { nombre: `Video ${n}`, duracion_s: 15, avanzar_tecla: true, titulo: '', texto: '', marker: `VID_${n}` },
        estimulo_texto: { nombre: `Estímulo ${n}`, duracion_s: 6, avanzar_tecla: true, titulo: `Estímulo ${n}`, texto: 'Contenido visual o pregunta en pantalla.', marker: `STIM_${n}` },
        cuestionario: {
          nombre: `Encuesta SAM ${n}`, duracion_s: 0, avanzar_tecla: false, titulo: 'Evaluación subjetiva',
          preguntas: [
            { id: 'valencia', texto: 'Valencia (1 = Desagradable · 9 = Muy agradable)', min: 1, max: 9 },
            { id: 'activacion', texto: 'Activación emocional (1 = Calmado · 9 = Muy excitado)', min: 1, max: 9 },
          ],
          marker: `SAM_${n}`,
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
      nombre: 'Nuevo Protocolo',
      descripcion: '',
      aleatorizar_estimulos: false,
      grabar_lsl_auto: true,
      bloques: [],
    };
    selectedBlkIdx = -1;
    $('expNameInput').value = currentExp.nombre;
    $('expAutoLsl').checked = true;
    $('expRandomize').checked = false;
    renderTimelineExp(); renderPropiedades();
    setExpStatus('Nuevo protocolo creado. Añade bloques y pulsa Guardar.');
  };

  async function guardarExperimentoActual() {
    if (!currentExp) return;
    currentExp.nombre = $('expNameInput').value.trim() || 'Protocolo de Estudio';
    currentExp.grabar_lsl_auto = $('expAutoLsl').checked;
    currentExp.aleatorizar_estimulos = $('expRandomize').checked;
    const res = await (await api('api/experiments/save', 'POST', JSON.stringify(currentExp))).json();
    currentExp = res.experiment;
    setExpStatus(`Protocolo '${currentExp.nombre}' guardado.`);
    await cargarBiblioteca();
  }
  $('expSaveBtn').onclick = () => guardarExperimentoActual().catch(e => setExpStatus(e.message, true));

  // ==================== REPRODUCTOR DE ESTÍMULOS ====================
  async function inyectarMarkerSeguro(label) {
    if (!playerAutoLslStarted || !label) return;
    try { await api('api/lsl/marker', 'POST', JSON.stringify({ label })); } catch {}
  }

  async function iniciarExperimento() {
    if (!currentExp || !currentExp.bloques?.length) {
      return setExpStatus('Añade al menos un bloque antes de ejecutar el experimento.', true);
    }
    await guardarExperimentoActual();
    const part = $('expRunPartInput').value.trim() || 'P001';

    const blks = currentExp.bloques.map(b => ({ ...b }));
    if (currentExp.aleatorizar_estimulos) {
      const stimIdx = [];
      blks.forEach((b, i) => { if (['imagen', 'video', 'estimulo_texto'].includes(b.tipo)) stimIdx.push(i); });
      const shuffled = [...stimIdx].sort(() => Math.random() - 0.5);
      const copy = [...blks];
      stimIdx.forEach((origI, k) => { blks[origI] = copy[shuffled[k]]; });
    }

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
      started_at: new Date().toISOString(),
      events: [],
      surveys: [],
      xdf_file: null,
    };

    $('plExpTitle').textContent = `${currentExp.nombre} · ${part}`;
    $('plRecBadge').hidden = !playerAutoLslStarted;
    $('expPlayerOverlay').hidden = false;
    await inyectarMarkerSeguro('EXP_START:' + currentExp.id);
    mostrarPasoPlayer(0);
  }

  function limpiarTimersPlayer() {
    if (playerTimer) { clearTimeout(playerTimer); playerTimer = null; }
    if (playerTickInt) { clearInterval(playerTickInt); playerTickInt = null; }
  }

  async function mostrarPasoPlayer(idx) {
    limpiarTimersPlayer();
    if (!playerActive) return;
    if (idx >= playerQueue.length) {
      return finalizarExperimento(false);
    }
    playerIdx = idx;
    const b = playerQueue[idx];
    $('plStepBadge').textContent = `${idx + 1} / ${playerQueue.length} · ${b.nombre}`;
    $('plCountdown').textContent = '';
    const mk = b.marker || `BLK_${idx + 1}`;
    const stage = $('plStage');
    stage.replaceChildren();

    if (b.tipo === 'baseline') {
      stage.innerHTML = `
        <div class="player-cross">+</div>
        <p class="muted" style="margin-top:24px;font-size:15px">${escapeHtml(b.texto || 'Mantén la mirada en la cruz central.')}</p>
      `;
    } else if (b.tipo === 'imagen') {
      if (b.media_url) {
        stage.innerHTML = `<img class="player-stim-img" src="${b.media_url}" alt="${escapeHtml(b.nombre)}">`;
      } else {
        stage.innerHTML = `<div class="sam-box"><h2>${escapeHtml(b.titulo || b.nombre)}</h2><p class="muted">Sin imagen cargada en este bloque.</p></div>`;
      }
    } else if (b.tipo === 'video') {
      if (b.media_url) {
        const vid = document.createElement('video');
        vid.className = 'player-stim-vid';
        vid.src = b.media_url;
        vid.autoplay = true;
        vid.controls = false;
        vid.onended = () => avanzarPasoPlayer();
        stage.append(vid);
      } else {
        stage.innerHTML = `<div class="sam-box"><h2>${escapeHtml(b.nombre)}</h2><p class="muted">Sin video cargado.</p></div>`;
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
        playerRunLog.surveys.push({ block: b.nombre, answers, t_iso: new Date().toISOString() });
        await inyectarMarkerSeguro(`SURVEY:${mk}:${JSON.stringify(answers)}`);
        avanzarPasoPlayer();
      };
      box.append(cont);
      stage.append(box);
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
    }

    // Sincronizar marcador LSL al siguiente frame de pantalla (VSync) tras pintar el estímulo en DOM
    requestAnimationFrame(() => {
      const tPerf = Math.round(performance.now() * 100) / 100;
      playerRunLog.events.push({ step: idx + 1, block: b.nombre, marker: mk, t_perf_ms: tPerf, t_iso: new Date().toISOString() });
      inyectarMarkerSeguro(`BLOCK_START:${mk}`);
    });

    const dur = Number(b.duracion_s) || 0;
    if (dur > 0 && b.tipo !== 'cuestionario') {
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
    const cur = playerQueue[playerIdx];
    if (cur) await inyectarMarkerSeguro(`BLOCK_END:${cur.marker || cur.nombre}`);
    mostrarPasoPlayer(playerIdx + 1);
  }

  async function finalizarExperimento(aborted = false) {
    limpiarTimersPlayer();
    if (!playerActive) return;
    playerActive = false;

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
    try { await api('api/experiments/run-log', 'POST', JSON.stringify(playerRunLog)); } catch {}

    const stage = $('plStage');
    stage.innerHTML = `
      <div class="sam-box" style="text-align:center">
        <h2 style="margin:0 0 8px">${aborted ? 'Experimento detenido' : 'Experimento completado'}</h2>
        <p class="muted">${recordedFile ? `Grabación XDF guardada: <code>${escapeHtml(recordedFile)}</code>` : 'Registro de ejecución y encuestas guardado (sin streams LSL activos durante esta prueba).'}</p>
        <div class="row" style="justify-content:center;margin-top:18px">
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
    if (e.key === 'Escape') { e.preventDefault(); finalizarExperimento(true); }
    else if (e.key === ' ') {
      const cur = playerQueue[playerIdx];
      if (cur && cur.tipo !== 'cuestionario' && cur.avanzar_tecla !== false) {
        e.preventDefault();
        avanzarPasoPlayer();
      }
    }
  });

  window.Studio.onEnterExperiments = cargarBiblioteca;
})();

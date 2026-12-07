/* ==========================================================================
   batch.js — Procesamiento por lotes (múltiples participantes Tobii G3)
   ========================================================================== */
(() => {
  const { $, api, clasificarArchivo, leerParametros, escapeHtml } = window.Studio;
  let batchSessions = [], batchTemplate = null;

  $('pickBatchDir').onclick = () => $('batchDirInput').click();
  $('pickBatchTpl').onclick = () => $('batchTplInput').click();

  $('batchTplInput').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {
      const tpl = JSON.parse(await f.text());
      if (!Array.isArray(tpl.apartados)) throw Error('Plantilla inválida.');
      batchTemplate = tpl;
      const roiTxt = tpl.recorte ? ' + ROI' : '';
      $('batchTplInfo').textContent = `Plantilla: ${tpl.apartados.length} áreas${roiTxt}`;
      $('batchTplInfo').className = 'badge ok';
    } catch (err) {
      $('batchTplInfo').textContent = 'Error en plantilla: ' + err.message;
      $('batchTplInfo').className = 'badge bad';
    }
    e.target.value = '';
  };

  $('batchDirInput').onchange = e => {
    const grupos = {};
    for (const f of e.target.files) {
      const rel = f.webkitRelativePath || f.name;
      const partes = rel.split('/');
      const carpeta = partes.length > 1 ? partes.slice(0, -1).join('/') : 'Raíz';
      const nombre = partes.length > 1 ? partes[partes.length - 2] : 'Grabación';
      const k = clasificarArchivo(f); if (!k) continue;
      if (!grupos[carpeta]) grupos[carpeta] = { nombre, carpeta, files: {} };
      grupos[carpeta].files[k] = f;
    }
    batchSessions = Object.values(grupos).filter(g => g.files.gaze).sort((a, b) => a.nombre.localeCompare(b.nombre));
    $('batchSummary').hidden = false;
    $('batchCount').textContent = `${batchSessions.length} sesiones válidas detectadas (con gazedata)`;
    $('batchProgress').style.width = '0%';
    $('batchStatus').textContent = batchSessions.length ? 'Listo para procesar en lote.' : 'No se encontraron subcarpetas con gazedata.';
    $('batchStatus').classList.toggle('err', !batchSessions.length);

    const tb = $('batchRows'); tb.replaceChildren();
    batchSessions.forEach((s, i) => {
      const tr = document.createElement('tr');
      const tags = ['gaze', 'video', 'imu', 'events', 'participant', 'recording']
        .filter(k => s.files[k]).map(k => `<span class="badge ok">${k}</span>`).join(' ');
      tr.innerHTML = `<td>${i + 1}</td><td><strong>${escapeHtml(s.nombre)}</strong></td><td>${tags}</td><td id="bst-${i}">Pendiente</td>`;
      tb.append(tr);
    });
  };

  function extraerMetaVideoLocal(videoFile) {
    return new Promise(resolve => {
      const v = document.createElement('video'), u = URL.createObjectURL(videoFile);
      let done = false;
      const fin = res => { if (done) return; done = true; URL.revokeObjectURL(u); resolve(res); };
      const timer = setTimeout(() => fin({ ancho: 1920, alto: 1080, duracion: null, imagen: null }), 6000);
      v.muted = true; v.preload = 'auto'; v.src = u;
      v.onloadeddata = () => {
        try { v.currentTime = Math.min(1.0, (v.duration || 1) * 0.1); }
        catch { clearTimeout(timer); fin({ ancho: v.videoWidth || 1920, alto: v.videoHeight || 1080, duracion: v.duration || null, imagen: null }); }
      };
      v.onseeked = () => {
        clearTimeout(timer); let img = null;
        try { const c = document.createElement('canvas'); c.width = v.videoWidth; c.height = v.videoHeight; c.getContext('2d').drawImage(v, 0, 0); img = c.toDataURL('image/jpeg', 0.8); } catch {}
        fin({ ancho: v.videoWidth || 1920, alto: v.videoHeight || 1080, duracion: v.duration || null, imagen: img });
      };
      v.onerror = () => { clearTimeout(timer); fin({ ancho: 1920, alto: 1080, duracion: null, imagen: null }); };
    });
  }

  $('runBatchBtn').onclick = async () => {
    if (!batchSessions.length) return;
    $('runBatchBtn').disabled = true;
    const st = $('batchStatus'); st.classList.remove('err');
    try {
      const { params, modo_ivt, fps } = leerParametros();
      const usarEventos = $('batchUseEvents').checked;
      const cats = ['experimento', ...($('batchIncludeTtl').checked ? ['ttl'] : [])];
      const recortarAoi = $('batchCropToAoi').checked;
      const filtrarCrop = $('batchFilterCrop').checked;
      const batchId = await (await api('lote/iniciar', 'POST', '')).text();

      for (let i = 0; i < batchSessions.length; i++) {
        const s = batchSessions[i], cell = $('bst-' + i);
        cell.textContent = 'Subiendo sensores...';
        st.textContent = `Procesando ${i + 1} de ${batchSessions.length}: ${s.nombre}`;
        for (const [k, nombre] of [['gaze', 'gazedata'], ['imu', 'imudata'], ['events', 'eventdata'], ['participant', 'participant'], ['recording', 'recording.g3']]) {
          if (s.files[k]) await api(`lote/${batchId}/${i}/${nombre}`, 'PUT', s.files[k]);
        }
        let vInfo = { ancho: 1920, alto: 1080, duracion: null, imagen: null };
        if (s.files.video) { cell.textContent = 'Leyendo escena...'; vInfo = await extraerMetaVideoLocal(s.files.video); }

        let apartados = [], recorte = null;
        if (batchTemplate) {
          const sx = vInfo.ancho / (batchTemplate.referencia_ancho || vInfo.ancho);
          const sy = vInfo.alto / (batchTemplate.referencia_alto || vInfo.alto);
          if (Array.isArray(batchTemplate.apartados)) {
            apartados = batchTemplate.apartados.map(a => {
              if (a.tipo === 'poly' && Array.isArray(a.puntos)) {
                const pts = a.puntos.map(p => [Math.round(p[0] * sx), Math.round(p[1] * sy)]);
                const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
                return { nombre: String(a.nombre), tipo: 'poly', puntos: pts, x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys) };
              }
              return { nombre: String(a.nombre), tipo: 'rect', x1: Math.round(a.x1 * sx), x2: Math.round(a.x2 * sx), y1: Math.round(a.y1 * sy), y2: Math.round(a.y2 * sy) };
            });
          }
          if (batchTemplate.recorte) {
            recorte = {
              x1: Math.round(batchTemplate.recorte.x1 * sx), x2: Math.round(batchTemplate.recorte.x2 * sx),
              y1: Math.round(batchTemplate.recorte.y1 * sy), y2: Math.round(batchTemplate.recorte.y2 * sy),
            };
          }
        }

        cell.textContent = 'Analizando...';
        const rItem = await (await api(`lote/${batchId}/${i}/procesar`, 'POST', JSON.stringify({
          etiqueta: s.nombre, ancho: vInfo.ancho, alto: vInfo.alto, duracion: vInfo.duracion,
          imagen: vInfo.imagen, apartados, recorte,
          recortar_aoi: recortarAoi, filtrar_metricas_recorte: filtrarCrop,
          usar_eventos: usarEventos, categorias: cats, params, modo_ivt, fps,
        }))).json();
        cell.innerHTML = `<span class="badge ok">${rItem.bloques} bloq. · ${rItem.cobertura}%</span>`;
        $('batchProgress').style.width = `${Math.round(((i + 1) / batchSessions.length) * 95)}%`;
      }

      st.textContent = 'Consolidando Excel maestro y vista de resultados...';
      const fin = await (await api(`lote/${batchId}/finalizar`, 'POST', '')).json();
      $('batchProgress').style.width = '100%';
      st.textContent = `Lote finalizado: ${batchSessions.length} grabaciones consolidadas.`;
      await window.Studio.abrirInformeEnEstudio(fin.report_id, fin.data_url, fin.url, fin.excel, fin.pdf);
    } catch (err) {
      st.textContent = 'Error en lote: ' + err.message; st.classList.add('err');
    } finally { $('runBatchBtn').disabled = false; }
  };
})();

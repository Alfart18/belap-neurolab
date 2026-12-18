/* ==========================================================================
   recording_view.js — Vista 3 (Grabación/Marcadores), Gestor de Archivos y Configuración
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  const ALLOWED_KEYS = ['Space', 'Tab', 'Enter', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12'];
  let knownStreams = [];
  let selectedUids = new Set();
  let monitoredUids = new Set();
  let isRecording = false;
  let lastRecordedFile = null;
  let lastRecordedSize = 0;
  let statusPollTimer = null;

  function setRecStatus(msg, isErr = false) {
    const el = $('recStatusBar');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  function fmtSize(bytes) {
    if (!bytes) return '0 KB';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
  }

  function fmtTimer(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const rem = s - m * 60;
    return `${String(m).padStart(2, '0')}:${rem < 10 ? '0' : ''}${rem.toFixed(1)}`;
  }

  function actualizarPreviewBids() {
    const slug = (v, fb) => (v || '').trim().replace(/[^A-Za-z0-9_-]+/g, '') || fb;
    const ext = $('recCompress')?.checked ? '.xdfz' : '.xdf';
    const name = `sub-${slug($('recPart')?.value, 'P001')}_ses-${slug($('recSes')?.value, 'S001')}_task-${slug($('recTask')?.value, 'Default')}_run-${slug($('recRun')?.value, '001')}${ext}`;
    if ($('recPreviewName')) $('recPreviewName').textContent = name;
  }
  ['recPart', 'recSes', 'recTask', 'recRun', 'recCompress'].forEach(id => {
    if ($(id)) {
      $(id).oninput = actualizarPreviewBids;
      $(id).onchange = actualizarPreviewBids;
    }
  });
  window.Studio.actualizarPreviewBids = actualizarPreviewBids;

  function renderStreams(activeStats = []) {
    const list = $('lslStreamList');
    if (!list) return;
    if (!knownStreams.length) {
      list.innerHTML = '<div class="empty-state">No se detectaron streams LSL activos. Enciende tu equipo (o activa el Simulador en Vista 1) y pulsa <strong>Buscar streams LSL</strong>.</div>';
      return;
    }

    const statsMap = new Map(activeStats.map(s => [s.uid, s]));
    list.replaceChildren();
    knownStreams.forEach(st => {
      const checked = selectedUids.has(st.uid);
      const live = statsMap.get(st.uid);
      const isMon = monitoredUids.has(st.uid);
      const row = document.createElement('div');
      row.className = 'stream-row' + (checked ? ' selected' : '');

      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = checked;
      cb.disabled = isRecording;
      cb.onchange = () => {
        if (cb.checked) selectedUids.add(st.uid);
        else selectedUids.delete(st.uid);
        row.classList.toggle('selected', cb.checked);
      };

      const info = document.createElement('div');
      info.style.minWidth = '0';
      const srTxt = st.nominal_srate ? `${st.nominal_srate} Hz` : 'Irregular';
      const gapNote = live && live.gap_count > 0 ? ` · <span style="color:var(--danger)">${live.gap_count} huecos</span>` : '';
      info.innerHTML = `
        <div class="row" style="gap:6px">
          <strong style="font-size:13px">${escapeHtml(st.name)}</strong>
          <span class="badge primary">${escapeHtml(st.model_name || st.type || 'LSL')}</span>
          ${isMon ? '<span class="badge ok">En monitor</span>' : ''}
        </div>
        <div class="muted mono" style="font-size:11px;margin-top:2px">
          ${st.channel_count} ch · ${srTxt} · ${escapeHtml(st.channel_format)} · ${escapeHtml(st.hostname || 'local')}
          ${live ? ` · <strong>${live.samples.toLocaleString()} muestras (${live.live_hz} Hz)</strong>${gapNote}` : ''}
        </div>
      `;

      const monBtn = document.createElement('button');
      monBtn.type = 'button';
      monBtn.className = 'btn-sm' + (isMon ? ' btn-primary' : '');
      monBtn.textContent = isMon ? 'En monitor' : 'Monitorear';
      monBtn.disabled = st.channel_format === 'string';
      monBtn.onclick = async () => {
        await window.Studio.toggleMonitorStream?.(st.uid);
        renderStreams(activeStats);
      };

      const isLiveRec = isRecording && !!live;
      const badge = document.createElement('span');
      badge.className = isLiveRec ? 'badge bad' : 'badge ok';
      badge.textContent = isLiveRec ? 'Grabando' : 'Disponible';

      row.append(cb, info, monBtn, badge);
      list.append(row);
    });
  }

  function aplicarEstadoLsl(st) {
    isRecording = !!st.recording;
    if (Array.isArray(st.monitor_uids)) {
      monitoredUids = new Set(st.monitor_uids);
    }

    const eng = $('lslEngineBadge');
    if (eng) {
      if (st.liblsl_available) {
        const maj = Math.floor((st.liblsl_version || 118) / 100);
        const min = (st.liblsl_version || 118) % 100;
        eng.textContent = `liblsl ${maj}.${min}`;
        eng.className = 'badge ok';
      } else {
        eng.textContent = 'liblsl no disponible';
        eng.className = 'badge bad';
      }
    }

    if (Array.isArray(st.streams)) {
      const prevIds = new Set(knownStreams.map(s => s.uid));
      knownStreams = st.streams;
      knownStreams.forEach(s => { if (!prevIds.has(s.uid)) selectedUids.add(s.uid); });
      const currIds = new Set(knownStreams.map(s => s.uid));
      [...selectedUids].forEach(u => { if (!currIds.has(u)) selectedUids.delete(u); });
    }

    if ($('recBanner')) $('recBanner').classList.toggle('is-recording', isRecording);
    if ($('recStateLbl')) $('recStateLbl').textContent = isRecording ? 'Grabación en curso · XDF' : 'Estado de grabación · En espera';
    if ($('recTimer')) $('recTimer').textContent = fmtTimer(st.elapsed_s);
    if ($('recActiveFile')) $('recActiveFile').textContent = isRecording ? st.file_name : (lastRecordedFile || '—');
    if ($('recFileSize')) $('recFileSize').textContent = fmtSize(isRecording ? st.size_bytes : (st.size_bytes || lastRecordedSize));
    if ($('recMarkerCount')) $('recMarkerCount').textContent = String(st.marker_count || 0);

    $('recStartBtn').hidden = isRecording;
    $('recStopBtn').hidden = !isRecording;
    $('topRecPill').hidden = !isRecording;

    document.querySelectorAll('.rec-quick-mk').forEach(b => { b.disabled = !isRecording; });
    $('recCustomMarker').disabled = !isRecording;
    $('recSendMarkerBtn').disabled = !isRecording;

    const feed = $('recMarkerFeed');
    if (feed) {
      feed.replaceChildren();
      (st.recent_markers || []).forEach(m => {
        const sp = document.createElement('span');
        sp.className = 'marker-chip';
        sp.textContent = `[${Number(m.t_rel).toFixed(1)}s] ${m.label}`;
        feed.append(sp);
      });
    }

    renderStreams(st.active_stats || []);
    window.Studio.renderCheckingDeviceList?.();
  }

  async function refrescarStreamsLsl() {
    const btn = $('recRefreshBtn');
    if (btn) btn.disabled = true;
    try {
      const res = await (await api('api/lsl/refresh', 'POST', JSON.stringify({ timeout: 0.9 }))).json();
      aplicarEstadoLsl(res.status);
      const n = (res.streams || []).length;
      setRecStatus(n > 0 ? `Se detectaron ${n} stream(s) LSL activos.` : '0 streams LSL activos. Conecta tus equipos o inicia el Simulador.');
    } catch (err) {
      setRecStatus('Error buscando streams LSL: ' + err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderSyncAuditHtml(aud) {
    const stMap = { ok: ['Sincronización OK', 'badge ok'], warn: ['Revisar jitter/huecos', 'badge warn'], bad: ['Pérdida de muestras', 'badge bad'] };
    const [lbl, cls] = stMap[aud.overall_status] || ['Auditado', 'badge'];
    const warnHtml = (aud.warnings && aud.warnings.length)
      ? `<div class="status-bar err" style="margin:0 0 10px">${aud.warnings.map(escapeHtml).join('<br>')}</div>`
      : '<div class="status-bar" style="margin:0 0 10px">Integridad temporal verificada sin huecos críticos ni desfase de relojes.</div>';
    const rows = (aud.streams || []).map(s => `
      <tr>
        <td><strong>${escapeHtml(s.name)}</strong></td>
        <td>${escapeHtml(s.type)}</td>
        <td class="mono">${s.nominal_srate_hz ?? s.nominal_srate ?? 0} Hz</td>
        <td class="mono">${s.effective_srate_hz ?? s.effective_srate ?? 0} Hz</td>
        <td class="mono">${Number(s.samples || 0).toLocaleString()}</td>
        <td class="mono">${s.gap_count} (${s.dropped_samples_est} est.)</td>
        <td class="mono">${s.jitter_p95_ms} ms</td>
        <td><span class="badge ${s.status === 'ok' ? 'ok' : (s.status === 'warn' ? 'warn' : 'bad')}">${escapeHtml(s.status)}</span></td>
      </tr>
    `).join('');
    const tableHtml = `
      <table class="data-tbl">
        <thead><tr><th>Stream</th><th>Tipo</th><th>Nominal</th><th>Efectiva</th><th>Muestras</th><th>Huecos</th><th>Jitter P95</th><th>Estado</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    `;
    return { lbl, cls, warnHtml, tableHtml, subtitle: `${aud.file_name} · ${aud.duration_s} s · Solapamiento multimodal: ${aud.overlap_pct}%` };
  }

  function mostrarAuditoriaSync(aud) {
    if (!aud) return;
    const built = renderSyncAuditHtml(aud);

    // Mostrar en el panel de 03 Grabación
    const box = $('syncAuditBox');
    if (box) {
      box.hidden = false;
      $('syncAuditFileLbl').textContent = built.subtitle;
      const badge = $('syncAuditOverallBadge');
      badge.textContent = built.lbl;
      badge.className = built.cls;
      $('syncAuditWarnings').innerHTML = built.warnHtml;
      $('syncAuditTableWrap').innerHTML = built.tableHtml;
    }

    // Mostrar también en el panel inline de 04 Gestor de Grabaciones si existe
    const mgrBox = $('managerSyncAuditBox');
    if (mgrBox) {
      mgrBox.hidden = false;
      $('mgrSyncAuditFileLbl').textContent = built.subtitle;
      const mbadge = $('mgrSyncAuditOverallBadge');
      mbadge.textContent = built.lbl;
      mbadge.className = built.cls;
      $('mgrSyncAuditWarnings').innerHTML = built.warnHtml;
      $('mgrSyncAuditTableWrap').innerHTML = built.tableHtml;
    }
  }
  $('closeSyncAuditBtn').onclick = () => { $('syncAuditBox').hidden = true; };
  if ($('closeMgrSyncAuditBtn')) {
    $('closeMgrSyncAuditBtn').onclick = () => { $('managerSyncAuditBox').hidden = true; };
  }

  function setManagerStatus(msg, isErr = false) {
    setRecStatus(msg, isErr);
    const el = $('managerStatusBar');
    if (!el) return;
    el.hidden = !msg;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  async function auditarGrabacion(fileName) {
    try {
      setManagerStatus(`Ejecutando auditoría de sincronización en ${fileName}...`);
      const res = await (await api('api/sync/audit', 'POST', JSON.stringify({ file_name: fileName }))).json();
      mostrarAuditoriaSync(res);
      setManagerStatus(`Auditoría completada para ${res.file_name} (${res.overall_status.toUpperCase()} · Solapamiento ${res.overlap_pct}%).`, res.overall_status === 'bad');
    } catch (err) {
      setManagerStatus('Error auditando XDF: ' + err.message, true);
    }
  }

  async function exportarFormato(fileName, fmt, btnEl) {
    if (btnEl) btnEl.disabled = true;
    try {
      const cfg = window.Studio.halConfig;
      const res = await (await api('api/lsl/export-format', 'POST', JSON.stringify({
        file_name: fileName,
        format: fmt || cfg?.csv_export_mode || 'csv_full',
      }))).json();
      const a = document.createElement('a');
      a.href = res.download_url;
      a.download = res.zip_name;
      a.click();
      setRecStatus(`Exportación ${res.format.toUpperCase()} generada (${res.files.length} archivos + info.json).`);
    } catch (err) {
      setRecStatus('Error exportando grabación: ' + err.message, true);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function cargarGrabaciones() {
    const list = $('recFileList');
    if (!list) return;
    try {
      const res = await (await api('api/lsl/recordings')).json();
      const items = res.items || [];
      if (!items.length) {
        list.innerHTML = '<div class="empty-state">Sin grabaciones XDF guardadas todavía.</div>';
        return;
      }
      list.replaceChildren();
      items.forEach(rec => {
        const item = document.createElement('div');
        item.className = 'rec-file-item';
        item.innerHTML = `
          <div class="row" style="justify-content:space-between">
            <strong class="mono" style="font-size:12.5px;word-break:break-all">${escapeHtml(rec.file_name)}</strong>
            <span class="muted mono" style="font-size:11px">${fmtSize(rec.size_bytes)} · ${escapeHtml(rec.modified)}</span>
          </div>
        `;
        const acts = document.createElement('div');
        acts.className = 'row';
        acts.style.flexWrap = 'wrap';

        const mkBtn = (txt, primary, fn) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'btn-sm' + (primary ? ' btn-primary' : '');
          b.textContent = txt;
          b.onclick = () => fn(b);
          return b;
        };

        acts.append(
          mkBtn('Análisis EEG', true, () => window.Studio.analizarEegDesdeGrabacion?.(rec.file_name)),
          mkBtn('Análisis Ring', false, () => window.Studio.analizarRingDesdeGrabacion?.(rec.file_name)),
          mkBtn('Exportar EDF+', false, b => exportarFormato(rec.file_name, 'edf', b)),
          mkBtn('Exportar CSV', false, b => exportarFormato(rec.file_name, '', b)),
          mkBtn('Auditoría Sync', false, () => auditarGrabacion(rec.file_name)),
          mkBtn('Resultados', false, async b => {
            b.disabled = true;
            try {
              const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: rec.file_name }))).json();
              await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
            } catch (err) { setRecStatus(err.message, true); }
            finally { b.disabled = false; }
          }),
          mkBtn('Unir Tobii', false, async b => {
            b.disabled = true;
            try {
              const out = await (await api('api/lsl/attach', 'POST', JSON.stringify({
                file_name: rec.file_name,
                sid: window.Studio.state.activeSid || '',
              }))).json();
              window.Studio.state.activeSid = out.sid;
              window.Studio.onXdfLoaded(out.summary, out.sync);
              switchView('prep');
            } catch (err) { setRecStatus(err.message, true); }
            finally { b.disabled = false; }
          }),
        );
        item.append(acts);
        list.append(item);
      });
    } catch (err) {
      list.innerHTML = `<p class="muted" style="color:var(--danger)">${escapeHtml(err.message)}</p>`;
    }
  }

  $('recRefreshBtn').onclick = refrescarStreamsLsl;
  $('recRefreshFilesBtn').onclick = cargarGrabaciones;
  $('recSelectAllBtn').onclick = () => { knownStreams.forEach(s => selectedUids.add(s.uid)); renderStreams(); };
  $('recSelectNoneBtn').onclick = () => { selectedUids.clear(); renderStreams(); };

  $('recStartBtn').onclick = async () => {
    const uids = [...selectedUids];
    if (!uids.length) {
      return setRecStatus('Selecciona al menos un stream LSL activo antes de grabar.', true);
    }
    $('recStartBtn').disabled = true;
    try {
      const st = await (await api('api/lsl/start', 'POST', JSON.stringify({
        stream_uids: uids,
        participant: $('recPart').value.trim() || 'P001',
        session: $('recSes').value.trim() || 'S001',
        task: $('recTask').value.trim() || 'Default',
        run: $('recRun').value.trim() || '001',
        compress: $('recCompress').checked,
      }))).json();
      lastRecordedFile = st.file_name;
      $('recQuickEegBtn').hidden = true;
      $('recQuickAnalyzeBtn').hidden = true;
      aplicarEstadoLsl(st);
      setRecStatus(`Grabación XDF iniciada: ${st.file_name}`);
    } catch (err) {
      setRecStatus('No se pudo iniciar la grabación: ' + err.message, true);
    } finally {
      $('recStartBtn').disabled = false;
    }
  };

  $('recStopBtn').onclick = async () => {
    $('recStopBtn').disabled = true;
    try {
      const res = await (await api('api/lsl/stop', 'POST', '{}')).json();
      lastRecordedFile = res.file_name;
      lastRecordedSize = res.size_bytes || 0;
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
      await cargarGrabaciones();
      if (res.sync_audit) mostrarAuditoriaSync(res.sync_audit);
      $('recQuickEegBtn').hidden = !lastRecordedFile;
      $('recQuickAnalyzeBtn').hidden = !lastRecordedFile;
      setRecStatus(`Grabación guardada en SQLite: ${res.file_name} (${fmtSize(res.size_bytes)}).`);
    } catch (err) {
      setRecStatus('Error deteniendo grabación: ' + err.message, true);
    } finally {
      $('recStopBtn').disabled = false;
    }
  };

  $('recQuickEegBtn').onclick = () => {
    if (lastRecordedFile) window.Studio.analizarEegDesdeGrabacion?.(lastRecordedFile);
  };
  $('recQuickAnalyzeBtn').onclick = async () => {
    if (!lastRecordedFile) return;
    $('recQuickAnalyzeBtn').disabled = true;
    try {
      const an = await (await api('api/lsl/analyze', 'POST', JSON.stringify({ file_name: lastRecordedFile }))).json();
      await window.Studio.abrirInformeEnEstudio(an.report_id, an.data_url, an.url, an.excel, an.pdf);
    } catch (err) {
      setRecStatus(err.message, true);
    } finally { $('recQuickAnalyzeBtn').disabled = false; }
  };

  async function enviarMarcador(label) {
    const clean = (label || '').trim();
    if (!clean || !isRecording) return;
    try {
      await api('api/lsl/marker', 'POST', JSON.stringify({ label: clean }));
      const st = await (await api('api/lsl/status')).json();
      aplicarEstadoLsl(st);
    } catch (err) {
      setRecStatus('Error registrando marcador: ' + err.message, true);
    }
  }

  document.querySelectorAll('.rec-quick-mk').forEach(btn => { btn.onclick = () => enviarMarcador(btn.dataset.mk); });
  $('recSendMarkerBtn').onclick = () => { enviarMarcador($('recCustomMarker').value); $('recCustomMarker').value = ''; };
  $('recCustomMarker').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); $('recSendMarkerBtn').click(); }
  });

  // ==================== VISTA CONFIGURACIÓN GLOBAL ====================
  function renderSettingsPanel(cfg) {
    if (!cfg) return;
    if ($('cfgThemeSel')) $('cfgThemeSel').value = cfg.theme || 'light';
    if (cfg.theme) window.Studio.applyTheme?.(cfg.theme, false);
    $('cfgPowerLineSel').value = String(cfg.power_line_freq || 60);
    $('cfgCsvModeSel').value = cfg.csv_export_mode || 'full';
    const wrap = $('cfgMarkersWrap');
    if (!wrap) return;
    wrap.replaceChildren();
    const mks = cfg.markers || [];
    for (let i = 0; i < 5; i++) {
      const m = mks[i] || { key: '', label: '' };
      const box = document.createElement('div');
      box.className = 'row';
      box.style.gap = '6px';
      const sel = document.createElement('select');
      sel.style.width = '90px';
      sel.dataset.mkIdx = String(i);
      sel.add(new Option('—', ''));
      ALLOWED_KEYS.forEach(k => sel.add(new Option(k, k)));
      sel.value = m.key || '';

      const inp = document.createElement('input');
      inp.type = 'text';
      inp.style.width = '125px';
      inp.placeholder = `Marcador ${i + 1}`;
      inp.value = m.label || '';
      inp.dataset.mkLbl = String(i);

      box.append(sel, inp);
      wrap.append(box);
    }
  }

  $('cfgSaveBtn').onclick = async () => {
    const markers = [];
    for (let i = 0; i < 5; i++) {
      const k = $('cfgMarkersWrap').querySelector(`select[data-mk-idx="${i}"]`)?.value || '';
      const lbl = $('cfgMarkersWrap').querySelector(`input[data-mk-lbl="${i}"]`)?.value.trim() || '';
      if (k) markers.push({ key: k, label: lbl || `MARKER_${i + 1}` });
    }
    try {
      const themeVal = $('cfgThemeSel')?.value || 'light';
      const res = await (await api('api/hal/config', 'POST', JSON.stringify({
        theme: themeVal,
        power_line_freq: Number($('cfgPowerLineSel').value || 60),
        csv_export_mode: $('cfgCsvModeSel').value || 'full',
        markers,
      }))).json();
      window.Studio.halConfig = res.config;
      window.Studio.applyTheme?.(res.config.theme || themeVal, false);
      renderSettingsPanel(res.config);
      if ($('cfgStatusBar')) {
        $('cfgStatusBar').textContent = `Configuración guardada (Tema ${res.config.theme === 'dark' ? 'Oscuro' : 'Claro'} · ${res.config.power_line_freq} Hz · CSV-${res.config.csv_export_mode} · ${markers.length} atajos).`;
        $('cfgStatusBar').classList.remove('err');
      }
    } catch (err) {
      if ($('cfgStatusBar')) {
        $('cfgStatusBar').textContent = 'Error: ' + err.message;
        $('cfgStatusBar').classList.add('err');
      }
    }
  };

  window.addEventListener('keydown', e => {
    if (window.Studio.state.currentView !== 'recorder' || !isRecording) return;
    const tag = (e.target?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    const keyName = e.code === 'Space' ? 'Space' : e.key;
    const hit = (window.Studio.halConfig?.markers || []).find(m => m.key === keyName);
    if (hit) {
      e.preventDefault();
      enviarMarcador(hit.label);
    }
  });

  function iniciarPolling() {
    if (!statusPollTimer) {
      statusPollTimer = setInterval(async () => {
        const v = window.Studio.state.currentView;
        if (v !== 'recorder' && v !== 'checking' && !isRecording) return;
        try {
          const st = await (await api('api/lsl/status')).json();
          aplicarEstadoLsl(st);
        } catch {}
      }, 1000);
    }
  }

  let silentRefreshInFlight = false;
  async function refrescarStreamsLslSilencioso() {
    if (isRecording || silentRefreshInFlight) return;
    silentRefreshInFlight = true;
    try {
      const res = await (await api('api/lsl/refresh', 'POST', JSON.stringify({ timeout: 0.45 }))).json();
      if (res.status) aplicarEstadoLsl(res.status);
      window.Studio.onLslStreamsUpdated?.(knownStreams);
      window.Studio.renderCheckingDeviceList?.();
    } catch {}
    finally { silentRefreshInFlight = false; }
  }

  window.Studio.knownStreams = () => knownStreams;
  window.Studio.monitoredUids = () => monitoredUids;
  window.Studio.setMonitoredUids = u => { monitoredUids = u; };
  window.Studio.refrescarStreamsLsl = refrescarStreamsLsl;
  window.Studio.refrescarStreamsLslSilencioso = refrescarStreamsLslSilencioso;
  window.Studio.cargarGrabaciones = cargarGrabaciones;
  window.Studio.onSettingsConfigLoaded = renderSettingsPanel;

  window.Studio.onEnterRecorder = async () => {
    actualizarPreviewBids();
    iniciarPolling();
    await refrescarStreamsLsl();
  };
  window.Studio.onEnterSettings = async () => {
    await window.Studio.cargarCatalogoHal?.();
    renderSettingsPanel(window.Studio.halConfig);
  };
})();

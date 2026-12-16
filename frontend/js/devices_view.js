/* ==========================================================================
   devices_view.js — Vista 1 (Dispositivos 100% Hardware Real),
   Validación silenciosa al arranque, Modal "Comprobar conexiones" (BT/USB/LAN),
   Inventario Unificado (Bitbrain + Tobii), Demográficos SQLite y Vista Simulador
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  const SERIAL_REGEX = /^[A-Za-z0-9][A-Za-z0-9\-_]{2,31}$/;
  const catalogMap = new Map();
  let catalogList = [];
  let currentConfig = null;
  let simulatedDevices = [];
  let liveStreams = [];
  let tobiiBridgeState = null;
  let glassesNetMap = new Map(); // host -> boolean
  let startupCheckedOnce = false;
  let startupIssues = [];
  let tobiiBridgePoll = null;

  function setDevMsg(txt, isErr = false) {
    const el = $('devStatusBar');
    if (!el) return;
    el.textContent = txt;
    el.classList.toggle('err', isErr);
  }

  function setSimMsg(txt, isErr = false) {
    const el = $('simStatusBar');
    if (!el) return;
    el.textContent = txt;
    el.classList.toggle('err', isErr);
  }

  function syncStudyToBids() {
    if (!currentConfig?.study) return;
    const st = currentConfig.study;
    if ($('studyPartIn')) $('studyPartIn').value = st.participant_id || 'P001';
    if ($('studyDatasetIn')) $('studyDatasetIn').value = st.dataset_name || 'BELAP_Study_01';
    if ($('studySesIn')) $('studySesIn').value = st.session_code || 'S001';
    if ($('recPart')) $('recPart').value = st.participant_id || 'P001';
    if ($('recSes')) $('recSes').value = st.session_code || 'S001';
    if ($('recTask')) $('recTask').value = st.dataset_name || 'Default';
    window.Studio.actualizarPreviewBids?.();
  }

  // ==================== ESTADO REAL POR DISPOSITIVO ====================
  function matchLiveStreamForDevice(d) {
    if (!liveStreams.length) return null;
    const dataStreams = liveStreams.filter(s => {
      const sn = (s.name || '').toLowerCase();
      const st = (s.type || '').toLowerCase();
      return !sn.includes('quality') && st !== 'quality' && s.channel_format !== 'string';
    });
    const pool = dataStreams.length ? dataStreams : liveStreams;
    const dName = (d.name || '').toLowerCase();
    const dSer = (d.serial || '').toLowerCase();
    if (d.device_type === 'tobii_pro_spark') {
      return pool.find(s => (s.name || '').toLowerCase().includes('tobii') || s.modality === 'eyetracking') || null;
    }
    if (d.device_type === 'bth_ring') {
      return pool.find(s => s.modality === 'ring' || (dName && (s.name || '').toLowerCase().includes(dName))) || null;
    }
    return pool.find(s => {
      const sn = (s.name || '').toLowerCase();
      return (dName && sn.includes(dName)) || (dSer && sn.includes(dSer)) || (d.category === 'eeg' && s.modality === 'eeg');
    }) || null;
  }

  function getDeviceLiveStatus(d) {
    if (d.device_type === 'tobii_pro_spark') {
      if (tobiiBridgeState?.running) {
        return { cls: 'live', badge: 'ok', text: `Transmitiendo (${tobiiBridgeState.effective_hz || tobiiBridgeState.frequency_hz || 60} Hz)` };
      }
      const st = matchLiveStreamForDevice(d);
      if (st) return { cls: 'live', badge: 'ok', text: `LSL activo (${st.nominal_srate || 60} Hz)` };
      return { cls: '', badge: '', text: 'Desconectado' };
    }
    if (d.device_type === 'tobii_pro_glasses3') {
      const host = d.host || '192.168.75.51';
      if (glassesNetMap.get(host) === true) return { cls: 'live', badge: 'ok', text: `Conectado (${host})` };
      if (glassesNetMap.get(host) === false) return { cls: 'warn', badge: 'warn', text: `Sin respuesta (${host})` };
      return { cls: '', badge: '', text: `LAN ${host}` };
    }
    const st = matchLiveStreamForDevice(d);
    if (st) {
      return { cls: 'live', badge: 'ok', text: `Transmitiendo (${st.nominal_srate || 256} Hz)` };
    }
    return { cls: '', badge: '', text: 'Desconectado' };
  }

  function renderConfiguredDevices() {
    const availEl = $('halDeviceList');
    const activeEl = $('halAssignedList');
    const devs = currentConfig?.devices || [];
    if ($('halDevCountLbl')) $('halDevCountLbl').textContent = `${devs.length} equipo(s)`;

    if (!devs.length) {
      availEl.innerHTML = '<div class="empty-state" style="border:none;padding:22px">Sin equipos registrados en el inventario. Pulsa <strong>+ Añadir dispositivo</strong> para registrar Bitbrain Diadem, Versatile 32ch, Ring, Tobii Pro Spark o Glasses 3.</div>';
      activeEl.innerHTML = '<div class="empty-state" style="border:none;padding:22px">Asigna uno o más equipos al participante actual desde el inventario.</div>';
      return;
    }

    availEl.replaceChildren();
    activeEl.replaceChildren();
    let assignedCount = 0;

    devs.forEach(d => {
      const liveSt = getDeviceLiveStatus(d);
      const row = document.createElement('div');
      row.className = 'device-item';
      row.style.flexWrap = 'wrap';
      const catLabel = d.category === 'eye_tracking' ? 'Eye Tracking' : (d.category === 'biosignal' ? 'Bioseñales' : 'EEG');
      row.innerHTML = `
        <div style="min-width:0;flex:1">
          <div class="row" style="gap:6px;flex-wrap:wrap">
            <span class="dev-state-dot ${liveSt.cls}" title="${escapeHtml(liveSt.text)}"></span>
            <strong style="font-size:12.5px">${escapeHtml(d.name)}</strong>
            <span class="badge primary">${escapeHtml(d.display_name || d.device_type)}</span>
            <span class="badge ${liveSt.badge}">${escapeHtml(liveSt.text)}</span>
          </div>
          <div class="muted mono" style="font-size:11px;margin-top:3px">
            ${escapeHtml(catLabel)} · Serial: ${escapeHtml(d.serial)}${d.host ? ' · IP: ' + escapeHtml(d.host) : ''} · ${(d.signals || []).join(', ')}
          </div>
        </div>
      `;

      const acts = document.createElement('div');
      acts.className = 'row';
      acts.style.flexWrap = 'wrap';

      // Acciones contextuales específicas por hardware
      if (d.device_type === 'tobii_pro_spark') {
        const running = !!tobiiBridgeState?.running;
        const bCap = document.createElement('button');
        bCap.type = 'button';
        bCap.className = running ? 'btn-sm btn-danger' : 'btn-sm btn-primary';
        bCap.textContent = running ? 'Detener LSL' : `Iniciar LSL (${Math.round(d.frequency_hz || 60)} Hz)`;
        bCap.onclick = () => {
          if (running) detenerPuenteTobii();
          else iniciarPuenteTobii(Number(d.frequency_hz || 60));
        };
        acts.append(bCap);
      } else if (d.device_type === 'tobii_pro_glasses3') {
        const bLan = document.createElement('button');
        bLan.type = 'button';
        bLan.className = 'btn-sm';
        bLan.textContent = 'Verificar LAN';
        bLan.onclick = () => verificarGlasses3(d.host || '192.168.75.51', bLan);
        acts.append(bLan);
      }

      const bEd = document.createElement('button');
      bEd.type = 'button'; bEd.className = 'btn-sm'; bEd.textContent = 'Editar';
      bEd.onclick = () => abrirModalDispositivo(d);

      const bDel = document.createElement('button');
      bDel.type = 'button'; bDel.className = 'btn-sm btn-danger'; bDel.textContent = 'Quitar';
      bDel.onclick = async () => {
        try {
          const res = await (await api('api/hal/devices/delete', 'POST', JSON.stringify({ uuid: d.uuid }))).json();
          currentConfig = res.config;
          window.Studio.halConfig = currentConfig;
          renderConfiguredDevices();
          setDevMsg(`Dispositivo '${d.name}' retirado del inventario.`);
        } catch (err) { setDevMsg(err.message, true); }
      };

      acts.append(bEd, bDel);
      row.append(acts);
      availEl.append(row);

      if (d.assigned_participant) {
        assignedCount++;
        const aRow = document.createElement('div');
        aRow.className = 'device-item';
        aRow.innerHTML = `
          <div class="row" style="min-width:0;gap:8px">
            <span class="dev-state-dot ${liveSt.cls}"></span>
            <div style="min-width:0">
              <strong style="font-size:12.5px">${escapeHtml(d.name)}</strong>
              <div class="muted mono" style="font-size:11px">${escapeHtml(d.serial)} · ${escapeHtml(liveSt.text)}</div>
            </div>
          </div>
          <span class="badge primary">${escapeHtml(d.assigned_participant)}</span>
        `;
        activeEl.append(aRow);
      }
    });

    if (!assignedCount) {
      activeEl.innerHTML = '<div class="empty-state" style="border:none;padding:20px">Edita un dispositivo para asignarle un código de participante.</div>';
    }
  }

  // ==================== VALIDACIÓN SILENCIOSA AL ARRANQUE ====================
  function renderStartupHealthBadge() {
    const btn = $('sysHealthBtn');
    const txt = $('sysHealthText');
    if (!btn || !txt) return;
    if (!startupIssues.length) {
      btn.classList.remove('is-warn');
      txt.textContent = 'Listo';
      btn.title = 'Sistema listo: todos los requisitos de adquisición verificados';
    } else {
      btn.classList.add('is-warn');
      txt.textContent = `Ajustes (${startupIssues.length})`;
      btn.title = 'Se requieren ajustes en el equipo — clic para ver detalles';
    }
  }

  function renderStartupModal(openIfIssues = false) {
    const list = $('startupIssueList');
    const title = $('startupCheckTitle');
    const intro = $('startupCheckIntro');
    if (!list) return;
    list.replaceChildren();
    if (!startupIssues.length) {
      if (title) title.textContent = 'Estado del equipo: Sistema listo';
      if (intro) intro.textContent = 'Todos los requisitos de adquisición (energía, Bluetooth, USB y motor liblsl) están operativos.';
      const li = document.createElement('li');
      li.className = 'status-bar';
      li.textContent = 'No se requieren ajustes. El equipo está listo para sesiones reales.';
      list.append(li);
    } else {
      if (title) title.textContent = 'Se requieren ajustes en el equipo';
      if (intro) intro.textContent = 'La verificación automática detectó las siguientes observaciones antes de adquirir señales reales:';
      startupIssues.forEach(msg => {
        const li = document.createElement('li');
        li.className = 'check-issue-item';
        li.textContent = msg;
        list.append(li);
      });
      if (openIfIssues) $('startupCheckModal').hidden = false;
    }
  }

  async function runSilentStartupValidation(autoOpenModal = false) {
    const issues = [];
    try {
      const [pcRes, hwRes, lslRes] = await Promise.all([
        api('api/hal/pc-check', 'POST', '{}').then(r => r.json()).catch(() => null),
        api('api/hardware/scan').then(r => r.json()).catch(() => null),
        api('api/lsl/status').then(r => r.json()).catch(() => null),
      ]);
      if (pcRes && !pcRes.ok && Array.isArray(pcRes.warnings)) {
        pcRes.warnings.forEach(w => issues.push(w));
      }
      if (hwRes) {
        if (hwRes.bluetooth_adapter && hwRes.bluetooth_radio_active === false) {
          issues.push('El adaptador Bluetooth está apagado. Actívalo en Windows para conectar equipos Bitbrain.');
        }
        renderHardwareScanResults(hwRes);
      }
      if (lslRes && lslRes.liblsl_available === false) {
        issues.push('El motor liblsl no está disponible en este equipo. Revisa libs/lsl.dll.');
      }
      if (lslRes && Array.isArray(lslRes.streams)) {
        liveStreams = lslRes.streams;
        renderConfiguredDevices();
      }
    } catch {}
    startupIssues = issues;
    startupCheckedOnce = true;
    renderStartupHealthBadge();
    renderStartupModal(autoOpenModal && issues.length > 0);
  }

  if ($('sysHealthBtn')) {
    $('sysHealthBtn').onclick = () => {
      renderStartupModal(false);
      $('startupCheckModal').hidden = false;
    };
  }
  if ($('startupCloseBtn')) $('startupCloseBtn').onclick = () => { $('startupCheckModal').hidden = true; };
  if ($('startupDismissBtn')) $('startupDismissBtn').onclick = () => { $('startupCheckModal').hidden = true; };
  if ($('startupRecheckBtn')) {
    $('startupRecheckBtn').onclick = async () => {
      $('startupRecheckBtn').disabled = true;
      await runSilentStartupValidation(false);
      renderStartupModal(false);
      $('startupRecheckBtn').disabled = false;
    };
  }
  if ($('startupCheckModal')) {
    $('startupCheckModal').onclick = e => {
      if (e.target === $('startupCheckModal')) $('startupCheckModal').hidden = true;
    };
  }

  // ==================== MODAL "COMPROBAR CONEXIONES" (BT / USB / LAN) ====================
  function switchConnTab(tab) {
    ['bt', 'usb', 'lan'].forEach(k => {
      const p = $('conn-pane-' + k);
      if (p) p.hidden = (k !== tab);
    });
    $('connModalTabs')?.querySelectorAll('[data-ctab]').forEach(b => {
      b.classList.toggle('active', b.dataset.ctab === tab);
    });
  }
  $('connModalTabs')?.querySelectorAll('[data-ctab]').forEach(btn => {
    btn.onclick = () => switchConnTab(btn.dataset.ctab);
  });

  if ($('openConnectionsBtn')) {
    $('openConnectionsBtn').onclick = async () => {
      $('connectionsModal').hidden = false;
      escanearHardwareLocal();
      refreshTobiiBridgeStatus();
    };
  }
  if ($('closeConnectionsBtn')) $('closeConnectionsBtn').onclick = () => { $('connectionsModal').hidden = true; };
  if ($('connectionsModal')) {
    $('connectionsModal').onclick = e => {
      if (e.target === $('connectionsModal')) $('connectionsModal').hidden = true;
    };
  }

  function renderHardwareScanResults(hw) {
    if (!hw) return;
    const btBadge = $('btAdapterBadge');
    if (btBadge) {
      if (hw.bluetooth_adapter && hw.bluetooth_radio_active !== false) {
        btBadge.textContent = 'Adaptador BT activo';
        btBadge.className = 'badge ok';
      } else if (hw.bluetooth_adapter) {
        btBadge.textContent = 'Adaptador BT apagado';
        btBadge.className = 'badge warn';
      } else {
        btBadge.textContent = 'Sin adaptador BT';
        btBadge.className = 'badge warn';
      }
    }

    const procs = hw.helper_processes || {};
    const slBadge = $('bitbrainProcBadge');
    if (slBadge) {
      const bbActive = !!(procs.bitbrain_running || procs['senns' + 'lite_running']);
      slBadge.textContent = bbActive ? 'Puente Bitbrain: Activo' : 'Puente Bitbrain: Inactivo';
      slBadge.className = bbActive ? 'badge ok' : 'badge';
    }
    const tbBadge = $('tobiiProcBadge');
    if (tbBadge) {
      tbBadge.textContent = procs.tobii_manager_running ? 'Tobii Manager: Activo' : 'Tobii Manager: Inactivo';
      tbBadge.className = procs.tobii_manager_running ? 'badge ok' : 'badge';
    }

    const errEl = $('hwScanError');
    if (errEl) {
      errEl.textContent = hw.error ? ('Aviso de escaneo OS: ' + hw.error) : '';
      errEl.hidden = !hw.error;
    }

    const btList = $('btDeviceList');
    if (btList) {
      const btDevs = hw.bluetooth_devices || [];
      if (!btDevs.length) {
        btList.innerHTML = '<div class="device-item"><span class="muted">Sin dispositivos Bluetooth detectados.</span></div>';
      } else {
        btList.replaceChildren();
        btDevs.forEach(d => {
          const el = document.createElement('div');
          el.className = 'device-item';
          const cls = d.status === 'Conectado' || d.status === 'OK' ? 'badge ok' : (d.category === 'Bitbrain' || d.status === 'Emparejado' ? 'badge primary' : 'badge');
          el.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(d.name)}</span><span class="${cls}">${escapeHtml(d.category)} · ${escapeHtml(d.status)}</span>`;
          btList.append(el);
        });
      }
    }

    const comList = $('comPortList');
    if (comList) {
      const ports = hw.serial_ports || [];
      const tobiiUsb = hw.tobii_usb_devices || [];
      comList.replaceChildren();
      tobiiUsb.forEach(t => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(t.name)}</span><span class="badge ok">Tobii USB · ${escapeHtml(t.status)}</span>`;
        comList.append(el);
      });
      ports.forEach(p => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(p.name)}</span><span class="badge ${p.status === 'OK' ? 'ok' : ''}">${escapeHtml(p.status)}</span>`;
        comList.append(el);
      });
      if (!ports.length && !tobiiUsb.length) {
        comList.innerHTML = '<div class="device-item"><span class="muted">Sin puertos COM ni USB Tobii detectados.</span></div>';
      }
    }
  }

  async function escanearHardwareLocal() {
    const btn = $('scanHwBtn');
    if (btn) btn.disabled = true;
    if ($('btAdapterBadge')) {
      $('btAdapterBadge').textContent = 'Escaneando...';
      $('btAdapterBadge').className = 'badge';
    }
    try {
      const hw = await (await api('api/hardware/scan')).json();
      renderHardwareScanResults(hw);
    } catch (err) {
      if ($('btAdapterBadge')) {
        $('btAdapterBadge').textContent = 'Error';
        $('btAdapterBadge').className = 'badge bad';
      }
      setDevMsg('Error escaneando hardware: ' + err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  if ($('scanHwBtn')) $('scanHwBtn').onclick = escanearHardwareLocal;

  if ($('halOpenBtBtn')) {
    $('halOpenBtBtn').onclick = async () => {
      try {
        const r = await (await api('api/hal/bt-settings', 'POST', '{}')).json();
        setDevMsg(r.message || 'Panel Bluetooth de Windows abierto.', !r.ok);
      } catch (err) {
        setDevMsg('No se pudo abrir Bluetooth: ' + err.message, true);
      }
    };
  }

  async function verificarGlasses3(host, btnEl = null) {
    const h = String(host || '192.168.75.51').trim();
    if (btnEl) btnEl.disabled = true;
    if ($('tobiiNetStatus')) $('tobiiNetStatus').textContent = `Consultando http://${h}/rest/system ...`;
    try {
      const res = await (await api('api/hardware/tobii-check', 'POST', JSON.stringify({ host: h }))).json();
      glassesNetMap.set(h, !!res.connected);
      renderConfiguredDevices();
      if ($('tobiiNetStatus')) {
        $('tobiiNetStatus').innerHTML = res.connected
          ? `<span class="badge ok">Tobii Pro Glasses 3 conectado en ${escapeHtml(res.host)}</span>`
          : `Sin respuesta de Tobii Pro Glasses 3 en ${escapeHtml(h)}.`;
      }
      setDevMsg(res.connected ? `Tobii Pro Glasses 3 conectado en ${h}.` : `Sin respuesta de Tobii Pro Glasses 3 en ${h}.`, !res.connected);
    } catch (err) {
      glassesNetMap.set(h, false);
      renderConfiguredDevices();
      if ($('tobiiNetStatus')) $('tobiiNetStatus').textContent = 'Error consultando Tobii G3: ' + err.message;
      setDevMsg('Error consultando Tobii G3: ' + err.message, true);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  if ($('checkTobiiIpBtn')) {
    $('checkTobiiIpBtn').onclick = () => verificarGlasses3($('tobiiIpInput').value, $('checkTobiiIpBtn'));
  }

  // ==================== PUENTE LSL TOBII PRO SPARK ====================
  function renderTobiiBridgeStatus(st) {
    if (!st) return;
    tobiiBridgeState = st;
    const badge = $('tobiiBridgeBadge');
    const msg = $('tobiiBridgeMsg');
    const startBtn = $('tobiiBridgeStartBtn');
    const stopBtn = $('tobiiBridgeStopBtn');
    const pyIn = $('tobiiBridgePyIn');
    if (pyIn && !pyIn.value && st.python_path) pyIn.value = st.python_path;

    const running = !!st.running;
    if (startBtn) startBtn.hidden = running;
    if (stopBtn) stopBtn.hidden = !running;

    if (badge) {
      if (running) {
        badge.textContent = `LSL ACTIVO · ${st.effective_hz || st.frequency_hz} Hz`;
        badge.className = 'badge ok';
      } else if (st.state === 'error') {
        badge.textContent = 'Revisar entorno / USB';
        badge.className = 'badge warn';
      } else {
        badge.textContent = 'Puente SDK: Detenido';
        badge.className = 'badge';
      }
    }
    if (msg) {
      if (running) {
        msg.style.color = 'var(--ok)';
        msg.textContent = `${st.stream_name} · ${st.model || 'Tobii Pro Spark'} (${st.serial || 'USB'}) · ${st.samples_sent || 0} muestras (${st.effective_hz || 0} Hz)`;
      } else if (st.error) {
        msg.style.color = 'var(--warn)';
        msg.textContent = st.error + (st.hint ? ' — ' + st.hint : '');
      } else {
        msg.style.color = 'var(--muted)';
        const pyInfo = st.in_process_sdk
          ? 'SDK tobii_research listo en Python principal.'
          : (st.detected_python_candidates?.length
            ? `Python 3.10 detectado: ${st.detected_python_candidates[0]}`
            : `Python ${st.current_python_version || ''}: indica ruta Python 3.10 con tobii-research si usas SDK USB directo.`);
        msg.textContent = `TobiiPro_Spark_Gaze (9 ch 0–1) · ${pyInfo}`;
      }
    }
    renderConfiguredDevices();
  }

  async function refreshTobiiBridgeStatus() {
    try {
      const st = await (await api('api/tobii/bridge/status')).json();
      renderTobiiBridgeStatus(st);
    } catch {}
  }

  async function iniciarPuenteTobii(freqHz = null) {
    const freq = Number(freqHz || $('tobiiBridgeFreqSel')?.value || 60);
    if ($('tobiiBridgeStartBtn')) $('tobiiBridgeStartBtn').disabled = true;
    try {
      const st = await (await api('api/tobii/bridge/start', 'POST', JSON.stringify({
        frequency_hz: freq,
        python_path: $('tobiiBridgePyIn')?.value?.trim() || '',
      }))).json();
      renderTobiiBridgeStatus(st);
      if (st.running) {
        setTimeout(() => window.Studio.refrescarStreamsLslSilencioso?.(), 450);
        setDevMsg(`Puente LSL Tobii Pro Spark activo (${st.stream_name} · ${st.frequency_hz} Hz).`);
      } else if (st.error) {
        setDevMsg(st.error, true);
      }
    } catch (err) {
      setDevMsg('Error iniciando puente Tobii LSL: ' + err.message, true);
    } finally {
      if ($('tobiiBridgeStartBtn')) $('tobiiBridgeStartBtn').disabled = false;
    }
  }

  async function detenerPuenteTobii() {
    try {
      const st = await (await api('api/tobii/bridge/stop', 'POST', '{}')).json();
      renderTobiiBridgeStatus(st);
      setTimeout(() => window.Studio.refrescarStreamsLslSilencioso?.(), 350);
      setDevMsg('Puente LSL Tobii Pro Spark detenido.');
    } catch (err) {
      setDevMsg(err.message, true);
    }
  }

  if ($('tobiiBridgeStartBtn')) $('tobiiBridgeStartBtn').onclick = () => iniciarPuenteTobii();
  if ($('tobiiBridgeStopBtn')) $('tobiiBridgeStopBtn').onclick = detenerPuenteTobii;

  // ==================== CATÁLOGO, MODAL + AÑADIR DISPOSITIVO Y VALIDACIÓN SERIAL ====================
  function poblarSelectorModelos(catFilter = 'all', selectedType = null) {
    const typeSel = $('hmTypeSel');
    if (!typeSel) return;
    typeSel.replaceChildren();
    const filtered = catalogList.filter(p => catFilter === 'all' || p.category === catFilter);
    filtered.forEach(p => {
      typeSel.add(new Option(`${p.display_name} [${p.vendor}]`, p.device_type));
    });
    if (selectedType && [...typeSel.options].some(o => o.value === selectedType)) {
      typeSel.value = selectedType;
    }
  }

  function validarSerialModal() {
    const dtype = $('hmTypeSel')?.value;
    const prof = catalogMap.get(dtype);
    const inp = $('hmSerialIn');
    const hint = $('hmSerialHint');
    if (!prof || !inp || !hint) return true;
    const val = inp.value.trim().toUpperCase();
    const pref = (prof.serial_prefix || '').toUpperCase();
    let ok = true;
    let msg = `Formato esperado: ${prof.serial_prefix}001 (3–32 caracteres alfanuméricos y guiones).`;
    if (!val) {
      ok = false;
      msg = `El serial es obligatorio (ejemplo: ${prof.serial_prefix}001).`;
    } else if (!SERIAL_REGEX.test(val)) {
      ok = false;
      msg = `Formato inválido: usa solo letras, números y guiones (ej. ${prof.serial_prefix}001).`;
    } else if (pref && (!val.startsWith(pref) || val.length <= pref.length)) {
      ok = false;
      msg = `Debe comenzar con el prefijo oficial '${prof.serial_prefix}' seguido del número (ej. ${prof.serial_prefix}001).`;
    }
    inp.classList.toggle('input-invalid', !ok);
    hint.textContent = msg;
    hint.style.color = ok ? 'var(--muted)' : 'var(--danger)';
    return ok;
  }

  function poblarOpcionesModelo(dtype, existing = null) {
    const prof = catalogMap.get(dtype);
    if (!prof) return;
    if (!existing) {
      $('hmNameIn').value = prof.device_type;
      $('hmSerialIn').value = `${prof.serial_prefix}001`;
      $('hmSerialSecIn').value = prof.dual_serial ? `${prof.serial_prefix}002` : '';
      $('hmLayoutIn').value = (prof.default_layout || []).join(', ');
      if ($('hmHostIn')) $('hmHostIn').value = dtype === 'tobii_pro_glasses3' ? '192.168.75.51' : '';
      if ($('hmFreqSel')) $('hmFreqSel').value = '60';
    }
    $('hmSerialSecRow').hidden = !prof.dual_serial;
    $('hmLayoutRow').hidden = !prof.custom_layout_supported;
    if ($('hmHostRow')) $('hmHostRow').hidden = dtype !== 'tobii_pro_glasses3';
    if ($('hmFreqRow')) $('hmFreqRow').hidden = dtype !== 'tobii_pro_spark';
    $('hmSdChk').disabled = !prof.sd_card_supported;
    if (!prof.sd_card_supported) $('hmSdChk').checked = false;
    $('hmNotesLbl').textContent = prof.notes || '';
    if ($('hmFormError')) $('hmFormError').hidden = true;
    validarSerialModal();

    const sigWrap = $('hmSignalsWrap');
    sigWrap.replaceChildren();
    const activeSigs = new Set(existing ? (existing.signals || []) : (prof.default_signals || []));
    (prof.signals || []).forEach(s => {
      const lbl = document.createElement('label');
      lbl.className = 'switch-row';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = s.id;
      cb.checked = activeSigs.has(s.id);
      cb.onchange = () => {
        if (!cb.checked) return;
        (prof.exclusive_signal_pairs || []).forEach(([a, b]) => {
          const other = s.id === a ? b : (s.id === b ? a : null);
          if (other) {
            const oEl = sigWrap.querySelector(`input[value="${other}"]`);
            if (oEl) oEl.checked = false;
          }
        });
      };
      lbl.append(cb, document.createTextNode(` ${s.id} (${s.channels} ch · ${s.srate_hz} Hz)`));
      sigWrap.append(lbl);
    });
  }

  function abrirModalDispositivo(existing = null) {
    $('hmModalTitle').textContent = existing ? 'Editar dispositivo' : 'Añadir dispositivo';
    $('hmUuidIn').value = existing?.uuid || '';
    const dtype = existing?.device_type || 'bth_diadem_ec';
    const prof = catalogMap.get(dtype);
    if ($('hmCatSel')) $('hmCatSel').value = existing && prof ? prof.category : 'all';
    poblarSelectorModelos($('hmCatSel')?.value || 'all', dtype);
    $('hmNameIn').value = existing?.name || '';
    $('hmSerialIn').value = existing?.serial || '';
    $('hmSerialSecIn').value = existing?.serial_secondary || '';
    if ($('hmHostIn')) $('hmHostIn').value = existing?.host || '192.168.75.51';
    if ($('hmFreqSel')) $('hmFreqSel').value = String(Math.round(existing?.frequency_hz || 60));
    $('hmParticipantIn').value = existing?.assigned_participant || $('studyPartIn').value || 'P001';
    $('hmOrderSel').value = existing?.channel_order || 'anatomic';
    $('hmLayoutIn').value = (existing?.layout_sensors || []).join(', ');
    $('hmSdChk').checked = !!existing?.sd_card;
    $('hmLslChk').checked = existing ? !!existing.lsl_streaming : true;
    poblarOpcionesModelo(dtype, existing);
    $('halDeviceModal').hidden = false;
  }

  if ($('hmCatSel')) {
    $('hmCatSel').onchange = () => {
      poblarSelectorModelos($('hmCatSel').value, null);
      poblarOpcionesModelo($('hmTypeSel').value, null);
    };
  }
  $('hmTypeSel').onchange = () => poblarOpcionesModelo($('hmTypeSel').value, null);
  $('hmSerialIn').oninput = validarSerialModal;
  $('halAddDevBtn').onclick = () => abrirModalDispositivo(null);
  $('hmCancelBtn').onclick = () => { $('halDeviceModal').hidden = true; };
  if ($('hmCancelFootBtn')) $('hmCancelFootBtn').onclick = () => { $('halDeviceModal').hidden = true; };
  $('halDeviceModal').onclick = e => { if (e.target === $('halDeviceModal')) $('halDeviceModal').hidden = true; };

  $('hmSaveBtn').onclick = async () => {
    const errBox = $('hmFormError');
    if (errBox) errBox.hidden = true;
    if (!validarSerialModal()) {
      if (errBox) {
        errBox.textContent = $('hmSerialHint').textContent;
        errBox.hidden = false;
      }
      return;
    }
    const sigs = [...$('hmSignalsWrap').querySelectorAll('input:checked')].map(i => i.value);
    const layout = $('hmLayoutIn').value.split(',').map(s => s.trim()).filter(Boolean);
    try {
      const res = await (await api('api/hal/devices/save', 'POST', JSON.stringify({
        uuid: $('hmUuidIn').value || undefined,
        device_type: $('hmTypeSel').value,
        name: $('hmNameIn').value.trim(),
        serial: $('hmSerialIn').value.trim().toUpperCase(),
        serial_secondary: $('hmSerialSecIn').value.trim().toUpperCase(),
        host: $('hmHostIn')?.value?.trim() || '',
        frequency_hz: Number($('hmFreqSel')?.value || 60),
        assigned_participant: $('hmParticipantIn').value.trim(),
        channel_order: $('hmOrderSel').value,
        signals: sigs,
        layout_sensors: layout,
        sd_card: $('hmSdChk').checked,
        lsl_streaming: $('hmLslChk').checked,
      }))).json();
      currentConfig = res.config;
      window.Studio.halConfig = currentConfig;
      renderConfiguredDevices();
      $('halDeviceModal').hidden = true;
      setDevMsg(`Dispositivo '${res.device.name}' (${res.device.serial}) guardado en el inventario.`);
    } catch (err) {
      if (errBox) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      }
      setDevMsg('Error guardando dispositivo: ' + err.message, true);
    }
  };

  // ==================== SESIÓN Y DEMOGRÁFICOS OPCIONALES (SQLITE) ====================
  if ($('toggleDemoBtn')) {
    $('toggleDemoBtn').onclick = () => {
      const bar = $('studyDemoBar');
      if (!bar) return;
      bar.hidden = !bar.hidden;
      $('toggleDemoBtn').textContent = bar.hidden ? 'Demográficos ▾' : 'Demográficos ▴';
    };
  }

  $('studySaveBtn').onclick = async () => {
    const partId = $('studyPartIn').value.trim() || 'P001';
    const dsName = $('studyDatasetIn').value.trim() || 'BELAP_Study_01';
    const sesCode = $('studySesIn').value.trim() || 'S001';
    try {
      const res = await (await api('api/hal/config', 'POST', JSON.stringify({
        study: {
          participant_id: partId,
          dataset_name: dsName,
          session_code: sesCode,
        },
      }))).json();
      currentConfig = res.config;
      window.Studio.halConfig = currentConfig;
      syncStudyToBids();

      // Sincronizar participante y demográficos opcionales con belap_research.db (SQLite)
      const ageRaw = $('studyAgeIn')?.value?.trim() || '';
      const sexVal = $('studySexIn')?.value || '';
      const handVal = $('studyHandIn')?.value || '';
      await api('api/research/participants/upsert', 'POST', JSON.stringify({
        code: partId,
        study_code: dsName,
        age: ageRaw ? Number(ageRaw) : null,
        sex: sexVal,
        handedness: handVal,
      }));
      const demoNote = (ageRaw || sexVal || handVal) ? ' (demográficos guardados en SQLite)' : '';
      setDevMsg(`Sesión guardada: ${partId} · ${dsName} · ${sesCode}${demoNote}.`);
    } catch (err) {
      setDevMsg('Error guardando sesión: ' + err.message, true);
    }
  };

  // ==================== VISTA INDEPENDIENTE: SIMULADOR ====================
  function renderSimStatus() {
    const badge = $('halSimBadge');
    const stopBtn = $('halSimStopBtn');
    const ctrls = $('halSimControls');
    const txt = $('halSimStatusTxt');
    window.Studio.updateGlobalSimBanner?.(simulatedDevices);

    if (simulatedDevices.length > 0) {
      if (badge) { badge.textContent = `ACTIVO (${simulatedDevices.length})`; badge.className = 'badge warn'; }
      if (stopBtn) stopBtn.hidden = false;
      if (ctrls) ctrls.hidden = false;
      if (txt) txt.textContent = 'Transmitiendo LSL simulado: ' + simulatedDevices.map(s => `${s.display_name} (${s.name})`).join(' · ');
    } else {
      if (badge) { badge.textContent = 'Apagado'; badge.className = 'badge'; }
      if (stopBtn) stopBtn.hidden = true;
      if (ctrls) ctrls.hidden = true;
      if (txt) txt.textContent = '';
    }
  }

  async function iniciarSimulador(dtype, name = '', layout = null) {
    try {
      setSimMsg(`Iniciando simulador para ${dtype}...`);
      const res = await (await api('api/hal/sim/start', 'POST', JSON.stringify({ device_type: dtype, name, layout }))).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLslSilencioso?.(), 450);
      setSimMsg(`Simulador activo para ${res.device.display_name}. Abre 02 Verificación Sensores para verlo en tiempo real.`);
    } catch (err) {
      setSimMsg('Error iniciando simulador: ' + err.message, true);
    }
  }

  async function detenerSimulador() {
    try {
      const res = await (await api('api/hal/sim/stop', 'POST', '{}')).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLslSilencioso?.(), 350);
      setSimMsg('Modo simulador detenido.');
    } catch (err) {
      setSimMsg(err.message, true);
    }
  }

  if ($('halSimStartBtn')) $('halSimStartBtn').onclick = () => iniciarSimulador($('halSimProfileSel').value);
  if ($('halSimStopBtn')) $('halSimStopBtn').onclick = detenerSimulador;
  if ($('globalSimStopBtn')) $('globalSimStopBtn').onclick = detenerSimulador;

  async function cambiarCalidadSim(level) {
    if (!simulatedDevices.length) return;
    try {
      await api('api/hal/sim/quality', 'POST', JSON.stringify({
        device_id: simulatedDevices[0].device_id,
        channel_index: 0,
        level,
      }));
      setSimMsg(`Calidad simulada en canal 1 cambiada a nivel ${level}.`);
    } catch (err) { setSimMsg(err.message, true); }
  }
  if ($('halSimQOkBtn')) $('halSimQOkBtn').onclick = () => cambiarCalidadSim(1);
  if ($('halSimQWarnBtn')) $('halSimQWarnBtn').onclick = () => cambiarCalidadSim(2);
  if ($('halSimQBadBtn')) $('halSimQBadBtn').onclick = () => cambiarCalidadSim(3);
  if ($('halSimQSatBtn')) $('halSimQSatBtn').onclick = () => cambiarCalidadSim(4);

  // ==================== CARGA DE CATÁLOGO Y CICLO DE VIDA ====================
  async function cargarCatalogoHal() {
    try {
      const data = await (await api('api/hal/catalog')).json();
      catalogMap.clear();
      catalogList = [...(data.bitbrain || []), ...(data.external || [])];
      const simSel = $('halSimProfileSel');
      if (simSel) simSel.replaceChildren();
      catalogList.forEach(p => {
        catalogMap.set(p.device_type, p);
        if (simSel) simSel.add(new Option(p.display_name, p.device_type));
      });
      poblarSelectorModelos($('hmCatSel')?.value || 'all', $('hmTypeSel')?.value || null);
      currentConfig = data.config;
      simulatedDevices = data.simulated || [];
      window.Studio.halConfig = currentConfig;
      if (currentConfig?.theme) window.Studio.applyTheme?.(currentConfig.theme, false);
      window.Studio.onVisualFiltersLoaded?.(data.visual_filters);
      window.Studio.onSettingsConfigLoaded?.(currentConfig);
      syncStudyToBids();
      renderConfiguredDevices();
      renderSimStatus();
    } catch {}
  }

  $('goCheckingBtn').onclick = () => switchView('checking');

  window.Studio.cargarCatalogoHal = cargarCatalogoHal;
  window.Studio.onLslStreamsUpdated = streams => {
    liveStreams = Array.isArray(streams) ? streams : [];
    const badge = $('autoLslStateBadge');
    if (badge) {
      badge.textContent = liveStreams.length ? `${liveStreams.length} stream(s) LSL` : 'Auto-LSL activo';
      badge.className = liveStreams.length ? 'badge ok' : 'badge';
    }
    if (window.Studio.state.currentView === 'devices') renderConfiguredDevices();
  };

  window.Studio.onEnterDevices = async () => {
    await cargarCatalogoHal();
    await refreshTobiiBridgeStatus();
    if (!startupCheckedOnce) {
      await runSilentStartupValidation(true);
    }
    if (!tobiiBridgePoll) {
      tobiiBridgePoll = setInterval(() => {
        if (window.Studio.state.currentView === 'devices') refreshTobiiBridgeStatus();
      }, 4000);
    }
  };

  window.Studio.onEnterSimulator = async () => {
    if (!catalogList.length) await cargarCatalogoHal();
    renderSimStatus();
  };
})();

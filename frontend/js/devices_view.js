/* ==========================================================================
   devices_view.js — Vista 1: Dispositivos, Estudio, Bluetooth y Simulador
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  const catalogMap = new Map();
  let currentConfig = null;
  let simulatedDevices = [];
  let hwScannedOnce = false;

  function setDevMsg(txt, isErr = false) {
    const el = $('devStatusBar');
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

  function renderConfiguredDevices() {
    const availEl = $('halDeviceList');
    const activeEl = $('halAssignedList');
    const devs = currentConfig?.devices || [];
    $('halDevCountLbl').textContent = `${devs.length} equipo(s)`;

    if (!devs.length) {
      availEl.innerHTML = '<div class="empty-state" style="padding:16px">Sin sensores configurados. Pulsa <strong>+ Añadir dispositivo</strong> para seleccionar entre 15 perfiles EEG/Biosignals o Tobii Pro.</div>';
      activeEl.innerHTML = '<div class="empty-state" style="padding:16px">Asigna uno o más sensores para la sesión actual.</div>';
      return;
    }

    availEl.replaceChildren();
    activeEl.replaceChildren();
    let assignedCount = 0;

    devs.forEach(d => {
      const row = document.createElement('div');
      row.className = 'device-item';
      row.style.flexWrap = 'wrap';
      row.innerHTML = `
        <div style="min-width:0;flex:1">
          <div class="row" style="gap:6px">
            <strong style="font-size:12.5px">${escapeHtml(d.name)}</strong>
            <span class="badge primary">${escapeHtml(d.display_name || d.device_type)}</span>
          </div>
          <div class="muted mono" style="font-size:11px">${escapeHtml(d.serial)} · ${(d.signals || []).join(', ')}</div>
        </div>
      `;
      const acts = document.createElement('div');
      acts.className = 'row';

      const bSim = document.createElement('button');
      bSim.type = 'button'; bSim.className = 'btn-sm'; bSim.textContent = 'Simular';
      bSim.onclick = () => iniciarSimulador(d.device_type, d.name, d.layout_sensors);

      const bEd = document.createElement('button');
      bEd.type = 'button'; bEd.className = 'btn-sm'; bEd.textContent = 'Editar';
      bEd.onclick = () => abrirModalDispositivo(d);

      const bDel = document.createElement('button');
      bDel.type = 'button'; bDel.className = 'btn-sm btn-danger'; bDel.textContent = 'Quitar';
      bDel.onclick = async () => {
        try {
          const res = await (await api('api/hal/devices/delete', 'POST', JSON.stringify({ uuid: d.uuid }))).json();
          currentConfig = res.config;
          renderConfiguredDevices();
        } catch (err) { setDevMsg(err.message, true); }
      };

      acts.append(bSim, bEd, bDel);
      row.append(acts);
      availEl.append(row);

      if (d.assigned_participant) {
        assignedCount++;
        const aRow = document.createElement('div');
        aRow.className = 'device-item';
        aRow.innerHTML = `
          <div>
            <strong style="font-size:12.5px">${escapeHtml(d.name)}</strong>
            <div class="muted mono" style="font-size:11px">${escapeHtml(d.serial)}</div>
          </div>
          <span class="badge ok">${escapeHtml(d.assigned_participant)}</span>
        `;
        activeEl.append(aRow);
      }
    });

    if (!assignedCount) {
      activeEl.innerHTML = '<div class="empty-state" style="padding:16px">Edita un dispositivo para asignarle un código de participante.</div>';
    }
  }

  function renderSimStatus() {
    const badge = $('halSimBadge');
    const stopBtn = $('halSimStopBtn');
    const ctrls = $('halSimControls');
    const txt = $('halSimStatusTxt');
    if (simulatedDevices.length > 0) {
      badge.textContent = `ACTIVO (${simulatedDevices.length})`;
      badge.className = 'badge warn';
      stopBtn.hidden = false;
      ctrls.hidden = false;
      txt.textContent = 'Transmitiendo LSL simulado: ' + simulatedDevices.map(s => `${s.display_name} (${s.name})`).join(' · ');
    } else {
      badge.textContent = 'Apagado';
      badge.className = 'badge';
      stopBtn.hidden = true;
      ctrls.hidden = true;
      txt.textContent = '';
    }
  }

  async function cargarCatalogoHal() {
    try {
      const data = await (await api('api/hal/catalog')).json();
      catalogMap.clear();
      const all = [...(data.bitbrain || []), ...(data.external || [])];
      const typeSel = $('hmTypeSel');
      const simSel = $('halSimProfileSel');
      typeSel.replaceChildren();
      simSel.replaceChildren();
      all.forEach(p => {
        catalogMap.set(p.device_type, p);
        typeSel.add(new Option(`${p.display_name} [${p.vendor}]`, p.device_type));
        simSel.add(new Option(p.display_name, p.device_type));
      });
      currentConfig = data.config;
      simulatedDevices = data.simulated || [];
      window.Studio.halConfig = currentConfig;
      window.Studio.onVisualFiltersLoaded?.(data.visual_filters);
      window.Studio.onSettingsConfigLoaded?.(currentConfig);
      syncStudyToBids();
      renderConfiguredDevices();
      renderSimStatus();
    } catch {}
  }

  function poblarOpcionesModelo(dtype, existing = null) {
    const prof = catalogMap.get(dtype);
    if (!prof) return;
    if (!existing) {
      $('hmNameIn').value = prof.device_type;
      $('hmSerialIn').value = `${prof.serial_prefix}001`;
      $('hmSerialSecIn').value = prof.dual_serial ? `${prof.serial_prefix}002` : '';
      $('hmLayoutIn').value = (prof.default_layout || []).join(', ');
    }
    $('hmSerialSecRow').hidden = !prof.dual_serial;
    $('hmLayoutRow').hidden = !prof.custom_layout_supported;
    $('hmSdChk').disabled = !prof.sd_card_supported;
    if (!prof.sd_card_supported) $('hmSdChk').checked = false;
    $('hmNotesLbl').textContent = prof.notes || '';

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
    $('hmTypeSel').value = dtype;
    $('hmNameIn').value = existing?.name || '';
    $('hmSerialIn').value = existing?.serial || '';
    $('hmSerialSecIn').value = existing?.serial_secondary || '';
    $('hmParticipantIn').value = existing?.assigned_participant || $('studyPartIn').value || 'P001';
    $('hmOrderSel').value = existing?.channel_order || 'anatomic';
    $('hmLayoutIn').value = (existing?.layout_sensors || []).join(', ');
    $('hmSdChk').checked = !!existing?.sd_card;
    $('hmLslChk').checked = existing ? !!existing.lsl_streaming : true;
    poblarOpcionesModelo(dtype, existing);
    $('halDeviceModal').hidden = false;
  }

  $('hmTypeSel').onchange = () => poblarOpcionesModelo($('hmTypeSel').value, null);
  $('halAddDevBtn').onclick = () => abrirModalDispositivo(null);
  $('hmCancelBtn').onclick = () => { $('halDeviceModal').hidden = true; };

  $('hmSaveBtn').onclick = async () => {
    const sigs = [...$('hmSignalsWrap').querySelectorAll('input:checked')].map(i => i.value);
    const layout = $('hmLayoutIn').value.split(',').map(s => s.trim()).filter(Boolean);
    try {
      const res = await (await api('api/hal/devices/save', 'POST', JSON.stringify({
        uuid: $('hmUuidIn').value || undefined,
        device_type: $('hmTypeSel').value,
        name: $('hmNameIn').value.trim(),
        serial: $('hmSerialIn').value.trim(),
        serial_secondary: $('hmSerialSecIn').value.trim(),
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
      setDevMsg(`Dispositivo '${res.device.name}' guardado.`);
    } catch (err) {
      setDevMsg('Error guardando dispositivo: ' + err.message, true);
    }
  };

  $('studySaveBtn').onclick = async () => {
    try {
      const res = await (await api('api/hal/config', 'POST', JSON.stringify({
        study: {
          participant_id: $('studyPartIn').value.trim() || 'P001',
          dataset_name: $('studyDatasetIn').value.trim() || 'BELAP_Study_01',
          session_code: $('studySesIn').value.trim() || 'S001',
        },
      }))).json();
      currentConfig = res.config;
      window.Studio.halConfig = currentConfig;
      syncStudyToBids();
      setDevMsg(`Estudio guardado: ${currentConfig.study.participant_id} · ${currentConfig.study.dataset_name}.`);
    } catch (err) {
      setDevMsg('Error guardando estudio: ' + err.message, true);
    }
  };

  $('halPcCheckBtn').onclick = async () => {
    const box = $('halPcCheckMsg');
    box.hidden = false;
    box.textContent = 'Verificando energía AC, batería y suspensión de Windows...';
    box.classList.remove('err');
    try {
      const r = await (await api('api/hal/pc-check', 'POST', '{}')).json();
      if (r.ok) {
        box.textContent = `Equipo verificado: AC=${r.ac_plugged ? 'Conectado' : 'N/D'} · Batería=${r.battery_pct != null ? r.battery_pct + '%' : 'N/D'} · Listo para adquisición.`;
      } else {
        box.classList.add('err');
        box.textContent = 'Recomendaciones de estabilidad: ' + (r.warnings || []).join(' | ');
      }
    } catch (err) {
      box.classList.add('err');
      box.textContent = 'Error verificando PC: ' + err.message;
    }
  };

  $('halOpenBtBtn').onclick = async () => {
    try {
      const r = await (await api('api/hal/bt-settings', 'POST', '{}')).json();
      setDevMsg(r.message || 'Panel Bluetooth abierto.', !r.ok);
    } catch (err) {
      setDevMsg('No se pudo abrir Bluetooth: ' + err.message, true);
    }
  };

  async function escanearHardwareLocal() {
    const btn = $('scanHwBtn');
    btn.disabled = true;
    $('btAdapterBadge').textContent = 'Escaneando...';
    $('btAdapterBadge').className = 'badge';
    try {
      const hw = await (await api('api/hardware/scan')).json();
      const btBadge = $('btAdapterBadge');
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

      const comList = $('comPortList');
      const ports = hw.serial_ports || [];
      const tobiiUsb = hw.tobii_usb_devices || [];
      comList.replaceChildren();
      tobiiUsb.forEach(t => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(t.name)}</span><span class="badge primary">Tobii USB · ${escapeHtml(t.status)}</span>`;
        comList.append(el);
      });
      ports.forEach(p => {
        const el = document.createElement('div');
        el.className = 'device-item';
        el.innerHTML = `<span class="mono" style="font-size:12px">${escapeHtml(p.name)}</span><span class="badge ${p.status === 'OK' ? 'ok' : ''}">${escapeHtml(p.status)}</span>`;
        comList.append(el);
      });
      if (!ports.length && !tobiiUsb.length) {
        comList.innerHTML = '<div class="device-item"><span class="muted">Sin puertos COM ni USB Tobii conectados.</span></div>';
      }
      hwScannedOnce = true;
    } catch (err) {
      $('btAdapterBadge').textContent = 'Error';
      $('btAdapterBadge').className = 'badge bad';
      setDevMsg('Error escaneando hardware: ' + err.message, true);
    } finally {
      btn.disabled = false;
    }
  }
  $('scanHwBtn').onclick = escanearHardwareLocal;

  $('checkTobiiIpBtn').onclick = async () => {
    const btn = $('checkTobiiIpBtn');
    const host = $('tobiiIpInput').value.trim() || '192.168.75.51';
    btn.disabled = true;
    $('tobiiNetStatus').textContent = `Consultando http://${host}/rest/system ...`;
    try {
      const res = await (await api('api/hardware/tobii-check', 'POST', JSON.stringify({ host }))).json();
      $('tobiiNetStatus').innerHTML = res.connected
        ? `<span class="badge ok">Tobii Pro Glasses 3 conectado en ${escapeHtml(res.host)}</span>`
        : `Sin respuesta de Tobii Pro Glasses 3 en ${escapeHtml(host)}.`;
    } catch (err) {
      $('tobiiNetStatus').textContent = 'Error consultando Tobii G3: ' + err.message;
    } finally {
      btn.disabled = false;
    }
  };

  async function iniciarSimulador(dtype, name = '', layout = null) {
    try {
      setDevMsg(`Iniciando simulador para ${dtype}...`);
      const res = await (await api('api/hal/sim/start', 'POST', JSON.stringify({ device_type: dtype, name, layout }))).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 450);
      setDevMsg(`Simulador activo para ${res.device.display_name}. Pulsa "Siguiente: Verificación Sensores" para verlo en vivo.`);
    } catch (err) {
      setDevMsg('Error iniciando simulador: ' + err.message, true);
    }
  }

  $('halSimStartBtn').onclick = () => iniciarSimulador($('halSimProfileSel').value);
  $('halSimStopBtn').onclick = async () => {
    try {
      const res = await (await api('api/hal/sim/stop', 'POST', '{}')).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 350);
      setDevMsg('Modo simulador detenido.');
    } catch (err) { setDevMsg(err.message, true); }
  };

  async function cambiarCalidadSim(level) {
    if (!simulatedDevices.length) return;
    try {
      await api('api/hal/sim/quality', 'POST', JSON.stringify({
        device_id: simulatedDevices[0].device_id,
        channel_index: 0,
        level,
      }));
      setDevMsg(`Calidad simulada en canal 1 cambiada a nivel ${level}.`);
    } catch (err) { setDevMsg(err.message, true); }
  }
  $('halSimQOkBtn').onclick = () => cambiarCalidadSim(1);
  $('halSimQWarnBtn').onclick = () => cambiarCalidadSim(2);
  $('halSimQBadBtn').onclick = () => cambiarCalidadSim(3);
  $('halSimQSatBtn').onclick = () => cambiarCalidadSim(4);

  // ---- Puente LSL Nativo · Tobii Pro Spark (60 / 33 Hz) ----
  let tobiiBridgePoll = null;
  function renderTobiiBridgeStatus(st) {
    if (!st) return;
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
        badge.textContent = 'Detenido';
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
            : `Python principal ${st.current_python_version || ''}: configura entorno Python 3.10 si usas SDK directo.`);
        msg.textContent = `TobiiPro_Spark_Gaze (9 ch) · ${pyInfo}`;
      }
    }
  }

  async function refreshTobiiBridgeStatus() {
    try {
      const st = await (await api('api/tobii/bridge/status')).json();
      renderTobiiBridgeStatus(st);
    } catch {}
  }

  if ($('tobiiBridgeCfgToggle')) {
    $('tobiiBridgeCfgToggle').onclick = () => {
      const box = $('tobiiBridgeCfgBox');
      if (box) box.hidden = !box.hidden;
    };
  }
  if ($('tobiiBridgeStartBtn')) {
    $('tobiiBridgeStartBtn').onclick = async () => {
      $('tobiiBridgeStartBtn').disabled = true;
      try {
        const st = await (await api('api/tobii/bridge/start', 'POST', JSON.stringify({
          frequency_hz: Number($('tobiiBridgeFreqSel')?.value || 60),
          python_path: $('tobiiBridgePyIn')?.value?.trim() || '',
        }))).json();
        renderTobiiBridgeStatus(st);
        if (st.running) {
          setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 450);
          setDevMsg(`Puente LSL Tobii Pro Spark activo (${st.stream_name} · ${st.frequency_hz} Hz).`);
        } else if (st.error) {
          setDevMsg(st.error, true);
        }
      } catch (err) {
        setDevMsg('Error iniciando puente Tobii LSL: ' + err.message, true);
      } finally {
        $('tobiiBridgeStartBtn').disabled = false;
      }
    };
  }
  if ($('tobiiBridgeStopBtn')) {
    $('tobiiBridgeStopBtn').onclick = async () => {
      try {
        const st = await (await api('api/tobii/bridge/stop', 'POST', '{}')).json();
        renderTobiiBridgeStatus(st);
        setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 350);
        setDevMsg('Puente LSL Tobii Pro Spark detenido.');
      } catch (err) {
        setDevMsg(err.message, true);
      }
    };
  }

  $('goCheckingBtn').onclick = () => switchView('checking');

  window.Studio.cargarCatalogoHal = cargarCatalogoHal;
  window.Studio.onEnterDevices = async () => {
    await cargarCatalogoHal();
    await refreshTobiiBridgeStatus();
    if (!tobiiBridgePoll) {
      tobiiBridgePoll = setInterval(() => {
        if (window.Studio.state.currentView === 'devices') refreshTobiiBridgeStatus();
      }, 3000);
    }
    if (!hwScannedOnce) escanearHardwareLocal();
  };
})();

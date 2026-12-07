/* ==========================================================================
   senns_parity.js — Paridad SennsLite V2.0 integrada en BELAP NeuroLab
   Catálogo 15 Bitbrain + Plugins Tobii · Modal Device Settings · Layout 10-10
   PC Readiness Check · Emparejamiento BT · Modo Simulador · Filtros Visuales
   Atajos de Teclado (5 marcadores) · Exportación EDF+ / CSV-Full / CSV-Lite
   ========================================================================== */
(() => {
  const { $, api, escapeHtml } = window.Studio;

  const ALLOWED_KEYS = ['Space', 'Tab', 'Enter', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12'];
  let catalogMap = new Map();
  let currentConfig = null;
  let simulatedDevices = [];

  function recMsg(txt, isErr = false) {
    window.Studio.setRecStatus?.(txt, isErr);
  }

  function renderConfiguredDevices() {
    const list = $('halDeviceList');
    const devs = currentConfig?.devices || [];
    $('halDevCountLbl').textContent = `${devs.length} equipo(s)`;
    if (!devs.length) {
      list.innerHTML = '<div class="device-item"><span class="muted">Sin dispositivos configurados. Pulsa "+ Añadir dispositivo" para elegir entre los 15 perfiles Bitbrain o Tobii Pro.</span></div>';
      return;
    }
    list.replaceChildren();
    devs.forEach(d => {
      const row = document.createElement('div');
      row.className = 'device-item';
      row.style.flexWrap = 'wrap';
      row.style.gap = '6px';
      const partTag = d.assigned_participant ? `<span class="badge ok">${escapeHtml(d.assigned_participant)}</span>` : '';
      row.innerHTML = `
        <div style="min-width:0;flex:1">
          <div class="row" style="gap:5px">
            <strong style="font-size:12.5px">${escapeHtml(d.name)}</strong>
            <span class="badge primary">${escapeHtml(d.display_name || d.device_type)}</span>
            ${partTag}
          </div>
          <div class="muted mono" style="font-size:11px">
            ${escapeHtml(d.serial)} · ${(d.signals || []).join(', ')} · ${d.channel_order === 'anatomic' ? 'Anatómico' : 'Sensor'}
          </div>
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
        } catch (err) { recMsg(err.message, true); }
      };

      acts.append(bSim, bEd, bDel);
      row.append(acts);
      list.append(row);
    });
  }

  function renderSimStatus() {
    const badge = $('halSimBadge');
    const stopBtn = $('halSimStopBtn');
    const ctrls = $('halSimControls');
    const txt = $('halSimStatusTxt');
    if (simulatedDevices.length > 0) {
      badge.textContent = `MODO SIMULADOR ACTIVO (${simulatedDevices.length})`;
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

  function renderSettingsPanel() {
    if (!currentConfig) return;
    $('cfgPowerLineSel').value = String(currentConfig.power_line_freq || 60);
    $('cfgCsvModeSel').value = currentConfig.csv_export_mode || 'full';

    const wrap = $('cfgMarkersWrap');
    wrap.replaceChildren();
    const mks = currentConfig.markers || [];
    for (let i = 0; i < 5; i++) {
      const m = mks[i] || { key: '', label: '' };
      const box = document.createElement('div');
      box.className = 'row';
      box.style.gap = '4px';
      const sel = document.createElement('select');
      sel.style.width = '86px';
      sel.dataset.mkIdx = String(i);
      sel.add(new Option('—', ''));
      ALLOWED_KEYS.forEach(k => sel.add(new Option(k, k)));
      sel.value = m.key || '';

      const inp = document.createElement('input');
      inp.type = 'text';
      inp.style.width = '115px';
      inp.placeholder = `Marcador ${i + 1}`;
      inp.value = m.label || '';
      inp.dataset.mkLbl = String(i);

      box.append(sel, inp);
      wrap.append(box);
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
        const lbl = `${p.display_name} [${p.vendor}]`;
        typeSel.add(new Option(lbl, p.device_type));
        simSel.add(new Option(p.display_name, p.device_type));
      });
      currentConfig = data.config;
      simulatedDevices = data.simulated || [];

      if (data.visual_filters) {
        const vf = data.visual_filters;
        $('vfNotchSel').value = vf.notch_enabled ? String(Math.round(vf.notch_hz || 60)) : '0';
        $('vfPassSel').value = vf.pass_enabled ? (vf.pass_mode || 'bandpass') : 'none';
        $('vfOrderSel').value = vf.channel_order || 'sensor';
      }

      renderConfiguredDevices();
      renderSimStatus();
      renderSettingsPanel();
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
        // Aplicar exclusión mutua oficial (ej. photodiode vs din/dio)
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
    $('hmParticipantIn').value = existing?.assigned_participant || $('recPart').value || 'P001';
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
      renderConfiguredDevices();
      $('halDeviceModal').hidden = true;
      recMsg(`Dispositivo '${res.device.name}' guardado en la configuración.`);
    } catch (err) {
      recMsg('Error guardando dispositivo: ' + err.message, true);
    }
  };

  $('halSettingsToggleBtn').onclick = () => {
    $('halSettingsPanel').hidden = !$('halSettingsPanel').hidden;
  };

  $('cfgSaveBtn').onclick = async () => {
    const markers = [];
    for (let i = 0; i < 5; i++) {
      const k = $('cfgMarkersWrap').querySelector(`select[data-mk-idx="${i}"]`)?.value || '';
      const lbl = $('cfgMarkersWrap').querySelector(`input[data-mk-lbl="${i}"]`)?.value.trim() || '';
      if (k) markers.push({ key: k, label: lbl || `MARKER_${i + 1}` });
    }
    try {
      const res = await (await api('api/hal/config', 'POST', JSON.stringify({
        power_line_freq: Number($('cfgPowerLineSel').value || 60),
        csv_export_mode: $('cfgCsvModeSel').value || 'full',
        markers,
      }))).json();
      currentConfig = res.config;
      renderSettingsPanel();
      recMsg(`Configuración guardada (${currentConfig.power_line_freq} Hz · CSV-${currentConfig.csv_export_mode} · ${markers.length} atajos).`);
    } catch (err) {
      recMsg('Error en configuración: ' + err.message, true);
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
        box.textContent = `Verificación del PC correcta: AC=${r.ac_plugged ? 'Conectado' : 'N/D'} · Batería=${r.battery_pct != null ? r.battery_pct + '%' : 'N/D'} · Sin riesgos detectados.`;
      } else {
        box.classList.add('err');
        box.textContent = 'Aviso de estabilidad del PC: ' + (r.warnings || []).join(' | ');
      }
    } catch (err) {
      box.classList.add('err');
      box.textContent = 'Error verificando PC: ' + err.message;
    }
  };

  $('halOpenBtBtn').onclick = async () => {
    try {
      const r = await (await api('api/hal/bt-settings', 'POST', '{}')).json();
      recMsg(r.message || 'Configuración Bluetooth abierta.', !r.ok);
    } catch (err) {
      recMsg('No se pudo abrir Bluetooth: ' + err.message, true);
    }
  };

  // ==================== SIMULADOR EXPLÍCITO ====================
  async function iniciarSimulador(dtype, name = '', layout = null) {
    try {
      recMsg(`Iniciando simulador para ${dtype}...`);
      const res = await (await api('api/hal/sim/start', 'POST', JSON.stringify({
        device_type: dtype,
        name,
        layout,
      }))).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 450);
      recMsg(`Modo simulador activo para ${res.device.display_name}. Pulsa "Monitorear" en el stream SIM_ detectado.`);
    } catch (err) {
      recMsg('Error iniciando simulador: ' + err.message, true);
    }
  }

  $('halSimStartBtn').onclick = () => iniciarSimulador($('halSimProfileSel').value);
  $('halSimStopBtn').onclick = async () => {
    try {
      const res = await (await api('api/hal/sim/stop', 'POST', '{}')).json();
      simulatedDevices = res.simulated || [];
      renderSimStatus();
      setTimeout(() => window.Studio.refrescarStreamsLsl?.(), 350);
      recMsg('Modo simulador detenido.');
    } catch (err) { recMsg(err.message, true); }
  };

  async function cambiarCalidadSim(level) {
    if (!simulatedDevices.length) return;
    try {
      await api('api/hal/sim/quality', 'POST', JSON.stringify({
        device_id: simulatedDevices[0].device_id,
        channel_index: 0,
        level,
      }));
      recMsg(`Calidad simulada en canal 1 cambiada a nivel ${level}.`);
    } catch (err) { recMsg(err.message, true); }
  }
  $('halSimQOkBtn').onclick = () => cambiarCalidadSim(1);
  $('halSimQWarnBtn').onclick = () => cambiarCalidadSim(2);
  $('halSimQBadBtn').onclick = () => cambiarCalidadSim(3);
  $('halSimQSatBtn').onclick = () => cambiarCalidadSim(4);

  // ==================== FILTROS VISUALES NO DESTRUCTIVOS ====================
  async function aplicarFiltrosVisuales() {
    const notchVal = Number($('vfNotchSel').value || 0);
    const passVal = $('vfPassSel').value || 'none';
    const orderVal = $('vfOrderSel').value || 'sensor';
    try {
      await api('api/lsl/visual-filters', 'POST', JSON.stringify({
        enabled: true,
        notch_enabled: notchVal > 0,
        notch_hz: notchVal > 0 ? notchVal : 60,
        pass_enabled: passVal !== 'none',
        pass_mode: passVal,
        low_hz: 1.0,
        high_hz: 30.0,
        channel_order: orderVal,
      }));
    } catch {}
  }
  ['vfNotchSel', 'vfPassSel', 'vfOrderSel'].forEach(id => { $(id).onchange = aplicarFiltrosVisuales; });

  // ==================== EXPORTACIÓN EDF+ / CSV-FULL / CSV-LITE ====================
  window.Studio.exportarFormatoSenns = async (fileName, fmt, btnEl) => {
    if (btnEl) btnEl.disabled = true;
    try {
      recMsg(`Exportando '${fileName}' en formato ${fmt || currentConfig?.csv_export_mode || 'csv_full'}...`);
      const out = await (await api('api/lsl/export-format', 'POST', JSON.stringify({
        file_name: fileName,
        format: fmt || '',
      }))).json();
      const a = document.createElement('a');
      a.href = out.download_url;
      a.download = out.zip_name;
      a.click();
      recMsg(`Exportación ${out.format.toUpperCase()} completada (${out.files.length} archivos + info.json).`);
    } catch (err) {
      recMsg('Error exportando grabación: ' + err.message, true);
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  };

  // ==================== ATAJOS DE TECLADO EN GRABACIÓN (HASTA 5 MARCADORES) ====================
  window.addEventListener('keydown', e => {
    if (window.Studio.state.currentView !== 'recorder' || !window.Studio.isRecording?.()) return;
    const tag = (e.target?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    const keyName = e.code === 'Space' ? 'Space' : e.key;
    const hit = (currentConfig?.markers || []).find(m => m.key === keyName);
    if (hit) {
      e.preventDefault();
      window.Studio.enviarMarcador?.(hit.label);
    }
  });

  // Cargar catálogo al arrancar
  cargarCatalogoHal();
})();

/* ==========================================================================
   studies_module.js — Gestión de Estudios, Participantes y Sesiones BELAP (SQLite)
   ========================================================================== */
(() => {
  const { $, api, escapeHtml, switchView } = window.Studio;

  function setResStatus(msg, isErr = false) {
    const el = $('resStatusBar');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('err', isErr);
  }

  async function cargarResumenInvestigacion() {
    try {
      const data = await (await api('api/research/overview')).json();
      renderStudies(data.studies || []);
      renderParticipants(data.participants || [], data.studies || []);
      renderSessions(data.sessions || []);
    } catch (err) {
      setResStatus('Error cargando repositorio SQLite: ' + err.message, true);
    }
  }

  function renderStudies(studies) {
    const sel = $('ptStudySel');
    const prev = sel.value;
    sel.replaceChildren();
    studies.forEach(s => sel.add(new Option(`${s.code} · ${s.title}`, String(s.id))));
    if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;

    if (!studies.length) {
      $('studiesTableWrap').innerHTML = '<div class="empty-state" style="border:none">Sin estudios registrados.</div>';
      return;
    }
    const rows = studies.map(s => `
      <tr>
        <td class="mono"><strong>${escapeHtml(s.code)}</strong></td>
        <td>${escapeHtml(s.title)}</td>
        <td class="mono">${s.n_participants ?? 0}</td>
        <td class="mono">${s.n_sessions ?? 0}</td>
        <td class="muted">${escapeHtml(s.created_at)}</td>
      </tr>
    `).join('');
    $('studiesTableWrap').innerHTML = `
      <table class="data-tbl">
        <thead><tr><th>Código</th><th>Título</th><th>Part.</th><th>Ses.</th><th>Creado</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    `;
  }

  function renderParticipants(participants, studies) {
    const stMap = new Map(studies.map(s => [s.id, s.code]));
    if (!participants.length) {
      $('participantsTableWrap').innerHTML = '<div class="empty-state" style="border:none">Aún no hay participantes registrados.</div>';
      return;
    }
    const rows = participants.map(p => `
      <tr>
        <td class="mono"><strong>${escapeHtml(p.code)}</strong></td>
        <td class="mono">${escapeHtml(stMap.get(p.study_id) || '—')}</td>
        <td class="mono">${p.age ?? '—'}</td>
        <td>${escapeHtml(p.sex || '—')}</td>
        <td>${escapeHtml(p.handedness || '—')}</td>
        <td class="muted">${escapeHtml(p.notes || '—')}</td>
      </tr>
    `).join('');
    $('participantsTableWrap').innerHTML = `
      <table class="data-tbl">
        <thead><tr><th>Código</th><th>Estudio</th><th>Edad</th><th>Sexo</th><th>Lat.</th><th>Notas</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    `;
  }

  function renderSessions(sessions) {
    if (!sessions.length) {
      $('sessionsTableWrap').innerHTML = '<div class="empty-state" style="border:none">Las grabaciones XDF realizadas desde Dispositivos y LSL se registran aquí automáticamente.</div>';
      return;
    }
    const tb = document.createElement('tbody');
    sessions.forEach(s => {
      const tr = document.createElement('tr');
      const syncCls = s.sync_status === 'ok' ? 'ok' : (s.sync_status === 'warn' ? 'warn' : (s.sync_status === 'bad' ? 'bad' : ''));
      const devs = Array.isArray(s.devices) ? s.devices.join(', ') : '';
      tr.innerHTML = `
        <td class="mono">#${s.id}</td>
        <td class="mono"><strong>${escapeHtml(s.participant_code)}</strong></td>
        <td class="mono">${escapeHtml(s.session_code)}</td>
        <td>${escapeHtml(s.task_name)}</td>
        <td class="muted">${escapeHtml(devs || '—')}</td>
        <td class="mono" style="font-size:11.5px">${escapeHtml(s.xdf_file || '—')}</td>
        <td><span class="badge ${syncCls}">${escapeHtml((s.sync_status || 'pending').toUpperCase())}</span></td>
        <td class="muted">${escapeHtml(s.created_at)}</td>
      `;
      const tdAct = document.createElement('td');
      if (s.xdf_file) {
        const bEeg = document.createElement('button');
        bEeg.type = 'button'; bEeg.className = 'btn-sm btn-primary'; bEeg.textContent = 'EEG';
        bEeg.onclick = () => window.Studio.analizarEegDesdeGrabacion?.(s.xdf_file);

        const bRing = document.createElement('button');
        bRing.type = 'button'; bRing.className = 'btn-sm'; bRing.textContent = 'Ring';
        bRing.style.marginLeft = '4px';
        bRing.onclick = () => window.Studio.analizarRingDesdeGrabacion?.(s.xdf_file);

        const bSync = document.createElement('button');
        bSync.type = 'button'; bSync.className = 'btn-sm'; bSync.textContent = 'Sync';
        bSync.style.marginLeft = '4px';
        bSync.onclick = () => {
          switchView('recorder');
          window.Studio.switchStep3Tab?.('live');
          window.Studio.auditarSyncGrabacion?.(s.xdf_file);
        };

        tdAct.append(bEeg, bRing, bSync);
      } else {
        tdAct.textContent = '—';
      }
      tr.append(tdAct);
      tb.append(tr);
    });
    const tbl = document.createElement('table');
    tbl.className = 'data-tbl';
    tbl.innerHTML = '<thead><tr><th>ID</th><th>Participante</th><th>Sesión</th><th>Tarea</th><th>Equipos</th><th>Archivo XDF</th><th>Sync</th><th>Fecha</th><th>Acciones</th></tr></thead>';
    tbl.append(tb);
    $('sessionsTableWrap').replaceChildren(tbl);
  }

  $('resRefreshBtn').onclick = cargarResumenInvestigacion;

  $('stCreateBtn').onclick = async () => {
    try {
      const code = $('stCodeIn').value.trim();
      const title = $('stTitleIn').value.trim();
      const description = $('stDescIn').value.trim();
      await api('api/research/studies', 'POST', JSON.stringify({ code, title, description }));
      $('stCodeIn').value = ''; $('stTitleIn').value = ''; $('stDescIn').value = '';
      setResStatus(`Estudio '${code.toUpperCase()}' creado correctamente.`);
      await cargarResumenInvestigacion();
    } catch (err) {
      setResStatus('Error creando estudio: ' + err.message, true);
    }
  };

  $('ptCreateBtn').onclick = async () => {
    try {
      const code = $('ptCodeIn').value.trim();
      const study_id = $('ptStudySel').value ? Number($('ptStudySel').value) : null;
      const age = $('ptAgeIn').value ? Number($('ptAgeIn').value) : null;
      const sex = $('ptSexIn').value;
      const handedness = $('ptHandIn').value;
      const notes = $('ptNotesIn').value.trim();
      await api('api/research/participants', 'POST', JSON.stringify({ code, study_id, age, sex, handedness, notes }));
      $('ptCodeIn').value = ''; $('ptAgeIn').value = ''; $('ptNotesIn').value = '';
      setResStatus(`Participante '${code.toUpperCase()}' registrado.`);
      await cargarResumenInvestigacion();
    } catch (err) {
      setResStatus('Error registrando participante: ' + err.message, true);
    }
  };

  window.Studio.onEnterStudies = cargarResumenInvestigacion;
})();

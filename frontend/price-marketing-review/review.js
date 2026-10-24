(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const labels = {AWAITING_REVIEW:'Awaiting review',NEEDS_INFORMATION:'Needs information',READY_FOR_DISCOVERY:'Ready for discovery',CLOSED:'Closed',NOT_RUN:'Not processed',RUNNING:'Processing',READY_FOR_REVIEW:'Ready for review',HELD_FOR_REVIEW:'Held for review',FAILED:'Processing failed',UNCERTAIN:'Outcome needs review',STALE:'Owner decision preserved',RETRY_AUTHORIZED:'Retry permitted · not started',RESOLVED_MANUALLY:'Continue manually',SYNTHETIC:'Synthetic record',LOCAL_UNVERIFIED:'Local record · unverified'};
  const friendly = value => labels[value] || String(value || '').replaceAll('_', ' ').toLowerCase();
  const date = value => value ? new Date(value).toLocaleString('en-US', {timeZone:'America/New_York', timeZoneName:'short'}) : 'Not recorded';
  let token = '', records = [], selected = null, needsReload = false, saving = false, loadingDetail = false, detailRequest = 0;
  let control = null, controlNeedsReload = false, recoveryRun = null;
  try {
    const supplied = new URLSearchParams(window.location.hash.slice(1)).get('session');
    token = supplied || sessionStorage.getItem('price-review-session') || '';
    if (supplied) sessionStorage.setItem('price-review-session', supplied);
    if (window.location.hash) history.replaceState(null, '', window.location.pathname);
  } catch (_) { token = new URLSearchParams(window.location.hash.slice(1)).get('session') || ''; }

  function notice(message, error = false) { $('notice').textContent = message; $('notice').dataset.tone = error ? 'error' : 'ok'; $('notice').hidden = !message; }
  function node(tag, text, className) { const element = document.createElement(tag); if (text !== undefined) element.textContent = text; if (className) element.className = className; return element; }
  function pill(element, value) { element.textContent = friendly(value); element.dataset.tone = ['FAILED','UNCERTAIN','HELD_FOR_REVIEW','NEEDS_INFORMATION'].includes(value) ? 'warn' : ['NOT_RUN','CLOSED','STALE','LOCAL_UNVERIFIED'].includes(value) ? 'neutral' : 'ok'; }
  function busy() { $('save').disabled = !selected || saving || loadingDetail || needsReload; $('reload-record').hidden = !needsReload; $('processing-save').disabled = !control || saving || controlNeedsReload; $('reload-processing').hidden = !controlNeedsReload; $('recovery-save').disabled = !recoveryRun || saving || loadingDetail || needsReload; }
  function recoveryChoice() { const retry = $('recovery-decision').value === 'AUTHORIZE_RETRY'; $('recovery-attestation-label').hidden = !retry; $('recovery-attestation').required = retry; }
  async function loadControl(keepDraft = false) {
    const data = await request('/api/processing'); control = data.control; controlNeedsReload = false;
    $('processing-state').textContent = control.paused ? 'Processing paused' : 'Processing allowed';
    $('processing-state').dataset.tone = control.paused ? 'warn' : 'ok';
    $('processing-save').textContent = control.paused ? 'Allow processing' : 'Pause processing';
    $('processing-note').textContent = control.updated_at ? 'Last change: ' + control.owner + ' · ' + control.note + ' · ' + date(control.updated_at) : 'No control changes recorded. An available provider is still required.';
    if (!keepDraft) { $('processing-owner').value = control.owner === 'Not set' ? 'Riley' : control.owner; $('processing-reason').value = ''; }
    busy();
  }
  async function request(path, body) {
    const response = await fetch(path, {method:body ? 'POST' : 'GET', cache:'no-store', credentials:'omit', headers:{'X-Review-Token':token, ...(body ? {'Content-Type':'application/json'} : {})}, ...(body ? {body:JSON.stringify(body)} : {})});
    let data; try { data = await response.json(); } catch (_) { const error = new Error('The workspace returned an unreadable response.'); error.status = response.ok ? 0 : response.status; throw error; }
    if (!response.ok) { const error = new Error(data.error || 'The workspace request failed.'); error.status = response.status; throw error; }
    return data;
  }
  function renderQueue() {
    const query = $('search').value.trim().toLowerCase();
    const shown = records.filter(record => [record.enquiry.business_name,record.enquiry.contact_name,record.enquiry.email,record.enquiry.event_id].join(' ').toLowerCase().includes(query));
    $('queue-count').textContent = shown.length + (shown.length === 1 ? ' enquiry' : ' enquiries') + ' shown · up to 500 local records';
    $('queue-list').replaceChildren();
    shown.forEach(record => {
      const button = node('button', undefined, 'queue-item'); button.type = 'button'; button.setAttribute('aria-pressed', String(selected?.id === record.id));
      button.append(node('strong', record.enquiry.business_name || 'Business not supplied'), node('span', record.enquiry.contact_name || 'Contact not supplied', 'queue-person'));
      const status = node('span', '', 'pill'); pill(status, record.status); button.append(status);
      button.addEventListener('click', () => { if (!saving) loadDetail(record.id).catch(error => notice(error.message, true)); });
      $('queue-list').append(button);
    });
    if (!shown.length) $('queue-list').append(node('p', query ? 'No enquiries match your search.' : 'No enquiries in this view yet.', 'muted'));
  }
  function renderDetail(data, keepDraft = false) {
    selected = data.record; needsReload = false;
    const enquiry = selected.enquiry;
    $('empty').hidden = true; $('record-detail').hidden = false;
    $('record-reference').textContent = 'ENQUIRY ' + selected.id + ' · ' + enquiry.source;
    $('submission-reference').textContent = 'Submission ID: ' + enquiry.event_id;
    $('business-name').textContent = enquiry.business_name || 'Business not supplied'; pill($('data-kind'), enquiry.data_kind);
    $('contact-name').textContent = enquiry.contact_name || 'Not supplied'; $('contact-email').textContent = enquiry.email || 'Not supplied'; $('current-owner').textContent = selected.owner;
    $('original-message').textContent = enquiry.message || 'No request details supplied.'; pill($('review-status'), selected.status);
    $('review-issues').replaceChildren(...selected.review_issues.map(issue => node('li', friendly(issue))));
    $('contact-permission').textContent = 'Permission to follow up: ' + (enquiry.contact_permission ? 'recorded in intake' : 'not recorded') + '. Received ' + date(selected.created_at) + '.';
    pill($('model-status'), selected.model_status);
    const proposal = selected.model_proposal;
    $('proposal').hidden = !proposal; $('model-empty').hidden = !!proposal;
    $('model-empty').textContent = selected.model_status === 'NOT_RUN' ? 'No model processing is recorded. You can still review the original request.' : 'No usable proposal is available. Review the run details and handle the request manually.';
    $('request-excerpt').textContent = proposal?.request_excerpt || '';
    $('detail-excerpts').replaceChildren(...(proposal?.detail_excerpts || []).map(text => node('li', text)));
    $('uncertainties').textContent = proposal?.uncertainties?.length ? 'Review flags: ' + proposal.uncertainties.map(friendly).join(', ') : 'Human review is required before choosing a next step.';
    $('model-runs').replaceChildren(...data.model_runs.map(run => {
      const box = node('div', undefined, 'run');
      const attribution = run.evidence_mode === 'SIMULATED_FIXTURE' ? 'Simulated response · no real-model result' : run.evidence_mode === 'NOT_CALLED' ? 'Provider not called' : friendly(run.evidence_mode);
      box.append(node('strong', run.provider + ' / ' + run.model), node('p', attribution), node('p', friendly(run.status) + (run.error_code ? ' · ' + friendly(run.error_code) : ''), 'muted'), node('p', 'Started ' + date(run.created_at), 'muted'));
      const attempts = node('details'); attempts.append(node('summary', 'Processing attempts: ' + run.attempt_count + ' / ' + (control?.max_attempts || 3)));
      const list = node('ol'); (run.attempt_history || []).forEach(attempt => list.append(node('li', 'Attempt ' + attempt.attempt + ': ' + friendly(attempt.status) + ' · ' + date(attempt.created_at), 'muted'))); attempts.append(list); box.append(attempts);
      if (run.resolution) box.append(node('p', 'Recovery recorded by ' + run.resolution.owner + ': ' + friendly(run.resolution.disposition) + '. Evidence reference: ' + run.resolution.evidence_reference + '. Operator attestation.', 'muted'));
      return box;
    }));
    const previousRun = recoveryRun;
    recoveryRun = data.model_runs.find(run => ['FAILED','UNCERTAIN','RETRY_AUTHORIZED'].includes(run.status)) || null;
    $('recovery-card').hidden = !recoveryRun;
    if (recoveryRun) {
      const same = previousRun?.id === recoveryRun.id && previousRun?.attempt_count === recoveryRun.attempt_count;
      $('retry-option').disabled = recoveryRun.status === 'RETRY_AUTHORIZED' || recoveryRun.attempt_count >= (control?.max_attempts || 3) || selected.status !== 'AWAITING_REVIEW';
      if (!keepDraft || !same) { $('recovery-owner').value = selected.owner; $('recovery-note').value = ''; $('recovery-evidence').value = ''; $('recovery-decision').value = 'CONTINUE_MANUALLY'; }
      if ($('retry-option').disabled && $('recovery-decision').value === 'AUTHORIZE_RETRY') $('recovery-decision').value = 'CONTINUE_MANUALLY';
      $('recovery-attestation').checked = false; recoveryChoice();
    }
    $('previous-note').textContent = selected.review_note ? 'Last decision note: ' + selected.review_note : 'No owner decision has been recorded yet.';
    if (!keepDraft) { $('owner').value = selected.owner; $('disposition').value = selected.status; $('note').value = ''; }
    $('record-version').textContent = 'Record version ' + selected.version;
    $('history').replaceChildren(...data.history.map(event => {
      const item = node('li'); item.append(node('strong', friendly(event.event)), node('small', date(event.created_at) + ' · ' + event.actor));
      if (event.detail.note) item.append(node('p', event.detail.note));
      if (event.detail.to) item.append(node('p', 'Next step: ' + friendly(event.detail.to), 'muted'));
      return item;
    }));
    renderQueue(); busy();
  }
  async function loadDetail(id, keepDraft = false) {
    const ticket = ++detailRequest; loadingDetail = true; busy();
    try { const data = await request('/api/enquiries/' + id); if (ticket === detailRequest) renderDetail(data, keepDraft); }
    finally { if (ticket === detailRequest) { loadingDetail = false; busy(); } }
  }
  async function loadQueue(selectFirst = false) {
    const data = await request('/api/enquiries?include_closed=' + $('include-closed').checked); records = data.records; renderQueue();
    if (selectFirst && !selected && records.length) await loadDetail(records[0].id);
  }
  $('search').addEventListener('input', renderQueue);
  $('include-closed').addEventListener('change', () => loadQueue().catch(error => notice(error.message, true)));
  $('refresh').addEventListener('click', async () => {
    if (saving) return;
    try { await loadControl(true); await loadQueue(true); if (selected) await loadDetail(selected.id, true); notice('Latest records loaded. Any unsaved decision note is preserved.'); } catch (error) { notice(error.message, true); }
  });
  $('reload-record').addEventListener('click', async () => {
    try { await loadDetail(selected.id, true); notice('Latest details loaded. Your unsaved note is preserved; review the record before saving again.'); } catch (error) { notice(error.message, true); }
  });
  $('review-form').addEventListener('submit', async event => {
    event.preventDefault(); if (!selected || saving || loadingDetail || needsReload || !$('review-form').reportValidity()) return;
    saving = true; busy();
    try {
      const saved = await request('/api/enquiries/' + selected.id + '/review', {expected_version:selected.version, disposition:$('disposition').value, owner:$('owner').value.trim(), note:$('note').value.trim()});
      if (saved.saved !== true || !saved.record || saved.record.id !== selected.id) throw new Error('Save could not be confirmed.');
      selected = saved.record; notice('Decision saved locally. No customer message was sent.');
      try { await loadDetail(selected.id); await loadQueue(); } catch (_) { needsReload = true; notice('Decision saved, but the display could not refresh. Reload the latest details before another decision.', true); }
    } catch (error) {
      if (error.status === 409 || !error.status || error.status >= 500) {
        needsReload = true;
        notice(error.status === 409 ? 'This record changed elsewhere. Reload its latest details before saving again. Your note is preserved.' : 'Save could not be confirmed. Reload the latest record and history before trying again. Your note is preserved.', true);
      } else notice(error.message, true);
    } finally { saving = false; busy(); }
  });
  $('processing-form').addEventListener('submit', async event => {
    event.preventDefault(); if (!control || saving || controlNeedsReload || !$('processing-form').reportValidity()) return;
    saving = true; busy();
    try {
      const result = await request('/api/processing', {paused:!control.paused, expected_version:control.version, owner:$('processing-owner').value.trim(), note:$('processing-reason').value.trim()});
      if (result.saved !== true || !result.control) throw new Error('Control change could not be confirmed.');
      await loadControl(); notice('Processing control saved. No model was started.');
    } catch (error) { controlNeedsReload = true; notice('Control change could not be confirmed. Reload processing state before changing it again. Your reason is preserved.', true); }
    finally { saving = false; busy(); }
  });
  $('reload-processing').addEventListener('click', () => loadControl(true).then(() => notice('Latest processing state loaded. Review it before changing the control again.')).catch(error => notice(error.message, true)));
  $('recovery-decision').addEventListener('change', recoveryChoice);
  $('recovery-form').addEventListener('submit', async event => {
    event.preventDefault(); if (!selected || !recoveryRun || saving || loadingDetail || needsReload || !$('recovery-form').reportValidity()) return;
    saving = true; busy();
    try {
      const result = await request('/api/enquiries/' + selected.id + '/resolve-model', {run_id:recoveryRun.id, expected_attempt:recoveryRun.attempt_count, expected_version:selected.version, request_sha256:recoveryRun.request_sha256, disposition:$('recovery-decision').value, owner:$('recovery-owner').value.trim(), note:$('recovery-note').value.trim(), evidence_reference:$('recovery-evidence').value.trim(), prior_attempt_resolved:$('recovery-attestation').checked});
      if (result.saved !== true || !result.record || result.record.id !== selected.id) throw new Error('Recovery could not be confirmed.');
      await loadDetail(selected.id); await loadQueue(); notice('Recovery decision recorded. No model was started.');
    } catch (error) { if (!error.status || error.status === 409 || error.status >= 500) { needsReload = true; notice('Recovery could not be confirmed. Reload the latest record before trying again. Your note is preserved.', true); } else notice(error.message, true); }
    finally { saving = false; busy(); }
  });
  busy();
  if (!token) notice('Open the private session link printed by the local launcher to load your review queue.', true);
  else Promise.all([loadControl(), loadQueue(true)]).catch(error => notice(error.message, true));
})();

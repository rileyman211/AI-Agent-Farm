(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const labels = {AWAITING_REVIEW:'Awaiting review',NEEDS_INFORMATION:'Needs information',READY_FOR_DISCOVERY:'Ready for discovery',CLOSED:'Closed',NOT_RUN:'Not processed',RUNNING:'Processing',READY_FOR_REVIEW:'Ready for review',HELD_FOR_REVIEW:'Held for review',FAILED:'Processing failed',UNCERTAIN:'Outcome needs review',STALE:'Owner decision preserved',RETRY_AUTHORIZED:'Retry permitted · not started',RESOLVED_MANUALLY:'Continue manually',SYNTHETIC:'Synthetic record',LOCAL_UNVERIFIED:'Local record · unverified'};
  const friendly = value => labels[value] || String(value || '').replaceAll('_', ' ').toLowerCase();
  const date = value => value ? new Date(value).toLocaleString('en-US', {timeZone:'America/New_York', timeZoneName:'short'}) : 'Not recorded';
  let token = '', records = [], selected = null, needsReload = false, saving = false, loadingDetail = false, detailRequest = 0;
  let control = null, controlNeedsReload = false, recoveryRun = null;
  let salesRecord = null, salesEnquiryId = null, salesNeedsReload = false;
  let readinessPanel = null, onboardingPanel = null, economicsPanel = null, qualificationPanel = null, messagesPanel = null, supportPanel = null;
  let discoveryBundle = null, discoveryEnquiryId = null, discoveryNeedsReload = false, discoveryDirty = false, viewedDraft = null, draftRequest = 0;
  const discoveryTextFields = ['problem','current_process','strengths','desired_outcome','baseline','systems_permissions','decision_budget_timing','unknowns','support_handoff'];
  const discoveryListFields = ['deliverables','exclusions','acceptance','client_inputs'];
  const noteLabels = [['current_process','Current process',1500],['strengths','Existing strengths',1000],['desired_outcome','Desired outcome — not a guarantee',1500],['baseline','Baseline, sample size and limits — leave unknown if unavailable',1000],['systems_permissions','Systems, access owner and permitted data/actions to confirm',1500],['decision_budget_timing','Decision maker, buyer budget and timing — not an approved fee',1000],['unknowns','Open questions and assumptions',1500]];
  const scopeLabels = [['deliverables','Proposed deliverables'],['exclusions','Additional exclusions'],['acceptance','Proposed acceptance checks'],['client_inputs','Client inputs and responsibilities']];
  function addDiscoveryField(parent, key, label, limit) {
    const caption = document.createElement('label'); caption.className = 'field-label'; caption.htmlFor = 'disc-' + key; caption.textContent = label;
    const input = document.createElement('textarea'); input.id = 'disc-' + key; input.rows = 3; input.maxLength = limit;
    $(parent).append(caption, input);
  }
  noteLabels.forEach(([key,label,limit]) => addDiscoveryField('discovery-note-fields',key,label,limit));
  scopeLabels.forEach(([key,label]) => addDiscoveryField('discovery-scope-fields',key,label + ' — one per line',4000));
  addDiscoveryField('discovery-scope-fields','support_handoff','Proposed support, handover, limits and offboarding',1500);
  Object.assign(labels, {DISCOVERY_TO_ARRANGE:'Discovery to arrange', ON_HOLD:'On hold', CLOSED_NO_FIT:'Closed · not proceeding'});
  try {
    const supplied = new URLSearchParams(window.location.hash.slice(1)).get('session');
    token = supplied || sessionStorage.getItem('price-review-session') || '';
    if (supplied) sessionStorage.setItem('price-review-session', supplied);
    if (window.location.hash) history.replaceState(null, '', window.location.pathname);
  } catch (_) { token = new URLSearchParams(window.location.hash.slice(1)).get('session') || ''; }

  function notice(message, error = false) { $('notice').textContent = message; $('notice').dataset.tone = error ? 'error' : 'ok'; $('notice').hidden = !message; }
  function salesNotice(message, error = false) { $('sales-notice').textContent = message; $('sales-notice').dataset.tone = error ? 'error' : 'ok'; $('sales-notice').hidden = !message; notice(message, error); }
  function discoveryNotice(message, error = false) { $('discovery-notice').textContent = message; $('discovery-notice').dataset.tone = error ? 'error' : 'ok'; $('discovery-notice').hidden = !message; notice(message, error); }
  function node(tag, text, className) { const element = document.createElement(tag); if (text !== undefined) element.textContent = text; if (className) element.className = className; return element; }
  function pill(element, value) { element.textContent = friendly(value); element.dataset.tone = ['FAILED','UNCERTAIN','HELD_FOR_REVIEW','NEEDS_INFORMATION'].includes(value) ? 'warn' : ['NOT_RUN','CLOSED','STALE','LOCAL_UNVERIFIED'].includes(value) ? 'neutral' : 'ok'; }
  function busy() { $('save').disabled = !selected || saving || loadingDetail || needsReload; $('reload-record').hidden = !needsReload; $('processing-save').disabled = !control || saving || controlNeedsReload; $('reload-processing').hidden = !controlNeedsReload; $('recovery-save').disabled = !recoveryRun || saving || loadingDetail || needsReload;
    $('sales-save').disabled = !selected || saving || loadingDetail || needsReload || salesNeedsReload;
    $('opportunity-fields').disabled = saving || loadingDetail || needsReload || salesNeedsReload;
    $('reload-opportunity').hidden = !salesNeedsReload;
    const blocked = !salesRecord || saving || loadingDetail || needsReload || salesNeedsReload || discoveryNeedsReload;
    $('discovery-fields').disabled = blocked; $('save-discovery').disabled = blocked;
    $('reload-discovery').hidden = !salesRecord; $('reload-discovery').disabled = saving || loadingDetail;
    $('use-saved-discovery').disabled = blocked || !discoveryBundle?.latest_discovery;
    const savedDiscovery = discoveryBundle?.latest_discovery;
    $('prepare-proposal').disabled = blocked || discoveryDirty || !savedDiscovery || !salesRecord.source_ready || salesRecord.stage !== 'DISCOVERY_TO_ARRANGE' || savedDiscovery.opportunity_version !== salesRecord.version || savedDiscovery.source_enquiry_version !== selected.version;
    $('copy-proposal').disabled = !viewedDraft || viewedDraft.stale || saving || loadingDetail;
    $('proposal-history').disabled = saving || loadingDetail || !discoveryBundle?.draft_history.length;
    readinessPanel?.sync();
    onboardingPanel?.sync();
    economicsPanel?.sync();
    qualificationPanel?.sync();
    messagesPanel?.sync();
    supportPanel?.sync();
  }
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
  async function loadSalesBoard() {
    const data = await request('/api/opportunities?include_closed=' + $('opportunity-include-closed').checked);
    $('opportunity-count').textContent = data.records.length + ' shown · up to 500 local opportunities';
    $('opportunity-list').replaceChildren(...data.records.map(record => {
      const button = node('button', undefined, 'opportunity-item'); button.type = 'button';
      button.dataset.held = String(!record.source_ready || record.stage === 'ON_HOLD');
      button.append(node('strong', record.source_enquiry.business_name), node('span', 'Opportunity ' + record.id + ' · ' + friendly(record.stage)),
        node('span', record.next_action), node('span', record.owner + ' · due ' + record.next_action_due_date + (record.overdue ? ' · overdue' : '')),
        node('span', friendly(record.source_enquiry.data_kind) + (!record.source_ready ? ' · source needs review' : ''), 'muted'));
      button.addEventListener('click', async () => {
        if (saving || loadingDetail) return;
        try { await loadDetail(record.enquiry_id); $('opportunity-card').scrollIntoView({block:'start'}); }
        catch (error) { notice(error.message, true); }
      });
      return button;
    }));
    if (!data.records.length) $('opportunity-list').append(node('p', 'No opportunities in this view. Review an enquiry first, then explicitly create its next action.', 'muted'));
  }
  function renderSales(data, keepDraft) {
    const preserve = keepDraft && salesEnquiryId === selected.id;
    salesRecord = data.opportunity || null; salesEnquiryId = selected.id; salesNeedsReload = false;
    if (!keepDraft) { $('sales-notice').textContent = ''; $('sales-notice').hidden = true; }
    const eligible = selected.status === 'READY_FOR_DISCOVERY' && selected.route === 'STANDARD_REVIEW' && !selected.review_issues.length && selected.enquiry.contact_permission && !selected.enquiry.sensitive_data;
    $('opportunity-title').textContent = salesRecord ? 'Opportunity ' + salesRecord.id + ' · ' + friendly(salesRecord.stage) : 'Create an accountable next action.';
    $('opportunity-summary').textContent = salesRecord ? 'Current owner: ' + salesRecord.owner + '. Due ' + salesRecord.next_action_due_date + ' (America/New_York). Version ' + salesRecord.version + '. Current action: ' + salesRecord.next_action : 'No opportunity is linked. Creating one is a separate owner decision after review.';
    $('opportunity-gate').textContent = eligible ? 'The source is ready for this internal handoff. A conversation is not recorded by this action.' : salesRecord ? 'The source currently needs review. Hold or close this opportunity before arranging contact.' : 'Requires a current Ready for discovery review, complete details and follow-up permission. Sensitive enquiries stay held.';
    $('opportunity-form').hidden = !salesRecord && !eligible;
    $('sales-stage-field').hidden = !salesRecord;
    $('sales-save').textContent = salesRecord ? 'Save next action' : 'Create opportunity';
    if (!preserve) {
      $('sales-owner').value = salesRecord?.owner || selected.owner;
      $('sales-action').value = salesRecord?.next_action || '';
      $('sales-due').value = salesRecord?.next_action_due_date || '';
      $('sales-stage').value = salesRecord?.stage || 'DISCOVERY_TO_ARRANGE';
      $('sales-note').value = '';
    }
    $('opportunity-history').replaceChildren(...(data.opportunity_history || []).map(event => {
      const item = node('li'); item.append(node('strong', friendly(event.event)), node('small', date(event.created_at) + ' · ' + event.actor), node('p', event.detail.note || ''));
      if (event.detail.next_action) item.append(node('p', event.detail.next_action + ' · due ' + event.detail.next_action_due_date));
      return item;
    }));
    renderDiscovery(data, keepDraft);
    readinessPanel?.render(data, keepDraft);
    onboardingPanel?.render(data, keepDraft);
    economicsPanel?.render(data, keepDraft);
    qualificationPanel?.render(data, keepDraft);
    messagesPanel?.render(data, keepDraft);
    supportPanel?.render(data, keepDraft);
  }
  function evidenceChoice() {
    const recorded = $('disc-evidence_kind').value === 'OPERATOR_NOTES';
    $('conversation-fields').hidden = !recorded; $('disc-participant').required = recorded; $('disc-conversation_date').required = recorded;
  }
  function displayDraft(draft) {
    viewedDraft = draft || null;
    $('proposal-text').value = draft?.body_text || '';
    $('proposal-state').textContent = draft ? 'Draft ' + draft.id + ' · discovery revision ' + draft.discovery_revision + ' · ' + (draft.stale ? 'STALE — review and save current discovery before preparing another draft. ' : 'Current input snapshot. ') + 'Internal template · not approved, sent or quoted.' : 'No saved proposal draft. Save a proposed scope before preparing one.';
  }
  function renderDiscovery(data, keepDraft) {
    const preserve = keepDraft && discoveryEnquiryId === selected.id;
    discoveryBundle = data.sales_discovery || null; discoveryEnquiryId = selected.id; discoveryNeedsReload = false; draftRequest += 1;
    $('discovery-card').hidden = !salesRecord;
    const saved = discoveryBundle?.latest_discovery, values = saved?.discovery;
    const stale = saved && (saved.opportunity_version !== salesRecord.version || saved.source_enquiry_version !== selected.version);
    $('discovery-summary').textContent = saved ? 'Saved revision ' + saved.revision + ' · ' + friendly(saved.evidence_mode) + ' · ' + friendly(values.evidence_kind) + '. Conversation not independently verified.' + (stale ? ' Source or opportunity changed: review and save a new revision before preparing a draft.' : '') : 'No discovery saved. Start with preparation; unknown details can stay empty.';
    if (!preserve) {
      $('discovery-owner').value = saved?.owner || salesRecord?.owner || '';
      discoveryTextFields.forEach(key => { $('disc-' + key).value = values?.[key] || ''; });
      discoveryListFields.forEach(key => { $('disc-' + key).value = (values?.[key] || []).join('\n'); });
      ['evidence_reference','participant','conversation_date'].forEach(key => { $('disc-' + key).value = values?.[key] || ''; });
      $('disc-service_kind').value = values?.service_kind || 'WEBSITE'; $('disc-evidence_kind').value = values?.evidence_kind || 'PREPARATION';
      discoveryDirty = false; $('discovery-notice').hidden = true;
    } else discoveryDirty = true;
    evidenceChoice();
    $('discovery-history').replaceChildren(...(discoveryBundle?.discovery_history || []).map(row => {
      const item = node('li'); item.append(node('strong', 'Revision ' + row.revision + ' · ' + friendly(row.evidence_kind)), node('small', row.owner + ' · ' + date(row.created_at))); return item;
    }));
    $('proposal-history').replaceChildren(...(discoveryBundle?.draft_history || []).map(row => {
      const option = node('option', 'Draft ' + row.id + ' · discovery ' + row.discovery_revision + ' · ' + row.owner); option.value = row.id; return option;
    }));
    displayDraft(discoveryBundle?.latest_draft);
  }
  function discoveryPayload() {
    const value = {};
    discoveryTextFields.forEach(key => { value[key] = $('disc-' + key).value.trim(); });
    discoveryListFields.forEach(key => { value[key] = $('disc-' + key).value.split('\n').map(item => item.trim()).filter(Boolean); });
    value.service_kind = $('disc-service_kind').value; value.evidence_kind = $('disc-evidence_kind').value;
    value.evidence_reference = $('disc-evidence_reference').value.trim();
    value.participant = value.evidence_kind === 'OPERATOR_NOTES' ? $('disc-participant').value.trim() : '';
    value.conversation_date = value.evidence_kind === 'OPERATOR_NOTES' ? $('disc-conversation_date').value : '';
    return value;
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
    const handoffs = data.destination_handoffs || [];
    $('destination-handoffs').replaceChildren(...handoffs.map(item => {
      const box = node('details');
      box.append(node('summary', 'Intent ' + item.intent_id + ' · ' + friendly(item.status) + ' · ' + item.attempt_count + ' / 3 attempts'));
      box.append(node('p', 'SIMULATED_FIXTURE · ' + (item.source_stale ? 'Source changed: original evidence retained.' : 'Bound to current source.') + (item.requires_reconciliation ? ' Reconciliation/manual review required.' : ''), 'muted'));
      box.append(node('p', 'Original source version ' + item.source.version + ' · Latest operator: ' + item.owner));
      const receipt = node('p', item.receipt ? 'Matched local fake record: ' + item.receipt.record_id : 'No matched fake receipt is recorded.');
      receipt.style.overflowWrap = 'anywhere'; box.append(receipt);
      box.append(node('p', item.receipt ? 'This confirms a local fake write only. Real CRM, customer contact and acceptance remain unverified.' : 'Inspect the saved attempt and follow the local guide before another explicit action.', 'muted'));
      const detail = node('details'); detail.append(node('summary', 'Exact intent and attempt evidence'));
      const evidence = node('pre'); evidence.style.whiteSpace = 'pre-wrap'; evidence.style.overflowWrap = 'anywhere';
      evidence.style.maxHeight = '20rem'; evidence.style.overflow = 'auto';
      evidence.textContent = JSON.stringify(item, null, 2); detail.append(evidence); box.append(detail);
      return box;
    }));
    if (!handoffs.length) $('destination-handoffs').append(node('p', 'No local fake handoff recorded. Reads do not prepare or dispatch work.', 'muted'));
    $('history').replaceChildren(...data.history.map(event => {
      const item = node('li'); item.append(node('strong', friendly(event.event)), node('small', date(event.created_at) + ' · ' + event.actor));
      if (event.detail.note) item.append(node('p', event.detail.note));
      if (event.detail.to) item.append(node('p', 'Next step: ' + friendly(event.detail.to), 'muted'));
      return item;
    }));
    renderSales(data, keepDraft);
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
    await loadSalesBoard();
  }
  $('disc-evidence_kind').addEventListener('change', evidenceChoice);
  for (const eventName of ['input','change']) $('discovery-form').addEventListener(eventName, () => { discoveryDirty = true; busy(); });
  $('use-saved-discovery').addEventListener('click', () => {
    renderDiscovery({sales_discovery:discoveryBundle}, false); busy();
    discoveryNotice('The form now shows the latest loaded saved revision. Preparing a draft uses these saved fields.');
  });
  $('reload-discovery').addEventListener('click', async () => {
    try { await loadDetail(selected.id, true); discoveryNotice('Latest evidence loaded. Your editing fields are preserved. Compare them, then use saved fields or save a reviewed revision.'); }
    catch (error) { discoveryNotice(error.message, true); }
  });
  $('discovery-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!salesRecord || saving || loadingDetail || needsReload || salesNeedsReload || discoveryNeedsReload || !$('discovery-form').reportValidity()) return;
    const enquiryId = selected.id, opportunityId = salesRecord.id;
    const body = {expected_revision:discoveryBundle?.latest_discovery?.revision || 0, expected_opportunity_version:salesRecord.version,
      expected_enquiry_version:selected.version, owner:$('discovery-owner').value.trim(), discovery:discoveryPayload()};
    saving = true; busy(); discoveryNotice('Saving this discovery revision. Wait for confirmation.');
    try {
      const result = await request('/api/opportunities/' + opportunityId + '/discovery', body);
      if (result.saved !== true || result.discovery?.opportunity_id !== opportunityId) throw new Error('Discovery save could not be confirmed.');
      await loadDetail(enquiryId); await loadSalesBoard(); discoveryNotice('Discovery revision saved locally. No buyer conversation was independently verified.');
    } catch (error) {
      if (!error.status || error.status === 409 || error.status >= 500) { discoveryNeedsReload = true; discoveryNotice('Discovery save could not be confirmed, or its inputs changed. Reload saved evidence before another save. Your fields are preserved.', true); }
      else discoveryNotice(error.message, true);
    } finally { saving = false; busy(); }
  });
  $('prepare-proposal').addEventListener('click', async () => {
    if ($('prepare-proposal').disabled) return;
    const enquiryId = selected.id, opportunityId = salesRecord.id;
    const body = {expected_discovery_revision:discoveryBundle.latest_discovery.revision, expected_opportunity_version:salesRecord.version,
      expected_enquiry_version:selected.version, owner:$('discovery-owner').value.trim()};
    saving = true; busy(); discoveryNotice('Preparing an internal template from the saved revision.');
    try {
      const result = await request('/api/opportunities/' + opportunityId + '/proposal-draft', body);
      if (result.saved !== true || result.draft?.opportunity_id !== opportunityId) throw new Error('Draft save could not be confirmed.');
      await loadDetail(enquiryId); await loadSalesBoard(); discoveryNotice('Internal draft saved. No AI was run. Nothing was approved, quoted or sent.');
    } catch (error) {
      if (!error.status || error.status === 409 || error.status >= 500) { discoveryNeedsReload = true; discoveryNotice('Draft save could not be confirmed, or its inputs changed. Reload saved evidence before trying again.', true); }
      else discoveryNotice(error.message, true);
    } finally { saving = false; busy(); }
  });
  $('proposal-history').addEventListener('change', async () => {
    const ticket = ++draftRequest, opportunityId = salesRecord?.id;
    try {
      const data = await request('/api/proposal-drafts/' + $('proposal-history').value);
      if (ticket !== draftRequest || salesRecord?.id !== opportunityId || data.draft?.opportunity_id !== opportunityId) return;
      displayDraft(data.draft); busy();
    } catch (error) { discoveryNotice(error.message, true); }
  });
  $('copy-proposal').addEventListener('click', async () => {
    if ($('copy-proposal').disabled) return;
    const draftId = viewedDraft.id, opportunityId = salesRecord.id;
    saving = true; busy();
    try {
      const data = await request('/api/proposal-drafts/' + draftId);
      if (data.draft?.opportunity_id !== opportunityId) throw new Error('Draft could not be checked.');
      displayDraft(data.draft);
      if (data.draft.stale) {
        discoveryNeedsReload = true;
        discoveryNotice('Saved draft is stale. Copy is held. Reload saved evidence before preparing another draft.', true);
        return;
      }
      try { await navigator.clipboard.writeText(data.draft.body_text); discoveryNotice('Internal draft copied. This does not authorize sending or approve its scope or price.'); }
      catch (_) { $('proposal-text').focus(); $('proposal-text').select(); discoveryNotice('Select and copy the internal draft text. Nothing was sent.'); }
    } catch (_) {
      discoveryNeedsReload = true;
      discoveryNotice('Draft status could not be checked. Copy is held; reload saved evidence before continuing.', true);
    } finally { saving = false; busy(); }
  });
  $('opportunity-include-closed').addEventListener('change', () => loadSalesBoard().catch(error => notice(error.message, true)));
  $('reload-opportunity').addEventListener('click', async () => {
    try { await loadDetail(selected.id, true); await loadSalesBoard(); salesNotice('Latest opportunity and source loaded. Your unsaved next-action fields are preserved; compare them before saving.'); }
    catch (error) { salesNotice(error.message, true); }
  });
  $('opportunity-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!selected || saving || loadingDetail || needsReload || salesNeedsReload || !$('opportunity-form').reportValidity()) return;
    const enquiryId = selected.id;
    const body = {expected_enquiry_version:selected.version, owner:$('sales-owner').value.trim(), next_action:$('sales-action').value.trim(),
      next_action_due_date:$('sales-due').value, note:$('sales-note').value.trim()};
    const path = salesRecord ? '/api/opportunities/' + salesRecord.id + '/update' : '/api/enquiries/' + enquiryId + '/opportunity';
    if (salesRecord) Object.assign(body, {expected_version:salesRecord.version, stage:$('sales-stage').value});
    saving = true; busy(); salesNotice('Saving this internal next action. Please wait for confirmation.');
    try {
      const result = await request(path, body);
      if (result.saved !== true || !result.opportunity || result.opportunity.enquiry_id !== enquiryId) throw new Error('Opportunity save could not be confirmed.');
      await loadDetail(enquiryId); await loadQueue(); salesNotice('Opportunity saved locally. No conversation, message, payment or sale was recorded.');
    } catch (error) {
      if (!error.status || error.status === 409 || error.status >= 500) {
        salesNeedsReload = true;
        salesNotice('Opportunity save could not be confirmed, or its source changed. Reload the opportunity and source before saving again. Your fields are preserved.', true);
      } else salesNotice(error.message, true);
    } finally { saving = false; busy(); }
  });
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
  readinessPanel = window.PriceReadiness({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  onboardingPanel = window.PriceOnboarding({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  economicsPanel = window.PriceEconomics({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  qualificationPanel = window.PriceQualification({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  messagesPanel = window.PriceMessages({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  supportPanel = window.PriceSupport({request,notice,
    getContext:()=>({record:selected,opportunity:salesRecord,busy:saving||loadingDetail,requireReload:needsReload||salesNeedsReload||discoveryNeedsReload}),
    setSaving:value=>{saving=value;busy();},
    refresh:async()=>{await loadDetail(selected.id);await loadSalesBoard();},reload:async()=>{await loadDetail(selected.id,true);}});
  busy();
  if (!token) notice('Open the private session link printed by the local launcher to load your review queue.', true);
  else Promise.all([loadControl(), loadQueue(true)]).catch(error => notice(error.message, true));
})();

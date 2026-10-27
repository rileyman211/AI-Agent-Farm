(function () {
  'use strict';

  const tabs = [['flow', 'Flow'], ['website', 'Website'], ['marketing', 'Marketing'], ['care', 'Client care']];
  const ui = { tab: 'flow', selected: '', search: '', completed: {}, storageKey: '', storageAvailable: true, notice: '' };
  const bindings = new WeakMap();
  const arr = value => Array.isArray(value) ? value : [];
  const esc = value => String(value == null ? '' : value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const text = value => {
    if (value == null) return '';
    if (typeof value !== 'object') return String(value);
    for (const key of ['title', 'name', 'label', 'text', 'description', 'value']) {
      if (value[key] != null && typeof value[key] !== 'object') return String(value[key]);
    }
    try { return JSON.stringify(value); } catch (_) { return ''; }
  };
  const safeUrl = value => {
    try { const url = new URL(String(value || '')); return ['http:', 'https:'].includes(url.protocol) ? url.href : ''; } catch (_) { return ''; }
  };
  const hash = value => {
    let result = 2166136261;
    for (const char of String(value)) { result ^= char.charCodeAt(0); result = Math.imul(result, 16777619); }
    return (result >>> 0).toString(36);
  };
  const taskKey = (group, item, index) => group + ':' + index + ':' + hash(text(item));
  const list = (items, empty) => arr(items).length ? `<ul class="pmp-list">${items.map(item => `<li>${esc(text(item))}</li>`).join('')}</ul>` : `<p class="pmp-muted">${esc(empty || 'No items defined yet.')}</p>`;
  const planned = '<span class="pmp-badge">PLANNED</span>';

  function stageWork(plan, stageId) {
    return arr(plan && plan.execution && plan.execution.stage_work).find(row => String(row.stage_id) === String(stageId));
  }

  function preparationLabel(work) {
    return work && work.status === 'DELIVERABLES_READY' ? 'SETUP FILES READY'
      : work && work.status === 'IN_PROGRESS' ? 'SETUP IN PROGRESS' : 'SETUP NOT STARTED';
  }

  function executionSummary(plan) {
    const execution = plan && plan.execution;
    if (!execution || !execution.available) return '';
    const summary = execution.summary || {};
    const count = value => Math.max(0, Math.floor(Number(value) || 0));
    return `<section class="pmp-execution-summary" aria-label="One-time setup progress"><div><span class="pmp-kicker">ONE-TIME SETUP</span><strong>${count(summary.ready_stages)} of ${count(summary.total_stages)} stage packages ready <span>· ${count(summary.artifact_count)} local files checked</span></strong></div><p>These are completed setup deliverables. Customer validation, live publication, contracts, payments, and client outcomes still need their own evidence. No recurring run is scheduled by this setup.</p></section>`;
  }

  function stagePreparation(plan, stage) {
    const work = stageWork(plan, stage.id);
    if (!work) return '';
    const ready = work.status === 'DELIVERABLES_READY';
    return `<section class="pmp-preparation" aria-label="Setup evidence for selected stage"><div class="pmp-preparation-heading"><h4>Completed setup work</h4><span class="pmp-preparation-state${ready ? ' is-ready' : ''}">${esc(preparationLabel(work))}</span></div>${arr(work.artifacts).length ? `<ul class="pmp-artifact-list">${work.artifacts.map(artifact => `<li class="${artifact.verified === true ? 'is-verified' : 'is-pending'}"><div><strong>${esc(artifact.label || artifact.path || 'Setup output')}</strong><code>${esc(artifact.path || 'Invalid artifact reference')}</code></div><span>${artifact.verified === true ? `${Math.max(0, Number(artifact.size) || 0).toLocaleString('en-US')} bytes · SHA ${esc(String(artifact.sha256 || '').slice(0, 12))}` : esc(String(artifact.state || 'NOT VERIFIED').replaceAll('_', ' '))}</span></li>`).join('')}</ul>` : '<p class="pmp-muted">No local setup outputs are verified for this stage yet.</p>'}<p class="pmp-preparation-boundary">File checks confirm preparation only. The business exit gate remains unverified.</p>${arr(work.remaining).length ? `<div class="pmp-remaining-gates"><h5>Still needed to pass the business gate</h5>${list(work.remaining)}</div>` : ''}</section>`;
  }

  function prepare(plan) {
    const key = 'priceMarketingPlanChecklist:v1:' + hash(plan && plan.business && plan.business.name || 'Price Marketing Co.');
    if (ui.storageKey !== key) {
      ui.storageKey = key;
      ui.completed = {};
      ui.storageAvailable = true;
      try {
        const stored = JSON.parse(localStorage.getItem(key) || '{}');
        if (stored && typeof stored === 'object' && !Array.isArray(stored)) {
          Object.keys(stored).forEach(item => { if (stored[item] === true) ui.completed[item] = true; });
        }
      } catch (_) { ui.storageAvailable = false; }
    }
    const stages = arr(plan && plan.stages);
    if (!stages.some(stage => String(stage.id) === ui.selected)) ui.selected = stages.length ? String(stages[0].id) : '';
  }

  function checks(items, group) {
    if (!arr(items).length) return '<p class="pmp-muted">No planning checklist defined yet.</p>';
    return `<div class="pmp-checks">${items.map((item, index) => {
      const key = taskKey(group, item, index);
      return `<label class="pmp-check ${ui.completed[key] ? 'is-checked' : ''}"><input type="checkbox" data-pmp-check="${esc(key)}" ${ui.completed[key] ? 'checked' : ''}><span>${esc(text(item))}</span></label>`;
    }).join('')}</div>`;
  }

  function localNote() {
    return `<p class="pmp-local-note">${ui.storageAvailable ? 'Checklist marks are saved only in this browser.' : 'Browser storage is unavailable. Checklist marks are kept for this visit only.'} They do not update runtime status, run agents, or trigger business actions.</p>`;
  }

  function exportedChecks(plan) {
    const entries = [];
    const add = (items, group, label) => arr(items).forEach((item, index) => {
      const key = taskKey(group, item, index);
      if (ui.completed[key]) entries.push({ key, section: label, item: text(item) });
    });
    arr(plan.stages).forEach(stage => add(stage.tasks, 'stage:' + stage.id, stage.title));
    add(plan.website && plan.website.launch_checks, 'website:launch', 'Website launch');
    arr(plan.marketing && plan.marketing.weeks).forEach((week, index) => add(week.actions, 'marketing:week:' + index, week.label || 'Marketing week ' + (index + 1)));
    arr(plan.operations && plan.operations.checklists).forEach((checklist, index) => add(checklist.items, 'care:' + index, checklist.title));
    return entries;
  }

  function offerCards(plan) {
    if (!arr(plan.offers).length) return '';
    return `<section class="pmp-section"><div class="pmp-section-heading"><h3>Offer readiness</h3><span class="pmp-muted">Configured services and proposed expansion</span></div><div class="pmp-offers">${plan.offers.map(offer => {
      const canPromote = offer.can_promote === true;
      const price = offer.price_usd != null && Number.isFinite(Number(offer.price_usd)) ? '$' + Number(offer.price_usd).toLocaleString('en-US', { maximumFractionDigits: 2 }) : 'Price to confirm';
      return `<article class="pmp-offer ${canPromote ? 'is-approved' : ''}"><div class="pmp-offer-top"><strong>${esc(offer.name)}</strong><span class="pmp-price">${esc(price)}</span></div><span class="pmp-offer-state ${canPromote ? 'is-approved' : ''}">${canPromote ? 'CONFIGURED FOR PROMOTION' : 'NOT CLEARED TO PROMOTE'}</span><p>${esc(offer.description || '')}</p><small>${esc(offer.status || 'PLANNED')}${offer.readiness_issue ? ' · ' + esc(offer.readiness_issue) : ''}</small></article>`;
    }).join('')}</div></section>`;
  }

  function graph(plan) {
    const stages = arr(plan.stages);
    const query = ui.search.trim().toLowerCase();
    const visible = stages.filter(stage => !query || [stage.title, stage.phase, stage.owner, stage.goal, ...arr(stage.tasks)].map(text).join(' ').toLowerCase().includes(query));
    const phases = [];
    visible.forEach(stage => { const phase = text(stage.phase) || 'Business journey'; if (!phases.includes(phase)) phases.push(phase); });
    if (!visible.length) return '<div class="pmp-no-results"><strong>No stages match your search.</strong><p>Try an offer, task, owner, or phase.</p><button type="button" data-pmp-clear-search>Clear search</button></div>';
    const positions = new Map();
    let maxRows = 1;
    phases.forEach((phase, column) => {
      const phaseStages = visible.filter(stage => (text(stage.phase) || 'Business journey') === phase);
      maxRows = Math.max(maxRows, phaseStages.length);
      phaseStages.forEach((stage, row) => positions.set(String(stage.id), { x: 22 + column * 248, y: 76 + row * 142 }));
    });
    const width = Math.max(766, phases.length * 248 + 20);
    const height = 76 + maxRows * 142 + 36;
    const paths = arr(plan.edges).map(edge => {
      const from = positions.get(String(edge.from)), to = positions.get(String(edge.to));
      if (!from || !to) return '';
      const sameColumn = from.x === to.x;
      let path;
      if (sameColumn) {
        const down = to.y > from.y, x = from.x + 106, y1 = from.y + (down ? 118 : 0), y2 = to.y + (down ? 0 : 118);
        path = `M ${x} ${y1} C ${x} ${y1 + (down ? 14 : -14)}, ${x} ${y2 - (down ? 14 : -14)}, ${x} ${y2}`;
      } else if (to.x > from.x && edge.kind !== 'loop') {
        const x1 = from.x + 212, y1 = from.y + 59, x2 = to.x, y2 = to.y + 59, bend = Math.max(18, (x2 - x1) / 2);
        path = `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`;
      } else {
        const x1 = from.x + 106, x2 = to.x + 106, y1 = from.y + 118, y2 = to.y + 118, bottom = height - 15;
        path = `M ${x1} ${y1} C ${x1} ${bottom}, ${x2} ${bottom}, ${x2} ${y2}`;
      }
      const kind = ['main', 'loop', 'branch'].includes(edge.kind) ? edge.kind : 'main';
      const active = [String(edge.from), String(edge.to)].includes(ui.selected);
      return `<path class="pmp-edge pmp-edge-${kind}${active ? ' is-active' : ''}" d="${path}" marker-end="url(#pmp-arrow)"><title>${esc(edge.label || edge.kind || 'Next stage')}</title></path>`;
    }).join('');
    return `<div class="pmp-map-scroll" tabindex="0" role="region" aria-label="Business journey flow. Scroll horizontally to explore phases."><div class="pmp-canvas" style="width:${width}px;height:${height}px"><svg class="pmp-connections" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true"><defs><marker id="pmp-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor"/></marker></defs>${paths}</svg>${phases.map((phase, index) => `<div class="pmp-phase" style="left:${22 + index * 248}px"><span>${String(index + 1).padStart(2, '0')}</span>${esc(phase)}</div>`).join('')}${visible.map(stage => {
      const pos = positions.get(String(stage.id));
      const index = stages.indexOf(stage) + 1;
      const work = stageWork(plan, stage.id);
      const preparation = work && work.status === 'DELIVERABLES_READY' ? 'FILES READY' : work && work.status === 'IN_PROGRESS' ? 'SETUP IN PROGRESS' : 'PLANNED';
      return `<button type="button" class="pmp-node${String(stage.id) === ui.selected ? ' is-selected' : ''}${work && work.status === 'DELIVERABLES_READY' ? ' has-setup-files' : ''}" style="left:${pos.x}px;top:${pos.y}px" data-pmp-stage="${esc(stage.id)}" aria-pressed="${String(stage.id) === ui.selected}" aria-controls="pmp-selected-stage"><span class="pmp-node-top"><span class="pmp-node-number"><i aria-hidden="true"></i>${String(index).padStart(2, '0')}</span><span class="pmp-node-status" title="Setup preparation; business lifecycle gates remain planned">${preparation}</span></span><strong>${esc(stage.title)}</strong><span class="pmp-node-owner">${esc(text(stage.owner) || 'Owner to assign')}</span></button>`;
    }).join('')}</div></div><div class="pmp-map-legend"><span><i class="pmp-legend-line"></i>Journey</span><span><i class="pmp-legend-line is-loop"></i>Branch / return loop</span><span>${visible.length} of ${stages.length} stages · <button type="button" data-pmp-details>Read selected stage ↓</button></span></div>`;
  }

  function stageDetail(plan) {
    const stage = arr(plan.stages).find(item => String(item.id) === ui.selected);
    if (!stage) return '';
    const connections = arr(plan.edges).filter(edge => String(edge.from) === String(stage.id));
    const stageTitle = id => { const found = arr(plan.stages).find(item => String(item.id) === String(id)); return found ? found.title : id; };
    return `<section id="pmp-selected-stage" class="pmp-stage-detail" aria-label="Selected stage details" tabindex="-1"><div class="pmp-detail-heading"><div><div class="pmp-kicker">${esc(stage.phase)} · WORKING PLAN</div><h3>${esc(stage.title)}</h3><p>${esc(stage.goal || '')}</p></div>${planned}</div><div class="pmp-owner"><span>RESPONSIBLE OWNER</span><strong>${esc(text(stage.owner) || 'Assign an owner before starting')}</strong></div>${stagePreparation(plan, stage)}<div class="pmp-detail-grid"><div><h4>Planning tasks</h4>${checks(stage.tasks, 'stage:' + stage.id)}${localNote()}</div><div class="pmp-handoff"><h4>Inputs needed</h4>${list(stage.inputs)}<h4>Expected outputs</h4>${list(stage.outputs)}</div></div><div class="pmp-gates"><div><span class="pmp-kicker">EXIT GATE</span><p>${esc(stage.gate || 'Agree an exit criterion before moving on.')}</p></div><div class="pmp-blocked"><span class="pmp-kicker">IF BLOCKED</span><p>${esc(text(stage.if_blocked) || 'Review the missing input with the responsible owner.')}</p></div></div>${connections.length ? `<div class="pmp-next-connections"><span class="pmp-muted">Next connections</span>${connections.map(edge => `<button type="button" data-pmp-stage="${esc(edge.to)}"><span>${esc(edge.label || edge.kind || 'Continue')}</span> → ${esc(stageTitle(edge.to))}</button>`).join('')}</div>` : ''}${arr(stage.links).length ? `<div class="pmp-runtime-links"><span class="pmp-muted">Related runtime views</span>${stage.links.map(link => `<button type="button" data-pmp-navigate="${esc(link.view)}">${esc(link.label || link.view)} ↗</button>`).join('')}</div>` : ''}</section>`;
  }

  function flowView(plan) {
    return `<div class="pmp-flow-toolbar"><div><h3>Your business, connected</h3><p class="pmp-muted">From the offer to the first payment, delivery, and the next client.</p></div><label class="pmp-search-label"><span class="pmp-visually-hidden">Search business stages</span><input type="search" data-pmp-search placeholder="Search stages, tasks, owners…" value="${esc(ui.search)}" autocomplete="off"></label></div>${graph(plan)}${stageDetail(plan)}${offerCards(plan)}`;
  }

  function websiteView(plan) {
    const site = plan.website || {}, url = safeUrl(site.current_url);
    return `<div class="pmp-section-heading"><h3>The website plan</h3><span class="pmp-badge">${esc(site.status || 'PLANNED')}</span></div><p class="pmp-muted">Website messaging, page structure, and checks to complete before promotion.</p>${url ? `<a class="pmp-external-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Configured website reference ↗</a>` : ''}<div class="pmp-site-preview"><span class="pmp-kicker">PLANNED WEBSITE COPY</span><h3>${esc(site.headline || 'Website headline to define')}</h3><p>${esc(site.subheadline || '')}</p><span class="pmp-preview-cta">${esc(text(site.primary_cta) || 'Primary call to action to define')} <span aria-hidden="true">↗</span></span><small>Copy preview · this is not a live inquiry form.</small></div><div class="pmp-section-cards">${arr(site.sections).map((section, index) => `<article class="pmp-content-card"><span class="pmp-card-number">${String(index + 1).padStart(2, '0')}</span><h4>${esc(section.title)}</h4><p>${esc(text(section.copy))}</p></article>`).join('')}</div><section class="pmp-section pmp-check-panel"><h3>Website launch checklist</h3>${checks(site.launch_checks, 'website:launch')}${localNote()}</section>${offerCards(plan)}`;
  }

  function marketingView(plan) {
    const marketing = plan.marketing || {};
    return `<div class="pmp-section-heading"><h3>Marketing, one week at a time</h3>${planned}</div><p class="pmp-muted">A preparation and execution plan. Posts, outreach, and schedules are not activated from this view.</p><div class="pmp-two-col"><section class="pmp-content-card"><h4>Working cadence</h4>${list(marketing.cadence, 'Set a cadence after confirming capacity.')}</section><section class="pmp-content-card"><h4>Channels</h4>${list(marketing.channels, 'Choose channels after validating the audience.')}</section></div><div class="pmp-weeks">${arr(marketing.weeks).map((week, index) => `<section class="pmp-week"><div class="pmp-week-heading"><span class="pmp-card-number">${String(index + 1).padStart(2, '0')}</span><div><span class="pmp-kicker">${esc(week.label || 'Week ' + (index + 1))}</span><h4>${esc(week.goal || 'Weekly goal to define')}</h4></div>${planned}</div><div class="pmp-two-col"><div><h5>Actions to prepare</h5>${checks(week.actions, 'marketing:week:' + index)}</div><div><h5>Content to create</h5>${list(week.content)}</div></div><div class="pmp-week-gate"><strong>Before moving on</strong><span>${esc(week.gate || 'Review the results and agree the next step.')}</span></div></section>`).join('')}</div>${localNote()}`;
  }

  function careView(plan) {
    const operations = plan.operations || {};
    return `<div class="pmp-section-heading"><h3>Keep the promise after the sale</h3>${planned}</div><p class="pmp-muted">Repeatable onboarding, delivery, support, renewal, and a clean handoff if a client leaves.</p><div class="pmp-care-grid">${arr(operations.checklists).map((checklist, index) => `<section class="pmp-content-card"><div class="pmp-card-heading"><span class="pmp-card-number">${String(index + 1).padStart(2, '0')}</span><h4>${esc(checklist.title)}</h4></div>${checks(checklist.items, 'care:' + index)}</section>`).join('')}</div>${localNote()}<section class="pmp-section"><div class="pmp-section-heading"><h3>What to measure</h3><span class="pmp-muted">Definitions · no results recorded here</span></div><div class="pmp-table-wrap"><table class="pmp-metric-table"><thead><tr><th scope="col">Measure</th><th scope="col">How to calculate it</th><th scope="col">Review</th></tr></thead><tbody>${arr(operations.metrics).map(metric => `<tr><th scope="row">${esc(metric.name)}</th><td>${esc(metric.formula)}</td><td>${esc(metric.cadence || 'To define')}</td></tr>`).join('')}</tbody></table></div></section>${arr(operations.risks).length ? `<section class="pmp-section pmp-risk-panel"><h3>Decisions and risks to resolve</h3>${list(operations.risks)}</section>` : ''}`;
  }

  function references(plan) {
    const assumptions = arr(plan.assumptions), sources = arr(plan.sources);
    if (!assumptions.length && !sources.length) return '';
    return `<details class="pmp-references"><summary>Plan inputs and assumptions</summary><div class="pmp-two-col"><div><h4>Assumptions to confirm</h4>${list(assumptions, 'No assumptions listed.')}</div><div><h4>Source references</h4>${sources.length ? `<ul class="pmp-list">${sources.map(source => {
      const url = source && typeof source === 'object' ? safeUrl(source.url) : safeUrl(source);
      const label = typeof source === 'object' ? text(source.title || source.name || source.path || source.label || source) : text(source);
      return `<li>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>` : esc(label)}</li>`;
    }).join('')}</ul>` : '<p class="pmp-muted">No source references listed.</p>'}</div></div></details>`;
  }

  function content(plan) {
    if (!plan || !arr(plan.stages).length) return `<div class="pmp-empty"><span class="pmp-kicker">PRICE MARKETING CO.</span><h2>The business plan is not available yet.</h2><p>Start the local runtime, then refresh the Business Plan view to load the connected roadmap.</p><p class="pmp-muted">This view does not start agents or change runtime settings.</p></div>`;
    const business = plan.business || {};
    const view = { flow: flowView, website: websiteView, marketing: marketingView, care: careView }[ui.tab] || flowView;
    return `<header class="pmp-header"><div><div class="pmp-kicker">${esc(business.name || 'PRICE MARKETING CO.')} / BUSINESS BLUEPRINT</div><h2>${esc(plan.title || 'Before the first sale. Through the next one.')}</h2><p>${esc(plan.description || business.positioning || '')}</p></div><button type="button" class="pmp-export" data-pmp-export>Export plan <span aria-hidden="true">↓</span></button></header><div class="pmp-plan-strip">${planned}<span>This roadmap is a plan. Runtime activity and business results are tracked in their own views.</span></div>${executionSummary(plan)}${arr(plan.next_actions).length ? `<section class="pmp-next-actions" aria-label="Suggested next planning steps"><div class="pmp-kicker">START HERE</div><div>${plan.next_actions.map((action, index) => `<button type="button" data-pmp-stage="${esc(action.stage_id || '')}"><span class="pmp-action-number">${String(index + 1).padStart(2, '0')}</span><span><strong>${esc(action.title)}</strong><small>${esc(action.why || '')}</small></span><span aria-hidden="true">↗</span></button>`).join('')}</div></section>` : ''}<nav class="pmp-tabs" role="tablist" aria-label="Business plan sections">${tabs.map(([id, label]) => `<button type="button" role="tab" id="pmp-tab-${id}" aria-controls="pmp-tab-panel" aria-selected="${ui.tab === id}" tabindex="${ui.tab === id ? 0 : -1}" class="${ui.tab === id ? 'is-active' : ''}" data-pmp-tab="${id}">${label}</button>`).join('')}</nav><div class="pmp-notice" role="status" aria-live="polite">${esc(ui.notice)}</div><div id="pmp-tab-panel" class="pmp-tab-panel" role="tabpanel" aria-labelledby="pmp-tab-${ui.tab}">${view(plan)}</div>${references(plan)}`;
  }

  function render(plan) {
    prepare(plan);
    return `<section class="pmp" data-pmp-root aria-label="Price Marketing business plan">${content(plan)}</section>`;
  }

  function bind(rootEl, plan, options) {
    if (!rootEl) return;
    prepare(plan);
    const root = rootEl.matches && rootEl.matches('[data-pmp-root]') ? rootEl : rootEl.querySelector('[data-pmp-root]');
    if (!root) return;
    const previous = bindings.get(root);
    if (previous) previous();
    const navigate = options && typeof options.navigate === 'function' ? options.navigate : null;

    function refresh(focus) {
      const scroll = root.querySelector('.pmp-map-scroll');
      const left = scroll ? scroll.scrollLeft : 0;
      root.innerHTML = content(plan);
      const replacement = root.querySelector('.pmp-map-scroll');
      if (replacement) replacement.scrollLeft = left;
      if (!focus) return;
      let target;
      if (focus.kind === 'search') target = root.querySelector('[data-pmp-search]');
      else if (focus.kind === 'detail') target = root.querySelector('.pmp-stage-detail');
      else if (focus.attr === 'data-pmp-stage') target = Array.from(root.querySelectorAll('.pmp-node')).find(element => element.getAttribute('data-pmp-stage') === focus.value);
      else target = Array.from(root.querySelectorAll('[' + focus.attr + ']')).find(element => element.getAttribute(focus.attr) === focus.value);
      if (target) {
        target.focus({ preventScroll: true });
        if (focus.kind === 'search' && typeof target.setSelectionRange === 'function' && focus.start != null) {
          try { target.setSelectionRange(focus.start, focus.end); } catch (_) { /* Search inputs need not expose a selection range. */ }
        }
      }
    }

    function onClick(event) {
      const button = event.target.closest && event.target.closest('button');
      if (!button || !root.contains(button)) return;
      if (button.hasAttribute('data-pmp-tab')) {
        const tab = button.getAttribute('data-pmp-tab');
        if (!tabs.some(item => item[0] === tab)) return;
        ui.tab = tab;
        refresh({ attr: 'data-pmp-tab', value: tab });
      } else if (button.hasAttribute('data-pmp-stage')) {
        const id = button.getAttribute('data-pmp-stage');
        if (!arr(plan && plan.stages).some(stage => String(stage.id) === id)) return;
        const fromNode = button.classList.contains('pmp-node');
        if (!fromNode) ui.search = '';
        ui.selected = id;
        ui.tab = 'flow';
        refresh(fromNode ? { attr: 'data-pmp-stage', value: id } : { kind: 'detail' });
        if (!fromNode) {
          const detail = root.querySelector('.pmp-stage-detail');
          if (detail && typeof detail.scrollIntoView === 'function') detail.scrollIntoView({ block: 'nearest' });
        }
      } else if (button.hasAttribute('data-pmp-details')) {
        const detail = root.querySelector('.pmp-stage-detail');
        if (detail) {
          detail.focus({ preventScroll: true });
          if (typeof detail.scrollIntoView === 'function') detail.scrollIntoView({ block: 'nearest' });
        }
      } else if (button.hasAttribute('data-pmp-clear-search')) {
        ui.search = '';
        refresh({ kind: 'search' });
      } else if (button.hasAttribute('data-pmp-navigate')) {
        const view = button.getAttribute('data-pmp-navigate');
        if (navigate) navigate(view);
        else { ui.notice = 'Use the main navigation to open this runtime view.'; refresh(); }
      } else if (button.hasAttribute('data-pmp-export')) {
        let objectUrl = '';
        try {
          const exported = Object.assign({}, plan, { browser_local_planning: { note: 'Browser-local checklist marks only. These marks do not change runtime or business status.', checked_items: exportedChecks(plan) } });
          objectUrl = URL.createObjectURL(new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' }));
          const link = document.createElement('a');
          link.href = objectUrl;
          link.download = 'price-marketing-business-plan.json';
          link.hidden = true;
          root.appendChild(link);
          link.click();
          link.remove();
          const urlToRevoke = objectUrl;
          setTimeout(() => URL.revokeObjectURL(urlToRevoke), 1000);
          ui.notice = 'Plan export prepared, including checklist marks from this browser.';
        } catch (_) {
          if (objectUrl) URL.revokeObjectURL(objectUrl);
          ui.notice = 'The browser could not prepare the download. Try exporting again.';
        }
        refresh({ attr: 'data-pmp-export', value: '' });
      }
    }

    function onInput(event) {
      if (!event.target.matches('[data-pmp-search]')) return;
      ui.search = event.target.value;
      refresh({ kind: 'search', start: event.target.selectionStart, end: event.target.selectionEnd });
    }

    function onChange(event) {
      if (!event.target.matches('[data-pmp-check]')) return;
      const key = event.target.getAttribute('data-pmp-check');
      if (event.target.checked) ui.completed[key] = true;
      else delete ui.completed[key];
      try { localStorage.setItem(ui.storageKey, JSON.stringify(ui.completed)); } catch (_) { ui.storageAvailable = false; }
      refresh({ attr: 'data-pmp-check', value: key });
    }

    function onKeyDown(event) {
      if (!event.target.matches('[data-pmp-tab]') || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const index = tabs.findIndex(item => item[0] === ui.tab);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      ui.tab = tabs[next][0];
      refresh({ attr: 'data-pmp-tab', value: ui.tab });
    }

    root.addEventListener('click', onClick);
    root.addEventListener('input', onInput);
    root.addEventListener('change', onChange);
    root.addEventListener('keydown', onKeyDown);
    bindings.set(root, () => {
      root.removeEventListener('click', onClick);
      root.removeEventListener('input', onInput);
      root.removeEventListener('change', onChange);
      root.removeEventListener('keydown', onKeyDown);
    });
  }

  window.PriceMarketingPlan = { render, bind };
})();

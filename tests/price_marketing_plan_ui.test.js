// Run with: node --test tests/price_marketing_plan_ui.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const sourcePath = path.join(__dirname, '../frontend/price-marketing-plan.js');

function loadModule(storage) {
  const context = { console, URL, Blob, setTimeout, clearTimeout };
  context.localStorage = storage || { getItem: () => null, setItem: () => {} };
  context.window = context;
  vm.runInNewContext(fs.readFileSync(sourcePath, 'utf8'), context, { filename: sourcePath });
  assert.equal(typeof context.PriceMarketingPlan.render, 'function');
  assert.equal(typeof context.PriceMarketingPlan.bind, 'function');
  return context.PriceMarketingPlan;
}

function samplePlan(marker = 'Synthetic Business') {
  const stage = (id, title) => ({
    id, title, phase: 'Before first sale', owner: 'Founder + AI assistance',
    goal: marker, inputs: ['Documented problem'], tasks: [marker],
    outputs: ['Reviewable offer'], gate: 'Scope reviewed',
    if_blocked: 'Return to customer research', links: [], status: 'PLANNED',
  });
  return {
    version: 1, title: marker, description: marker,
    business: { name: marker, market: 'Synthetic market', positioning: 'Test offer' },
    assumptions: ['Planning only'], sources: ['config/synthetic.json'],
    offers: [{ id: 'sample', name: marker, price_usd: 35, status: 'CONFIGURED', can_promote: true,
      description: marker, readiness_issue: '' }],
    stages: [stage('research', marker), stage('delivery', 'Deliver and maintain')],
    edges: [{ from: 'research', to: 'delivery', kind: 'main', label: 'Continue' }],
    website: { status: 'PLANNED', current_url: 'https://example.com', headline: marker,
      subheadline: marker, primary_cta: 'Review workflow',
      sections: [{ title: marker, copy: marker }], launch_checks: ['Verify inquiry route'] },
    marketing: { cadence: ['Weekly'], channels: ['Owned website'], weeks: [
      { label: 'Week one', goal: marker, actions: [marker], content: [marker], gate: 'Review fit' },
    ] },
    operations: { checklists: [{ title: 'Monthly care', items: [marker] }],
      metrics: [{ name: 'Reply rate', formula: 'Replies / delivered messages', cadence: 'Weekly' }],
      risks: ['Scope creep'] },
    next_actions: [{ title: marker, why: 'Start small', stage_id: 'research' }],
  };
}

test('missing plan is a useful empty state, never invented business activity', () => {
  const ui = loadModule();
  for (const input of [null, undefined, {}]) {
    const html = ui.render(input);
    assert.equal(typeof html, 'string');
    assert.ok(html.length > 20);
    assert.match(html, /runtime|load|unavailable|start/i);
    assert.doesNotMatch(html, /sale completed|client won|payment received/i);
  }
});

test('configured plan renders connected stages as planning with escaped content', () => {
  const ui = loadModule();
  const marker = '<img src=x onerror="globalThis.pwned=true">';
  const html = ui.render(samplePlan(marker));
  assert.doesNotMatch(html, /<img\s+src=x/i);
  assert.ok(html.includes('&lt;img') || html.includes('&#60;img'));
  assert.match(html, /research/);
  assert.match(html, /delivery/);
  assert.match(html, /PLANNED|planning/i);
  assert.match(html, /Founder/);
});

test('storage failures and malformed saved data leave the plan usable', () => {
  const unavailable = {
    getItem() { throw new Error('Storage unavailable'); },
    setItem() { throw new Error('Storage unavailable'); },
  };
  assert.ok(loadModule(unavailable).render(samplePlan()).length > 100);
  const malformed = { getItem: () => '{not valid json', setItem: () => {} };
  assert.ok(loadModule(malformed).render(samplePlan()).length > 100);
});

test('rendering does not mutate canonical plan facts or falsely activate blocked offers', () => {
  const ui = loadModule();
  const plan = samplePlan();
  plan.offers.push({ id: 'disabled', name: 'Disabled growth', price_usd: 49,
    status: 'DISABLED_REBUILD_REQUIRED', can_promote: false,
    readiness_issue: 'Rebuild required', description: 'Unavailable' });
  const before = JSON.stringify(plan);
  ui.render(plan);
  ui.render(plan);
  assert.equal(JSON.stringify(plan), before);
  assert.equal(plan.offers[1].can_promote, false);
});

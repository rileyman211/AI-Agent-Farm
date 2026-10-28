// Execute the actual display functions without a browser, GUI or dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../frontend/app.js'), 'utf8');
const start = source.indexOf('function tokenUsageText(');
assert.ok(start >= 0);
const helper = source.slice(start, source.indexOf('async function ensureApiToken()', start));
const history = source.split('\n').find(line => line.startsWith('function historyView()'));
assert.ok(history);
const context = vm.createContext({state: {missions: []}, hero: () => '',
  esc: value => String(value ?? ''), shortId: value => value});
vm.runInContext(helper + '\n' + history, context);
const display = record => context.tokenUsageText(record);
assert.equal(display({tokens_used: 0, token_usage_unreported: true}), 'UNKNOWN (0 reported)');
assert.equal(display({input_tokens: 7, output_tokens: 3,
  provider_calls: [{token_usage_observed: false}, {token_usage_observed: true}]}),
  'UNKNOWN (10 reported)');
assert.equal(display({input_tokens: 0, output_tokens: 0,
  provider_calls: [{token_usage_observed: true}]}), '0 reported');
assert.equal(display({tokens_used: 10}), '10 reported');
// Legacy stage metadata must also render honestly before any source adoption.
assert.equal(display({tokens_used: 0, steps: [{provider_metadata:
  {token_usage_observed: false}}]}), 'UNKNOWN (0 reported)');
if (process.argv[2]) {
  const state = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  context.state.missions = state.missions;
  const rendered = context.historyView();
  assert.ok(rendered.includes('// tokens UNKNOWN (0 reported)'));
  assert.equal((rendered.match(/TOKENS: UNKNOWN \(0 reported\)/g) || []).length, 4);
  assert.ok(rendered.includes('AWAITING_APPROVAL'));
  console.log('Saved four-stage mission history: unknown usage, approval pending.');
}
console.log('Token usage display checks passed.');

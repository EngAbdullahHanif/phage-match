const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'viewer/index.html'), 'utf8');
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1].replace(/\n\s*init\(\);\s*$/, '');
const evidence = JSON.parse(fs.readFileSync(path.join(root, 'demo_outputs/H001/evidence_bundle.json')));

function renderContext() {
  const elements = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, { dataset: {} });
    return elements.get(id);
  } };
  const context = vm.createContext({ document, evidence });
  vm.runInContext(script, context);
  return { elements, context };
}

test('marks demo and latest mock runs explicitly', () => {
  const { elements, context } = renderContext();
  vm.runInContext(`renderMeta(evidence, { id: 'results', label: 'Latest run' })`, context);
  assert.equal(elements.get('bundleMode').textContent, 'Synthetic demo');
  vm.runInContext(`renderMeta({ test_mode: false }, { id: 'results', label: 'Latest run' })`, context);
  assert.equal(elements.get('bundleMode').textContent, 'Recorded run');
  vm.runInContext(`renderMeta({}, { id: 'results', label: 'Latest run' })`, context);
  assert.equal(elements.get('bundleMode').textContent, 'Run mode unrecorded');
});

test('shows selected evidence status and run provenance as text', () => {
  const { elements, context } = renderContext();
  vm.runInContext(`renderDetail({ ...evidence.shortlist[0], phage_id: '<fixture>' }, evidence);
                   renderProvenance(evidence, { label: 'Demo pack' });`, context);
  assert.match(elements.get('detail').innerHTML, /Structural.*mocked/);
  assert.match(elements.get('detail').innerHTML, /&lt;fixture&gt;/);
  assert.equal(elements.get('provenance').hidden, false);
  const provenance = JSON.parse(elements.get('footerMeta').textContent);
  assert.equal(provenance.source, 'Demo pack');
  assert.deepEqual(provenance.manifest_hashes, evidence.manifest_hashes);
  assert.equal(provenance.modules.structural.status, 'mocked');
});

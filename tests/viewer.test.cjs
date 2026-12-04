const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'viewer/index.html'), 'utf8');
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1].replace(/\n\s*init\(\);\s*$/, '');
const evidence = JSON.parse(fs.readFileSync(path.join(root, 'demo_outputs/H001/evidence_bundle.json')));

class Element {
  constructor(tag = '') {
    this.tag = tag;
    this.dataset = {};
    this.attributes = {};
    this.handlers = {};
    this.children = [];
  }
  set innerHTML(value) { this.html = value; this.children = []; this.text = ''; }
  get innerHTML() { return this.html; }
  set textContent(value) { this.text = value; this.children = []; this.html = ''; }
  get textContent() { return this.text; }
  appendChild(child) { this.children.push(child); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.handlers[name] = callback; }
  emit(name) { return this.handlers[name](); }
}

function renderContext(handlers = {}) {
  const elements = new Map();
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new Element());
      return elements.get(id);
    },
    createElement(tag) { return new Element(tag); }
  };
  const window = { location: { search: '?preferred=demo' }, addEventListener() {} };
  const context = vm.createContext({ document, evidence, window, URLSearchParams, ...handlers });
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
  assert.match(elements.get('runMeta').textContent, /Profile unrecorded.*Version unrecorded/);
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


const header = 'host_id,phage_id,rank,confidence_score,primary_reason,safety_flags';
const demoCsv = `${header}\nH001,P001,1,0.9,fixture,none\nH001,P002,2,0.7,other,none\n`;

function response(text) {
  return text === undefined ? { ok: false } : { ok: true, text: async () => text };
}

test('reads quoted commas, escaped quotes, line breaks, and empty CSV', () => {
  const csv = `\uFEFF${header}\r\nH001,P001,1,0.7,"Alpha, ""beta""\r\nsecond line","flag A, flag B"\r\n`;
  const { context } = renderContext({ csv, header });
  const result = JSON.parse(vm.runInContext('JSON.stringify(parseCsv(csv))', context));
  assert.deepEqual(result, [{ host_id: 'H001', phage_id: 'P001', rank: 1, confidence_score: 0.7,
    primary_reason: 'Alpha, "beta"\r\nsecond line', safety_flags: ['flag A', 'flag B'] }]);
  assert.equal(vm.runInContext("parseCsv('\\n').length", context), 0);
  assert.equal(vm.runInContext('parseCsv(header).length', context), 0);
  assert.throws(() => vm.runInContext(`parseCsv(header + '\\nH001,P001,1,0.7,"unfinished')`, context), /unclosed/);
  assert.throws(() => vm.runInContext(`parseCsv(header + '\\nH001,P001,1,NaN,fixture,none')`, context), /invalid ID, rank, or score/);
});

test('empty and incomplete bundles display a useful state and a failed selection can recover', async () => {
  const resources = {
    '../demo_outputs/H001/ranking.csv': demoCsv,
    '../demo_outputs/H001/evidence_bundle.json': JSON.stringify(evidence),
    '../rankings/H001/ranking.csv': header,
    '../rankings/H001/evidence_bundle.json': '{}',
    '../results/H001/ranking.csv': `${header}\nH001,P001,1`,
    '../results/H001/evidence_bundle.json': '{}'
  };
  const { context, elements } = renderContext({ fetch: async url => response(resources[url]) });
  assert.match(html, /<label for="sourceSelect">Bundle source<\/label>/);
  assert.match(html, /<button id="refreshBtn" type="button"/);
  assert.match(html, /<summary>Run provenance<\/summary>/);
  await vm.runInContext('init()', context);
  const source = elements.get('sourceSelect');
  const shortlist = elements.get('shortlist');
  const detail = elements.get('detail');
  const provenance = elements.get('provenance');
  assert.equal(source.value, 'demo');
  assert.equal(shortlist.children[0].attributes['aria-pressed'], 'true');
  shortlist.children[1].emit('click');
  assert.equal(shortlist.children[0].attributes['aria-pressed'], 'false');
  assert.equal(shortlist.children[1].attributes['aria-pressed'], 'true');
  assert.match(detail.innerHTML, /P002/);

  source.value = 'rankings';
  await source.emit('change');
  assert.match(shortlist.textContent, /no ranked results/);
  assert.equal(provenance.hidden, false);
  assert.equal(JSON.parse(elements.get('footerMeta').textContent).pipeline_version, null);
  assert.equal(elements.get('bundleMode').textContent, 'Run mode unrecorded');

  source.value = 'results';
  await source.emit('change');
  assert.equal(source.value, 'results');
  assert.match(shortlist.innerHTML, /role="alert".*Choose another source or select Reload/);
  assert.equal(shortlist.attributes['aria-busy'], 'false');
  assert.equal(provenance.hidden, true);

  resources['../results/H001/ranking.csv'] = demoCsv;
  await elements.get('refreshBtn').emit('click');
  assert.equal(shortlist.children.length, 2);
  assert.equal(provenance.hidden, false);
});

test('an older response cannot replace a more recent selection', async () => {
  let completeSlow;
  const slow = new Promise(resolve => { completeSlow = resolve; });
  const { context, elements } = renderContext({ fetch: async url => {
    if (url === '../results/H001/ranking.csv') return slow;
    return response(url.endsWith('ranking.csv') ? demoCsv : JSON.stringify(evidence));
  } });
  await vm.runInContext('init()', context);
  const select = elements.get('sourceSelect');
  select.value = 'results';
  const pending = select.emit('change');
  select.value = 'rankings';
  await select.emit('change');
  completeSlow(response(demoCsv));
  await pending;
  assert.equal(select.value, 'rankings');
  assert.match(elements.get('runMeta').textContent, /Source: Rankings/);
});

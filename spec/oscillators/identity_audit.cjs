// Independent ECMAScript calculation for the literal P10 examples.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

function jcs(value) {
  if (Array.isArray(value)) {
    return '[' + value.map(jcs).join(',') + ']';
  }
  if (value !== null && typeof value === 'object') {
    const members = Object.keys(value).sort().map(
      key => JSON.stringify(key) + ':' + jcs(value[key]),
    );
    return '{' + members.join(',') + '}';
  }
  if (typeof value === 'number') {
    assert(Number.isFinite(value), 'JCS requires a finite binary64 value');
  }
  return JSON.stringify(value);
}

function sha256(bytes) {
  return createHash('sha256').update(bytes).digest('hex');
}

function normalize(model) {
  const normalized = structuredClone(model);
  const collections = {
    states: 'id',
    parameters: 'id',
    reactions: 'id',
    observables: 'id',
    equations: 'state',
  };
  for (const [name, key] of Object.entries(collections)) {
    const rows = normalized[name];
    assert.equal(new Set(rows.map(row => row[key])).size, rows.length);
    rows.sort((left, right) => {
      if (left[key] < right[key]) return -1;
      if (left[key] > right[key]) return 1;
      return 0;
    });
  }
  assert.equal(new Set(normalized.assumptions).size, normalized.assumptions.length);
  normalized.assumptions.sort();
  return normalized;
}

function audit(folder, template) {
  const directory = join(__dirname, 'examples', folder);
  const load = name => JSON.parse(readFileSync(join(directory, name), 'utf8'));
  const fir = load('fir.json');
  assert.equal(fir.canonicalization_version, '0.3.0');
  assert.equal(fir.model.schema_version, '0.3.0');
  assert.equal(fir.model.template, template);

  const model = normalize(fir.model);
  const modelBytes = jcs(model);
  const identityBytes = jcs({
    domain: 'fenix.fir',
    canonicalization_version: '0.3.0',
    model,
  });
  const digest = sha256(identityBytes);
  assert.equal(load('zero-grid.result.json').fir_digest, digest);
  for (const backend of ['python', 'julia']) {
    const manifest = load('zero-grid.' + backend + '.manifest.json');
    assert.equal(manifest.fir.digest, digest);
    assert.equal(
      manifest.output.sha256,
      sha256(readFileSync(join(directory, 'zero-grid.result.json'))),
    );
  }
  for (const kind of ['design', 'experiment']) {
    const source = load(kind + '.json');
    assert.equal(source.digest, sha256(jcs(source.content)));
  }

  const permuted = structuredClone(fir.model);
  for (const name of ['states', 'parameters', 'reactions', 'observables', 'equations', 'assumptions']) {
    permuted[name].reverse();
  }
  assert.equal(jcs(normalize(permuted)), modelBytes);
  return { modelBytes, identityBytes, digest };
}

function auditCatalog() {
  const directory = join(__dirname, 'catalog');
  const catalog = JSON.parse(readFileSync(join(directory, 'catalog.json'), 'utf8'));
  const reports = {};
  for (const row of catalog.cases.filter(row => row.identity)) {
    const fir = JSON.parse(readFileSync(join(directory, row.input), 'utf8'));
    const model = normalize(fir.model);
    assert.deepEqual(normalize(model), model);
    const modelBytes = jcs(model);
    const identityBytes = jcs({
      domain: 'fenix.fir',
      canonicalization_version: fir.canonicalization_version,
      model,
    });
    const digest = sha256(identityBytes);
    assert.equal(modelBytes, readFileSync(join(directory, row.identity.model), 'utf8'));
    assert.equal(identityBytes, readFileSync(join(directory, row.identity.identity), 'utf8'));
    assert.equal(digest, row.identity.digest);
    reports[row.id] = digest;
  }
  return reports;
}

if (process.argv[2] === '--catalog') {
  process.stdout.write(JSON.stringify(auditCatalog()) + '\n');
} else {
  const reports = {
    'single-cell': audit('single-cell', 'repressilator.single_cell.v1'),
    'three-strain': audit('three-strain', 'repressilator.three_strain.v1'),
  };
  process.stdout.write(JSON.stringify(reports) + '\n');
}

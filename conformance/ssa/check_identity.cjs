// Independent ECMAScript JCS witness for the ASCII-keyed P05 literal.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

function read(name) {
  return fs.readFileSync(path.join(__dirname, name));
}

function canonical(value) {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value !== null && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map(
      key => JSON.stringify(key) + ':' + canonical(value[key])
    ).join(',') + '}';
  }
  return JSON.stringify(value);
}

const example = JSON.parse(read('wire-example.json'));
const expected = read('wire-example.jcs');
const records = JSON.parse(read('wire-record.json'));
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
assert.equal(canonical(example), expected.toString('utf8'));
assert.equal(sha(expected), records.manifest.fir_digest);
for (const document of [records.design, records.experiment]) {
  assert.equal(sha(canonical(document.content)), document.digest);
}
assert.equal(sha(read('wire-result.json')), records.manifest.result_sha256);
for (const entry of JSON.parse(read('ssa-only-identities.json'))) {
  const actual = read(entry.id + '.jcs');
  assert.equal(canonical(entry.identity), actual.toString('utf8'));
  assert.equal(sha(actual), entry.sha256);
  assert.equal(actual.length, entry.bytes);
}
console.log('PASS: ECMAScript reproduces the P05 literal identity and record digests');

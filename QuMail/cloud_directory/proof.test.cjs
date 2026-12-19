const { test } = require('node:test');
const assert = require('node:assert/strict');
const { DatabaseSync } = require('node:sqlite');
const { readFileSync } = require('node:fs');
const { createHash, randomBytes } = require('node:crypto');
const { ml_dsa65 } = require('@noble/post-quantum/ml-dsa');

const source = readFileSync('src/index.ts', 'utf8') + '\nexport { enrollAccountAndDevice };';
const output = require('esbuild').buildSync({
  stdin: { contents: source, loader: 'ts', resolveDir: process.cwd() },
  bundle: true, write: false, format: 'cjs', platform: 'node',
});
const mod = {};
new Function('module', 'require', output.outputFiles[0].text)(mod, require);
const hash = text => createHash('sha256').update(text).digest('hex');
const b64 = bytes => Buffer.from(bytes).toString('base64');
const keys = ml_dsa65.keygen(randomBytes(32));
const identity = 'a'.repeat(32);

// Only key packets are needed here. Sequoia handles OpenPGP policy on import.
function packet(tag, algorithm, material) {
  const header = Buffer.alloc(16);
  header[0] = 192 | tag;
  header[1] = 255;
  header.writeUInt32BE(10 + material.length, 2);
  header[6] = 6;
  header[11] = algorithm;
  header.writeUInt32BE(material.length, 12);
  return Buffer.concat([header, material]);
}
const primary = packet(6, 30, randomBytes(1984));
const signer = packet(14, 30, Buffer.concat([randomBytes(32), keys.publicKey]));
const certificate = () => b64(Buffer.concat([primary, signer, packet(14, 35, randomBytes(1216))]));

function fixture(t, ttl = 300) {
  const sql = new DatabaseSync(':memory:');
  t.after(() => sql.close());
  sql.exec(readFileSync('schema.sql', 'utf8'));
  const db = { prepare(query) {
    const stmt = sql.prepare(query);
    return { bind: (...args) => ({
      first: () => stmt.get(...args),
      run: () => ({ meta: stmt.run(...args) }),
    }) };
  }};
  const nonce = randomBytes(32).toString('hex');
  const now = Math.floor(Date.now() / 1000);
  sql.prepare('INSERT INTO directory_nonces(nonce_hash, expires_at, created_at) VALUES (?, ?, ?)').run(hash(nonce), now + ttl, now);
  const raw = certificate();
  const dsa = b64(keys.publicKey);
  const message = Buffer.from(['QUMAIL-DIRECTORY-POP-v2', identity, 'device', hash(dsa), hash(raw), nonce].join('\0'));
  const signature = b64(ml_dsa65.sign(keys.secretKey, message));
  const enroll = (cert = raw, sig = signature, kem = cert) => mod.exports.enrollAccountAndDevice(
    db, 'account', 'custom', '', identity, 'device', 'Test',
    { raw_public_base64: cert, kem_public_base64: kem, dsa_public_base64: dsa }, nonce, sig);
  return { enroll, raw, message, count: () => sql.prepare('SELECT count(*) AS n FROM devices').get().n };
}

test('swapped encryption subkey invalidates the complete certificate proof', async t => {
  const f = fixture(t);
  assert.equal((await f.enroll(certificate())).status, 403);
  assert.equal(f.count(), 0);
});
test('a different encryption alias cannot bypass the signed certificate', async t => {
  const f = fixture(t);
  assert.equal((await f.enroll(f.raw, undefined, certificate())).status, 403);
  assert.equal(f.count(), 0);
});
test('a proof made by another signing key fails', async t => {
  const f = fixture(t);
  const other = ml_dsa65.keygen(randomBytes(32));
  assert.equal((await f.enroll(f.raw, b64(ml_dsa65.sign(other.secretKey, f.message)))).status, 403);
  assert.equal(f.count(), 0);
});
test('an accepted challenge cannot be replayed', async t => {
  const f = fixture(t);
  assert.equal((await f.enroll()).status, 200);
  assert.equal((await f.enroll()).status, 403);
  assert.equal(f.count(), 1);
});
test('an expired challenge fails even with a valid signature', async t => {
  const f = fixture(t, -1);
  assert.equal((await f.enroll()).status, 403);
  assert.equal(f.count(), 0);
});

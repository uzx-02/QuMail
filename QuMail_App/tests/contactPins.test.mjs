import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash, webcrypto } from 'node:crypto';
import ts from 'typescript';
import * as sync from '../src/lib/incrementalSync.ts';

const email = 'contact@example.org';
const owner = 'me@example.org';
const hash = text => createHash('sha256').update(text).digest('hex');
const compiled = new Map();

// Load the app's transport, Gmail parser and vault with native modules substituted.
function fixture() {
  const state = { keys: ['first'], alerts: [], allow: false, sent: [], opened: [], store: new Map() };
  const raw = { id: '1', labelIds: [], payload: {
    headers: [{ name: 'From', value: email }, { name: 'Content-Type', value: 'multipart/mixed' },
      { name: 'X-QuMail-PQ-Payload', value: 'hybrid-v1' }],
    body: { data: btoa('-----BEGIN PGP MESSAGE-----\n\nYWJj\n-----END PGP MESSAGE-----') },
  } };
  const fetch = async url => ({ ok: true, status: 200, json: async () =>
    url.includes('/messages?') ? { messages: [{ id: raw.id }] } : raw });
  const modules = {
    '../lib/incrementalSync': sync, '../types': {}, '../lib/reply': {}, './Attachments': { readProtected: async body => ({ body, attachments: [] }) },
    'expo-web-browser': { maybeCompleteAuthSession() {} }, 'expo-auth-session': {},
    'expo-local-authentication': {},
    'react-native': { Alert: { alert(title, message, buttons) {
      state.alerts.push({ title, message });
      buttons[state.allow ? 1 : 0].onPress();
    } } },
    'expo-secure-store': {
      deleteItemAsync: async key => state.store.delete(key),
      getItemAsync: async key => key.includes('email_v1') ? owner : state.store.get(key) ?? null,
      setItemAsync: async (key, value) => state.store.set(key, value),
    },
    'expo-crypto': {
      CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
      digestStringAsync: async (_, text) => hash(text),
      digest: (alg, data) => webcrypto.subtle.digest(alg, data),
    },
    './CryptoBridge': {
      base64ToUint8Array: value => Buffer.from(value, 'base64'),
      stringToUint8Array: value => Buffer.from(value),
      uint8ArrayToString: value => Buffer.from(value).toString(),
      cryptoBridge: { openMessage: async ({ senderPublic }) => {
        state.opened.push(senderPublic.toString());
        return Buffer.from('Subject: Signed\r\n\r\nhello');
      } },
    },
  };
  function load(name) {
    if (!compiled.has(name)) {
      const code = readFileSync(new URL('../src/bridge/' + name + '.ts', import.meta.url), 'utf8');
      const js = ts.transpileModule(code, { compilerOptions: {
        module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
      } }).outputText;
      compiled.set(name, new Function('require', 'exports', 'fetch', js));
    }
    const exports = {};
    compiled.get(name)(id => modules[id], exports, fetch);
    modules['./' + name] = exports;
    return exports;
  }
  const { vaultManager } = load('VaultManager');
  vaultManager.lockVault = async () => {};
  vaultManager.getAccount = async () => ({ email: owner });
  vaultManager.getSecretCertBytes = async () => Buffer.from('secret');
  const { CombinedGmailTransport } = load('MailTransport');
  const base = CombinedGmailTransport.prototype;
  base.getAccessToken = async () => 'session';
  base.fetchWithDirectoryAuth = async () => {
    if (state.failure) throw new Error(state.failure);
    return ({ ok: true, json: async () => ({
    found: true, devices: state.keys.map((key, i) => ({ device_id: state.ids?.[i], public_key_bundle: { raw_public_base64: btoa(key) } })),
  }) });
  };
  base.sendMessage = async function (msg) {
    if (msg.securityMode === 'standard') return { id: 'explicit-standard' };
    const info = await this.checkRecipient(msg.recipients[0]);
    assert.equal(info.registered, true);
    state.sent.push(atob(info.publicCertBase64));
    return { id: 'sent' };
  };
  const { mailTransport: mail } = load('PinnedMailTransport');
  state.mail = mail;
  state.send = () => mail.sendMessage({ recipients: [email], securityMode: 'pq' });
  state.pin = () => JSON.parse([...state.store.values()][0]);
  return state;
}

test('first directory contact saves only SHA-256 fingerprints', async () => {
  const f = fixture();
  assert.ok((await f.mail.checkRecipient(email)).registered);
  assert.deepEqual(f.pin(), [hash('first')]);
  assert.equal(f.store.size, 1);
});

test('same set of device keys survives reordering, duplicate keys and address casing', async () => {
  const f = fixture();
  f.keys.push('second');
  await f.mail.checkRecipient(email.toUpperCase());
  f.keys = ['second', 'first', 'first'];
  await f.send();
  assert.deepEqual(f.sent, ['second']);
  assert.equal(f.store.size, 1);
  assert.equal(f.alerts.length, 0);
});

test('changed send key prompts even with a warm cache and cancellation blocks delivery', async () => {
  const f = fixture();
  await f.mail.checkRecipient(email);
  f.keys = ['second'];
  await assert.rejects(f.send(), /key changed/i);
  assert.match(f.alerts[0].title, /key changed/i);
  assert.deepEqual(f.sent, []);
  assert.deepEqual(f.pin(), [hash('first')]);
  const info = await f.mail.checkRecipient(email);
  assert.equal(info.registered, false);
  assert.equal(info.publicCertBase64, undefined);
  assert.match(info.warning, /key changed/i);
});

test('incoming changed key cannot earn a verified badge even if native verification would succeed', async () => {
  const f = fixture();
  const [good] = await f.mail.fetchMessages('inbox');
  assert.equal(good.indicator.badgeLevel, 'SECURE');
  f.mail.clearSync();
  f.keys = ['second'];
  const [row] = await f.mail.fetchMessages('inbox');
  assert.equal(row.indicator.badgeLevel, 'ALERT');
  assert.match(row.indicator.headline, /key changed/i);
  assert.deepEqual(f.opened, ['first']);
  assert.deepEqual(f.pin(), [hash('first')]);
  assert.equal(f.alerts.length, 0);
});

test('explicit confirmation replaces exactly the displayed keys', async () => {
  const f = fixture();
  await f.mail.checkRecipient(email);
  f.keys = ['second'];
  f.allow = true;
  await f.send();
  assert.ok(f.alerts[0].message.includes(hash('second')));
  assert.ok(f.alerts[0].message.includes(hash('first')));
  assert.deepEqual(f.sent, ['second']);
  assert.deepEqual(f.pin(), [hash('second')]);
});

test('expiry of the directory cache does not drop the contact pin', async t => {
  const f = fixture();
  const now = Date.now();
  await f.mail.checkRecipient(email);
  f.keys.push('extra');
  t.mock.method(Date, 'now', () => now + 601000);
  const info = await f.mail.checkRecipient(email);
  assert.equal(info.registered, false);
  assert.match(info.message, /key changed/i);
  assert.deepEqual(f.pin(), [hash('first')]);
});

test('a new incoming message checks the directory even with a warm lookup cache', async () => {
  const f = fixture();
  await f.mail.checkRecipient(email);
  f.keys = ['second'];
  const [row] = await f.mail.fetchMessages('inbox');
  assert.equal(row.indicator.badgeLevel, 'ALERT');
  assert.match(row.indicator.headline, /key changed/i);
  assert.deepEqual(f.opened, []);
  assert.deepEqual(f.pin(), [hash('first')]);
});

test('sign-out clears the cache but preserves the account pin', async () => {
  const f = fixture();
  await f.mail.checkRecipient(email);
  await f.mail.signOut();
  f.keys = ['second'];
  const info = await f.mail.checkRecipient(email);
  assert.equal(info.registered, false);
  assert.match(info.warning, /key changed/i);
  assert.deepEqual(f.pin(), [hash('first')]);
});

test('new devices require consent before delivery even when reusing a certificate', async () => {
  for (const key of ['second', 'first']) {
    const f = fixture();
    f.ids = ['desktop'];
    await f.mail.checkRecipient(email);
    const original = f.pin();
    f.keys.push(key);
    f.ids.push('phone');
    f.mail.clearSync();
    assert.equal((await f.mail.checkRecipient(email)).registered, false);
    await assert.rejects(f.send(), /key changed/i);
    assert.deepEqual(f.sent, []);
    assert.deepEqual(f.pin(), original);
    assert.ok(f.alerts[0].message.includes('phone'));
    f.allow = true;
    await f.send();
    assert.deepEqual(f.sent, ['first']);
    assert.deepEqual(f.pin(), [...original, JSON.stringify(['phone', hash(key)])].sort());
    f.allow = false;
    await f.send();
    assert.equal(f.alerts.length, 2);
  }
});

for (const reason of ['', 'directory error', 'timeout']) {
  test('pinned delivery fails closed on ' + (reason || 'empty directory'), async () => {
    const f = fixture();
    await f.mail.checkRecipient(email);
    const original = f.pin();
    f.keys = [];
    f.failure = reason;
    await assert.rejects(f.send(), /Nothing was sent/);
    const draft = { recipients: [email], securityMode: 'standard' };
    await assert.rejects(f.mail.sendMessage(draft), /Choose a delivery mode/);
    await assert.rejects(f.mail.sendMessage({ ...draft, securityMode: 'weblink' }), /Choose a delivery mode/);
    assert.deepEqual(f.sent, []);
    assert.deepEqual(f.pin(), original);
    assert.equal((await f.mail.sendMessage({ ...draft, chosenMode: 'standard' })).id, 'explicit-standard');
  });
}

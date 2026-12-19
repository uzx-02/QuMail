const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {transformSync} = require('../cloud_directory/node_modules/esbuild');
const incrementalSync = require('../../QuMail_App/src/lib/incrementalSync.ts');
const source = fs.readFileSync(require.resolve('../../QuMail_App/src/bridge/MailTransport.ts'), 'utf8');
const code = transformSync(source, {loader:'ts',format:'cjs'}).code;

function setup(statuses, refresh = true) {
  const store = {
    getItemAsync: async key => {
      if (key.includes('account_email')) return 'test@example.invalid';
      if (key.includes('refresh_token')) return refresh ? 'mock-refresh' : null;
      if (key.includes('access_token')) return 'mock-old';
      return null;
    },
    setItemAsync: async () => {},
  };
  const fakeFetch = async url => {
    if (url.includes('userinfo')) return {ok:false};
    const [status, body] = statuses.shift();
    return {status,ok:status === 200,json:async()=>body};
  };
  const m = {};
  new Function('module','require','fetch',code)(m, name =>
    name === '../lib/incrementalSync' ? incrementalSync :
    name === 'expo-secure-store' ? store : {maybeCompleteAuthSession(){}}, fakeFetch);
  const client = new m.exports.CombinedGmailTransport();
  client.parseGmailMessage = async msg => msg.id;
  return {client, auth:m.exports.MailAuthRequired};
}

const listing = [200,{messages:[{id:'one'}]}];
const message = [200,{id:'one',payload:{headers:[
  {name:'Content-Type',value:'multipart/alternative'},
  {name:'X-QuMail-Secure-Link',value:'weblink-v1'},
]}}];
// A matching metadata response triggers a second request for the full message.
const page = [listing,message,message];
const refreshed = [200,{access_token:'mock-new'}];
for (const [name, sequence] of [
  ['listing',[[401],refreshed,...page]],
  ['message detail',[listing,message,[401],refreshed,...page]],
]) test('retry after 401 on '+name, async()=>{
  const {client} = setup(sequence);
  assert.deepEqual(await client.fetchMessages('inbox'),['one']);
  assert.equal(sequence.length,0);
});

for (const [name, sequence, refresh] of [
  ['revoked grant',[[401],[400,{error:'invalid_grant'}]],true],
  ['refresh missing',[[401]],false],
  ['retry rejected',[[401],refreshed,[401]],true],
]) test(name,async()=>{
  const {client,auth} = setup(sequence,refresh);
  await assert.rejects(client.fetchMessages('inbox'),auth);
});
test('server failure preserves prior mailbox, genuine empty clears it',async()=>{
  const {client,auth} = setup([...page,[503],[200,{resultSizeEstimate:0}]]);
  await client.fetchMessages('inbox');
  await assert.rejects(client.fetchMessages('inbox'),err=>!(err instanceof auth));
  assert.deepEqual(client.messages,['one']);
  assert.deepEqual(await client.fetchMessages('inbox'),[]);
});

test('Android enrollment sends only an ID token, never a Gmail bearer', async () => {
  const email = 'test@example.invalid';
  const id = 'x.' + Buffer.from(JSON.stringify({email,exp:Date.now()/1000+600})).toString('base64url') + '.x';
  let token = id;
  const requests = [];
  const modules = {
    '../lib/incrementalSync': incrementalSync,
    'expo-secure-store': {
      getItemAsync: async key => key.includes('id_token') ? token : key.includes('access_token') ? 'mail-secret' : null,
      setItemAsync: async () => {},
    },
    'expo-crypto': {randomUUID: () => 'device', CryptoDigestAlgorithm:{SHA256:'SHA256'},
      digestStringAsync: async (_,text) => require('node:crypto').createHash('sha256').update(text).digest('hex')},
    './VaultManager': {vaultManager:{getSecretCertBytes:async()=>Buffer.from('secret'),getPublicCertBytes:async()=>Buffer.from('public')}},
    './CryptoBridge': {
      base64ToUint8Array: s => Buffer.from(s,'base64'), uint8ArrayToString: b => b.toString(),
      uint8ArrayToBase64: b => b.toString('base64'), stringToUint8Array: s => Buffer.from(s),
      cryptoBridge:{directoryProof:async()=>({verifyingKey:Buffer.from('sign'),signature:Buffer.from('proof')})},
    },
  };
  const m = {};
  const load = new Function('module','require','fetch','process',code);
  const missing = {};
  load(missing, name => modules[name] || {maybeCompleteAuthSession(){}}, () => assert.fail('unexpected network'), {env:{}});
  await assert.rejects(new missing.exports.CombinedGmailTransport().ensureDeviceEnrolled(email), /directory address/);
  load(m, name => modules[name] || {maybeCompleteAuthSession(){}},
    async (url, options) => {
      requests.push(options);
      return {ok:true,json:async()=>url.endsWith('challenge') ? {nonce_hex:'a'.repeat(64)} : {session_token:'session'}};
    }, {env:{EXPO_PUBLIC_DIRECTORY_URL:'https://directory.invalid'}});
  const client = new m.exports.CombinedGmailTransport();
  assert.equal(await client.ensureDeviceEnrolled(email),'session');
  const body = JSON.parse(requests[1].body);
  assert.equal(body.id_token,id);
  assert.equal('access_token' in body,false);
  assert.doesNotMatch(JSON.stringify(requests),/mail-secret/);
  token = null;
  assert.equal(await client.ensureDeviceEnrolled(email),null);
  assert.equal(requests.length,2);
});

const {test} = require('node:test');
const assert = require('node:assert/strict');
const {buildSync} = require('esbuild');
const bundle = buildSync({entryPoints:['src/index.ts'], bundle:true, write:false, format:'cjs', platform:'node'});
const mod = {};
new Function('module','require',bundle.outputFiles[0].text)(mod, require);
const worker = mod.exports.default;
const env = {DIRECTORY_PEPPER:'fixture', GOOGLE_CLIENT_ID:'test.invalid'};
const post = (path, data, extra = {}) => worker.fetch(
  new Request('https://directory.invalid/api/v1/' + path, {method:'POST', body:JSON.stringify(data)}),
  {...env, ...extra}, {}
);

test('Google enrollment refuses a mailbox token even alongside an ID token', async () => {
  for (const data of [{access_token:'mail'}, {id_token:'id',access_token:'mail'}, {access_token:null}]) {
    const res = await post('auth/google', data);
    assert.equal(res.status, 400);
    assert.match(await res.text(), /access.token/i);
  }
});

const email = 'person@example.invalid';
const linkPath = 'weblinks/' + 'a'.repeat(32) + '/request-otp';
const DB = {prepare(sql) {
  return {
    bind() { return this; }, run:async()=>({}),
    first:async()=>sql.includes('FROM weblinks') ? {
      has_email_otp:1, expires_at:Date.now(), recipient_email_salt:'salt',
      recipient_email_hash:require('node:crypto').createHash('sha256').update(email+'salt').digest('hex'),
    } : null,
  };
}};

test('mock OTP requires an explicit development build and flag', async () => {
  for (const path of ['auth/custom/send-otp', linkPath]) {
    for (const ENVIRONMENT of [undefined,'production','prod','unknown']) {
      assert.equal((await post(path,{email},{DB,DEV_MOCK_OTP:'true',ENVIRONMENT})).status,503);
    }
    assert.equal((await post(path,{email},{DB,ENVIRONMENT:'development'})).status,503);
    const response = await post(path,{email},{DB,ENVIRONMENT:'development',DEV_MOCK_OTP:'true'});
    assert.equal(response.status,200);
    if (path.startsWith('auth')) assert.match((await response.json()).dev_mock_otp,/^\d{6}$/);
  }
});

test('delivery logs omit addresses, codes, response bodies and exception messages', async t => {
  const logs = [];
  for (const method of ['log','warn','error','info']) t.mock.method(console,method,(...args)=>logs.push(args.join(' ')));
  const env = {DB,ENVIRONMENT:'production',BREVO_API_KEY:'test',BREVO_SENDER_EMAIL:'test@example.invalid'};
  let calls = 0;
  t.mock.method(globalThis,'fetch',async()=>{
    calls++;
    if (calls===3) throw new Error('delivery-private');
    return new Response('{"messageId":"delivery-private"}',{status:calls===1 ? 200 : 502});
  });
  for (let i=0;i<3;i++) assert.equal((await post(linkPath,{email},env)).status,200);
  assert.equal(calls,3);
  assert.equal((await post(linkPath,{email},{DB,ENVIRONMENT:'development',DEV_MOCK_OTP:'true'})).status,200);
  assert.doesNotMatch(logs.join('\n'), /@|delivery-private|\d{6}/);
});

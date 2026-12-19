// Exercise the Android TypeScript with WebCrypto in place of the Expo native runtime.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {randomBytes} = require('node:crypto');
const {transformSync} = require('../cloud_directory/node_modules/esbuild');
const root = require('node:path').resolve(__dirname, '../../QuMail_App/src/bridge/');
const cryptoAdapter = {
  getRandomBytesAsync: randomBytes,
  CryptoDigestAlgorithm: {SHA256:'SHA-256'},
  digest: (algo, data) => crypto.subtle.digest(algo,data),
  AESEncryptionKey:{import: (key, encoding) => crypto.subtle.importKey('raw',Buffer.from(key,encoding),'AES-GCM',false,['encrypt','decrypt'])},
  AESSealedData:{fromParts: (iv, data) => ({iv, data})},
  aesDecryptAsync: async ({iv,data},key,opts) => new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv,...opts},key,data)),
  aesEncryptAsync: async (bytes,key,opts) => {
    const iv = randomBytes(12);
    const data = await crypto.subtle.encrypt({name:'AES-GCM',iv,...opts},key,bytes);
    return {iv: encoding => encoding ? iv.toString(encoding) : iv, ciphertext: () => new Uint8Array(data)};
  }
};
const read = file => fs.readFileSync(root+'/'+file+'.ts','utf8');
const transport = read('MailTransport');
const source = read('Attachments') + '\nexport ' + transport.slice(transport.indexOf('function buildInnerMime('),transport.indexOf('async function refreshGoogleAccessToken'));
const code = transformSync(source,{loader:'ts',format:'cjs'}).code;
const adapter = {
  base64ToUint8Array: value => Buffer.from(value,'base64'),
  uint8ArrayToBase64: value => Buffer.from(value).toString('base64'),
};
const sandbox = {};
new Function('module','require','stringToUint8Array','uint8ArrayToBase64',code)(
  sandbox, name => name === 'expo-crypto' ? cryptoAdapter : adapter, value => Buffer.from(value),adapter.uint8ArrayToBase64);
const api = sandbox.exports;
(async()=>{
  const input = JSON.parse(fs.readFileSync(0,'utf8'));
  const parts = [{filename:input.id+'.enc',body:{attachmentId:'gmail-id'}}];
  const result = await api.readProtected(input.inner,parts,async()=>input.ciphertext);
  assert.equal(result.body,'Hey');
  assert.equal(result.attachments[0].data,input.data);
  const altered = Buffer.from(input.ciphertext,'base64url');
  altered[0] ^= 1;
  await assert.rejects(api.readProtected(input.inner,parts,async()=>altered.toString('base64url')));
  const legacy = await api.readProtected(input.inner,
    [{filename: input.name + '.enc', body: {data:input.ciphertext}}], async()=>assert.fail());
  assert.equal(legacy.attachments[0].data,input.data);
  await assert.rejects(api.readProtected(input.inner,[],async()=>assert.fail()));
  const webData = randomBytes(Math.max(524289, Buffer.from(input.data, "base64").length));
  const web = await api.prepareFiles([{name:input.name,size:webData.length,data:webData.toString('base64')}],randomBytes(32));
  const [{key,spec}] = web.uploads;
  assert.equal(spec.chunk_count, Math.ceil(webData.length / 524288));
  assert.ok(!JSON.stringify(spec).includes(input.name));
  const link = 'a'.repeat(32);
  const recovered = [];
  await api.uploadChunks(link,web.uploads,async(path, options)=>{
    const iv = Buffer.from(path.split('?iv=')[1],'base64url');
    const additionalData = Buffer.from([link,spec.attachment_id,recovered.length].join(':'));
    recovered.push(Buffer.from(await crypto.subtle.decrypt({name:'AES-GCM',iv,additionalData},key,options.body)));
    return {ok:true};
  });
  assert.equal(Buffer.compare(webData,Buffer.concat(recovered)),0);
  const prepared = await api.prepareFiles(result.attachments);
  const inner = api.buildInnerMime('bob@example.invalid',['alice@example.invalid'],'Subject','Hey',
    'Fri, 11 Dec 2026 10:00:00 +0000','<reply@example.invalid>',prepared.manifest);
  process.stdout.write(JSON.stringify({inner:inner.toString(),outer:prepared.parts[0]}));
})();

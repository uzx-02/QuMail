const { Miniflare, convertV4MiniflareOptions } = require('miniflare');
const { buildSync } = require('esbuild');
const { randomBytes, createHash } = require('node:crypto');
const assert = require('node:assert/strict');
const test = require('node:test');

test('local D1 download preserves authenticated binary chunks', async () => {
  const bundle = buildSync({entryPoints:['src/index.ts'], bundle:true, write:false, format:'esm', platform:'browser'});
  const mf = new Miniflare(convertV4MiniflareOptions({modules:true, script:bundle.outputFiles[0].text, d1Databases:['DB'],
    bindings:{DIRECTORY_PEPPER:'local-only'}, compatibilityDate:'2024-11-01'}));
  try {
    const db = await mf.getD1Database('DB');
    await db.exec('CREATE TABLE weblink_access_grants(grant_hash TEXT,link_id TEXT,expires_at INTEGER);\nCREATE TABLE weblink_attachments(link_id TEXT,attachment_id TEXT);\nCREATE TABLE weblink_attachment_chunks(link_id TEXT,attachment_id TEXT,chunk_index INTEGER,iv_b64 TEXT,ciphertext BLOB);');
    await db.exec("CREATE TABLE accounts(account_id TEXT,qumail_identity_id TEXT); CREATE TABLE sessions(account_id TEXT,device_id TEXT,expires_at INTEGER,scope TEXT,session_token_hash TEXT); CREATE TABLE weblinks(link_id TEXT,sender_account_id TEXT,expires_at INTEGER,is_burned INTEGER); ALTER TABLE weblink_attachments ADD COLUMN chunk_count INTEGER;");
    const session = randomBytes(32).toString('hex');
    const expires = Math.floor(Date.now()/1000)+300;
    await db.prepare("INSERT INTO accounts VALUES('sender','identity')").run();
    await db.prepare("INSERT INTO sessions VALUES('sender','device',?,'directory:access',?)")
      .bind(expires,createHash('sha256').update(session).digest('hex')).run();
    const link = randomBytes(16).toString('hex');
    await db.prepare("INSERT INTO weblinks VALUES(?,'sender',?,0)").bind(link,expires).run();
    const grant = randomBytes(32).toString('hex');
    await db.prepare('INSERT INTO weblink_access_grants VALUES(?,?,?)')
      .bind(createHash('sha256').update(grant).digest('hex'),link,Math.floor(Date.now()/1000)+300).run();
    const key = await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
    for (const size of [33792,524288,524289,5*1024**2,10*1024**2]) {
      const file = randomBytes(size);
      const id = randomBytes(16).toString('hex');
      await db.prepare('INSERT INTO weblink_attachments VALUES(?,?,?)').bind(link,id,Math.ceil(size/524288)).run();
      const pieces = [];
      for (let index=0; index*524288<size; index++) {
        const iv = randomBytes(12);
        const additionalData = Buffer.from([link,id,index].join(':'));
        const alg = {name:'AES-GCM',iv,additionalData};
        const ciphertext = await crypto.subtle.encrypt(alg,key,file.subarray(index*524288,(index+1)*524288));
        const url = 'http://localhost/api/v1/weblinks/'+link+'/attachments/'+id+'/chunks/'+index;
        const upload = await mf.dispatchFetch(url+'?iv='+iv.toString('base64url'), {
          method:'PUT', headers:{Authorization:'Bearer '+session,'Content-Type':'application/octet-stream'}, body:ciphertext
        });
        assert.equal(upload.status,200,await upload.text());
        const response = await mf.dispatchFetch(url,{headers:{'X-QuMail-WebLink-Grant':grant}});
        assert.equal(response.status,200);
        assert.equal(response.headers.get('X-QuMail-Chunk-IV'),iv.toString('base64url'));
        const received = await response.arrayBuffer();
        assert.equal(Buffer.compare(Buffer.from(received),Buffer.from(ciphertext)),0);
        pieces.push(Buffer.from(await crypto.subtle.decrypt(alg,key,received)));
        await assert.rejects(crypto.subtle.decrypt({...alg,additionalData:Buffer.from('wrong')},key,received));
      }
      assert.equal(Buffer.compare(Buffer.concat(pieces),file),0);
      console.log(size, "bytes verified across",pieces.length,"chunks");
    }
  } finally { await mf.dispose(); }
});

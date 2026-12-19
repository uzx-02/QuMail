import test from 'node:test';
import assert from 'node:assert/strict';
import { PageIndex, candidate, syncQuery } from '../src/lib/incrementalSync.ts';

const payload = {headers:[{name:'Content-Type',value:'multipart/encrypted; protocol="application/pgp-encrypted"'}]};
function setup() {
  const index = new PageIndex();
  const calls = [];
  let page = [];
  const read = async (id, format) => {
    calls.push([id, format]);
    return {id, labelIds: ['STARRED'], payload};
  };
  const sync = async (ids, account = 'a', folder = 'inbox', time = 0) =>
    page = await index.load(index.begin(), account, folder, ids, page, read, async raw =>
      ({id:raw.id, folder, seen:false, securityMode:'pq', indicator:{badgeLevel:'SECURE'}}), time);
  return {index, calls, sync};
}

test('unchanged Gmail bodies are skipped, new mail and flags update, deleted IDs disappear', async () => {
  const {sync,calls} = setup();
  await sync(['1','2']);
  const page = await sync(['3','2']);
  assert.deepEqual(calls, [['1','metadata'],['2','metadata'],['1','full'],['2','full'],['3','metadata'],['2','minimal'],['3','full']]);
  assert.deepEqual(page.map(row=>row.id), ['3','2']);
  assert.ok(page[1].seen && page[1].starred);
  assert.deepEqual(await sync([]), []);
});
test('failed decryptions, expired entries, account and folder changes, lock all force full reads', async () => {
  const {index, sync,calls} = setup();
  const first = await sync(['1']);
  first[0].indicator.badgeLevel = 'ALERT';
  await sync(['1']);
  await sync(['1'],'a','inbox',600001);
  await sync(['1'],'b');
  await sync(['1'],'b','sent');
  index.invalidate();
  await sync(['1'],'b','sent');
  assert.equal(calls.filter(x=>x[1]==='full').length, 6);
});
test('discard stale in-flight results on lock', async () => {
  const index = new PageIndex();
  const pending = index.load(index.begin(),'a','inbox',['1'],[],async()=>({id:'1',payload:{}}),async()=>({}));
  index.invalidate();
  await assert.rejects(pending,/superseded/);
});
test('warm 25-message page requests no full bodies', async () => {
  const {sync,calls} = setup();
  const ids = Array.from({length:25},(_,i)=>String(i));
  await sync(ids);
  calls.length=0;
  await sync(ids);
  assert.equal(calls.length,25);
  assert.ok(calls.every(x=>x[1]==='minimal'));
});

test('ordinary messages, missing headers and subject lookalikes never reach full or parse', async () => {
  const page = new PageIndex();
  const calls = [];
  const rows = await page.load(page.begin(),'a','inbox',['1','2','3'],[],async(id,format)=>{
    calls.push(format);
    return {id, snippet:'-----BEGIN PGP MESSAGE-----',payload:{headers:[
      {name:'Subject', value:'Encrypted message'},
      {name:'Content-Type',value:id==='1'?'text/plain':'multipart/mixed'},
      {name:'X-QuMail-PQ-Payload',value:'other'}
    ]}};
  },async()=>assert.fail('ordinary parser reached'));
  assert.deepEqual(rows,[]);
  assert.deepEqual(calls,['metadata','metadata','metadata']);
  assert.ok(!/snippet|subject|from|body|attachment/i.test(syncQuery('metadata')));
  assert.equal(candidate({payload:{}}),null);
});
test('recognize only explicit markers on mixed and alternative messages',()=>{
  const classify=(type,name,value)=>candidate({payload:{headers:[{name:'content-type',value:type},{name,value}]}});
  assert.equal(classify('multipart/mixed; boundary=x','X-QuMail-PQ-Payload','hybrid-v1'),'pq');
  assert.equal(classify('multipart/alternative','X-QuMail-Secure-Link','weblink-v1'),'weblink');
  assert.equal(classify('text/html','X-QuMail-Secure-Link','weblink-v1'),null);
});
test('mixed page ignores ordinary IDs and checks full response identity',async()=>{
  const page=new PageIndex();
  const requested=[];
  const read=async(id,format)=>{
    if(format==='full') requested.push(id);
    return {id,payload:id==='1'?{}:payload};
  };
  const rows=await page.load(page.begin(),'a','inbox',['1','2'],[],read,async m=>({id:m.id}));
  assert.deepEqual(requested,['2']);
  assert.deepEqual(rows,[{id:'2'}]);
  await assert.rejects(page.load(page.begin(),'a','inbox',['2'],[],async(id,f)=>({id:f==='full'?'3':id,payload}),async()=>assert.fail()),/mismatch/);
});

// Exercise the real React dialog in an isolated Chromium profile with a mock bridge.
// Run from frontend with node --test tests/first-run.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { build } from 'esbuild';

test('Windows first-run screens and recovery actions', async t => {
  const browser = [process.env.CHROME_BIN, 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','/usr/bin/google-chrome','/usr/bin/chromium']
    .find(binary => binary && existsSync(binary));
  assert.ok(browser, 'Install Chrome or Edge or set CHROME_BIN');
  const bundle = await build({entryPoints:['tests/first-run.browser.tsx'], write:false, bundle:true,
    outdir:'out', jsx:'automatic', define:{'import.meta.env.DEV':'false','process.env.NODE_ENV':'"production"'}});
  const js = bundle.outputFiles.find(f=>f.path.endsWith('.js')).text;
  const css = bundle.outputFiles.find(f=>f.path.endsWith('.css')).text;
  const server = createServer((req,res)=>{
    if (req.url==='/app.js') {res.setHeader('Content-Type','text/javascript');res.end(js);return;}
    res.setHeader('Content-Type','text/html; charset=utf-8');
    res.end('<!doctype html><style>'+css+'</style><div id="root"></div><script src="/app.js"></script>');
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const profile = mkdtempSync(join(tmpdir(),'qm-window-'));
  try {
    const {stdout} = await promisify(execFile)(browser, ['--headless','--disable-background-networking',
      '--no-first-run','--no-default-browser-check','--user-data-dir='+profile, '--window-size=420,680',
      '--virtual-time-budget=30000','--dump-dom','http://127.0.0.1:'+server.address().port],{timeout:60000})
      .catch(()=>{throw new Error('Browser test process failed');});
    // Never print the DOM or form data on assertion failure.
    const stage = stdout.match(/data-stage="([a-z0-9-]+)"/)?.[1] || 'startup';
    assert.equal(stage,'complete');
    for(const state of ['welcome','join','paste','request','review','server','signin','waiting',
        'result','manual','settings','guide','serverGuide','share','replace','leave','help']) {
      await t.test(state,()=>assert.ok(stdout.includes('data-seen-'+state.toLowerCase()+'="yes"')));
    }
  } finally {
    server.close();
    rmSync(profile,{recursive:true,force:true,maxRetries:4,retryDelay:300});
  }
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { sendDelay } from '../src/lib/sendDelay.ts';
for (const seconds of [0, 5, 10, 30]) {
  test('dispatch once after ' + seconds + ' seconds', async t => {
    t.mock.timers.enable({apis:['setInterval']});
    let sent = 0;
    const ticks = [];
    const gate = sendDelay(seconds, n => ticks.push(n));
    const result = gate.ready.then(ok => { if (ok) sent++; });
    if (seconds) {
      t.mock.timers.tick(seconds * 1000 - 1);
      await Promise.resolve();
      assert.equal(sent, 0);
      assert.equal(ticks.at(-1), 1);
      t.mock.timers.tick(1);
    }
    await result;
    t.mock.timers.tick(60000);
    assert.equal(sent, 1);
  });
}
test('last-second undo cancels without dispatch', async t => {
  t.mock.timers.enable({apis:['setInterval']});
  const gate = sendDelay(5, () => {});
  t.mock.timers.tick(4999);
  gate.cancel();
  t.mock.timers.tick(60000);
  assert.equal(await gate.ready, false);
});

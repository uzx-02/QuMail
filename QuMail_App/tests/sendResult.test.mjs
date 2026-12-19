import test from 'node:test';
import assert from 'node:assert/strict';
import { sendConfirmed } from '../src/lib/sendResult.ts';
test('accepted mail remains successful when sync fails', async () => {
  let refreshed = false;
  await sendConfirmed(async () => ({id:'42'}), async () => { refreshed = true; throw Error('offline'); });
  assert.ok(refreshed);
});
test('failure and missing receipt never trigger success refresh', async () => {
  let refreshed = false;
  const refresh = async () => { refreshed = true; };
  await assert.rejects(sendConfirmed(async () => { throw Error('Device enrollment required'); }, refresh), /enrollment/);
  await assert.rejects(sendConfirmed(async () => ({}), refresh), /unconfirmed/);
  assert.equal(refreshed, false);
});

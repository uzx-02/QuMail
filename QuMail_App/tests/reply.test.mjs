import test from 'node:test';
import assert from 'node:assert/strict';
import { replyDraft, replyHeaders, replyContext } from '../src/lib/reply.ts';
const mail = { senderEmail: 'a@test.org', subject: 'Re: secret', body: 'private',
  securityMode: 'pq', threadId: '123', messageId: '<parent@test.org>', references: '<root@test.org>' };
test('PQ reply previews locally and preserves the thread', () => {
  const draft = replyDraft(mail);
  assert.equal(draft.subject, mail.subject);
  assert.equal(draft.body, '');
  assert.equal(draft.mode, 'pq');
  assert.equal(draft.cloak, true);
  const context = replyContext(draft, [mail.senderEmail]);
  assert.equal(context.threadId, '123');
  assert.deepEqual(replyHeaders(context), ['In-Reply-To: <parent@test.org>', 'References: <root@test.org> <parent@test.org>']);
});
test('changed recipients and forwards do not inherit a thread', () => {
  const draft = replyDraft({...mail, subject: 'Hello'});
  assert.equal(draft.subject, 'Re: Hello');
  assert.deepEqual(replyContext(draft, ['b@test.org']), {});
  assert.deepEqual(replyContext(draft, [mail.senderEmail, 'b@test.org']), {});
  const forward = replyDraft(mail, true);
  assert.equal(forward.recipient, '');
  assert.equal(forward.parent, undefined);
});
test('reject injected message identifiers', () => {
  assert.deepEqual(replyHeaders({inReplyTo: '<a@test.org>\r\nBcc: x@test.org'}), []);
});

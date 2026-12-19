import type { EmailMessage, OutboundMessage } from '../types';

const validId = (id: string) => /^<[^\s<>@]+@[^\s<>@]+>$/.test(id) && !/[\r\n]/.test(id);

export function replyDraft(mail: EmailMessage, forward = false) {
  const subject = mail.subject.replace(/[\r\n]+/g, ' ').trim();
  const recipient = mail.folder === 'sent' ? mail.recipients.join(', ') : mail.senderEmail;
  return {
    recipient: forward || /[\r\n]/.test(recipient) ? '' : recipient,
    subject: forward ? 'Fwd: ' + subject : /^re:/i.test(subject) ? subject : 'Re: ' + subject,
    mode: mail.securityMode ?? 'pq',
    cloak: mail.securityMode === 'pq' || !!mail.cloakSubjectHeaders,
    parent: forward ? undefined : mail,
    body: forward ? '---------- Forwarded message ----------\n' + mail.body : '',
  };
}

export function replyContext(draft: ReturnType<typeof replyDraft> | undefined, recipients: string[]) {
  if (!draft?.parent || recipients.length !== 1 || recipients[0] !== draft.recipient) return {};
  return {
    threadId: draft.parent.threadId,
    inReplyTo: draft.parent.messageId,
    references: draft.parent.references || draft.parent.inReplyTo,
  };
}

export function replyHeaders(msg: OutboundMessage) {
  const id = msg.inReplyTo?.trim();
  if (!id || !validId(id)) return [];
  const ids = (msg.references || '').split(/\s+/).filter(validId).filter(x => x !== id);
  while ([...ids, id].join(' ').length > 960 && ids.length) ids.shift();
  if (id.length > 960) return [];
  return ['In-Reply-To: ' + id, 'References: ' + [...ids, id].join(' ')];
}

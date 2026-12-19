import type { EmailMessage } from '../types';

type Format = 'minimal' | 'metadata' | 'full';

export function syncQuery(format: Format) {
  if (format !== 'metadata') return '?format=' + format;
  return '?format=metadata&fields=id,labelIds,payload(headers(name,value))' +
    '&metadataHeaders=Content-Type&metadataHeaders=X-QuMail-PQ-Payload&metadataHeaders=X-QuMail-Secure-Link';
}

// Routing hints only. Authentication remains the native verifier's responsibility.
export function candidate(raw: any) {
  const headers = raw?.payload?.headers;
  if (!Array.isArray(headers)) return null;
  function unique(name: string): string {
    const values = headers.filter((h: { name?: string }) => h?.name?.toLowerCase() === name);
    return values.length === 1 ? String(values[0].value || '').trim() : '';
  }
  const type = unique('content-type').toLowerCase();
  const mime = type.split(';', 1)[0].trim();
  if (mime === 'multipart/encrypted' &&
      /;\s*protocol\s*=\s*(?:"application\/pgp-encrypted"|application\/pgp-encrypted)\s*(?:;|$)/.test(type)) return 'pq';
  if (mime === 'multipart/mixed' && unique('x-qumail-pq-payload') === 'hybrid-v1') return 'pq';
  if (mime === 'multipart/alternative' && unique('x-qumail-secure-link') === 'weblink-v1') return 'weblink';
  return null;
}

// The transport owns one live page. No message data is written to disk here.
export class PageIndex {
  private generation = 0;
  private owner = '';
  private expires = 0;

  invalidate() {
    this.generation++;
    this.owner = '';
    this.expires = 0;
  }

  current(ticket: number) { return this.generation === ticket; }

  begin() { return ++this.generation; }

  async load(ticket: number, account: string, folder: string, ids: string[],
             previous: EmailMessage[], read: (id: string, format: Format) => Promise<any>,
             parse: (raw: any) => Promise<EmailMessage>, now = Date.now()) {
    const check = () => {
      if (ticket !== this.generation) throw new Error('Sync superseded');
    };
    check();
    const scope = JSON.stringify([account, folder]);
    const reuse = !!account && this.owner === scope && now < this.expires && folder !== 'drafts';
    const index = new Map((reuse ? previous : []).filter(row =>
      row.folder === folder && (row.securityMode === 'weblink' ||
      (row.securityMode === 'pq' && row.indicator?.badgeLevel === 'SECURE'))
    ).map(row => [row.id, row]));
    const result = await Promise.all(ids.map(async id => {
      const old = index.get(id);
      const raw = await read(id, old ? 'minimal' : 'metadata');
      check();
      if (raw?.id !== id) throw new Error('Unexpected Gmail message ID');
      if (old) {
        if (!Array.isArray(raw.labelIds)) throw new Error('Incomplete Gmail labels');
        return {...old, seen: !raw.labelIds.includes('UNREAD'), starred: raw.labelIds.includes('STARRED')};
      }
      const type = candidate(raw);
      if (!type) return null;
      const message = await read(id, 'full');
      check();
      if (message?.id !== id || candidate(message) !== type) throw new Error('Gmail metadata mismatch');
      return parse(message);
    }));
    check();
    this.owner = scope;
    if (!reuse) this.expires = now + 600000;
    return result.filter((row): row is EmailMessage => row !== null);
  }
}

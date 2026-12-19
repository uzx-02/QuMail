import { Alert } from 'react-native';
import type { EmailMessage, OutboundMessage, RecipientInfo } from '../types';
import { CombinedGmailTransport } from './MailTransport';
import { vaultManager } from './VaultManager';

export { MailAuthRequired } from './MailTransport';

const address = (email: string) => email.trim().toLowerCase().replace(/^<|>$/g, '').replace(/^["']|["']$/g, '');
const warning = 'Contact key changed';

function confirmChange(email: string, previous: string[], next: string[]) {
  return new Promise<boolean>(resolve => Alert.alert(warning,
    'Verify these SHA-256 fingerprints with ' + email + ' through another channel before replacing the saved keys.' +
    '\n\nSaved\n' + previous.join('\n') + '\n\nNew\n' + next.join('\n'),
    [
      { text: 'Cancel', style: 'cancel', onPress: () => resolve(false) },
      { text: 'Replace keys', style: 'destructive', onPress: () => resolve(true) },
    ], { cancelable: false }));
}

class PinnedMailTransport extends CombinedGmailTransport {
  // Refresh directory data before sending without evicting the inbox page.
  private directory = new CombinedGmailTransport();
  private changed = new Set<string>();

  override clearSync() {
    super.clearSync();
    this.directory = new CombinedGmailTransport();
    this.changed.clear();
  }

  private async lookup(email: string, sending: boolean): Promise<RecipientInfo> {
    const contact = address(email);
    const owner = (await vaultManager.getStoredEmail())?.trim().toLowerCase();
    if (!owner) throw new Error('Unlock your account to check contact keys.');
    const directory = this.directory;
    const info = await directory.checkRecipient(contact);
    if (directory !== this.directory) throw new Error('Contact lookup superseded');
    if (contact === owner) return info;
    const certs = info.publicCertsBase64 ?? (info.publicCertBase64 ? [info.publicCertBase64] : []);
    const result = await vaultManager.checkContactPins(owner, contact, certs,
      sending ? (old, next) => confirmChange(contact, old, next) : undefined, info.deviceIds);
    if (directory !== this.directory) throw new Error('Contact lookup superseded');
    if (result === 'trusted') this.changed.delete(contact);
    if (result === 'changed') this.changed.add(contact);
    if (this.changed.has(contact) || result === 'unavailable') {
      const message = this.changed.has(contact) ? warning : "Cannot verify saved contact keys. Nothing was sent. Try again later.";
      // Withhold every candidate from the inherited signature and sealing paths.
      return { registered: false, securityMode: 'pq', message, warning: message };
    }
    return info;
  }

  override checkRecipient(email: string) {
    return this.lookup(email, false);
  }

  override async sendMessage(msg: OutboundMessage) {
    if (msg.securityMode !== 'pq') {
      if (msg.chosenMode !== msg.securityMode) {
        const owner = (await vaultManager.getStoredEmail())?.trim().toLowerCase();
        if (!owner) throw new Error('Unlock your account to check contact keys.');
        for (const recipient of msg.recipients) {
          if (await vaultManager.checkContactPins(owner, address(recipient), []) !== 'unknown') {
            throw new Error('You used PQ Mail with this contact. Choose a delivery mode for this message before sending.');
          }
        }
      }
      return super.sendMessage(msg);
    }
    this.directory.clearSync();
    for (const recipient of msg.recipients) {
      const info = await this.lookup(recipient, true);
      if (info.warning) throw new Error(info.warning);
    }
    return super.sendMessage(msg);
  }

  override async fetchMessages(folder: string, limit?: number): Promise<EmailMessage[]> {
    // Newly parsed mail must not inherit an earlier compose lookup. The page
    // index still skips parsing previously authenticated, unchanged messages.
    this.directory.clearSync();
    const rows = await super.fetchMessages(folder, limit);
    return rows.map(row => {
      if (row.securityMode !== 'pq' || !this.changed.has(address(row.senderEmail))) return row;
      return {
        ...row, body: warning, snippet: warning, attachments: [], hasAttachments: false,
        indicator: {
          badgeLevel: 'ALERT', headline: warning,
          description: 'The sender certificate set differs from your saved keys. This message is unverified.',
          actionAdvice: 'Verify the new fingerprints with the sender before trusting them.',
        },
      };
    });
  }
}

export const mailTransport = new PinnedMailTransport();

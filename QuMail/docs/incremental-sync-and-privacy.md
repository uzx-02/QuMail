# QuMail Test · sync and privacy review

## What we can tell a jury

QuMail encrypts PQ messages on the sender's device and verifies them on the receiving device. An observer with only the encrypted email cannot ordinarily recover the protected body or attachments. This assumes trusted recipient keys, working cryptography, and uncompromised endpoints. Email routing addresses, timing, approximate sizes, thread references and any unmasked subject remain visible.

QuMail is also a mailbox client. It can access ordinary email. Its encrypted-message indicator describes the processing of that message, not the access granted to the application. WebLink is a separate browser flow. A link invitation alone does not prove a valid PQ signature.

## What the clients actually do

| Boundary | Windows | Android |
|---|---|---|
| Gmail authorization | `core/config.py` requests the broad `mail.google.com` scope for IMAP/SMTP | `src/bridge/MailTransport.ts` requests `gmail.modify` |
| Classification | `launch_react_desktop.py` checks encrypted MIME, nested parts, QuMail headers and OpenPGP armor. It scans message data for WebLink and passcode patterns. | `parseGmailMessage` checks MIME type, headers, subject and snippet. These are hints and can misclassify a message. |
| Ordinary mail | Full messages are fetched on a cache miss. Preview masking happens after access. The app extracts ordinary bodies and subjects. | Full Gmail responses on misses. The ordinary view uses Gmail snippets. This does not imply every separate attachment is downloaded. |
| PQ identity and credentials | The vault uses AES-GCM. Windows Google token storage uses Fernet with a DPAPI wrapping path. | Expo SecureStore holds tokens and secret certificates. The PIN is Base64-encoded inside SecureStore and functions as a UI check. It does not derive the key that encrypts the vault. |
| Local exposure | The account JSON cache includes ordinary content, decrypted messages and Base64 attachment bytes. A process able to read this file can recover content. Treat saved verification badges as cached UI state. | The active page holds plaintext in memory. A compromised unlocked phone remains in scope for data loss. |

Google documents [Gmail permissions](https://developers.google.com/workspace/gmail/api/auth/scopes) and [message formats](https://developers.google.com/workspace/gmail/api/reference/rest/v1/Format). See also the [OWASP secure storage requirement](https://mas.owasp.org/MASVS/controls/MASVS-STORAGE-1/).

## Incremental sync candidate

Windows checks current UID membership and flags for the configured folder windows. Reuse requires the same account, mailbox, UIDVALIDITY, UID and live session. Missing UIDVALIDITY forces a full read. No verification result is imported from disk into this index. Android lists the current page and asks for ID and labels only on eligible hits. Its index is restricted to the active account and folder. Both refresh the index after ten minutes. Errors in PQ verification are retried rather than treated as successful results.

This reduces repeated downloads. It does not revoke Gmail permissions, remove the existing desktop JSON cache or continuously verify signatures between refreshes. Android still performs per-ID requests. A cold start, account switch or expiry can require a full page refresh.

## Reproduction and next checks

Run from QuMail with the Windows test environment:

```powershell
python -m pytest tests/test_incremental_sync.py tests/test_react_desktop_bridge.py -k "incremental_sync or starred_mail_sync_from_server_flags_and_folder or fetch_standard_email_body_on_demand or extract_email_body_and_subject_multipart_fallback or post_quantum_send_and_inbox_decapsulation or large_attachment_handling_and_unicode_filenames"
```

From QuMail_App run `node --test tests/*.test.mjs` and `node node_modules/typescript/bin/tsc --noEmit`. Offline fixtures measure full-body fetch counts, not Gmail latency.

On disposable accounts, compare first refresh and two warm refreshes. Send one PQ message and one ordinary message. Check each appears once and only verified PQ mail receives the verified PQ indicator. Toggle read and star in Gmail, archive one message, then refresh both clients. Lock, switch accounts, check for stale content, then repeat the attachment test and restart. Avoid real confidential mail during testing.

## Priorities before broader use

1. Minimize local retention. Protect any durable content with authenticated encryption bound to a user and device. Plan and test safe migration of existing JSON and backups separately.
2. Fetch headers and structure first. Require explicit opt-in to ordinary body downloads. Test network requests and disk writes with synthetic markers. A dedicated mailbox gives a stronger isolation boundary than a display filter.
3. Bind vault unlock to platform authentication, review directory key changes and revocations, and clearly separate invitation detection from verified senders.
4. Review the packaged UI, logs, translations, exports and crash reports for plaintext. Obtain independent assessment before claiming resistance to endpoint compromise.

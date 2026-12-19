# QuMail private mailbox candidate

This revision supersedes the sync and storage behavior described in the earlier incremental-sync review. It applies to the candidate in `dist/PrivateMailboxTest`. Existing installations keep their previous behavior.

## Claims and boundaries

The Windows and Android inbox paths examine message IDs, flags or labels and selected MIME headers before fetching new content. Ordinary messages that fail this screen are omitted. No subject, sender, preview or body is requested for that decision. A positive screen permits content retrieval. Only successful cryptographic verification should establish PQ authenticity.

| Routing evidence | Download decision |
|---|---|
| Plain text, HTML or an ordinary attachment, even with the subject “Encrypted message” | Skip |
| Multipart encrypted with OpenPGP protocol | Fetch for verification, including other senders' compatible OpenPGP mail |
| Multipart mixed with X-QuMail-PQ-Payload equal to hybrid-v1 | Fetch for verification |
| Multipart alternative with X-QuMail-Secure-Link equal to weblink-v1 | Fetch invitation. The header does not authenticate the link. |
| Legacy unmarked link invitations and OTP emails | Read in the provider app |

The routing fields are Content-Type, X-QuMail-PQ-Payload and X-QuMail-Secure-Link. Android uses [Gmail metadataHeaders](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get) with a partial response. IMAP uses BODY.PEEK with HEADER.FIELDS. A sender can imitate headers. OAuth permissions remain broad. This is a client-side retrieval policy, not provider-enforced denial of access. The usual page limit applies before screening, so a busy inbox can push protected mail outside the visible window.

## Windows cache

The cache uses an account-specific .qmc file in the Windows test profile. Every save creates a fresh AES-256-GCM key and nonce. Windows [DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) protects the key under the current user's credentials. The authentication data binds the account and file header. Only ciphertext and protected key material reach the temporary file before atomic replacement. Failure does not trigger a plaintext fallback.

This protects a copied cache without the user's DPAPI context. An attacker controlling the logged-in process or user account can still access data. It does not prevent rollback to an older authenticated file. The encryption covers the message cache, not all settings, logs, clipboard contents, screenshots, exports or operating system artifacts. Android keeps the active page in memory. User-saved attachments are ordinary files.

**Legacy data**. The candidate ignores existing JSON caches and does not remove or convert them. Previously cached plaintext remains exposed. Check for local-only drafts and queued messages in the previous build before switching. Do not run the old and new test clients concurrently. Reverting to an older test version resumes its former caching behavior.

## Verification

Use disposable accounts and non-sensitive, unique markers. Run the following from QuMail and QuMail_App respectively.

```powershell
python -m pytest tests/test_incremental_sync.py tests/test_private_cache.py tests/test_react_desktop_bridge.py -k "private_cache or incremental_sync or starred_mail_sync_from_server_flags_and_folder or fetch_standard_email_body_on_demand or extract_email_body_and_subject_multipart_fallback or post_quantum_send_and_inbox_decapsulation or large_attachment_handling_and_unicode_filenames"
node --test tests/*.test.mjs
node node_modules/typescript/bin/tsc --noEmit
```

The automated checks use simulated mailbox responses and real Windows cryptographic calls. They do not measure actual Gmail behavior. Before promotion:

1. Use a test mailbox with ordinary plain text, an ordinary PDF, a subject lookalike, PQ text, a PQ attachment and a marked WebLink invitation. Keep them within the latest 25 messages.
2. Verify the ordinary items remain available in Gmail and are absent from both QuMail views. For stronger evidence, trace requested message IDs and formats without saving authorization headers, URLs containing keys, bodies or credentials. Confirm there is no full or attachment request for a skipped ID.
3. Verify both directions, including attachments, warm refresh, restart, lock and account switching. Check for missing MIME headers if a valid message is absent.
4. Verify new cache files are .qmc and the old JSON timestamps are unchanged. Test corrupt-file handling only on disposable copies. Check drafts and the outbox before any migration or rollback.

## User observations and desktop refresh follow-up

On the installed privacy build, the user confirmed that existing encrypted messages opened, a newly delivered ordinary message was absent from QuMail, and bidirectional PQ communication worked. These observations establish display behavior. Network request selection was tested separately with offline fixtures.

The user reported slow Windows refreshes. The separate DesktopRefreshTest candidate sends attachment references to the inbox view, skips repeat header checks for ordinary UIDs within a session window, shares overlapping refresh results and removes forced photo and hardware requests from manual refresh. Drafts and queued messages retain the data needed to edit or retry them.

One synthetic inbox row with a 10 MiB attachment serialized to 13,981,176 bytes through getMessages and 189 bytes through getMailboxView using Python JSON. This measures the UI response size only. The encrypted file and the first IMAP download still contain the attachment.

To measure live performance, compare initial sync and two manual refreshes in the same unlocked account within ten minutes. Inspect the Refresh ms log fields for waiting time, IMAP time, processing time and counts of reused and downloaded messages. Confirm a new reply arrives and that Save produces the expected file after a warm refresh. Check that cancelling Save creates no download.

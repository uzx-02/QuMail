# Desktop refresh diagnosis — 16 December 2026

Windows QuMail Test, installed build 6791702. These observations concern one test account and one connection environment. No app update was installed during this investigation.

## What repeated

Two consecutive installed refreshes reported 10 cache hits and 6 downloaded rows. The IMAP stages took 88.125 and 81.875 seconds. The processing stages took 1.547 and 1.500 seconds. The original aggregate logs contain no per-message identifiers.

The encrypted test cache contained 5 verified and 3 signature-alert rows in each of Inbox and Sent. The live index admits verified PQ rows and WebLink invitations. Signature alerts are retried. Two read-only IMAP comparisons matched the six alert rows by folder and UID, screened routing headers, and found the same six session-scoped HMAC tags and sizes across both samples. The cache itself lacks a persistent UIDVALIDITY binding, so this is a present-time match, not retrospective proof of the IDs in earlier logs.

| Folder | Three alert MIME sizes in bytes | Sum |
|---|---|---:|
| Inbox | 19,959 / 19,947 / 19,966 | 59,872 |
| Sent | 11,873 / 11,857 / 60,594 | 84,324 |
| Total | | 144,196 |

The controlled second pass fetched those alerts in two batches with BODY.PEEK. The Inbox transfer returned 59,872 bytes in 8.485 s and Sent returned 84,324 bytes in 12.438 s. Together that was 20.923 s including the overhead of both commands. The metadata-only passes took 100.922 s and 102.281 s on their own. Avoiding the six retries alone will not fix this latency.

## Timing evidence

| Probe | Milliseconds |
|---|---|
| IMAP NOOP before sign-in, separate connection | 266, 250 |
| Authenticated IMAP NOOP | 7,094, 7,125, 7,110, 7,109 |
| IMAP LIST | 7,141 |
| Inbox EXAMINE / SEARCH / routing headers / size | 7,062 / 7,047 / 7,078 / 7,063 |
| Spam EXAMINE / SEARCH, no matched rows | 7,047 / 7,219 |
| Starred EXAMINE / SEARCH, no matched rows | 7,093 / 7,079 |
| Gmail REST inbox IDs only, 32 returned | 437, 329, 359, 344 |
| Gmail REST profile, historyId only | 406 |
| Gmail history, zero changes, same HTTP session | 328, 344, 328 |

The timing points to repeated authenticated IMAP round trips. The protocol calls measured different workloads. A no-change history request is not a complete UI refresh. The diagnostic includes size queries that the installed client does not issue. No server-side cause, account throttle, or universal performance bound was established.

## Next experiment

Keep the working build. Prototype Gmail history as an opt-in read-only comparison alongside IMAP. Capture the starting history ID before a baseline scan. Reconcile all pages of added, removed and relabelled messages, screening metadata before body access. Keep pending retries separate from mailbox changes. Commit the account-scoped cursor atomically with durable changes. If the cursor expires, repeat the selective baseline. Never treat a failed signature as a verified message. Retain IMAP for other providers.

Acceptance checks should include unchanged refresh, arrival during baseline, ordinary mail exclusion, an encrypted reply, a 10 MiB attachment, flag changes, deletion, account switch, lost authorization, stale cursor, and restart. Measure time to visible inbox and bytes fetched separately.

## Reproduction

Set QM_DIAG_ACCOUNT locally to the authorized Windows test mailbox. Use the project's Windows Python environment from the QuMail directory. The test account must already be enrolled and have a .qmc snapshot. Standard QuMail authentication may refresh expired credentials.

- Run `python -m tools.diagnose_test_sync` for two size-only passes on protected candidates in the local snapshot.
- Add `--measure-transfer` to time one read-only BODY.PEEK transfer of the matching alert rows on pass two. Payloads are discarded in memory.
- Use `--compare` for the Gmail profile, message IDs, history checks and authenticated IMAP NOOP timings.

Tags use a fresh random secret per process. They cannot be compared across runs. No message contents or account identifiers are included in the report.

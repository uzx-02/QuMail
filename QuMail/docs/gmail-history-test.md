# Windows Gmail History trial

Package the Windows test profile with QUMAIL_BUILD_HISTORY=1. The candidate
shares the test login and vault. Keep the entire QuMail-Test-App folder.
Close other test instances and empty the test Outbox before switching.
The first run imports local drafts and queued work from the IMAP cache.
The two caches then diverge. Pending sends could be repeated on rollback.

The client checks Gmail IDs and selected MIME routing headers within bounded
Inbox, Sent, Spam and Starred windows. Only matching candidates receive raw
MIME requests. A marker can be imitated. Filtering does not restrict OAuth
permissions. The encrypted history-v1 snapshot includes protected rows,
labels, retry state, excluded ID hashes and the history cursor. Expired
cursors trigger a new baseline. Changes cause a bounded folder reconciliation.
This is polling, so arrival latency also depends on the refresh interval.

Read-only test account observation, excluding sign-in and UI rendering, took
21.68 s for initial discovery with 44 header checks and 16 raw candidates.
Three unchanged checks took 339, 348 and 342 ms. These are transport timings.
No live label writes or new deliveries were tested in that probe.

Time first refresh, unchanged refresh and restart separately. Send a new
protected message from Android, check the attachment and signature, then
confirm an ordinary message stays out of the list. Check starring in Gmail.
Before rollback finish pending sends and preserve new drafts. Close the
candidate and reopen the previous test build, or launch the candidate with
QUMAIL_TEST_GMAIL_HISTORY=0 in its process environment for IMAP.

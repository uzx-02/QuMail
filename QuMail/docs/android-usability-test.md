# Android usability test

The verified baseline is the local tag `codex/interop-verified-20261216` at
`7ead6c5`. The user reported successful two-way encrypted text, a 33 KB PDF,
a 1 MB image from Android, 6 MB and 10 MB files from Windows, and Android
sync after a 15–20 minute pause and restart. These are user observations.

## Build and rollback

Advanced custom builds require EXPO_PUBLIC_DIRECTORY_URL, a group Android ID from the build environment and a matching signing identity.

Run `python tools/build_android_test.py --usability` from QuMail with the
test Android OAuth ID in `EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID`. The output
is `dist/AndroidUsabilityTest/QuMail-Test.apk`. Verify the signing certificate
and package `com.qumail.test` match the archived test APK before updating.
Both builds share the test app's data. Keep the original QuMail separate.

The local baseline archive is in
`%LOCALAPPDATA%\QuMail-Test-Backups\interop-20261216-7ead6c5`.
Check the APK against SHA256SUMS.txt before reinstalling the archived
same-version APK as an update. Avoid uninstalling or clearing storage,
which could erase test identity keys. The archive holds binaries and OAuth
configuration only. It does not restore account data or device keys.

## Device checks pending

Use disposable accounts and a harmless attachment. Check Sent and the other
device after each attempt.

1. Reply to a decrypted Windows message. Check recipient, one Re prefix,
   PQ selection, subject hiding and local preview. Check the reply opens
   on Windows. Inspect In-Reply-To and References in Gmail's original
   message view. Gmail conversation grouping can also depend on subject.
2. Close the composer. Open another message, a new draft and Forward.
   Check no previous recipient leaks into a new draft or forward.
3. Set Undo Send to five seconds. Attach a file, send, then tap Undo.
   Wait ten seconds. Expect no delivery and an editable draft with the file.
   Repeat with Android Back and with backgrounding during the countdown.
4. Let the countdown expire. Check one success notification and one
   delivered message. Repeat with the delay disabled.
5. Open a draft, enable airplane mode and send. Check failure feedback and
   retained fields. Restore connectivity and check Sent before retrying.
6. Repeat both attachment directions and restart sync before promoting.

From QuMail_App run `node --test tests/*.test.mjs` with Node 25 and
`node node_modules/typescript/bin/tsc --noEmit` for local checks.

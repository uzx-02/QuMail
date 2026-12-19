# QuMail podium rehearsal • 16 December 2026

Windows source checkpoint 897040b on codex/gmail-history-test. Keep both
working test installations in place through the presentation.

| Live check | Operator-reported outcome |
| --- | --- |
| Initial sync, refresh and older mail | Passed. About 30 seconds initially, perceived millisecond refresh, older encrypted mail readable. |
| Bidirectional encrypted delivery and signature check | Passed |
| Restart and incremental refresh | Passed |
| Android to Windows attachment | Passed. Exact file size and hash were not recorded. |
| Ordinary Gmail message absent in QuMail | Passed. This establishes inbox filtering only. |

These are manual observations. No automated timing trace was collected during the rehearsal.

## Local recovery copies

Keep dist/PodiumFreeze-897040b private and outside Git. Verify SHA-256 before use.
Extract the entire Windows archive together. All 211 packaged files matched
the installed test files and the archived contents.

- Windows-Test.tar — `d19b09975ef2cb71d5a78341e8225243c99cb9999d50d716230baecc3d3ddc97`
- QuMail-Test.exe — `c90501d533808bea09dc68d1aae206d3d7fc7e1cd457cbecc6a588ace7325902`
- QuMail-Test.apk — `4bcf44b179e8ad2375fec6074b707a00c9b3e88c21a9b17d6f7c71031e7bbc94`

The APK matches dist/PrivateMailboxTest/QuMail-Test.apk. The device
disconnected before checksum comparison. Treat the APK as an unconfirmed
recovery candidate until compared with the installed com.qumail.test package.
These archives preserve application files only. Keep existing app data intact.

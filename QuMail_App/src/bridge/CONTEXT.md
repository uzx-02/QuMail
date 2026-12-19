# Mobile mail bridge

[Change map](../../../CONTEXT.md) · [Android guidance](../../AGENTS.md)

[App.tsx](../../App.tsx) uses this layer for mail operations and account state.
Keep transport behavior separate from native method signatures when tracing a failure.

## Data flow

- [PinnedMailTransport.ts](PinnedMailTransport.ts) checks contact pins through [VaultManager.ts](VaultManager.ts) before using [MailTransport.ts](MailTransport.ts). Follow `cryptoBridge.sealMessage` on send and `cryptoBridge.openMessage` on receive.
- [CryptoBridge.ts](CryptoBridge.ts) converts byte arrays to Base64 for `NativeModules.CryptoBridgeModule` and decodes returned data. Check the [Kotlin boundary](../../modules/android-bridge/CONTEXT.md) for argument types and order.
- [VaultManager.ts](VaultManager.ts) coordinates account state, SecureStore and native vault access. Review account switching when changing key lookup.
- [Attachments.ts](Attachments.ts) prepares files, uploads WebLink chunks and reads protected content through `prepareFiles`, `uploadChunks` and `readProtected`.

## Change impact

Compare attachment formats with the [desktop envelope](../../../QuMail/core/crypto_envelope/CONTEXT.md) and upload limits with the [Worker](../../../QuMail/cloud_directory/CONTEXT.md).
A sync cursor change can affect refresh behavior without changing the JNI interface.

Check [transport tests](../../../QuMail/tests/android_mail_sync.test.cjs), [mobile unit tests](../../tests/) and [desktop exchange tests](../../../QuMail/tests/test_mobile_attachment_exchange.py).

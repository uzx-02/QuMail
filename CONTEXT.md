# QuMail change impact

Start with the [routing guide](AGENTS.md) for platform instructions and checks.
Pick the contract you intend to change. Follow the first link to its owner, then inspect the affected readers.

| Change | Owner | Also check | Outside the direct change |
| --- | --- | --- | --- |
| Protected MIME headers, body or attachments | [Desktop envelope](QuMail/core/crypto_envelope/CONTEXT.md) | [Mobile parsing](QuMail_App/src/bridge/CONTEXT.md) and [exchange tests](QuMail/tests/test_mobile_attachment_exchange.py) | D1 schema |
| Desktop provider requests or certificate handling | [Rust providers](QuMail/native/CONTEXT.md) | [Python caller](QuMail/core/crypto_envelope/provider.py) and [vault](QuMail/core/vault/provider.py) | Android JNI signatures |
| OpenPGP packet compatibility | [Both Rust implementations](QuMail/native/CONTEXT.md) | [Desktop roundtrip](QuMail/tests/test_cryptographic_roundtrip.py), [RFC fixtures](QuMail/tests/test_rfc9980_compliance.py) and [Android bridge](QuMail_App/modules/android-bridge/CONTEXT.md) | Worker routing |
| Directory lookup, proof or device sessions | [Worker](QuMail/cloud_directory/CONTEXT.md) | [CloudDirectoryClient](QuMail/core/cloud_directory.py) and [mobile transport](QuMail_App/src/bridge/CONTEXT.md) | MIME layout |
| WebLink chunk format or limits | [Worker storage](QuMail/cloud_directory/CONTEXT.md) | [CloudDirectoryClient.create_weblink](QuMail/core/cloud_directory.py) and [mobile attachments](QuMail_App/src/bridge/Attachments.ts) | SMTP login |
| Android mail sync or account state | [TypeScript bridge](QuMail_App/src/bridge/CONTEXT.md) | [App](QuMail_App/App.tsx) and [sync tests](QuMail/tests/android_mail_sync.test.cjs) | Desktop launch scripts |
| Native module name, argument order or ABI | [Kotlin bridge](QuMail_App/modules/android-bridge/CONTEXT.md) | [TypeScript caller](QuMail_App/src/bridge/CryptoBridge.ts), [JNI exports](QuMail/native/unified_crypto/src/jni.rs) and packaged libraries | Windows executables |

Desktop uses provider processes. Android loads a shared library. Interoperability depends on compatible wire data across these builds.
The directory supplies identity data and WebLink services. Ordinary message sealing and opening run on the clients.

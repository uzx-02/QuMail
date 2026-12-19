# Android native crypto bridge

[Change map](../../../CONTEXT.md) · [Android guidance](../../AGENTS.md)

This module exposes Rust operations to React Native. Registration, JNI names and packaged ABIs must agree for an installed build to load them.

## From JavaScript to Rust

- [Expo configuration](expo-module.config.json) names [CryptoBridgePackage](android/src/main/java/com/qumail/CryptoBridgePackage.kt). Its `createNativeModules` returns [CryptoBridgeModule](android/src/main/java/com/qumail/CryptoBridgeModule.kt).
- `getName` supplies the name used by [CryptoBridge.ts](../../src/bridge/CryptoBridge.ts). Trace `sealMessage` and `openMessage` across the Base64 conversion and promise result.
- [CryptoBridgeNative.kt](android/src/main/java/com/qumail/CryptoBridgeNative.kt) loads `qumail_crypto` and declares native methods. Match package, method names and parameter order to [jni.rs](../../../QuMail/native/unified_crypto/src/jni.rs).

## Change impact

A native signature change reaches Kotlin and [Rust](../../../QuMail/native/CONTEXT.md). A change to the JavaScript-facing method also reaches the [TypeScript bridge](../../src/bridge/CONTEXT.md).
The desktop provider executables have a separate build path.

[Build the JNI libraries](../../README.md#build-the-jni-libraries-unverified) locally for `arm64-v8a` and `x86_64` before packaging.
Review [Android build tooling](../../../QuMail/tools/build_android_test.py). Verify library loading and a seal/open roundtrip on each target ABI after native changes.

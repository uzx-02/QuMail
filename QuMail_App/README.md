# QuMail Android — advanced custom build

**Windows first. Android needs an admin-built APK for now.** Your group admin builds, signs and tests this app. Earlier test builds exchanged protected messages with Windows.

This is a demonstration application. It is not production-grade or independently audited.

<!-- TOC -->
- [What Works](#what-works)
- [Architecture](#architecture)
- [Setup](#setup)
- [Configuration](#configuration)
- [Security Posture](#security-posture)
- [Known Limitations](#known-limitations)
- [Project Status](#project-status)
- [Related Documentation](#related-documentation)

---

### What Works

| Capability | State | Implementation |
|---|---|---|
| Google sign-in | Requires group registration and signing key | `expo-auth-session` with the Gmail modify and send scopes |
| Gmail receive | Working | Gmail REST API |
| Gmail send | Working | Gmail REST API |
| Directory enrollment | Requires configured group server | Challenge, ML-DSA proof of possession, Google token, device record |
| PQ mail send | Working | Native seal to up to four recipient certificates |
| PQ mail receive | Working | Native open and signature verification |
| WebLink create | Working | AES-256-GCM through the native bridge |
| WebLink access | Working | Recipient opens the link in a browser with the fragment key |
| App lock | Working | Biometrics or PIN |
| Cross-platform PQ mail | Demonstrated with earlier test builds | Desktop to Android and Android to Desktop messages exchanged |

The app uses Expo SDK 58, React Native 0.88, the New Architecture, and a custom Expo module that loads the shared Rust crypto library built for Android.

---

### Architecture

```mermaid
flowchart LR
    UI["React Native screens"] --> V["VaultManager"]
    UI --> MT["MailTransport"]
    UI --> CB["CryptoBridge"]
    V --> SS["expo-secure-store"]
    MT --> G["Gmail REST API"]
    MT --> D["QuMail Cloud Directory"]
    CB --> JNI["CryptoBridgeModule Kotlin"]
    JNI --> SO["libqumail_crypto.so"]
    SO --> PQ["ML-KEM-768 plus X25519 and ML-DSA-65 plus Ed25519"]
```

| Path | Responsibility |
|---|---|
| `App.tsx` | Application shell, folders, compose, reading pane, lock state |
| [CryptoBridge.ts](src/bridge/CryptoBridge.ts) | Typed wrapper over the native module |
| [VaultManager.ts](src/bridge/VaultManager.ts) | Identity initialization, SecureStore, biometric and PIN gates |
| [MailTransport.ts](src/bridge/MailTransport.ts) | Google OAuth, Gmail REST, directory enrollment, PQ and WebLink send |
| [modules/android-bridge](modules/android-bridge) | Kotlin module plus JNI declarations |
| `src/components` and `src/screens` | UI components and screens |

The cryptographic format matches the Desktop profile: an OpenPGP v6 certificate with hybrid signing and encryption, AES-256-GCM payloads, and ML-DSA directory proof.

---

### Setup

Prerequisites: Node.js, Android Studio, Android SDK, and a device or emulator. Admins also need a group server address, matching Android client, signing key and physical phone for verification.

```powershell
npm install
```

```powershell
npx expo-doctor
```

```powershell
npx expo run:android  # Development only
```

The native crypto module requires a development build. Expo Go cannot load `libqumail_crypto.so`.

Run the type checker before submitting changes.

```powershell
npx tsc --noEmit
```

Run `node --test tests/*.test.mjs` for the Android tests.

---

### Configuration

| Setting | Location | Notes |
|---|---|---|
| Directory endpoint | [MailTransport.ts](src/bridge/MailTransport.ts) | Set EXPO_PUBLIC_DIRECTORY_URL to your own HTTPS directory origin before building. Do not distribute without both group settings. |
| Google OAuth client | [app.json](app.json) scheme and build environment | Set EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID. Confirm the browser returns to the installed app. |
| Android preview package | `com.qumail.test` | Register this package and its actual signer. |
| Native crypto library | [modules/android-bridge](modules/android-bridge) | Built from the Desktop Rust crypto core. |

Do not commit OAuth secrets or directory secrets. The app uses public client identifiers only.

---

### Security Posture

Implemented:

- Secret certificate stored through SecureStore.
- Biometric or PIN app unlock.
- Native key operations through JNI. The secret certificate does not need to be used in JavaScript for every operation.
- Directory enrollment bound to a Google identity and an ML-DSA proof of possession.
- PQ signature verification on receive.

Recorded gaps for future work:

- WebLink keys currently use `Math.random()`. Replace with `expo-crypto` or a native CSPRNG call.
- Received sender certificates are not pinned locally. A compromised directory could present a different sender certificate.
- The PIN is stored in a reversible encoding and is a UI gate, not a cryptographic control.
- Bridge fallbacks can return synthetic success when the native module is unavailable.
Gmail only at launch. Outlook and other providers are planned.

Full details and priorities are in the Desktop repository's development register: `../QuMail/docs/DEVELOPMENT_TRACKING.md`.

---

### Known Limitations

- This group-specific companion has fewer features than Windows.
Gmail only at launch. Outlook and other providers are planned.
- PQ sends are capped at four recipient certificates by the shared crypto format.
- iOS is untested.
- No directory is configured by default.
- No QKD protection. The hardware demonstration is a separate Desktop-side project.
- The app has no automated test or CI pipeline yet.

These limitations are acceptable for the 1.0 demonstration and are tracked for the next iteration.

---

### Project Status

This optional companion has fewer features than Windows. Demonstrations used specific test versions.

It is not production software.

---

### Related Documentation

| Document | Location |
|---|---|
| QuMail project overview | `../QuMail/README.md` |
| Architecture reference | `../QuMail/docs/ARCHITECTURE.md` |
| Codebase audit | `../QuMail/INTERNAL_REVIEW.md` |
| Development tracking register | `../QuMail/docs/DEVELOPMENT_TRACKING.md` |
| Firmware demonstration report | `../QuMail/firmware/QuMail_TRNG_ESP32/QuMail TRNG Demo Report.md` |
| License | [AGPL-3.0](../LICENSE) |

## Build the JNI libraries (unverified)

On Windows install Rust, Android SDK and NDK 27.1.12297006. Start at the repository root. Copy [config.toml.example](../QuMail/native/unified_crypto/.cargo/config.toml.example) to the adjacent `config.toml`. Replace the SDK placeholder and check the API 24 clang and LLVM paths. Cargo reads the file when invoked from the crate directory.

```powershell
rustup target add aarch64-linux-android x86_64-linux-android
$jni = Join-Path $PWD 'QuMail_App/modules/android-bridge/android/src/main/jniLibs'
$targets = @{'aarch64-linux-android'='arm64-v8a'; 'x86_64-linux-android'='x86_64'}
Push-Location QuMail/native/unified_crypto
$previous = $env:RUSTFLAGS
try {
  $env:RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=/home/USER --remap-path-prefix=$PWD=/src/qumail -C link-arg=-Wl,-z,max-page-size=16384"
  foreach ($target in $targets.Keys) {
    cargo build --release --locked --target $target
    if ($LASTEXITCODE) { throw "Build failed for $target" }
    $dest = Join-Path $jni $targets[$target]
    New-Item -ItemType Directory -Force $dest | Out-Null
    Copy-Item "target/$target/release/libqumail_crypto.so" $dest
  }
} finally {
  $env:RUSTFLAGS = $previous
  Pop-Location
}
```

Use paths without spaces in the flags. Remap any external Cargo or toolchain directories too. Check both binaries for local paths before distribution. The flags retain 16 KiB alignment because `RUSTFLAGS` overrides target flags. [The test staging script](../QuMail/tools/build_android_test.py) expects the generated Android project and the module's JNI files. Set `EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID` for that separate step.

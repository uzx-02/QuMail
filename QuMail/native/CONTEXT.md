# Rust providers

[Change map](../../CONTEXT.md) · [Desktop guidance](../AGENTS.md)

Windows calls executables through private pipes. Android calls a library through JNI.
The targets share protocol requirements but compile different provider sources.

## Windows

- [provider_resolver.py](../core/provider_resolver.py) locates the binaries. [build_providers.ps1](../tools/build_providers.ps1) builds them.
- [crypto_provider main](crypto_provider/src/main.rs) includes [vault_provider provider.rs](vault_provider/src/provider.rs). Changes there also reach [vault_provider main](vault_provider/src/main.rs).
- Match operation names and payloads with the [envelope caller](../core/crypto_envelope/provider.py) and [vault caller](../core/vault/provider.py).

### Windows build prerequisites

Use x64 Windows, PowerShell 7, Python 3.12 with the locked requirements, Rust stable MSVC via rustup, Visual Studio C++ Build Tools with Windows SDK, LLVM and Conda. Cargo needs registry access on first build. Run from QuMail in a fresh shell without provider path overrides. Install LLVM with `winget install LLVM.LLVM` and restart the shell.
```powershell
conda create -n qm-build --override-channels -c defaults openssl=3.5.9=hbb43b14_0
conda activate qm-build
$env:OPENSSL_DIR = Join-Path $env:CONDA_PREFIX 'Library'
$env:LIBCLANG_PATH = Join-Path $env:ProgramFiles 'LLVM\bin'
pwsh -NoProfile -File tools/build_providers.ps1
python main.py --dev --check-provider
```

The build pins the OpenSSL import libraries and DLLs or accepts the original audited static library. Distribute the generated bin directory together. The manifest checks file consistency. Verify publisher identity separately.

## Android

- [unified_crypto lib.rs](unified_crypto/src/lib.rs) exposes its own [provider](unified_crypto/src/provider.rs) and [JNI exports](unified_crypto/src/jni.rs).
- Trace `Java_com_qumail_CryptoBridgeNative_nativeSealMessage` and its open counterpart to the [Kotlin declarations and packaged ABIs](../../QuMail_App/modules/android-bridge/CONTEXT.md).
- Windows builds leave the Android libraries unchanged. A host Cargo test cannot establish which code is installed on a device.

## Compatibility checks

For packet changes inspect both providers, [RFC tests](../tests/test_rfc9980_compliance.py) and [desktop roundtrips](../tests/test_cryptographic_roundtrip.py).
A pipe-only change affects Python callers without changing JNI. A wire change also needs a send/open check in both directions on Android and Windows.

Copy [the NDK example](unified_crypto/.cargo/config.toml.example) to `unified_crypto/.cargo/config.toml` locally and replace the SDK placeholder. Follow the [Android build notes](../../QuMail_App/README.md#build-the-jni-libraries-unverified).

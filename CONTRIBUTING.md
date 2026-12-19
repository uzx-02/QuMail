# Contributing to QuMail

## Build prerequisites

Use Windows x64, Python 3.12, Node.js with TypeScript stripping (tested with Node 25), npm and Rust MSVC. Follow the [native prerequisites](QuMail/native/CONTEXT.md) for OpenSSL and LLVM. The [Android guide](QuMail_App/README.md#build-the-jni-libraries-unverified) covers JNI packaging.

From `QuMail`, install `packaging/requirements-dev.lock` in a virtual environment with hash checking. Build both Rust providers using their lockfiles. Point `QUMAIL_CRYPTO_PROVIDER_PATH` and `QUMAIL_VAULT_PROVIDER_PATH` at the corresponding executables. Run `npm ci` in each JavaScript project, including the Worker before mail-sync tests.

## Local checks

Run commands in the listed directories. For Python, set `TEMP` and `TMP` to a writable `C:\Temp` and use an empty `QUMAIL_DATA_DIR`.

| Directory | Command |
| --- | --- |
| `QuMail` | `python -m pytest -q` |
| `QuMail` | `node --test tests/android_mail_sync.test.cjs` |
| `QuMail/cloud_directory` | `npx tsc --noEmit` and `node --test attachment.test.cjs` |
| `QuMail/frontend` | `npx tsc --noEmit` |
| `QuMail_App` | `npx tsc --noEmit`, `node --test tests/*.test.mjs` and `npx expo lint` |
| `QuMail/native/crypto_provider` and `QuMail/native/vault_provider` | `cargo test --locked` |

[GitHub CI](.github/workflows/m1.yml) is unverified. Local tests used installed native providers.

## Pull requests

Describe the behavior change and include regression tests. Keep assertions intact and report passing test results. Exclude credentials, local paths, deployment IDs, generated binaries and real messages. Use [private reporting](SECURITY.md) for vulnerabilities.

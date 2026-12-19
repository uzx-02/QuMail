# QuMail routing

Start with the [change-impact table](CONTEXT.md) for work spanning platforms.
Follow the existing guidance for each affected tree.

| Task | Instructions | Start here |
| --- | --- | --- |
| Windows desktop or React UI | [Desktop](QuMail/AGENTS.md) | [Launcher](QuMail/main.py) and [frontend](QuMail/frontend/src/) |
| Protected mail or Windows providers | [Desktop](QuMail/AGENTS.md) | [Envelope](QuMail/core/crypto_envelope/CONTEXT.md) and [Rust](QuMail/native/CONTEXT.md) |
| Directory, device sessions or WebLinks | [Desktop](QuMail/AGENTS.md) | [Worker](QuMail/cloud_directory/CONTEXT.md) |
| Expo mail, vault or sync | [Android](QuMail_App/AGENTS.md) | [TypeScript bridge](QuMail_App/src/bridge/CONTEXT.md) |
| Android native crypto | [Android](QuMail_App/AGENTS.md) and [Rust tree](QuMail/AGENTS.md) | [Kotlin bridge](QuMail_App/modules/android-bridge/CONTEXT.md) and [Rust](QuMail/native/CONTEXT.md) |

## Checks by working directory

| Directory | PowerShell command | Result |
| --- | --- | --- |
| `QuMail` | `python main.py --dev --check-provider` | verified |
| `QuMail` with the project Python environment and local providers | `python -m pytest -q` | unverified |
| `QuMail` | `node --test tests/android_mail_sync.test.cjs` | unverified |
| `QuMail/frontend` | `.\node_modules\.bin\tsc.cmd --noEmit` | verified |
| `QuMail/cloud_directory` | `.\node_modules\.bin\tsc.cmd --noEmit` | verified |
| `QuMail/cloud_directory` | `node --test attachment.test.cjs` | unverified |
| `QuMail/native/unified_crypto` | `cargo test --locked` | verified on Windows host |
| `QuMail/native/crypto_provider` | `cargo test --locked` | unverified |
| `QuMail/native/vault_provider` | `cargo test --locked` | unverified |
| `QuMail_App` | `.\node_modules\.bin\tsc.cmd --noEmit` | verified |
| `QuMail_App` | `node --test tests/*.test.mjs` | verified |
| `QuMail_App` | `.\node_modules\.bin\expo.cmd lint` | unverified |

# Work on QuMail

Start at the [project map](../../CONTEXT.md) and [task list](../../AGENTS.md). Windows uses [Python and Rust](../../QuMail/AGENTS.md). The [Worker](../../QuMail/cloud_directory/CONTEXT.md) runs the group address book. [Android](../../QuMail_App/AGENTS.md) connects the [mail code](../../QuMail_App/src/bridge/CONTEXT.md) to [native code](../../QuMail_App/modules/android-bridge/CONTEXT.md).

## Prepare Windows

1. Use PowerShell 7, Git, Python 3.12, Node with npm, stable Rust with the MSVC toolchain, Visual Studio C++ Build Tools and Windows SDK. Install Edge WebView2 for the desktop window (unverified). A complete installation on a new PC is (unverified).
2. Follow [Windows build prerequisites](../../QuMail/native/CONTEXT.md). The tested configuration used LLVM's libclang.dll and Conda OpenSSL 3.5.9 build hbb43b14_0. Set OPENSSL_DIR to the environment's Library folder and LIBCLANG_PATH to LLVM's bin folder. The build checks the library fingerprints. Do not substitute a newer version.
3. From the repository root run these commands. A virtual environment keeps Python packages separate. Install the Worker packages before pytest because the attachment tests use them.

```powershell
Set-Location QuMail
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r packaging/requirements-dev.lock
npm.cmd --prefix cloud_directory ci
npm.cmd --prefix frontend ci
npm.cmd --prefix ../QuMail_App ci
pwsh -NoProfile -File tools/build_providers.ps1
.\.venv\Scripts\python.exe main.py --dev --check-provider
```

Stop on failure. Both providers must show OK. To open the app run `.\.venv\Scripts\python.exe main.py --dev` (unverified). Use the [group guide](../group-admin/README.md) for real accounts.

## Test from QuMail

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/android_mail_sync.test.cjs
foreach ($crate in 'crypto_provider','vault_provider','unified_crypto') {
  cargo test --locked --manifest-path "native/$crate/Cargo.toml"
}
Push-Location cloud_directory
node --test *.test.cjs
.\node_modules\.bin\tsc.cmd --noEmit
Pop-Location
Push-Location frontend
.\node_modules\.bin\tsc.cmd --noEmit
.\node_modules\.bin\tsc.cmd --noEmit -p tsconfig.node.json
Pop-Location
Push-Location ../QuMail_App
node --test tests/*.test.mjs
.\node_modules\.bin\tsc.cmd --noEmit
.\node_modules\.bin\expo.cmd lint
Pop-Location
```

The Rust host test for unified_crypto has no test cases. It cannot verify an installed Android build (unverified).

## Before proposing a change

1. Explain the problem, the change and how you tested it. Include failures and checks you could not run.
2. Review every changed file. Leave credentials, personal paths, real mail, local databases and scanner output out of Git.
3. Update guides and check links. Keep existing assertions. See [security evidence](../security/README.md).
4. Use [private vulnerability reporting](../../SECURITY.md) for security issues. Never attach a working mailbox or a secret.

## Monthly Rust dependency review

Dependabot failed its lockfile validation for getrandom 0.4.3 to 0.4.4 even though Cargo resolved that update in all three crates. The Cargo bot is removed. The Cargo audit and OSV checks remain required.

Once a month, on a review branch, run `cargo update` then `cargo audit` in each of `QuMail/native/crypto_provider`, `QuMail/native/vault_provider` and `QuMail/native/unified_crypto`. Review every lockfile diff and audit result. Run `cargo test --locked` in each crate and rebuild the Windows providers.

From `QuMail`, run `python -m pytest -q tests/test_rfc9980_compliance.py`. Repeat the external rPGP interop experiment in both directions, comparing exact plaintext and verifying signatures. The experiment harness is not bundled. Record the versions and results before merging.

## Regenerate Python locks

Run these commands from `QuMail` with Python 3.12 and uv 0.11.15. Edit the inputs under `packaging` first. Compile runtime first so the development lock uses the same runtime versions.

```powershell
uv pip compile packaging/requirements.in --python-version 3.12 --universal --generate-hashes --output-file packaging/requirements-runtime.lock
uv pip compile packaging/requirements-dev.in --python-version 3.12 --universal --generate-hashes --constraint packaging/requirements-runtime.lock --output-file packaging/requirements-dev.lock
```

The repository stores these two locks with CRLF endings. Normalize the generated files before reviewing the diff with this command from the same directory.

```powershell
python -c "from pathlib import Path; [p.write_bytes(p.read_text(encoding='utf-8').replace(chr(10),chr(13)+chr(10)).encode()) for p in map(Path, ['packaging/requirements-runtime.lock','packaging/requirements-dev.lock'])]"
```

Review the pinned versions and hashes, then install with the hashed development lock as described above. Dependabot watches the packaging directory for input changes. Regenerate and commit the applicable locks with each input change.

## Windows first-run guide

Edit [the English catalog](../../QuMail/frontend/src/lib/firstRun.en.json) and regenerate the marked guide sections from the repository root with `python tools/generate_first_run_docs.py`. Run `python tools/generate_first_run_docs.py --check` to check for drift. The browser destinations are fixed in [setup_bridge.py](../../QuMail/core/setup_bridge.py). Keep real credentials and invitations out of examples and test output.

From QuMail/frontend after npm ci, run `node --test tests/first-run.test.mjs` with Chrome or Edge installed. Set CHROME_BIN to the executable if needed. This exercises React with a simulated bridge. Review Google consent in a separate live test.

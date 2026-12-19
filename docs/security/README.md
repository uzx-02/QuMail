# Security evidence

- [Security policy and limitations](../../SECURITY.md)
- [Network destinations and privacy](../NETWORK_CALLS.md)
- [Dependency scan results and repeatable commands](SCAN_REPORT.md)
- [Generate software inventories](SBOM.md)

Local results describe a specific checkout. GitHub Actions results require a run on GitHub.

## Monthly Rust dependency review

Dependabot failed its lockfile validation for getrandom 0.4.3 to 0.4.4 even though Cargo resolved that update in all three crates. The Cargo bot is removed. The Cargo audit and OSV checks remain required.

Once a month, on a review branch, run `cargo update` then `cargo audit` in each of `QuMail/native/crypto_provider`, `QuMail/native/vault_provider` and `QuMail/native/unified_crypto`. Review every lockfile diff and audit result. Run `cargo test --locked` in each crate and rebuild the Windows providers.

From `QuMail`, run `python -m pytest -q tests/test_rfc9980_compliance.py`. Repeat the external rPGP interop experiment in both directions, comparing exact plaintext and verifying signatures. The experiment harness is not bundled. Record the versions and results before merging.

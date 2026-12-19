# ESP32 disposable provider trial

Run from the repository root on Windows using the project Python environment, Cargo with the pinned dependencies cached, and PowerShell 7. Close other serial readers before selecting a port.

    .\.venv\Scripts\python research\validation\esp32_provider_trial\run.py COM5

Omit the port to repeat the experiment with the recorded ESP32 sample. A live run requires the firmware handshake and exactly 32 bytes. A serial error fails the live run.

The runner verifies the Sequoia 2.4.1 crate checksum, patches an extracted copy of its Rust backend in a temporary directory and builds a separate executable using QuMail's unified provider source. The stock side uses the repository's prebuilt vault and crypto executables over anonymous pipes. All identities are disposable. The normal exit path removes the temporary build.

For the controlled comparison, a fresh 32-byte OS random key and the board sample feed HMAC-SHA-256 with counter-separated input blocks. The test repeats generation with identical inputs and then flips one sample bit while holding the OS contribution fixed. It compares raw public components for the primary, signing and transport keys. The test also exchanges signed encrypted messages in both directions and checks the recovered bytes. Randomness for ephemeral X25519 encryption keys still comes from the operating system.

This is an experimental seed-input interface for disposable keys. The component comparison measures input dependence. It does not measure how much unpredictable entropy the circuit contributes. The trial uses the Rust backend on one side and the stock desktop OpenSSL backend on the other.

## Observed results

The recorded fixture and a fresh 32-byte sample from the firmware handshake on COM5 each passed six raw public-component comparisons and both signed message exchanges. For the live run the serial helper completed before compilation and piped its sample to the runner:

    pwsh -NoProfile -File research/validation/esp32_provider_trial/read_board.ps1 COM5 | .\.venv\Scripts\python research/validation/esp32_provider_trial/run.py --board-stdin

The repository stock binaries matched the SHA-256 values in bin/manifest.json. The tests used their generate, seal and open pipe operations without opening a user vault.

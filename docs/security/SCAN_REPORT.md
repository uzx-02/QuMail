# Dependency security check — 2026-12-19

Automated scans are not an independent audit. They compare package versions with known reports. They cannot prove that a release is safe or that a particular binary includes a fix.

We checked the eight active lockfiles on Windows with Python 3.12 and Node 25.9.0. The baseline is `5abc9c1`. The updated locks are at `b7e9d29`. The historical blocked provider input is not an installable lock. We did not upload mail or contact data.

| Tool and unit | Before | After |
| --- | ---: | ---: |
| npm audit 11.14.1, Android affected packages | 10 | 7 |
| npm audit, Worker | 8 | 0 |
| npm audit, desktop frontend | 0 | 0 |
| cargo-audit 0.23.0, crypto provider vulnerabilities | 10 | 0 |
| cargo-audit, vault provider | 10 | 0 |
| cargo-audit, Android Rust library | 13 | 2 |
| pip-audit 2.10.1, development findings | 4 | 0 |
| pip-audit, runtime | 0 | 0 |
| OSV-Scanner 2.7.0, distinct advisory IDs | 55 | 8 |

Do not add the columns across tools. npm includes affected parent packages. The Python report listed PYSEC-2026-1845 twice, giving three distinct IDs. OSV counts IDs across all files, including aliases. Cargo also reported one maintenance warning and four withdrawn versions per crate before the refresh, none after.

## Remaining reports

The Android Rust and SVG dependencies are present at runtime. Reachability below refers to the current mail and UI paths. Upgrade the affected dependencies through their parent projects as soon as compatible releases are available. Recheck before shipping Android.

| ID | Package | Exposure and next action |
| --- | --- | --- |
| [RUSTSEC-2026-0387](https://rustsec.org/advisories/RUSTSEC-2026-0387.html) | crypto-bigint 0.5.5 | Runtime via Sequoia's Rust backend, elliptic-curve and cx448. QuMail uses X25519 and Ed25519 hybrids, not the affected legacy curves for its own keys. External certificate processing remains a review point. Update when the backend supports the corrected dependency. |
| [RUSTSEC-2023-0071](https://rustsec.org/advisories/RUSTSEC-2023-0071.html), [GHSA-c38w-74pg-36hr](https://github.com/advisories/GHSA-c38w-74pg-36hr) | rsa 0.9.10 | Runtime through Sequoia. QuMail's packet checks require ML-KEM plus X25519 and its generated secret keys do not perform RSA decryption. Update when Sequoia's Rust backend drops 0.9. |
| [GHSA-2xp8-p559-r942](https://github.com/advisories/GHSA-2xp8-p559-r942) | css-what 6.2.2 | Runtime dependency of react-native-svg. The app uses bundled icons and does not pass email selectors to this parser. Update with css-select and react-native-svg. |
| [GHSA-4x64-245j-54h4](https://github.com/advisories/GHSA-4x64-245j-54h4) | css-what | No incoming CSS is serialized into icon styles. Same SVG update. |
| [GHSA-9j36-46c5-8qff](https://github.com/advisories/GHSA-9j36-46c5-8qff) | css-what | No sender-supplied selector trees are serialized. Same SVG update. |
| [GHSA-c859-jr93-m5j4](https://github.com/advisories/GHSA-c859-jr93-m5j4) | minimatch 10.2.6 | Build time. Expo fingerprinting processes project paths, not mail. Move to a compatible patched Expo dependency when available. |
| [GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249) | minimatch | Build time. A hostile project glob could disrupt tooling. Same Expo update. |

The other npm parents are css-select, react-native-svg, lucide-react-native, @expo/fingerprint and expo. npm proposed downgrading Expo from 58 to 52. No forced downgrade or unsupported major override was applied.

## What changed and what receives mail

- **Runtime.** Sequoia 2.4.1 → 2.6.0. Desktop `native/crypto_provider/src/main.rs` and Android `native/unified_crypto/src/provider.rs` process untrusted armored mail with the tolerant reader and decryptor. [RUSTSEC-2026-0610](https://rustsec.org/advisories/RUSTSEC-2026-0610.html) and 0611 apply to this parser. Both platforms parse sender certificates with `Cert::from_bytes` and verify signatures, so treat 0615 as relevant. Desktop vault inspection also reads imported certificates. DSA and RSA reports 0609 and 0612 concern legacy algorithms outside the supported mail profile. The 0613 passphrase derivation and 0614 display issues concern key import or display, not ordinary message decryption. The shared dependency was updated for all seven. Android's curve25519-dalek moved to 5.1.0 for RUSTSEC-2026-0620.
- **Runtime.** serde_json 1.0.151 → 1.0.157. The two Windows provider entry points deserialize locally constructed pipe JSON into `Value` with `from_slice`. Network message bytes are numeric arrays inside that request. Mail does not control the JSON nesting. Treat [RUSTSEC-2026-0650](https://rustsec.org/advisories/RUSTSEC-2026-0650.html) as relevant to the local input boundary. No use of RawValue map decoding (0649) or boolean map keys (0659) was found there. Android uses JNI byte arrays. All three locks were updated.
- **Build time.** Android cross-spawn, terser and node-forge findings concerned tool execution, bundling and development certificates. Worker esbuild and sharp findings concerned build tools. **Development only.** Wrangler's local emulator used busboy, undici, ws and zod. These npm packages are outside the deployed Worker entry point. Wrangler 3 → 4 required the Miniflare configuration adapter.
- **Development only.** pytest 8 → 9.0.3 and opentelemetry-api 1.45.0 → 1.46.2 resolve the Python findings. Neither was in the runtime lock. The chrono maintenance notice disappeared when the Rust locks changed.

The five RFC 9980 tests passed. A separate local rPGP 0.22.1 experiment verified exact plaintext and signatures in both directions with the updated Windows providers. This did not rebuild or test an installed Android library. Existing binaries need a rebuild.

## Repeat the scans

From the Git root in PowerShell 7, run these commands on each revision with the versions above. Use a different output directory for each run. Findings produce nonzero exits. Check stderr and confirm all eight OSV inputs were read. Advisory databases change over time.

```powershell
$out = Join-Path C:\Temp ("QuMail-scan-" + (git rev-parse --short HEAD))
New-Item -ItemType Directory -Force $out | Out-Null
$locks = @()
foreach ($dir in 'QuMail_App','QuMail/cloud_directory','QuMail/frontend') {
    $name = Split-Path -Leaf $dir
    npm.cmd --prefix $dir audit --json > "$out/$name.json" 2> "$out/$name.err"
    $locks += @('-L', "$dir/package-lock.json")
}
foreach ($name in 'crypto_provider','vault_provider','unified_crypto') {
    $file = "QuMail/native/$name/Cargo.lock"
    cargo audit --file $file --json > "$out/$name.json" 2> "$out/$name.err"
    $locks += @('-L', $file)
}
foreach ($name in 'dev','runtime') {
    $file = "QuMail/packaging/requirements-$name.lock"
    pip-audit -r $file --require-hashes --format json --output "$out/$name.json" 2> "$out/$name.err"
    $locks += @('-L', "requirements.txt:$file")
}
osv-scanner scan source @locks --format json > "$out/osv.json" 2> "$out/osv.err"
$report = Get-Content -Raw "$out/osv.json" | ConvertFrom-Json
($report.results.packages.vulnerabilities.id | Sort-Object -Unique).Count
```

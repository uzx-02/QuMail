# QuMail Technical Proof & Evaluation Report

Windows desktop • Offline provider and MIME evaluation • 2026-12-11T09:18:12.227455+05:30

Freshly generated identities exchanged a signed, encrypted MIME body through the installed desktop providers. The evaluation covers replay classification, authenticated attachment positions and a physical entropy sample.

## 1 · Packet and directory evidence

A disposable sender sealed a 1 KiB body for a separately generated recipient, and the recipient opened the exported MIME envelope. A Python packet reader inspected the resulting bytes independently of the provider. The capture records both executable hashes and the host runtime.

| Object | Observed bytes or field | Interpretation |
| --- | --- | --- |
| Recipient key packet | Tag 1, offset 0, body 1197 B, version 06, algorithm 23 hex | v6 PKESK, ML-KEM-768 + X25519 |
| Encrypted body | Tag 18, offset 1200, prefix 02 09 03 06 | SEIPD v2, AES-256, GCM, chunk-size octet 6 |
| Sender certificate | v6 signing subkey algorithm 1e hex | ML-DSA-65 + Ed25519 |
| Message signature | Native open verified and recovered matching bytes | Provider verified the composite signature. The independent dump inspected the public certificate and encrypted packets only. |
| Mail transport | multipart/encrypted, Subject = Encrypted message | Outer MIME exposed the placeholder while carrying the protected body. |

The legacy packet parser in the installed GnuPG 2.4.9 recognized the outer tags but reported unknown versions for the v6 recipient packet and v2 encrypted body. QuMail embeds Sequoia OpenPGP for its RFC 9580 v6 profile and the hybrid algorithm IDs 0x23 and 0x1e. This run verifies the observed profile; it does not certify full standards compliance.

Executing the directory schema in memory exposed a public_key_bundle column and no dedicated private-key or message-key column. The local D1 state contained zero tables, so this run provides schema evidence only. The contents of public-key JSON in a populated deployment remain unverified.

## 2 · Receiver and input-boundary tests

| Test | Seconds¹ | Observation |
| --- | --- | --- |
| test_replay_classification | 1.243 | PASS |
| test_ciphertext_bit | 0.316 | PASS |
| test_other_signer | 0.185 | PASS |
| test_seal_bounds[5-64] | 0.070 | PASS |
| test_seal_bounds[1-65537] | 0.057 | PASS |
| test_chunk_tag_and_fragment | 0.006 | PASS |
| test_client_weblink_attachment_uploads_ciphertext_only | 0.054 | PASS |

Full pytest evaluation: 151 collected, 8 failures, 0 errors, 0 skipped. The table reports the targeted checks.

The separate pre-change checkpoint run had 11 failing cases. Of the 8 failing cases in the updated run, 0 were new by test name. The checkpoint used a temporary source export and the installed provider binaries.

¹ JUnit case times include attributed fixture work. Exact executable assertions are in tests/test_proof_adversarial.py and its imported desktop replay test.

Ciphertext integrity protects the body against modification. A single changed bit inside the encrypted packet produced a provider failure and no plaintext return value at the API boundary.

Sender authentication requires the expected signing certificate. Opening the same valid envelope with another public signer certificate returned a provider failure.

Replay Detection & Classification: PASS (duplicate transport delivery flagged while preserving inbox readability). Opening identical signed bytes twice returned FRESH and then DUPLICATE, and both reads returned the original body.

Recipient and size limits bound requests to the sealing service. Five recipient entries and a 65,537-byte input each produced a handled provider failure; these boundary checks did not measure peak memory or exercise inbound load.

The desktop provider caps protected inner MIME at 64 KiB and recipient certificates at four. These implementation limits bound processing and keep SMTP-carried envelopes small; SMTP itself does not impose these limits. Selecting WebLink routes up to 30 MiB of attachments through the chunk uploader. Automatic size-based switching was not established.

New WebLinks authenticate the UTF-8 link ID, attachment ID and decimal chunk index, separated by colons. Changing the tag or only the index raised InvalidTag. The fragment key recovered the original bytes and its raw, hex and Base64 forms were absent from captured API arguments. A WebCrypto check of the viewer function recovered both legacy and bound fixtures and rejected an incorrect index. Publish the compatible viewer before distributing clients that create bound attachments.

Android now obtains the WebLink key and OTP salt from Expo Crypto’s asynchronous secure random-byte API. Both Android and Worker TypeScript checks passed. Android device execution was outside this run.

## 3 · Latency, size and end-to-end integrity

Each size used 20 sequential iterations on one Windows host with a single recipient and no archive key. Elapsed time includes Python encoding, subprocess startup and native work. Seal and open timings exclude MIME processing. P95 is the nineteenth ordered observation. Key generation ran once per iteration and is independent of payload size.

| Operation | Mean ms | P95 ms | Min ms | Max ms |
| --- | --- | --- | --- | --- |
| Generate | 59.24 | 63.08 | 56.77 | 65.65 |
| seal · 1 KiB | 59.26 | 63.08 | 56.97 | 63.63 |
| open · 1 KiB | 56.97 | 60.85 | 54.89 | 61.07 |
| seal · 10 KiB | 63.59 | 67.74 | 61.01 | 67.89 |
| open · 10 KiB | 60.73 | 62.96 | 58.63 | 65.50 |
| seal · 45 KiB | 79.85 | 82.87 | 76.62 | 83.22 |
| open · 45 KiB | 76.40 | 78.55 | 74.09 | 79.93 |

For identical ASCII bodies, the staged sizes show the cost of MIME, recipient and signature packets, and ASCII armor. Growth is relative to original body bytes. The wire column measures the serialized email before SMTP or Gmail transport.

| Body B | Stage | Mean B | P95 B | Min B | Max B | Growth |
| --- | --- | --- | --- | --- | --- | --- |
| 1024 | inner | 1938.00 | 1938.00 | 1938.00 | 1938.00 | 89.26% |
| 1024 | armor | 9231.00 | 9231.00 | 9231.00 | 9231.00 | 801.46% |
| 1024 | wire | 10007.00 | 10007.00 | 10007.00 | 10007.00 | 877.25% |
| 10240 | inner | 14550.00 | 14550.00 | 14550.00 | 14550.00 | 42.09% |
| 10240 | armor | 26382.00 | 26382.00 | 26382.00 | 26382.00 | 157.64% |
| 10240 | wire | 27421.00 | 27421.00 | 27421.00 | 27421.00 | 167.78% |
| 46080 | inner | 63592.00 | 63592.00 | 63592.00 | 63592.00 | 38.00% |
| 46080 | armor | 93052.00 | 93052.00 | 93052.00 | 93052.00 | 101.94% |
| 46080 | wire | 95117.00 | 95117.00 | 95117.00 | 95117.00 | 106.42% |

| File B | Chunks | Ciphertext B | IV bytes | Crypto growth |
| --- | --- | --- | --- | --- |
| 1048576 | 2 | 1048608 | 24 | 0.00534% |
| 10485760 | 20 | 10486080 | 240 | 0.00534% |

The WebLink client encrypted fresh random file bytes and issued captured binary PUT requests. Ciphertext includes the GCM tags. IV bytes are counted in binary form and the figures exclude URL encoding, filename metadata, JSON, HTTP and TLS. These are cryptographic storage costs, not network throughput.

SHA-256 comparisons matched for 60 body round trips and 40 chunk-reassembled files. The raw observations retain both digests for each comparison.

## 4 · ESP32 entropy evidence

COM5 115200 8N1 TRNG_READY:ZENER_TRNG_ESP32 16384 bytes. The measurements describe this capture of the firmware output stream.

| Statistic | Measured value |
| --- | --- |
| Shannon entropy | 7.988006 bits/byte |
| Pearson chi-square (255 df) | 271.71875 |
| Mean byte | 127.675049 |
| Monte Carlo pi | 3.117949 |
| Absolute relative pi error | 0.7526% |

Byte frequencies use all 16,384 bytes and a uniform expected count of 64 per byte. Each of 2,730 nonoverlapping six-byte groups supplies two unsigned big-endian 24-bit coordinates in the unit square; 2,128 fell within the quarter-circle. These descriptive statistics cannot establish unpredictability or minimum entropy.

Sample SHA-256 83fea1c8dc6bd20dd39e7931904bb26d06465163a52ce27db0b6c3ee61c80f31

## 5 · Evidence and reproducibility

Run from the QuMail root with the project Python environment. The audit and benchmark use disposable identities and local provider executables. WebLink HTTP calls are captured in process.

```text
python research/validation/run_fresh_proof_benchmarks.py audit
python -m pytest tests/test_proof_adversarial.py --junitxml=research/validation/fresh_proof/tests.xml
python research/validation/run_fresh_proof_benchmarks.py bench
python research/validation/render_fresh_proof.py
```

[fresh-audit.txt](fresh-audit.txt)

[run_fresh_proof_benchmarks.py](run_fresh_proof_benchmarks.py)

[../../tests/test_proof_adversarial.py](../../tests/test_proof_adversarial.py)

[fresh_proof/message.eml](fresh_proof/message.eml)

[fresh_proof/message.pgp](fresh_proof/message.pgp)

[fresh_proof/sender.pgp](fresh_proof/sender.pgp)

[fresh_proof/recipient.pgp](fresh_proof/recipient.pgp)

[fresh_proof/gpg.txt](fresh_proof/gpg.txt)

[fresh_proof/schema.txt](fresh_proof/schema.txt)

[fresh_proof/pytest.txt](fresh_proof/pytest.txt)

[fresh_proof/tests.xml](fresh_proof/tests.xml)

[fresh_proof/full-suite.xml](fresh_proof/full-suite.xml)

[fresh_proof/samples.json](fresh_proof/samples.json)

[fresh_proof/esp32_sample.bin](fresh_proof/esp32_sample.bin)

[fresh_proof/esp32-source.txt](fresh_proof/esp32-source.txt)

[fresh_proof/ports.txt](fresh_proof/ports.txt)

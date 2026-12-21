# QuMail

QuMail protects email before it leaves your device.<br>
Use your existing Gmail account on Windows.<br>
**Windows first. Android needs an admin-built APK for now.**<br>
Your recipient opens the message and checks who signed it.

**Research preview** for small groups testing with non-sensitive messages. Gmail only at launch.

PQ Mail protects message content. Your provider still sees who writes to whom and when. Recipients need QuMail or a compatible OpenPGP client. OpenPGP is a format for signed, encrypted mail. Most other apps have not been tested (unverified). WebLink offers a browser option.

[Member guide](docs/member/README.md) · [Group admin guide](docs/group-admin/README.md) · [Contributor guide](docs/contributor/README.md)

## License

Copyright (C) 2026 uzx-02

QuMail is licensed under the [GNU Affero General Public License version 3](LICENSE) (AGPL-3.0). Third-party components retain their respective terms. See the [dependency license inventory](DEPENDENCY_LICENSES.tsv) and [third-party notices](THIRD_PARTY_NOTICES.md).

## Security

This unaudited research prototype is unsuitable for sensitive communication. Read the [limitations and private reporting instructions](SECURITY.md).

## Roadmap

Outlook and other mail providers are planned. See the [roadmap](docs/ROADMAP.md).

## Technical background

QuMail is a Windows-first research preview for sending signed, encrypted Gmail messages. Windows ships without Google registration. [Join a group](docs/member/README.md) or [set up your own](docs/group-admin/README.md). The sender encrypts the message locally, the mail provider carries an OpenPGP/MIME envelope, and the recipient decrypts it and verifies the signature on their device. No mailbox migration or mail-server modification is required.

**Project status** — Development of the 1.0 prototype has concluded. The published source uses the isolated **QuMail Test** configuration. Earlier Android packages were local test builds. Ask your group admin whether a custom build is available. Keep existing profiles until you have verified access to older encrypted messages. Installing another build does not transfer private keys.

## Sending a message

| Mode | What the recipient needs | How it works |
| --- | --- | --- |
| PQ Mail | An enrolled QuMail device | The sender looks up active device certificates and seals the message for those keys. A missing recipient key stops the send. |
| WebLink | A browser and the invitation link | The browser retrieves ciphertext and decrypts it using a secret in the URL fragment. Treat the full link as sensitive. |
| Standard | An email account | The mail provider delivers ordinary email without QuMail payload encryption. |

PQ Mail uses ML-KEM-768 + X25519 for key establishment, ML-DSA-65 + Ed25519 for signatures, and AES-256-GCM for message content. The experimental OpenPGP v6 profile has been demonstrated between QuMail clients. Third-party interoperability and production security remain (unverified).

## Clients and infrastructure

- [Windows desktop](QuMail/README.md) supports Gmail OAuth, SMTP submission, IMAP retrieval, optional Gmail History sync, and an encrypted local cache.
- The optional [custom Android build](QuMail_App/README.md) uses the Gmail API and a native Rust bridge. Refresh, replies and delayed sending depend on a working group build.
- [Directory and WebLink service](QuMail/cloud_directory/) uses a Cloudflare Worker and D1 for device enrollment, public-key discovery, and encrypted WebLink storage.

Mail providers can still observe routing addresses, timing, and approximate message sizes. Mailbox filtering limits what the client retrieves while OAuth permissions remain broad. Both clients rely on the directory for key discovery.

## Evidence

The [technical proof report](QuMail/research/validation/PROOF_REPORT.md) records matching SHA-256 digests for 60 message-body round trips and 40 reconstructed WebLink files. These were local tests. The [cross-device notes](QuMail/docs/android-usability-test.md) describe separate Windows–Android delivery checks with the test apps.

See the [architecture](QuMail/docs/ARCHITECTURE.md), [mailbox privacy checks](QuMail/docs/private-mailbox-test.md), and [Gmail History behavior](QuMail/docs/gmail-history-test.md) for implementation details. The ESP32 experiment is separate from application key generation, which uses operating-system randomness.

## Build from source

See [CONTRIBUTING.md](CONTRIBUTING.md) for prerequisites and local checks, [Windows providers](QuMail/native/CONTEXT.md) for the native toolchain and [Advanced Android build for group admins](QuMail_App/README.md#build-the-jni-libraries-unverified) for the mobile build.

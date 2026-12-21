# Changelog

All notable changes to QuMail are documented here using the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format.

## [Unreleased]

- Windows now guides members and admins through group setup before signing in. Supply a private invitation, Desktop client file or both client details. Windows ships without a Google registration.
- Compare the invitation confirmation code independently before accepting a server. Manage one group per Windows profile in Settings → Group setup. Android requires a group-specific build.
- Web client files and incomplete Gmail permissions now block setup or sign-in with recovery guidance.

### Fixed

- Concurrent Windows profile checks now use separate temporary files, preventing intermittent "QuMail Test profile unavailable" errors.
- An idle serial port no longer counts as active TRNG hardware. The current reader must supply a sample that passes the health checks.
- Directory requests no longer retry outside the redirect policy. Model downloads reject insecure redirects, and proof reports use defusedxml.

### Changed

- CI runs on pushes to `main`, pull requests and manual requests. Weekly security scans continue. New runs cancel older runs of the same workflow on the same ref. Provider jobs have 25 minutes, the provider build step and desktop job each have 20, and JavaScript jobs and security scans each have 15.
- Rust dependencies now receive monthly manual review. Contributor instructions cover the review and Python lock regeneration.
- Windows CI builds and verifies both providers before running the full desktop suite on Python 3.12.
- Security checks distinguish reviewed lockfile advisories from new findings. Dependabot groups weekly minor and patch updates and leaves major and cryptographic upgrades for manual review.

### Added

- Desktop OpenPGP key discovery now offers an optional Web Key Directory lookup in Security settings. It is off by default because a lookup tells the recipient's domain which address was requested.
- Added dependency scan evidence, automated security checks and CycloneDX inventory tooling.

### Changed

- **Breaking** — Enrollment proofs now cover the complete advertised certificate. Deploy the updated desktop and Android clients together with the Worker. Older enrollment proofs are rejected.
- Windows installations now require pywin32. Both Python locks include it on Windows.
- Updated Sequoia, serde_json, Wrangler, pytest and transitive dependencies.

### Removed

- Removed automatic third-party avatar requests, remote font downloads and remote message images. Sender initials are generated locally.
- Android no longer sends Gmail access tokens to the directory. Google enrollment requires an ID token and rejects requests containing an access token. OAuth scopes are unchanged.

### Security

- New devices for pinned contacts require confirmation before encryption. If the directory cannot confirm saved devices, sending stops. Users can still choose Standard for an individual message.
- The Worker omits private delivery details from logs and permits mock codes only with an explicit development flag in development.
- Windows provider preflight rejects failed integrity and mitigation checks.

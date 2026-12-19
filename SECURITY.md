# Security

QuMail is an unaudited research prototype. Do not use it for sensitive communication.

## Reporting a vulnerability

Use **Security → Report a vulnerability** in the project's GitHub repository to submit a private report or email qumail.dev@proton.me. Include the affected version, platform, steps to reproduce with synthetic data, expected behavior and observed impact. Keep exploit details out of public issues. Never send mailbox credentials, tokens, private keys or personal mail.

## Known limitations

- Mail providers can see routing metadata, including correspondents and timing.
- Gmail sign-in requests broad mailbox access.
- The directory receives email addresses, device IDs and public certificates.
- Until signed group invitations and key transparency are available, the directory can substitute a contact's key at first contact. Verify fingerprints independently.
- The Worker serves the WebLink viewer JavaScript. A malicious operator could change it to read the link fragment containing the decryption key.
- Uninstalling the Android app removes contact pins. Verify contacts again after reinstalling.
- Android pinning UI tests use mocks. Physical-device behavior remains unverified.

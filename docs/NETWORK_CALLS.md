# Network calls

The clients send email through the configured mailbox and use the configured directory for device enrollment, contact lookup and WebLinks. A request also exposes network metadata such as the source IP and timing to the destination.

| Destination | When and why | Data sent |
| --- | --- | --- |
| Google Accounts, OAuth, OpenID and Google APIs | Sign-in, token refresh, account identity and Gmail sync | Client ID, Desktop client secret at the token endpoint, consent scopes, authorization code and PKCE verifier or refresh token at the token endpoint. Google receives its own access token for API calls. |
| Gmail IMAP, SMTP and REST or a manually configured mailbox | Send and receive | Mail credentials, routing headers, mailbox queries and message bytes. Standard messages and WebLink invitations are visible to the provider. |
| Group server address | Only **Check and continue** triggers a setup GET to `/api/v1/health` over HTTPS without redirects | DNS lookup and normal connection metadata. No invitation, account, tokens or credentials. Success checks availability only. |
| Google Cloud, Google help and account management | A guide or permission button opens a fixed page in the system browser on click | Normal browser headers and existing Google cookies may identify the browser session. No invitation data in the URL. Destinations are listed in [setup_bridge.py](../QuMail/core/setup_bridge.py). |
| Configured Worker | Enrollment, lookup, encrypted link storage and retrieval | Google ID token for enrollment, device identity, public certificate and proof. Subsequent requests use directory sessions. Lookup includes the contact address. WebLinks send ciphertext and access controls. |
| huggingface.co and its model download redirects | User requests offline translation model installation | Model and file names, HTTP client metadata. Translation runs locally. No mail text is uploaded. |
| Contact domain or openpgpkey subdomain | Desktop Settings → General → OpenPGP key discovery (off by default), or an explicitly supplied WKD provider | Address domain, local part and WKD hash. Automatic discovery is off because this identifies the contact. |
| Localhost and explicitly configured test services | Desktop UI, OAuth callback and optional development services | Local application requests, redirect code or test protocol data. Keep these services isolated. |

The Worker fetches Google verification keys. Brevo receives the delivery address and code when sending an OTP. Turnstile verification sends the challenge response and client IP to Cloudflare when used.

Sender initials are local. The clients do not need a font CDN, avatar API, remote message images, analytics service or automatic update service. Opening a link manually contacts its destination. Build tools, dependency downloads and installer signing are separate from the mail clients.

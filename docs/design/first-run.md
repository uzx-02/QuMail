# First run · from a new installation to a protected message

**Approved design · historical baseline at 73de22b.** QuMail distributes no Google registration. Each group or individual controls its own. Windows members can join without creating a Google project. Windows first. Android is advanced / custom build only. Group admins build and sign their own APK. No real account, current profile, deployment or phone was used for this review.

## Historical first run before this change

This is the English release path traced from source, including alternate states. Quotes are current strings. Braces stand for runtime values. The owner observed the empty-profile failure. Compiled assets, translations, external browser and OS dialogs can vary. Google's account picker, consent and policy pages are outside QuMail and have not been observed in an authenticated session. No experimental password forms are reachable in the release flow.

### Windows · open and sign in

| State and source under QuMail | Current text and effect |
| --- | --- |
| Startup · main.py, frontend/src/App.tsx initData | The production launcher needs the provider and built frontend. The bridge banner reads “Connecting to QuMail Desktop Service (Edge WebView2 IPC Handshake)...”. Failure shows “QuMail desktop bridge did not attach within 6 seconds. Please ensure QuMail is launched via Launch-QuMail-Modern.bat.”, an initialization error or “Desktop bridge connection unavailable.” **Retry Connection** runs initData again. |
| Returning session | “Mailbox Locked” → “Unlock Mailbox” checks the PIN if set, “Unlocking...” then “Mailbox unlocked and ready.” or “Incorrect Security PIN” and a possible cooldown. A restored unlocked account goes to its inbox. Compose without an account opens sign-in. |
| No account · components/SignInModal.tsx | “QuMail” · “1.0” · “Sign in or register your account with post-quantum end-to-end security.” Then “For protected mail, open Settings → General → Directory address after signing in. Ask the person who set up your group for the directory address.” **Close** only exists with an existing account. There is no setup picker or Settings route here. |
| Agreement | “I have read and agree to the Terms & Conditions and Privacy Policy.” Both named buttons open the local HTML pages separately. Checking the box clears the error. **Sign In with Google** without consent shows “Please review and check the agreement to the Terms & Conditions and Privacy Policy before continuing.” |
| Missing registration | With consent, the button starts the bridge call without checking configuration first. “Google desktop OAuth configuration was not found. Import a desktop client JSON in Settings.” No follow-up button. Repeating sign-in repeats the dead end. |
| Waiting · lib/api.ts signInWithGoogle → launch_react_desktop.py googleAuth → connectGoogle | “Opening secure Google sign-in in your browser...” or fallback “Authorizing in browser...” and “Waiting for browser sign-in...”. The main button disables. **Cancel & Try Again** cancels only. It and the 90-second UI timer set “Google sign-in was cancelled. You may try again or select another account.” The Python callback allows up to 300 seconds and can report “Google OAuth callback timed out. Please try connecting again.” A late response can replace feedback. |
| Other failures | Bridge absent “Google Auth requires the QuMail desktop environment.” Exception fallback “Google OAuth failed”. Modal uses the returned message or “Google authentication was not completed.” / “Google authentication encountered an error.” No distinct Workspace, unverified or quota recovery. |
| Browser · transport/oauth2_gmail.py | The user picks an account and grants or declines access. Local callback errors include “Invalid OAuth callback.”, “OAuth callback rejected.” and “Authorization was not completed.” The success page says “Authentication Successful”, “Your Google account has been securely linked with QuMail.”, “Google OAuth 2.0 Credentials Sealed”, “Post-Quantum Key Exchange Initialized (ML-KEM-768)” and “Background Mailbox Sync Active”. **Return to QuMail** invokes the app scheme. “You have successfully signed in. You can safely close this browser tab (Ctrl+W) or click the button above to return to QuMail.” Footer “QuMail Post-Quantum Security”. This callback precedes completed app setup. Its claims are premature. |
| Return · App.tsx handleSignIn | “Verifying the Google identity and restoring your QuMail vault...” then “Connected as {email}. Initializing post-quantum mailbox...”. Login selects Inbox and starts background sync. The modal closes. Login errors can be logged without a recovery screen. Device registration can be deferred. No distinct visible confirmation that group enrollment worked. |
| Inbox and exceptions | Loading skeletons, message rows or “No messages in this folder”. “Offline Mode: No Internet Connection. Working with local cached messages.” **Retry Connection** refreshes mail. “Google session expired — reconnect your account to sync and send.” **Reconnect Google** opens recovery. **Dismiss banner** hides the respective notice. |

### Automatic first-login tour

App.tsx marks completion before opening OnboardingTour.tsx after 800 ms. **Next** or Right/Enter advances, **Back** or Left goes back. **Get started** ends it. **Skip tour** (×), Escape or the backdrop closes it. Help can replay it. This tour cannot solve a pre-login problem.

1. **Welcome to QuMail** — QuMail is an email client designed with post-quantum encryption standards. This brief walkthrough introduces the core interface and security controls.
1. **Compose Messages** — Create and dispatch emails using your chosen security mode: Standard email, Post-Quantum sealed (ML-KEM-768), or a zero-knowledge Secure Private Link.
1. **Inbox & Mail Folders** — Access your messages and folders from the sidebar. Messages indicate their encryption status with cryptographic badges in the list.
1. **Search & Filtering** — Search across message subjects, senders, and content. The filter menu provides granular filters for date ranges, folders, and security tiers.
1. **Post-Quantum Security Status** — Displays connection security and active cryptographic primitives. QuMail implements NIST FIPS 203 (ML-KEM-768) and FIPS 204 (ML-DSA-65).
1. **Settings & Customization** — Configure mailbox preferences, dark/light themes, typography, key management, security policies, and offline translation.
1. **Help & FAQs** — Access detailed documentation, cryptographic architecture FAQs, or replay this interactive walkthrough at any time.
1. **Walkthrough Complete** — You are ready to use QuMail. If you need documentation or wish to revisit this tour, use the Help menu in the top bar.

### Current setup after login

- **Settings → Accounts** in SettingsModal.tsx shows “Google Workspace & Gmail”, “One-click secure login via RFC 6749 OAuth 2.0 with PKCE”, “Google Cloud OAuth 2.0 Client” and “Client ID: {first 16 characters}...” or “Bundled release configuration”. Missing state “This build has no bundled Google sign-in configuration. Contact the release maintainer.”
- **Advanced override** → “Selecting...” opens a single-file chooser (“JSON Files (*.json)”, “All Files (*.*)”). Cancel “No file was selected.” Invalid “Selected JSON does not contain a valid desktop OAuth client ID.” Success “Google Client Credentials verified and saved.” then recheck. This is local parsing, not Google verification. No window “No active window available.” Other failures can show exception text or “Import cancelled or failed.”
- “Connect Your Google Account” / “Opens your default browser to authorize QuMail securely with Google.” **Sign in with Google** → “Authenticating with Google...” → “Verifying the Google identity and restoring the associated QuMail vault...” → “Signed in successfully as {email}”. Missing-client branch “This QuMail build is missing its bundled Google sign-in configuration. Contact the release maintainer.” **Manage Google Permissions** goes to Google, which does not remove local setup.
- **Settings → General → Directory address** says “Ask the person who set up your group for the directory address.” **Save directory address** submits the trimmed value, including blank to clear. Invalid input can produce “Enter an HTTPS address without a path.” No live connection or enrollment test in this form. The backend reads settings.json beside the vault. A saved address alone does not prove enrollment.

### Current first send

| State · App.tsx, ComposeModal.tsx and lib/i18n.ts | English controls and effects |
| --- | --- |
| **Compose** | Opens “New Message”. “Recipients (comma-separated)” accepts addresses or “Suggested Contacts”. **Remove {address}** removes a chip. “Subject” defaults to “(No Subject)”. “Write your quantum-safe message here...” is the body hint. **Attach files** adds files. “{filename}” may trigger a 10 MiB total limit. **Discard Draft** discards. **Minimize to dock** / **Expand**, **Maximize** / **Restore** change the window. **Close (auto-saved to Drafts)** closes it. |
| Mode selector | “Quantum-Safe” → “Quantum-Safe Private (ML-KEM-768)” / “Direct post-quantum key encapsulation with ML-DSA digital signatures.” “Secure Link” → “Secure Private Link (Browser OTP)” with expiry, burn and passcode options. “Standard” → “Standard Email (Cleartext)” / “Regular TLS” / “Standard unsealed email for non-sensitive, external communication.” Only the first is the protected group path. |
| **Send** | No address → “Please enter at least one recipient email address.” Optional “Confirm Dispatch” shows “To: {to}”, “Subject: {subject}” with optional “ (Subject Hidden)” and “Protection: {mode}”. **Cancel** returns to draft. **Confirm & Send** submits. “Sending...” during dispatch. |
| Recipient check | A warning blocks and displays the backend warning. A missing registration can show “External Recipient(s) Detected”, “The following recipient(s) do not have registered Post-Quantum ML-KEM keys:” followed by the list and “Switch to Secure Private Link to send this email end-to-end encrypted with zero installation required for external recipients.” **Edit Recipients** dismisses. **Switch to Secure Private Link & Send** changes mode and immediately dispatches a link. This is a different delivery method. |
| Delay and outcomes | Optional “Sending in {seconds}s…” with **Undo** to cancel pending dispatch. Backend messages take precedence over fallbacks “Recipient does not have registered PQ keys. Please use Secure Web Link.”, “Failed to dispatch email.”, “SMTP dispatch failed. Message queued in Outbox for retry.” or “Message sealed and queued in Outbox (no SMTP transport configured).” Retry shows “Retrying SMTP dispatch from Outbox...” then “Outbox message dispatched successfully.” or “Retry failed. Message remains in Outbox.” |
| Success | “Quantum Private Mail dispatched and sealed successfully.” Other modes say “Secure Web Link sent successfully.” or “Message sent successfully.” **Dismiss** clears the toast. None proves receipt. The recipient must open the message in QuMail, read it and check the sender. |

### Android today

QuMail_App/src/components/SignInModal.tsx and src/lib/i18n.ts show “QuMail”, “Post-Quantum Encrypted Mail Client for Gmail & Standard IMAP/SMTP”, “Active Mailbox Identity”, “Connect your account with on-device post-quantum encryption.” and “QuMail Mobile • NIST FIPS 203 / 204 On-Device Cryptography • 16 KB ELF”. The tagline overstates release support. No address gives “This build has no directory. Ask the person who set up your group for the directory address. You need a build with that address.” There is no member address editor. **Sign in with Google** starts the browser flow with a spinner. Missing or mismatched client throws “This test build needs its registered Google Android client ID.” The password route is development-only. Returning members can unlock with biometrics or **Unlock with PIN**, or switch accounts.

After Google approval and return, the app needs a local identity and device enrollment. Inbox → **Compose** → “New Message” → “To” / “Recipient email address...”, “Subject” / “Subject...”, “Protection Level” → **Post-Quantum Sealed** (“NIST ML-KEM-768 & ML-DSA-65 with AES-256-GCM”), “Message” / “Compose quantum-encrypted message...” → **Send**. Alternatives **Secure Web Link** and **Standard Cleartext** change delivery. PinnedMailTransport checks before sealing. “Contact key changed” shows “Saved” and “New”. **Cancel** blocks, **Replace keys** accepts after independent comparison. “Cannot verify saved contact keys. Nothing was sent. Try again later.” blocks an unavailable saved contact. First contact has no previously trusted key. Do not describe it as verified by an independent authority.

## Proposed Windows screens and exact copy

Windows first. One group per Windows profile. No built-in Google registration. Read either guide before signing in. The three member methods are listed in priority order. Each requires the same Desktop Client ID and Client secret. Only the group server address is optional.

### Welcome

**QuMail** · **Research preview**

> Send and read Gmail messages in QuMail.
> Protect a message so only you and the people you choose can read it.
> The people you write to also need QuMail to read protected messages.

**What is a group?** → “A group is the people you want to exchange protected messages with, such as a team, family or club.”

- **Join a group** — “I have setup details from someone I trust.”
- **Set up for my group** — “I’m setting this up for myself or others.”

Shared controls: **Language**, **Help**, **Back**, **Next**, **Save and close**. Preserve completed steps, never unsaved secrets. No automatic browser launch, clipboard read, server contact or sign-in.

### Join a group

**1 of 3 · Connect your group's Google sign-in**

“Use the invitation code your group admin sent you. Never enter your Gmail password here.”

1. **Paste invitation code** → “Paste the whole code once.” **Review invitation** decodes it locally. Show the complete **Client ID** and **Group server address** or “No group server address included.” Never display the secret on the review page. “Confirm these details with your admin through a channel you trust. A valid code doesn’t prove who sent it.” **Confirm details** / **Cancel**. No network call here.
2. **Import Google setup file** → “Choose the Desktop file your admin shared with you privately.” **Choose file** / **Use this file**. Parse locally, require both values and show the same review.
3. **Enter details by hand** → **Client ID** and **Client secret** (masked). “Copy both values exactly as your admin gave them to you.” **Review details** / **Cancel**.

**I don't have one** opens “Ask your group admin” with this copyable message:

> Hi! I’d like to join our group in QuMail. Please send me our invitation code privately. If it doesn’t include the group server address, please send that too. Which developer email should I expect to see on Google’s sign-in screen?

**Copy message** / **Back**. No automatic sending. Show the invitation safety note from Share here too.

**2 of 3 · Confirm your group server address**

“QuMail uses this address to find the keys that protect your messages.”

**Group server address**
the web address your group admin gave you; it starts with https://

If included, show the full address already filled in. Never make the member type it again. Otherwise show an empty field. “Check this address with your admin. Continuing contacts this server without sending your account details.” **Check and continue** validates locally, checks the server health without credentials or redirects, saves the confirmed address on success and advances. No second check or save button. A changed address invalidates prior confirmation. A successful response does not establish trust.

**Skip for now** — “Ordinary Gmail works. You can’t send protected messages until you add the group server address in Settings → Group setup.” Skipping makes no connection and leaves the server inactive even if supplied. Never downgrade a draft.

**3 of 3 · Sign in to Gmail**

“Google will open in your browser. Google will ask for broad access to your Gmail, including permission to read, send and permanently delete mail.”

“Google may say it hasn't verified this app. That is expected for your group's own setup. Only continue if your group admin told you to expect it, and check the developer email shown is theirs.”

**Show Google steps** opens the warning guide below. Display the confirmed server. “After sign-in, QuMail will share your email address, device ID, public keys and proof of sign-in with {host}.” When skipped, show “No group server address yet” instead. **Change setup** / **Change group server address**. Keep the unchecked agreement “I have read and agree to the Terms & Conditions and Privacy Policy.” Both links open local documents.

**Sign in with Google** requires complete setup and agreement. “Finish signing in in your browser.” **Cancel sign-in** ends the attempt. Browser callback “Return to QuMail to finish signing in.” **Return to QuMail** → “Checking your account…” → “Signed in. Connecting this device to your group…” → “This device is ready for protected mail.” After skipping, “You're signed in. Ordinary Gmail works. Add your group server address in Settings → Group setup to send protected messages.” **Add group server address** / **Open inbox**.

### What to click at Google (unverified wording)

If the developer email is missing or unfamiliar, stop and ask your admin. Otherwise, if you trust this setup, look for a link such as Advanced, then the option to continue to the app. Read the permissions and continue only if you agree. Never bypass a block. Google may vary the wording, controls and developer details. Confirm on real screens before release.

### First message

Without a group server, show only “You're signed in. Ordinary Gmail works. Add your group server address in Settings → Group setup to send protected messages.” and actions to add an address or open Gmail. With a server, wait for device enrollment before offering protected Compose.

Show a dismissible inbox card before any optional tour. “Try a protected message. Ask another member to sign in first. Choose Compose, enter their Gmail address, select Protected mail and send a short test. Ask them to open it and confirm they can read it.” **Compose** opens Protected mail, **Show me around** starts the tour, **Later** dismisses. On first contact show “This is your first message to this person. For private information, compare the key details with them by phone first.” **View key details** / **Back to draft** / **Send protected message**. Never call a first lookup proof of identity.

“Checking your recipient…” → “Sending protected message…” → “Protected message sent. Ask the recipient to confirm they could read it.” For a queued message use “Waiting to send. Check Outbox.” Keep changed-key and new-device confirmations separate and mandatory. Missing member “We couldn’t find this person in your group. Check their address and ask them to finish setup.” **Edit recipient** / **Check again**. A failed lookup preserves the draft and chosen protection. No one-click change to another delivery method in this wizard.

### Set up for my group · five chapters, then Share

“Set up Google sign-in for yourself or your group. You’ll need a Google account and a browser. Your progress stays on this computer.”

Show **{done} of {total} steps complete**. **I’ve done this** records an external action, not proof of completion. Never check a box just because a browser opened. File validation, sign-in and enrollment require actual results. **Start over** resets checklist progress only after confirmation. Every external action says “Opens in your browser”. Open only the selected fixed link on click. “Check the project name at the top of each Google page.”

#### 1 · Get Gmail ready for your group

- [Open Google Cloud](https://console.cloud.google.com/projectcreate) → “Choose a project name. Select your organization and location if asked. Choose Create, then select the new project.” Fallback **IAM & Admin → Create a Project**.
- [Open Gmail API](https://console.cloud.google.com/apis/enableflow%3Bapiid%3Dgmail.googleapis.com) → “Choose your project and select Enable. If Gmail API is already on, continue.” Fallback **APIs & Services → Library → Gmail API**.

#### 2 · Choose who can sign in

- [Open Branding](https://console.developers.google.com/auth/branding) → “Under Google Auth platform → Branding, choose Get started if asked. Enter the App name and User support email. Choose Next. Under Audience choose External for personal Gmail accounts. Use Internal only for your own eligible organization. Enter your contact email, read the policy and, if you agree, choose Continue and Create.”
- [Open Audience](https://console.developers.google.com/auth/audience) → “While your group is in Testing, Google limits who can sign in. Add yourself so you can check that sign-in works before publishing. Under Test users choose Add users, enter your Gmail address and a second tester’s address, then choose Save.” Follow organization rules for internal accounts.

#### 3 · Choose what QuMail can do

[Open Data Access](https://console.developers.google.com/auth/scopes) → “Choose Add or Remove Scopes. These are the permission names Google uses. Select the four entries below and save your changes.”

“Members will see a request for broad Gmail access, including permission to read, send and permanently delete mail.”

| Exact Windows scope from QuMail/core/config.py GMAIL_SCOPES | Purpose | Action |
| --- | --- | --- |
| `https://mail.google.com/` | Full Gmail access | **Copy scope** |
| `openid` | Identify the signed-in account | **Copy scope** |
| `https://www.googleapis.com/auth/userinfo.email` | See the email address | **Copy scope** |
| `https://www.googleapis.com/auth/userinfo.profile` | See profile information | **Copy scope** |

Each button copies only its row's value. Give it a unique accessible name. Selecting scopes in Google Cloud does not grant access for members. This list is for Windows. Keep Android build permissions separate.

#### 4 · Get your Windows sign-in file

[Open Clients](https://console.developers.google.com/auth/clients) → “Choose Create Client. For Application type choose Desktop app. Enter a name, then select Create. Download the JSON file while the result is open. Keep the file private.”

**Import Google setup file** → “Choose the file you just downloaded.” **Choose another file** / **Use this file**. “Google setup saved. Google hasn’t checked it yet.” Require both values. Reject web, mobile, service-account or incomplete configurations.

#### 5 · Test sign-in and publish for your group

- **Test Google sign-in** → “Sign in with the Gmail account you added as a tester.” Reuse the member agreement and browser help. “Google sign-in worked. Protected mail still needs a group server address.” Distinguish successful refresh from initial approval.
- [Open Audience](https://console.developers.google.com/auth/audience) → “We recommend publishing for regular group use. Use Testing only for a short trial. In Testing, each member’s Gmail access expires after 7 days and they must sign in again. Under Publishing status, select Publish app, confirm and check for In production.” Explain that this broadens availability. Never publish automatically. **I published it** / **Run a short trial**. Sign in again after publication and verify access.
- “Publishing doesn’t mean Google has verified your app. Members may still see ‘Google hasn’t verified this app’. Tell them in advance and give them the developer email to check. Google limits projects showing this warning to 100 new users in total per project. Publishing doesn’t reset that limit.” **Review verification requirements** opens [Google’s unverified-app guidance](https://support.google.com/cloud/answer/7454865). The separate Testing list allows up to 100 testers. [Google’s audience guidance](https://support.google.com/cloud/answer/15549945) covers external Testing and exemptions. QuMail’s full Gmail scopes do not qualify for the identity-only exemption.
- **Open group server guide** / **Add group server address** / **Later**. Include the [group-admin instructions](../group-admin/README.md) locally, covering the private Worker, D1, sender verification, secrets, deployment, health checks and backups. Put only the permitted Client IDs in the Worker’s Google allowlist. Never put the Desktop secret there. Register this device and test with a second member. Skipping the server leaves ordinary Gmail only.

#### Share · Invite your members

“Google treats desktop apps as public clients. Their client secret can’t be kept confidential. Your invitation includes that secret and may set your group server address. Share it only with your group through a channel you trust. Never post it publicly or commit it to GitHub.”

Show the complete Client ID and optional group server address, then **Show invitation code**, **Copy invitation code**, **Hide code**, **Edit details**, **Finish**. Reveal the single selectable string only after an explicit action in an unlocked session. “Code copied. Send it privately. Tell members which developer email to expect.” When no address is included, show “Members will need your group server address before they can send protected messages.” Allow a labeled trial invitation to the second tester. Only describe protected mail as ready after actual enrollment and a successful two-account test. No automatic delivery. Include this safety notice verbatim in the member and administrator guides.

## Invitation format · version 1

1. One ASCII string: `QM1.<payload>.<check>`. Literal prefix QM1 identifies version 1. No credentials in examples.
2. Payload data is the ordered JSON array `[client_id,client_secret,server_or_null,group_name_or_null]`. The first two values are nonempty strings. The third field is an HTTPS origin or null. The last is null or a nonblank group name of up to 40 characters without controls, rendered only as plain text.
3. Serialize as compact UTF-8 JSON, no BOM or whitespace between elements, no slash escaping. Require printable ASCII credentials, reject whitespace and control characters, escape only double quotes and backslashes. Do not silently alter credentials.
4. Encode those bytes as unpadded RFC 4648 base64url. Require canonical encoding. Base64 is reversible, not encryption.
5. Check is the first 8 bytes of SHA-256 over the ASCII bytes of `QM1.` followed by the encoded payload, rendered as 16 lowercase hexadecimal characters. Exclude the final separator and check.
6. Reject surrounding whitespace. Limit input to 2000 ASCII characters. Require exactly three segments, supported version, correct checksum, canonical data and validated fields. Reject malformed inputs before any persistence or network access.
7. Normalize an optional server to an HTTPS origin with lower-case ASCII DNS host, no terminal slash or default port, optional valid nondefault port, no userinfo, path, query or fragment. Reject loopback, private and local destinations, including after DNS resolution. Do not follow redirects.
8. Display the full decoded Client ID and server for confirmation, never the decoded secret. Show the 16 hex digits in four blocks of four on both Share and Review. A supplied server requires the checkbox “I checked this code with my admin through another channel (a call or a different chat app)” before saving. Someone could change the server address in an invitation and send you to their own server. A checksum detects typing errors. Anyone can substitute a server and recompute it. Use a trusted channel and independently verify the destination. Signed invitations are on the roadmap.
9. Never include private keys, Google account tokens, extra endpoint settings or member addresses. Keep the code out of logs, URLs, telemetry, screenshots and Git. Clipboard history and synchronization can retain copies. Clear only an unchanged app-written clipboard entry after a short disclosed interval where supported.
10. There is no built-in expiration or revocation in this offline format. If leaked, notify the admin, review the registration and server, rotate affected credentials as appropriate, and reissue setup. Removing one local copy cannot invalidate other copies.

## Recovery copy

Keep errors beside the relevant control, preserve earlier steps, restore focus and offer **Back**. Never show raw credentials, paths, provider payloads or stack traces. Only identify a specific Google error when supported by a returned code. Otherwise offer **What do you see in your browser?** with the following self-help choices.

| State | Message | Actions |
| --- | --- | --- |
| Setup missing | “Before you sign in, add your group's invitation code or setup file, or enter the Client ID and Client secret.” | **Add Google setup**, **Set up for my group** |
| Incomplete permission grant | QuMail needs every permission it asked for. Sign in again and leave every box ticked. | **Try again** |
| Invalid setup | “We couldn’t read this setup. Check the Client ID and Client secret or choose the file Google gave you for a Desktop app.” | **Try again**, **Show where to find it** |
| Wrong file type | “This is a Web client. Create a client of type Desktop app and download that file.” | **Choose another file**, **Open Clients** |
| Picker closed or write denied | “No file selected. Nothing changed.” / “We couldn’t save setup on this computer. Check that you can save files here.” | **Choose file**, **Try again** |
| Agreement missing | “Please read the terms and privacy policy before deciding whether to continue.” | Focus checkbox and both links. Never accept on the user’s behalf. |
| Browser unavailable | “We couldn’t open your browser. Check your default browser and try again.” | **Try again**, **Back** |
| Cancelled or permission declined | “Sign-in stopped. Your setup is saved.” | **Try again**, **Change setup** |
| Timeout | “We didn’t hear back from Google in time. Close the old sign-in tab and try again.” | **Try again**, **Get help**. Use one deadline and invalidate late callbacks. |
| Google hasn’t verified this app | “Google may say it hasn't verified this app. That is expected for your group's own setup. Only continue if your group admin told you to expect it, and check the developer email shown is theirs.” | **Show Google steps**, **Back** |
| Not on test list | “Ask your admin to add your Gmail address as a tester.” | **Copy request** |
| Workspace policy | “Your organization does not allow this app. Use a personal Gmail account or ask your IT admin.” | **Choose another account**. Only use a permitted account for personal mail. Never transfer organizational mail to evade policy. |
| 100-user limit | “This group has reached Google's limit for unverified apps. Tell your admin.” | **Copy message for admin** |
| Invalid invitation | “This code looks incomplete or mistyped. Ask your admin to send it again.” | **Request another code** opens the request screen. |
| Wrong client, rejected exchange or expired permission | “Google didn’t accept this setup. Check both Google sign-in details with your organizer.” / “Google needs you to sign in again.” | **Review setup**, **Sign in again**. Offer local file import. Never put a secret into a support message. |
| No group server address | “You can use Gmail. Add your group server address to send protected group mail.” | **Add group server address**, **Later** |
| Bad or unreachable address | “Enter the secure address from your invitation, starting with https:// and ending at the site name.” / “We couldn’t reach your group server. Check your connection and the group server address.” | **Edit group server address**, **Try again**, **Continue without address** outside a send |
| Enrollment failed after Google success | “You’re signed in to Gmail, but this device hasn’t joined the group. Ask your group admin to check Google setup.” | **Retry joining**, **Review address**, **Open inbox** |
| Changed key or device | “This person’s keys or devices changed. Nothing was sent. Check the new details with them by phone.” | **Cancel**, **Compare keys**. Keep explicit confirmation before any encryption to a new device. |
| Offline | “You’re offline. You can read the guide and save your setup. Connect to finish signing in.” | **Read guide**, **Try again** |

## Evidence and implementation decisions

### Implementation notes

The original review below predates this implementation. The Windows exchange now explicitly includes the Client ID and secret in the form body. Refresh includes the matching secret. Missing granted permissions stop sign-in. The legacy loader retains compatibility for existing callers, but the first-run path requires both values and disables bundled fallback.

The first-message prompt is a dismissible dialog. Choosing Compose preselects protected mail. Existing recipient and delivery dialogs remain in use. The app hides invitations after a minute or when the document becomes hidden. Clear the clipboard and its history manually. The guide uses English fallback pending translation.

### Real Desktop experiment and read-only code review (historical)

The owner tested a real Google Desktop registration with loopback, PKCE and only openid and email. Without client_secret the exchange returned HTTP 400 “client_secret is missing”. With the secret it returned HTTP 200. Refresh without it returned HTTP 400 with the same message. This establishes the requirement for the tested client. It does not test Gmail permissions, successful refresh with the secret or all Google registrations. Require both fields for all new Windows setup. [Google describes Desktop apps as public clients](https://developers.google.com/identity/protocols/oauth2/native-app). A value required by the endpoint can still be recoverable by installed software. Follow [Google’s credential handling policy](https://developers.google.com/identity/protocols/oauth2/policies) and keep distribution private.

**Request construction in QuMail.** No deliberate omission of a supplied, nonblank secret for a matching client was found. No product code was changed or executed.

- transport/oauth2_gmail.py: _load_client_config and _normalize_client_config retain the configured secret. authorize_google_account gives this configuration to InstalledAppFlow and calls flow.fetch_token when a secret exists. In the installed google_auth_oauthlib.flow.Flow.fetch_token, the helper puts the configured secret into the session request. requests_oauthlib.OAuth2Session.fetch_token normally uses HTTP Basic client authentication here. The secret need not appear as a named form field. Only a missing secret selects the direct session branch without it. Credentials are deliberately reconstructed with client_secret=None before saving. This protects token storage and does not strip it from an earlier request.
- get_access_token and get_fresh_id_token reload setup. Both pass the secret to _refresh_public_client_credentials only when the grant’s Client ID matches. The helper adds client_secret to the POST data when supplied. On mismatch they currently try without it. Never attach a different client’s secret. Instead require reconnection before any request. transport/development_google.py GoogleAuthorization.authorize also uses the configured flow and refresh constructs Credentials with the configured secret. The separate Android registration never receives this Desktop secret.
- In tests/test_oauth_public_client.py, test_desktop_client_config_does_not_require_client_secret currently accepts an ID alone. test_public_client_refresh_does_not_require_or_send_a_client_secret uses the ID-only public_oauth_profile, asserts refresh returned the mocked access token and the POST data lacks client_secret. test_public_client_authorization_exchange_omits_client_secret injects no secret, checks the token URL, code, inclusion of client ID and its value, no secret keyword and a 20-second identity wait. Neither test drops an existing secret.
- test_authorization_uses_optional_local_secret_but_does_not_persist_it supplies a secret, mocks the flow and checks the code and saved credential’s null secret. It does not inspect the actual outgoing client authentication. test_refresh_optionally_sends_configured_desktop_secret calls the helper explicitly with a secret and checks the posted value and that the credential’s own secret remains null.

**Implementation plan.** Require both values in core/config.py validate_google_client_config, launch_react_desktop.py selectGoogleClientSecret and all three setup paths before sign-in. Reject incomplete legacy profiles with a recovery screen. Normalize one installed Desktop configuration. Reject web/array/service-account files, unexpected endpoints, placeholder credentials and wrong types. Never trust token_uri or auth_uri from an invitation, file or cached token. Use fixed Google destinations and keep PKCE, state, issuer, nonce and audience checks. Protect the secret under Windows user-bound storage. Never log it. The only intentional cleartext exposures in the UI are explicit setup input and privileged invitation display/copy. Do not store the invitation itself. Review old file precedence below so an outdated import cannot hide the selected registration.

Add prepared-request tests intercepting the real library before network I/O, verifying the matching secret in client authentication and PKCE, refresh from both callers after restart and no credential leakage into saved account tokens. Keep no-secret compatibility coverage for isolated lower-level behavior. Explicitly review the old validator contract and add requirements for rejecting incomplete user setup, including on client mismatch. No silent secretless retry. The earlier packaging test expecting a bundled client also needs explicit migration review.

### Where it lives

New setup is an atomic, Windows DPAPI-protected record in `get_user_config_dir()/group-setup.v1`. A protected empty record blocks legacy fallback after removal. The original downloads remain untouched. Without this record the loader checks the existing configured path and then gmail_client_secret.json and google_client_secret.json in order. Only installed pairs with a secret can start sign-in. Web files need replacing. A formerly converted file already saved as installed cannot be identified from that wrapper. No Google registration ships with Windows.

Use Settings → Group setup to replace or remove setup. To change an existing server, leave and join again. Account revocation is separate.

### Leave one group and join another

**One group per Windows profile** across all Gmail accounts. **Settings → Group setup → Leave group** displays the current server, affected accounts and pending drafts. “Leaving signs you out of this group on this computer. Your saved messages and private keys stay here. Messages waiting to send will stay paused. This won’t delete your Google account or remove records from the group server.” **Cancel** preserves everything. **Leave and sign out** requires an unlocked profile and explicit confirmation.

Stop old requests and invalidate late responses. Clear the active server, setup, protected client secret, local grants, group sessions and cached lookups. Preserve encrypted history, account keys, drafts and pins in their original trust context. No automatic resend or re-enrollment. Direct the user to their old admin for server removal and to Google for grant revocation. If offline, clearly state that only local sign-out took place. On failure stay signed out with a retry, never mix settings.

Return to **Welcome → Join a group**. Collect new setup, confirm the new group server address, sign in again and verify device registration. Compare any changed keys before accepting them, including known contacts moving to the new group. Never reset trust to bypass a warning. Rejoining the original group restores its saved trust context after authentication. Treat changing to a different group in the address editor as this same leave-and-join action.

### Google page verification

The checklist targets were read from Google's links in [Create a project](https://developers.google.com/workspace/guides/create-project), the [Gmail quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python), [configure consent](https://developers.google.com/workspace/guides/configure-oauth-consent) and [create credentials](https://developers.google.com/workspace/guides/create-credentials). Their documented English labels support Create a Project, Enable, Branding, Audience, Test users, Add users, Save, Data Access, Add or Remove Scopes, Clients, Create Client and Desktop app. Choose External for personal Gmail even where a Workspace quickstart illustrates Internal.

**Unverified in the signed-in console:** all destinations after redirect, actual project selection, Get started wording, the download button/icon, availability of later downloads, scope picker save labels, organization-specific screens and exact Google warnings. Use the menu fallbacks and confirm the correct project on every page. Never scrape Google pages or infer completion from a click.

[Manage App Audience](https://support.google.com/cloud/answer/15549945) describes Publish app, In production, Testing’s 100 listed users and seven-day grants for these Gmail scopes. Basic profile-only exceptions do not cover QuMail. The [unverified app cap](https://support.google.com/cloud/answer/7454865) can separately limit new users to 100 in total. Publishing does not reset it. Do not promise unrestricted access or encourage projects to evade it.

### Android decision

**Windows first. Android is advanced / custom build only.** The group admin builds and signs once for the group. A member installs that verified build. No QuMail-owned project and no desktop file on the phone. An unconfigured build must show “This Android app hasn’t been set up for your group. Ask your organizer for the group’s Android app.” **What to ask for** / **Close**.

- QuMail_App/src/types/index.ts reads EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID. src/bridge/MailTransport.ts reads EXPO_PUBLIC_DIRECTORY_URL and rejects a missing build ID or different stored ID. The SecureStore read does not make arbitrary runtime replacement supported. The browser return scheme is derived from the ID. app.json declares qumail-test and com.qumail.test, not the derived Google scheme. QuMail/tools/build_android_test.py looks for exactly one existing reverse-Google scheme and replaces it in a staged native manifest. Its presence after clean Expo prebuild is unverified. Check the generated manifest and installed intent resolution before claiming this works.
- [Google's platform policy](https://developers.google.com/identity/protocols/oauth2/policies) requires separate platform registrations. [Android registration](https://developers.google.com/workspace/guides/create-credentials) binds a package and signing certificate SHA-1. [Loopback migration](https://developers.google.com/identity/protocols/oauth2/resources/loopback-migration) reserves this route for desktop among these two platforms. Do not present an Android app as desktop. [Google’s Android client settings](https://support.google.com/googleapi/answer/6158849) describe custom schemes as disabled by default and discouraged because another app can intercept them. A pasted ID cannot add a manifest handler or change package signing.
- Runtime group selection is not universally impossible. A future native Google authorization design still needs valid registrations for the installed package and signer, reliable return handling, correct audience and Worker acceptance. Prototype separately with genuine devices and Google policy review. No claim of feasibility for arbitrary groups in one APK. Prefer a supported native flow over enabling a risky scheme as a workaround.

## One guide, two presentations

The Windows app loads [the English guide](../../QuMail/frontend/src/lib/firstRun.en.json) locally. The [generator](../../tools/generate_first_run_docs.py) reads that catalog and the fixed browser destinations to update both guides. Run `python tools/generate_first_run_docs.py` and verify with `python tools/generate_first_run_docs.py --check`. Hindi and Marathi currently fall back to English for this flow.

Use QuMail/frontend/src/lib/i18n.ts and QuMail_App/src/lib/i18n.ts for app controls and status labels. Map shared catalog keys to the existing language choice, en/hi/mr, with complete reviewed translations, English fallback and visibly distinct exact Google labels. Keep Google menu names alongside the explanation. Provide a glossary on request only. “Group server address” locates the group’s public key service. “OAuth” is Google asking permission without giving QuMail your password. “Vault” means protected storage on this device. “Post-quantum” describes protection designed to withstand future quantum computers. Remove these terms from the basic steps. Fail CI if regenerated guides differ, keys or placeholders are missing, an action lacks a destination or an unapproved host appears. Review external labels at release time.

## Offline, accessibility and another launch

- Ship instructions, glossary, consent documents and checklist locally. No telemetry, prefetch, auto-open or clipboard polling. Open console links only when clicked in the system browser. Keep the step visible and offer **Copy link** if launch fails. No automatic link following from imported files. Group health checks require explicit confirmation, verified HTTPS, no credentials, no redirects, no local/private destinations in release and a short timeout. Do not contact a pasted address while typing. Avoid sending identity to a replacement host without renewed consent.
- Use one heading and one primary action per step. Focus the heading on entry, then Back, fields in reading order, help, consent links, primary action and secondary actions. Enter activates the focused button only. Escape cancels a dialog without losing progress. Trap and restore focus around dialogs, announce errors and progress, label external links, support screen readers, reduced motion and visible focus. Use text plus icons, 4.5:1 body contrast, 3:1 controls and large text, 44 px touch targets. At 320 CSS px or 200% zoom stack choices, wrap codes and keep all controls reachable by vertical scrolling.
- Store versioned progress per profile locally with no tokens or file contents. Recheck actual setup and enrollment on resume. First launch with setup only returns to the next step, with **Resume setup** / **Start over**. Skipped address stays skipped with the inbox prompt. Successful setup goes to the inbox or the existing lock screen. Signed out with valid setup goes to sign-in with **Change setup**. Cancelled and expired sessions never auto-open Google. Existing users keep keys and mail. A missing former bundled client opens setup before reconnection. Never conflate reopening a guide with erasing account data.

## Documentation changes before release

| Location | Specific correction |
| --- | --- |
| README.md · introduction, platform list, project status and getting started | Qualify “works with your existing Gmail account” with required user/group registration. Distinguish general Windows software, group-specific Android builds and historical demos. Add separate Join and Set up links. No automatic transfer of keys. |
| QuMail/README.md · Android Application, Android from source, Gmail and Cloud Directory setup, limitations | Remove the release app-password claim and manual secret path as primary setup. Replace compiled-source edits with build inputs and package checks. Replace Settings-only instructions. Correct the stale no-receive-pinning note without claiming physical validation. |
| QuMail_App/README.md · feature table, development, configuration and limitations | Qualify “Working” sign-in and enrollment as configured-build results. Require both environment values, correct the package from com.qumail to com.qumail.test for this tree, and explain signing, redirect, prebuild and hardware verification. No universal APK, desktop client import or Expo Go claim. |
| docs/member/README.md · Get the app, Install, First sign-in, Send a test, FAQ | Describe invitation, full Desktop file and manual pair in order. Verify the developer email and group server address independently. Give the exact Windows sequence and recovery actions. Explain Android uses a group-built signed APK, no pasted code, and do not assume a desktop consent checkbox on Android. Document deferred group setup and proof of receipt. |
| docs/group-admin/README.md · accounts, online setup, distribution | Generate from the guide. State exactly where the organizer imports the download, how to share an invitation, full file or both manual values privately, production for groups and Testing for trials, optional Android client, Worker allowlist, signing, secure handoff, updates and what never to share. |
| RELEASING.md · Windows and Android, docs/contributor/README.md | Remove the Windows build-time registration prerequisite and check for accidental bundled resources. Retain both Android build inputs and add a clean-manifest, signer, redirect and device gate. Explain how to preview the guide without accounts. |
| QuMail/docs/android-usability-test.md and QuMail/docs/DEVELOPMENT_TRACKING.md C6 | Preserve dated historical results. Distinguish the earlier APK from current requirements. Add the group origin and redirect check to the test recipe. Clarify that the ID comes from a build variable rather than a universal source default. |
| docs/ROADMAP.md | Replace the shared verified client plan with owner-controlled setup. Track wizard status honestly. |
| SECURITY.md and docs/NETWORK_CALLS.md | Explain the trust placed in organizers and imported IDs, first-contact substitution, broad Gmail permissions and local removal versus revocation. List Google console navigation on click, ordinary browser session/network metadata, group health requests and later enrollment data. Never attach account data to guide links. |
| QuMail/docs/ARCHITECTURE.md and both client help surfaces | Record the new registration boundary and separate Google sign-in from joining a group. Review privacy language against actual data flows. Keep historical evidence separate from future claims. |

### Windows first · public wording inventory

Use this lead everywhere: **“Windows first. Android is an advanced / custom build. Your group admin must build, sign and test an APK for your group.”** There is no universal Android download. A personalized APK still has a Google client supplied by its administrator. Windows ships without one. Keep the chapter describing current screens literal, including old labels. The following are proposed replacements only. Locators refer to the source snapshot above.

| File and current sentence or control | Proposed text or placement |
| --- | --- |
| README.md · “It works with your existing Gmail account on Windows and Android.” | “Use your existing Gmail account on Windows.” Follow immediately with the lead above. |
| README.md · “QuMail is a Windows and Android research prototype for sending signed, encrypted email through an existing mailbox.” | “QuMail is a Windows-first research preview for sending signed, encrypted Gmail messages.” |
| README.md · “The regular Windows and Android packages were built locally with separate app identities.” | “Earlier Android packages were local test builds. Ask your group admin whether a custom build is available.” Retain the warning about keys. |
| README.md · “Android uses the Gmail API and a native Rust cryptography bridge.” / “It supports incremental refresh, replies, and delayed sending.” | “The optional custom Android build uses the Gmail API and a native Rust bridge. Refresh, replies and delayed sending depend on a working group build.” Label the mobile build link “Advanced Android build for group admins”. |
| QuMail/README.md · “Platform: Windows and Android”, “QuMail is a post-quantum encrypted email prototype for Windows and Android.” and “It adds end-to-end PQ mail and zero-install encrypted WebLinks on top of Gmail OAuth or standard IMAP/SMTP accounts.” | Use “Windows first” on the badge. “QuMail protects Gmail messages on Windows. Android is an advanced / custom build for group admins.” No release promise for other providers. |
| QuMail/README.md · “Android Application”, “The Android app is a companion client, not a full port of Desktop.” and “Google OAuth and an app-password entry path” | “Android (advanced / custom build)” in navigation and heading. “Your admin builds this companion app for your group. Sign in with Google using that build.” |
| QuMail/README.md · “Android uses Gmail REST for mail transport. Other providers are planned.” and “Desktop and Android interoperability — Demonstrated” | “Configured Android builds use Gmail. Earlier test builds exchanged protected messages with Windows.” |
| QuMail/README.md · “Android from source”, “See the Android guide and test APK instructions.” and “The custom crypto bridge requires a native build.” | “Advanced / custom build for group admins. Follow the Android guide to produce a native signed APK with your own Google registration and group server address.” Retain package and signing checks. |
| QuMail/README.md · “The Android directory URL is compiled into MailTransport.ts. Change it before building against a different Worker.” | “Set EXPO_PUBLIC_DIRECTORY_URL and EXPO_PUBLIC_TEST_ANDROID_CLIENT_ID before building. A different group needs a new configured build.” Relabel the Android application guide link as advanced. |
| QuMail_App/README.md · “QuMail Android”, “Android companion client for the QuMail 1.0 Stable Prototype.” and the next sentence promising Windows interoperability | “QuMail Android — advanced / custom build. QuMail is Windows first. Your group admin builds this app. Earlier test builds exchanged protected messages with Windows.” |
| QuMail_App/README.md · “Google sign-in — Working”, “Directory enrollment — Working”, “Cross-platform PQ mail — Demonstrated” | “Requires the group’s Android registration and signing key”, “Requires its configured group server” and “Demonstrated with earlier test builds”. |
| QuMail_App/README.md · “Prerequisites: Node.js, Android Studio, Android SDK, and a device or emulator.” | “Group admins also need the server address, a matching Android client, signing key and physical phone for verification.” Mark run:android as development only. |
| QuMail_App/README.md · “Without it, protected mail is unavailable.” / “Replace with your own client configuration for a distributable build.” / “Android package — com.qumail” | “Do not distribute a build without both group settings. Register com.qumail.test and the actual signer for this preview. Confirm the browser returns to the installed app.” |
| QuMail_App/README.md · “Android is a companion client. Some Desktop features are not present.” / “QuMail Android 1.0 is part of the QuMail 1.0 Stable Prototype.” and its demonstration sentence | “Windows first. This optional companion requires a group-specific build, has fewer features and was demonstrated on particular test versions.” |
| docs/member/README.md · “Ask your group admin for a Windows bundle or an Android installation file (APK)” and “Ask the admin to build the apps.” | “Ask your admin for the Windows bundle, invitation code and group server address. Only ask for Android if your admin offers a signed custom APK.” Keep independent checksum confirmation. |
| docs/member/README.md · “For Android use the APK filename instead.”, “Install on Android (unverified)”, “Copy the verified APK to the phone.” and “Ask for a signed test APK if installation fails.” | Move these under “Android — advanced / custom build only”. “Use only your group’s verified APK. Stop and ask the admin if verification or installation fails.” Retain all platform safety warnings. |
| docs/member/README.md · “Choose Sign In with Google on Windows or Sign in with Google on Android.” / “On Android the address is built into the app. If missing, ask for a configured build.” | “On Windows choose Join a group first. On Android use Sign in with Google only in your admin’s configured build. You cannot paste Windows setup into it.” |
| docs/member/README.md · “Windows shows Quantum-Safe Private (ML-KEM-768) and Android shows Post-Quantum Sealed.” and mode comparison rows | Lead with Windows Protected mail. Move Android’s Post-Quantum Sealed, Secure Web Link and Standard Cleartext labels into the custom-build sidebar. |
| docs/group-admin/README.md · “Create a second Android client” / “Keep both client IDs.” / “Set GOOGLE_CLIENT_ID … to the two client IDs separated by a comma.” | “Start with one Desktop client. Only advanced admins building an Android APK need a second client. Add that ID to the server’s accepted IDs when applicable.” |
| docs/group-admin/README.md · “Build both clients.” / “Android needs a configured build.” | “Provide Windows first. Android is optional. Build, sign and test your own APK before offering it to members.” |
| RELEASING.md · “Android (unverified)”, “Replace both example values with your group’s settings before generating the Android project.” and “Put the final ZIP and APK …” | “Android — advanced / custom build by group admins only. Publish the general Windows ZIP alone. If offering Android, configure both build values and distribute the signed APK and checksum separately to the intended group.” Keep the signing warnings. |
| docs/ROADMAP.md · “Signed Windows installers and Android APKs so members can check the publisher.” / “A verified shared Google client so groups need less setup.” | “Prioritize signed Windows installers. Help advanced admins sign their custom Android builds. Each group supplies its own Google registration.” |
| QuMail/docs/android-usability-test.md · “Run … --usability … with the test Android OAuth ID” and QuMail/docs/DEVELOPMENT_TRACKING.md C6 “The default Google OAuth client ID is compiled into the app source.” | “This advanced test build requires your group server address, Android ID and matching signing identity. The ID comes from the build environment.” Mark older observations historical. |

Keep dated proof reports, factual architecture, Android risk disclosures and test commands as evidence. They do not promise an installable app. The scope here is public positioning, setup and release instructions, not rewriting past results.

## Acceptance tests and release gates

1. **Validator and storage.** Accept a complete Desktop file, valid invitation and manual pair. Reject a missing or blank secret and an ID alone. Reject web, Android-shaped, service-account, array, wrong types, malformed JSON, oversize, hostile endpoints and pasted URLs. Exercise picker cancel, read-only and concurrent writes, fallback paths, conflicts, rollback, replacement, removal and restart. Assert secrets never enter logs, token caches, bundles, ordinary UI state or analytics. Test explicit reveal, masking, clipboard expiry, checksum failure and a forged but checksummed server. Check a clean packaged startup without Google data. The existing test_bundled_oauth_config_is_used_when_no_user_override expects the opposite. Preserve it as a legacy-loader compatibility test if retained, add a separate release-path no-bundle assertion and review the contract change explicitly.
2. **Screen and bridge.** Cover both choices with no account or address, every error row, Back, resume, consent gating, empty setup recovery without Settings, one browser launch per click, cancellation, stale callback rejection, timer agreement, permission denial, expired grants, account switching, locked profile and offline startup. Callback success alone must never mark sign-in or enrollment complete. No guide network requests before a deliberate click.
3. **Protected mail.** Check missing, invalid, offline, redirected and reachable group services, failed enrollment, adding an address later, empty lookup, contact change and new device. Verify no downgrade, unchanged pins on cancellation, queued vs sent and retained drafts. Test recipient receipt and sender verification independently.
4. **Content and accessibility.** Check both rendered forms against the catalog, localized labels and fallback, all external link targets, keyboard-only and screen reader use, dark/light contrast, small windows, zoom and progress after a guide update. Test a nontechnical user finding setup without documentation or developer tools.
5. **Real account and phone required.** With consent, two disposable accounts and an empty profile, walk the console links, confirm current labels, test-only membership, downloaded format, all three setup paths, sign-in and refresh, publication behavior if authorized, Gmail sync and protected send/receipt. Record the first confusing step and redacted errors. Never publish just to exercise a test. Check Workspace policy and caps only where available. Verify a signed Android APK return path, ID audience, enrollment and changed-key warning on hardware. Do not infer success from mocks or old reports.

6. **Group transitions and method selection.** Check all three input methods, both token operations, confirmation before network access and no fallback to an ID alone. Verify the trial and production branches, warning vs policy block, cancellation, offline leave, late responses, failed cleanup, rejoining, account isolation, preserved pins and paused sends.

**Decided:** Windows first, invitation first, file second and manual credential pair third, one group per Windows profile, advanced admin-built Android APKs and a production recommendation for ongoing groups. Main risks are misleading Google warnings, trust in setup received from others, credentials leaking from files, broad Gmail permissions and carrying data across groups.

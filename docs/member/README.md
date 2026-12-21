# Join a QuMail group

**Windows first. Android needs an admin-built APK for now.**

Use a test Gmail account and a harmless message. These instructions describe the English controls in the source. Installation and screens are **(unverified)**.

## Get the app first

1. Ask your group admin for a Windows bundle, its SHA-256 checksum and a private invitation. A checksum is a file fingerprint. Confirm it through another trusted channel.
2. A source download is not an installer. If you see folders named QuMail and QuMail_App, stop here. Ask the admin to [build the Windows app](../../RELEASING.md). There is no ready-to-install app in this checkout.
3. On Windows open PowerShell in the download folder. For a file named QuMail.zip run `Get-FileHash .\QuMail.zip -Algorithm SHA256`. Compare all 64 characters. Stop on a mismatch. Matching numbers alone cannot prove who published the file.

## Install on Windows (unverified)

1. Right-click the verified ZIP and choose **Extract All…**. Keep all the extracted files together.
2. Open **QuMail-Test.exe**. Windows may show **Windows protected your PC** or **Unknown publisher** because the preview is unsigned. Stop and confirm the source with your admin. Do not turn off Windows protection.

## Android — advanced custom build only (unverified)

Use only your admin’s signed APK. Verify its checksum as above using the APK filename. Sign in with Google in that build. Windows invitations cannot configure it. Its modes are **Post-Quantum Sealed**, **Secure Web Link** and **Standard Cleartext**.

1. Copy the verified APK to the phone. Open it in **Files**. Installing outside the store is called sideloading.
2. If Android asks, open **Settings** and enable **Allow from this source** for Files only. Choose **Install**, then turn that permission off. Names vary by phone.
3. Android rejects unsigned APKs. Stop and ask your admin if verification or installation fails. If Play Protect warns you, stop and contact your admin. Keep your old app and keys.

<!-- first-run:begin -->

## Join a group on Windows

A group is the people you want to exchange protected messages with, such as a team, family or club.

The people you write to also need QuMail to read protected messages.

### 1. Connect your group's Google sign-in

Choose **Paste invitation code**. If needed, choose **Import Google setup file** with a Desktop app JSON file or **Enter details by hand** with both Client ID and Client secret. Never enter your Gmail password here.

Google treats desktop apps as public clients. Their client secret can’t be kept confidential. Your invitation includes that secret and may set your group server address. Share it only with your group through a channel you trust. Never post it publicly or commit it to GitHub.

If you don’t have an invitation, choose **I don't have one** and copy this message.

> Hi! I’d like to join our group in QuMail. Please send me our invitation code privately. If it doesn’t include the group server address, please send that too. Which developer email should I expect to see on Google’s sign-in screen?

Review the group name, Client ID and server. Compare all four blocks of the confirmation code with your admin. For an invitation with a server, only tick the following box after checking.

> I checked this code with my admin through another channel (a call or a different chat app)

Someone could change the server address in an invitation and send you to their own server.

### 2. Confirm your group server address

Group server address means the web address your group admin gave you; it starts with https://

Check the supplied address or enter it. **Check and continue** contacts that server. **Skip for now** saves only Google setup.

Ordinary Gmail works. You can’t send protected messages until you add the group server address in Settings → Group setup.

### 3. Sign in to Gmail

Members will see a request for broad Gmail access, including permission to read, send and permanently delete mail.

Read the terms and privacy policy. If you agree, tick the box and choose **Sign in with Google**.

Google may say it hasn't verified this app. That is expected for your group's own setup. Only continue if your group admin told you to expect it, and check the developer email shown is theirs.

If the developer email is missing or unfamiliar, stop and ask your admin. Otherwise, if you trust this setup, look for a link such as Advanced, then the option to continue to the app. Read the permissions and continue only if you agree. Never bypass a block.

QuMail needs every permission it asked for. Sign in again and leave every box ticked.

Try a protected message. Ask another member to sign in first. Choose Compose, enter their Gmail address, select Quantum-Safe Private and send a short test. Ask them to open it and confirm they can read it.

One group per Windows profile. In **Settings → Group setup**, add a missing address, replace setup or leave before joining another group. Check your Outbox first. Leaving signs accounts out locally. Keep your original keys and revoke access separately at Google if needed.

<!-- first-run:end -->

## Send a test (unverified)

1. Compare key fingerprints with the other member by phone before sending private content. Choose **Compose**. Enter one group member’s Gmail address, a subject and a harmless body.
2. Select PQ Mail. Windows shows **Quantum-Safe Private (ML-KEM-768)**.
3. Check the recipient and choose **Send**. If **Confirm Dispatch** appears, choose **Confirm & Send**. Ask the recipient to confirm receipt separately.

| Mode | What it means |
| --- | --- |
| PQ Mail | Encrypts to registered devices. PQ means post-quantum, designed for protection against future quantum computers. |
| WebLink | **Secure Private Link (Browser OTP)** on Windows. The browser opens encrypted content. Keep the whole link private. |
| Standard | **Standard Email (Cleartext)**. The email itself is readable by the mail provider. |

## Troubleshooting and FAQ (unverified)

- **Contact key changed** means the saved identity or devices differ. Cancel. Call the person on a number you already know. Compare every new fingerprint. Only approve if they match. Otherwise tell the admin.
- **Cannot check saved devices?** Check the address and connection. Retry later. Do not switch to Standard just to clear an error.
- **Google blocked sign-in?** Ask the admin to check the client registration and access limit.
- **Will reinstalling restore old messages?** No guarantee. Keep your original keys. Reinstalling Android removes saved contact fingerprints.
- **Can I use Outlook?** Gmail only at launch.

## Glossary

A directory is the group's address book for public keys. A public key lets others lock messages for you. A private key opens them. A signature helps check the sender and whether the message changed.

[Limits and reporting](../../SECURITY.md) · [Group setup](../group-admin/README.md)

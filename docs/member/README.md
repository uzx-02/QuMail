# Join a QuMail group

Use a test Gmail account and a harmless message. These instructions describe the English controls in the source. Installation and screens are **(unverified)**.

## Get the app first

1. Ask your group admin for a Windows bundle or an Android installation file (APK), its SHA-256 checksum and the directory address. A checksum is a file fingerprint. Confirm it through another trusted channel.
2. A source download is not an installer. If you see folders named QuMail and QuMail_App, stop here. Ask the admin to [build the apps](../../RELEASING.md). There is no ready-to-install app in this checkout.
3. On Windows open PowerShell in the download folder. For a file named QuMail.zip run `Get-FileHash .\QuMail.zip -Algorithm SHA256`. For Android use the APK filename instead. Compare all 64 characters. Stop on a mismatch. Matching numbers alone cannot prove who published the file.

## Install on Windows (unverified)

1. Right-click the verified ZIP and choose **Extract All…**. Keep all the extracted files together.
2. Open **QuMail-Test.exe**. Windows may show **Windows protected your PC** or **Unknown publisher** because the preview is unsigned. Stop and confirm the source with your admin. Do not turn off Windows protection.

## Install on Android (unverified)

1. Copy the verified APK to the phone. Open it in **Files**. Installing outside the store is called sideloading.
2. If Android asks, open **Settings** and enable **Allow from this source** for Files only. Choose **Install**, then turn that permission off. Names vary by phone.
3. Android rejects unsigned APKs. Ask for a signed test APK if installation fails. If Play Protect warns you, stop and contact your admin. Keep your old app and keys.

## First sign-in (unverified)

1. Read the terms and privacy policy. If you agree, check the box. Choose **Sign In with Google** on Windows or **Sign in with Google** on Android.
2. Pick the test Gmail account. Google may say **Google hasn’t verified this app** because the group’s app requests broad mailbox permissions without completed Google review. Stop if the name, permissions or owner surprise you. Confirm them with your admin before granting access.
3. On Windows open **Settings → General → Directory address**. Paste the group's HTTPS address and choose **Save directory address**. Reopen settings to check it. On Android the address is built into the app. If missing, ask for a configured build.
4. Have the other member sign in too. Compare key fingerprints with them by phone before sending private content.

## Send a test (unverified)

1. Choose **Compose**. Enter one group member’s Gmail address, a subject and a harmless body.
2. Select PQ Mail. Windows shows **Quantum-Safe Private (ML-KEM-768)** and Android shows **Post-Quantum Sealed**.
3. Check the recipient and choose **Send**. If **Confirm Dispatch** appears, choose **Confirm & Send**. Ask the recipient to confirm receipt separately.

| Mode | What it means |
| --- | --- |
| PQ Mail | Encrypts to registered devices. PQ means post-quantum, designed for protection against future quantum computers. |
| WebLink | **Secure Private Link (Browser OTP)** on Windows or **Secure Web Link** on Android. The browser opens encrypted content. Keep the whole link private. |
| Standard | **Standard Email (Cleartext)** or **Standard Cleartext**. The email itself is readable by the mail provider. |

## Troubleshooting and FAQ (unverified)

- **Contact key changed** means the saved identity or devices differ. Cancel. Call the person on a number you already know. Compare every new fingerprint. Only approve if they match. Otherwise tell the admin.
- **Cannot check saved devices?** Check the address and connection. Retry later. Do not switch to Standard just to clear an error.
- **Google blocked sign-in?** Ask the admin to check the client registration and access limit.
- **Will reinstalling restore old messages?** No guarantee. Keep your original keys. Reinstalling Android removes saved contact fingerprints.
- **Can I use Outlook?** Gmail only at launch.

## Glossary

A directory is the group's address book for public keys. A public key lets others lock messages for you. A private key opens them. A signature helps check the sender and whether the message changed.

[Limits and reporting](../../SECURITY.md) · [Group setup](../group-admin/README.md)

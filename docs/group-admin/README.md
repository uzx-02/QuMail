# Set up a group

Plan for about an hour and careful work (unverified). Google review can take longer. One-click setup and signed invitation QR codes are planned. Today each group needs its own directory, a service that lists the public keys of members' devices. It also hosts WebLinks.

## Accounts and permission (unverified)

1. Get a Google account for app registration, a Cloudflare account for the directory and a Brevo account for emailed verification codes. Verify your sender address with Brevo.
2. In Google Cloud create a project. Enable **Gmail API** in **APIs & Services → Library**. Open **Google Auth Platform → Branding** and fill in the app name, support address and contact information.
3. In **Audience** choose the appropriate audience. In **Data Access** declare the permissions requested by the clients. OAuth means Google lets the app access mail with the member's permission.
4. In **Clients → Create client**, choose **Desktop app**. Download its JSON configuration to a private folder. Create a second **Android** client for package `com.qumail.test` and the SHA-1 fingerprint of the signing certificate used for the APK. Keep both client IDs.
5. For external Gmail use, **Testing** allows up to 100 listed test users. Mail authorizations expire after seven days. Use **Publish app** to move to **In production** when eligible. Publishing does not complete verification. An unverified app requesting sensitive or restricted access can show a warning and face a separate 100-user cap. Follow Google's review requirements before wider use. [Publishing status](https://support.google.com/cloud/answer/15549945) and [unverified apps](https://support.google.com/cloud/answer/7454865).

## Try the service on this computer

Wrangler runs the Cloudflare program, called a Worker. D1 stores directory records. From the project root in PowerShell with Node installed, use these commands. The local test used Wrangler 4.176.0. Use only made-up data.

```powershell
Set-Location QuMail/cloud_directory
npm.cmd ci
.\node_modules\.bin\wrangler.cmd --version
.\node_modules\.bin\wrangler.cmd d1 execute DB --local --file schema.sql
.\node_modules\.bin\wrangler.cmd dev --local --port 8787 --var DIRECTORY_PEPPER:local-test-only
```

In a second PowerShell window run `(Invoke-RestMethod http://localhost:8787/api/v1/health).status`. Expect **healthy**. Stop the server with Ctrl+C. This check does not test Gmail or code delivery.

## Put your own directory online (unverified)

1. Stay in QuMail/cloud_directory. Edit wrangler.toml in a private checkout. Never commit these changes. Use the top section, not env.dev. Set a unique Worker name. Set ENVIRONMENT to production and DEV_MOCK_OTP to false. Keep the DB binding. Never use the local test secret online.
2. Sign in and create your database. Replace the example name below with your unique name.

```powershell
.\node_modules\.bin\wrangler.cmd login
.\node_modules\.bin\wrangler.cmd d1 create my-group-db
```

3. In wrangler.toml set database_name and database_id from the result. Check the account and database before initializing an **empty** database. Set GOOGLE_CLIENT_ID in the top [vars] section to the two client IDs separated by a comma. Set BREVO_SENDER_EMAIL to the verified sender.
4. Enter secrets only at the prompts. DIRECTORY_PEPPER is a random 256-bit secret written as 64 hexadecimal characters used to disguise address records. Generate it in a password manager and back it up. Do not change it during updates. Use your Brevo API key for the second prompt. If Wrangler asks to create the named Worker, confirm the account and name first.

```powershell
.\node_modules\.bin\wrangler.cmd d1 execute DB --remote --file schema.sql
.\node_modules\.bin\wrangler.cmd secret put DIRECTORY_PEPPER
.\node_modules\.bin\wrangler.cmd secret put BREVO_API_KEY
.\node_modules\.bin\wrangler.cmd deploy
```

5. Check the returned HTTPS address with /api/v1/health appended. Give members the address without that path. [Build both clients](../../RELEASING.md). Windows members enter the address in **Settings → General → Directory address**. Android needs a configured build. Test with two accounts before inviting anyone.
6. For updates, back up D1 and the private configuration. Review migrations before applying them. Run local checks again and deploy compatible clients and Worker together. Do not reinitialize a live database.

## Costs and trust (unverified)

[Workers Free](https://developers.cloudflare.com/workers/platform/pricing/) includes 100,000 requests a day with CPU limits. [D1 Free](https://developers.cloudflare.com/d1/platform/pricing/) includes five million rows read and 100,000 written per day. [Brevo](https://www.brevo.com/pricing/) limits free delivery. Check current quotas before inviting members. Exceeding limits can interrupt service or require a paid plan.

The operator receives addresses, device IDs, public certificates and enrollment identity information. They do not normally receive private keys, Gmail access tokens or readable PQ message bodies. They can substitute keys on first contact or change the browser code to read WebLink secrets. [Read the security limitations](../../SECURITY.md).

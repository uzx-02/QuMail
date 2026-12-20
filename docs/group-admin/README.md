# Set up a group

**Windows first. Android needs an admin-built APK for now.**

Plan for about an hour and careful work (unverified). Google review can take longer. One-click setup and signed invitation QR codes are planned. Today each group needs its own directory, a service that lists the public keys of members' devices. It also hosts WebLinks.

<!-- first-run:begin -->

## Set up for my group on Windows

Set up Google sign-in for yourself or your group. You’ll need a Google account and a browser. Your progress stays on this computer.

Open **Set up for my group**. Tick completed tasks as you go. Google labels and links may vary.

### 1. Get Gmail ready for your group

[Open Google Cloud](https://console.cloud.google.com/projectcreate). Choose a project name. Select your organization and location if asked. Choose Create, then select the new project.

[Open Gmail API](https://console.cloud.google.com/apis/enableflow%3Bapiid%3Dgmail.googleapis.com). Check the project name on each Google page. Choose Enable. If already enabled, continue. You can also find Gmail API under APIs & Services → Library.

### 2. Choose who can sign in

[Open Branding](https://console.developers.google.com/auth/branding). Under Google Auth platform → Branding, choose Get started if asked. Enter App name and User support email. Select External for personal Gmail or Internal only for your eligible organization. Add contact information, review the policy and choose Continue and Create if you agree.

[Open Audience](https://console.developers.google.com/auth/audience). During Testing, add yourself so you can test sign-in before publishing. Under Test users → Add users, enter your Gmail address and a second tester’s address. Choose Save. Internal accounts follow organization policy.

### 3. Choose what QuMail can do

[Open Data Access](https://console.developers.google.com/auth/scopes). Choose Add or Remove Scopes. Select all four Windows permissions below and save. Each member still decides whether to grant access.

Members will see a request for broad Gmail access, including permission to read, send and permanently delete mail.

- `https://mail.google.com/`
- `openid`
- `https://www.googleapis.com/auth/userinfo.email`
- `https://www.googleapis.com/auth/userinfo.profile`

### 4. Get your Windows sign-in file

[Open Clients](https://console.developers.google.com/auth/clients). Choose Create Client → Application type → Desktop app. Enter a name, then Create. Download the JSON file while the result is open. Keep it private. Import the file below.

Choose **Import Google setup file** in QuMail. Confirm the Client ID. This is a Web client. Create a client of type Desktop app and download that file.

### 5. Test sign-in and publish for your group

Choose **Test Google sign-in** with your own account.

We recommend publishing for regular group use. Use Testing only for a short trial. In Testing, each member’s Gmail access expires after 7 days and they must sign in again.

Publishing doesn’t verify the app. Warn members about Google’s unverified-app screen and tell them which developer email to expect. Google limits projects showing that warning to 100 new users in total per project. Publishing doesn’t reset it. Testing separately allows up to 100 listed testers.

[Open Audience](https://console.developers.google.com/auth/audience). After testing with your own account, review who can join. Under Publishing status choose Publish app, confirm and check for In production. Sign in again after publishing.

[Review verification requirements](https://support.google.com/cloud/answer/7454865). Review Google’s requirements before wider use. You may need to submit your app for verification.

### Set up your group server

Set up a private Cloudflare Worker and an empty D1 database. Use a private checkout of QuMail/cloud_directory with Node installed. Verify a sender with Brevo for email codes. Never commit settings or secrets.

Run npm.cmd ci, then .\node_modules\.bin\wrangler.cmd login. For each command below use that same wrangler.cmd executable. Confirm the account. Run d1 create my-group-db with a unique name.

In wrangler.toml use the top section, not env.dev. Set a unique Worker name. Keep binding DB and set database_name and database_id from creation. Set ENVIRONMENT to production, DEV_MOCK_OTP to false, GOOGLE_CLIENT_ID to your Desktop Client ID and BREVO_SENDER_EMAIL to your verified sender. Never use the Client secret here.

Only on the new empty database run d1 execute DB --remote --file schema.sql. Generate and back up a random 64-hex-character DIRECTORY_PEPPER. Run secret put DIRECTORY_PEPPER and secret put BREVO_API_KEY. Enter each value only at its prompt. Keep the pepper unchanged across upgrades.

Run deploy. Copy the returned HTTPS address without any path. Use Check and continue to test it. Confirm device registration and exchange a harmless protected message with a second tester before inviting others. Back up D1 and review migrations before updates. Never reinitialize a live database.

Windows first. Android is advanced / custom build only. If you build and sign an APK for your group, register its package and signing fingerprint separately and add that Client ID to GOOGLE_CLIENT_ID, separated by a comma.

### Invite your members

Choose **Share** or **Settings → Group setup → Invite your members**. Enter an optional group name (up to 40 characters), then **Show invitation code** and **Copy invitation code**.

Google treats desktop apps as public clients. Their client secret can’t be kept confidential. Your invitation includes that secret and may set your group server address. Share it only with your group through a channel you trust. Never post it publicly or commit it to GitHub.

Someone could change the server address in an invitation and send you to their own server.

Call each member to compare the confirmation code in four blocks. Tell them which developer email to expect. Hide the code and clear clipboard history.

Without an invitation, share the Desktop file privately and give members the address separately. In a trial, add each tester first. Send the [member guide](../member/README.md).

<!-- first-run:end -->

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

3. In wrangler.toml set database_name and database_id from the result. Check the account and database before initializing an **empty** database. Set GOOGLE_CLIENT_ID in the top [vars] section to your Desktop Client ID. Only for an optional custom Android build, register com.qumail.test with its actual signing SHA-1 and append the Android Client ID separated by a comma. Set BREVO_SENDER_EMAIL to the verified sender.
4. Enter secrets only at the prompts. DIRECTORY_PEPPER is a random 256-bit secret written as 64 hexadecimal characters used to disguise address records. Generate it in a password manager and back it up. Do not change it during updates. Use your Brevo API key for the second prompt. If Wrangler asks to create the named Worker, confirm the account and name first.

```powershell
.\node_modules\.bin\wrangler.cmd d1 execute DB --remote --file schema.sql
.\node_modules\.bin\wrangler.cmd secret put DIRECTORY_PEPPER
.\node_modules\.bin\wrangler.cmd secret put BREVO_API_KEY
.\node_modules\.bin\wrangler.cmd deploy
```

5. Use **Check and continue** with the returned HTTPS address. [Provide Windows first](../../RELEASING.md). Test with two accounts before inviting anyone. Build, sign and test your own Android APK before offering it separately.
6. For updates, back up D1 and the private configuration. Review migrations before applying them. Run local checks again and deploy compatible clients and Worker together. Do not reinitialize a live database.

## Costs and trust (unverified)

[Workers Free](https://developers.cloudflare.com/workers/platform/pricing/) includes 100,000 requests a day with CPU limits. [D1 Free](https://developers.cloudflare.com/d1/platform/pricing/) includes five million rows read and 100,000 written per day. [Brevo](https://www.brevo.com/pricing/) limits free delivery. Check current quotas before inviting members. Exceeding limits can interrupt service or require a paid plan.

The operator receives addresses, device IDs, public certificates and enrollment identity information. They do not normally receive private keys, Gmail access tokens or readable PQ message bodies. They can substitute keys on first contact or change the browser code to read WebLink secrets. [Read the security limitations](../../SECURITY.md).

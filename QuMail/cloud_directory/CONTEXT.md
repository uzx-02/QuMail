# Cloud directory and WebLinks

[Change map](../../CONTEXT.md) · [Desktop guidance](../AGENTS.md)

The [Worker entry point](src/index.ts) handles identity lookup, authenticated device operations and WebLinks.
The clients seal ordinary mail locally. The Worker serves encrypted WebLink data and browser viewer code.

## OTP delivery

Set `BREVO_SENDER_EMAIL` to a verified Brevo sender address in each deployed Worker environment alongside `BREVO_API_KEY`. Both device enrollment and WebLink access use this sender. Missing settings return HTTP 503 unless `DEV_MOCK_OTP` is `true`.

## Request paths

- `fetch` routes authentication challenges, session creation and directory lookup. Compare requests with [CloudDirectoryClient.lookup](../core/cloud_directory.py) and [CombinedGmailTransport](../../QuMail_App/src/bridge/MailTransport.ts).
- WebLink uploads store ciphertext chunks with identifiers and IVs in D1. Trace download through the viewer in the same module. `scheduled` handles expiry cleanup.
- Compare the [schema](schema.sql) with [migrations](migrations/) before changing queries. Check the environment and D1 binding in [wrangler.toml](wrangler.toml) and [wrangler.test.toml](wrangler.test.toml).

## Change impact

Chunk limits and field names affect [mobile uploads](../../QuMail_App/src/bridge/Attachments.ts), [CloudDirectoryClient.create_weblink](../core/cloud_directory.py) and the viewer.
A directory response change need not alter the [protected MIME format](../core/crypto_envelope/CONTEXT.md).
The [Flask directory](../services/directory/server.py) is a separate development harness.

Check [local D1 attachment behavior](attachment.test.cjs) and [desktop directory tests](../tests/test_cloud_directory.py).

## D1 setup

Create separate development and test databases with `npx wrangler d1 create <database_name>` using each TOML file’s database name. Paste the returned ID into the matching `database_id` placeholders locally, including the dev override. Apply [schema.sql](schema.sql) to each empty database before deployment. Keep deployment IDs out of commits.

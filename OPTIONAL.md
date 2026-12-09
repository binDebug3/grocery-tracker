# Optional setup and features

## Local port

The default Docker setup is for use from the Docker host. If port 8765 is in
use, run `GROCERY_LOCAL_PORT=8766 docker compose up -d` and open
[port 8766](http://127.0.0.1:8766).

## Household access with OIDC and an HTTPS reverse proxy

Use the authentication override to share the app over HTTPS. It removes the
direct application port and publishes OAuth2 Proxy as the only entry point.
Tracker owners can invite household members from **Settings** after sign-in
is configured.

If you already use an authenticated installation, keep your `.env` and
include `compose.auth.yml` in the commands when you upgrade. Both configurations
use the same Compose project name and volumes. If switching from local mode,
the PostgreSQL password in `.env` must match the password already initialized
in the Temporal database volume. The fresh local stack uses `grocery-local`
unless you set `GROCERY_TEMPORAL_DB_PASSWORD`. To change an initialized
password, update the PostgreSQL role and `.env` together before restarting.

### Set up OAuth2 Proxy and sign-in

Start with the [environment template](.env.example). For a new installation,
copy it to `.env` and limit it to your user.

```sh
cp -n .env.example .env
chmod 600 .env
```

1. Register a confidential Authorization Code client with PKCE S256 at the
   [OIDC provider](https://oauth2-proxy.github.io/oauth2-proxy/configuration/providers/openid_connect/).
   Register the exact HTTPS callback on your public-facing proxy, such as
   `https://grocery.example.org/oauth2/callback`. The ID token must supply
   a stable `sub` and the account’s `email`.
2. Set `GROCERY_OIDC_ISSUER` to the discovery document’s issuer,
   `GROCERY_OIDC_REDIRECT_URL` to the registered callback, and set the client
   credentials and cookie secret in the deployment’s protected `.env`.
   Set `GROCERY_ADMIN_SUBJECT` to the intended admin’s subject for that client.
3. Keep `GROCERY_BIND_IP=127.0.0.1` when the HTTPS reverse proxy runs on the
   Docker host and can reach the loopback listener. For a remote proxy, set
   the specific Docker host address it reaches. Set `GROCERY_CADDY_IP` to
   the trusted proxy's source address as seen by OAuth2 Proxy.
   Restrict access to the published port to that proxy. Configure the
   identity provider’s application access policy. If appropriate, set
   `GROCERY_OIDC_EMAIL_DOMAINS` to a comma-separated allowlist.
   [OAuth2 Proxy configuration](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview/#environment-variables)

### Configure the HTTPS reverse proxy

Point your HTTPS site's upstream at OAuth2 Proxy on the address configured
by `GROCERY_BIND_IP` and `GROCERY_PORT` (8877 by default). For example, for
Caddy on the same host:

```caddyfile
grocery.example.org {
    reverse_proxy 127.0.0.1:8877
}
```

Use the same HTTPS hostname in the OIDC registration and
`GROCERY_OIDC_REDIRECT_URL`. If you use the bundled
[Caddy route](Caddyfile.route), set `GROCERY_UPSTREAM` to the same upstream.

```sh
docker compose -f compose.yml -f compose.auth.yml config -q
docker compose -f compose.yml -f compose.auth.yml up -d --build
docker compose -f compose.yml -f compose.auth.yml ps
```

Sign in using the configured admin account. Upload a test receipt and confirm
it reaches OCR review. Verify that an unassigned account cannot open the
receipt or photo.

### Add a sign-in choice to an existing Authentik installation

Keep the Grocery Tracker provider, issuer, client, callback, and admin subject
in place. Add an upstream source such as [Google](https://docs.goauthentik.io/users-sources/sources/social-logins/google/)
or [GitHub](https://docs.goauthentik.io/users-sources/sources/social-logins/github/)
in Authentik. Expose it in the intended authentication flow and retain the
Grocery Tracker application’s user or group policy. Verify the flow on a
test account first. Link any new sign-in method to the existing Authentik
account through its [connected services](https://docs.goauthentik.io/users-sources/user/user-interface/#connected-services).
Tracker membership and admin access follow the issuer’s stable `sub`. Use
a fresh database or plan an explicit identity migration when changing the
issuer for an existing installation.

After authorization, verify the original sign-in and the new method from
separate private browser sessions. An owner and a member should each see
the same trackers and permissions through both methods. Check that an
unassigned identity cannot open a protected receipt or its photo. To roll
back a new sign-in choice, remove it from the authentication flow and
recheck the original method.

## Export purchase history and receipt comparisons

In **Receipts**, tick the confirmed receipts you want, or choose **All
confirmed receipts** in the export dialog. Both exports are scoped to the
active tracker and exclude unconfirmed and trashed receipts.

- **Export purchase CSV** downloads one row per purchase item. It includes the
  receipt ID, date, store, item, category, original quantity and unit, line
  amount paid, and normalized price and unit. Weight-based prices use pounds.
  Missing or unusable quantities leave the normalized fields blank.
- **Export comparisons** downloads a ZIP with the saved parse, corrected
  receipt, OCR text, and parser version when available. Use **Download
  comparison** in a confirmed receipt for a single JSON file. Both flows can
  include original photos, which are off by default.

For recovery, use the [volume and database backup instructions](COMMANDS.md#backup-and-rollback).

## Optional AI receipt checks and item merges

Set `GROCERY_AI_API_URL` to the complete
OpenAI-compatible chat-completions URL, set `GROCERY_AI_MODEL`, and add
`GROCERY_AI_API_KEY` if required in the protected service `.env`. Use HTTPS
for hosted providers. For a local provider use an address reachable from the
app container. Tracker owners choose whether receipt checks and merge suggestions run and whether
each request needs preview approval. Test with a synthetic message from
Settings. The app allows 125 seconds for a provider response. OAuth2 Proxy
allows 150 seconds so it can return the app's result after a cold model load.
For a local provider that has moved, check both its listener address
and reachability from inside the Grocery container before testing inference.
Receipt checks and the connection test use `reasoning_effort=none` by default
for Ollama-style `gemma4:` tags. This leaves the token budget for the answer.
Set `GROCERY_AI_RECEIPT_REASONING_EFFORT=default` to omit the reasoning field,
or set a value supported by the configured provider. Other models use their
provider default when the setting is blank.

The default local Compose stack can reach the provider using its standard
network. For the authenticated stack, add the AI network override when
deploying so the app can reach a provider outside its internal network.

```sh
docker compose -f compose.yml -f compose.auth.yml -f compose.ai.yml up -d
```

In receipt review, check suggested changes against the cited OCR lines.
Predicted categories stay marked as unverified until changed or confirmed.
For similar items in **Insights**, **Accept** keeps the name on the
suggestion and **Review** lets you choose which name to keep.

## Run without Docker

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run
`uv run --locked --no-dev -m grocery_tracker.app` from the repository root and
open `http://127.0.0.1:8765`. uv uses Python 3.13, the same minor version as the
container. This loopback preview supports uploads and photo-free manual entry.
Set `GROCERY_DATA_DIR` to keep development data outside the checkout.

For OCR, start a local Temporal development server on `127.0.0.1:7233`.
Run `uv run --locked --group ocr rapidocr download_models`, then run
`uv run --locked --group ocr -m grocery_tracker.worker`
and start the web app with:

```sh
GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 uv run --locked --group ocr -m grocery_tracker.app
```

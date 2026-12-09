# Grocery Tracker container commands

Run these commands from the Grocery repository root.

## Start and verify

1. Follow [OIDC setup](#configure-oidc-for-a-fresh-installation) and fill in
   the application's settings.

   ```sh
   cp -n .env.example .env
   chmod 600 .env
   ```

2. Validate the configuration and launch the stack.

   ```sh
   docker compose config -q
   docker compose up -d --build
   docker compose ps
   ```

3. Check that the app, OCR worker, Temporal, PostgreSQL, and proxy reach
   `healthy`. Open the HTTPS URL and sign in as the configured admin.
   Upload a test receipt and confirm it reaches OCR review. Check that an
   unassigned account cannot access that receipt or its photo.

## Run a versioned release

Use the files from the [GitHub release](https://github.com/binDebug3/grocery-tracker/releases)
you want to run. The release images target Linux x86-64. Use a current
Docker Compose v2 release with support for the `!reset` tag. Configure
OIDC and `.env` as above, then pull and start the prebuilt images.

```sh
docker compose -f compose.yml -f compose.release.yml config -q
docker compose -f compose.yml -f compose.release.yml pull
docker compose -f compose.yml -f compose.release.yml up -d --no-build
docker compose -f compose.yml -f compose.release.yml ps
```

The override defaults to the version associated with the release files. Before
upgrading, back up your data and review the target release notes. If the
packages are private, sign in to GHCR with an account that has package read
access before pulling.

## Cut a container release

Set the release version in `pyproject.toml`, `compose.release.yml`, and the
Docker release link in `README.md`. Run
`uv lock` and include the updated lockfile with the version change. After the
changes are on `main`, push a matching tag such as `v0.5.1`. GitHub Actions
runs the checks, builds and smoke-tests all three containers, then pushes
versioned GHCR images and creates the GitHub release. Set the visibility of
all three packages in GitHub Packages to allow anonymous pulls when the
images are ready to share.

## Backup and rollback

Archive the `grocery_data` volume and dump both Temporal databases
(`temporal` and `temporal_visibility`) with `pg_dump -Fc` as one recovery
set. Preserve the protected `.env` separately. Use Compose `down` without
volume removal when stopping the stack. Before reverting across a schema
change, check compatibility and preserve a snapshot of any new writes.

## Refresh the product catalog

Run `uv run --locked --no-dev -m grocery_tracker.data.import_grocery_catalog --help` from the
repository root for the importer inputs. Pass the Grocery data volume as
`--data-dir` and an Open Food Facts CSV archive, USDA Branded CSV ZIP, or both.
Store the archives outside Git and back up the data volume first. The
importer replaces the catalog atomically after a successful import.
Reopen an unconfirmed receipt to verify name lookup.

## Configure federated sign-in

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

### Configure OIDC for a fresh installation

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

## Configure optional AI receipt checks

On an authorized deployment, set `GROCERY_AI_API_URL` to the complete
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

The main Compose file uses an internal app network. For an approved
deployment that needs to reach a provider outside that network, opt in once
from the Grocery repository root:

```sh
ln -s compose.ai.yml compose.override.yml
```

Docker Compose loads the override automatically. With explicit `-f`
arguments, include both files. The extra network attaches to the Grocery web app.

After deploying the approved Git revision, test with a receipt fixture that
has a missing purchase date or a totals mismatch. Cancel the preview once
and verify review remains available. Then send one request and compare the
correction with its cited OCR text before applying it. Also test a balanced
receipt with abbreviated produce and an empty category. Check that the
untouched review gets a readable name and an active category, and that a
saved draft keeps manual edits. In Insights, use two
same-unit fixture items with similar names. Verify the suggestion count
updates and the merge saves only after you choose which name to keep. Disable AI in Settings
to stop receipt checks. To remove the outbound network, unlink the local
`compose.override.yml` and recreate Grocery during an authorized
maintenance window.

# Grocery Tracker container commands

Run these from the repository root on VM 101. Before startup, confirm the Authentik application, CT 200 Caddy upstream and private listener, and the Caddy-only firewall rule for port 8877. The published port must not be reachable directly from other clients. Preserve both the receipt and Temporal database volumes during updates and rollback.

1. For a new installation, run `bash hosts/vm-docker/scripts/onboarding/onboard.sh` and enter service `grocery`, title `Grocery Tracker`, and slug `grocery-tracker`. After the provider exists, this asks for its client ID and secret, generates a cookie secret, writes mode-0600 `.env`, and validates Compose without starting it. For an existing installation, preserve its `.env` and Authentik credentials. Do not paste secrets into shell history or Git.
2. Add a random `GROCERY_TEMPORAL_DB_PASSWORD` to the existing mode-0600 `.env` if absent. Keep its value across updates. Before first startup, back up `grocery_grocery_data`. After deployment, use `pg_dump -Fc` for both `temporal` and `temporal_visibility`, and archive `grocery_grocery_data` in the same protected recovery set. Preserve `.env` separately. Validate configuration: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml config -q`.
3. Build and start with `stewfam start grocery`, or use its documented Compose command:

   ```sh
   sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml up -d --build
   ```
4. Check that the app, worker, Temporal, PostgreSQL, and OAuth2 Proxy are running and health checks pass: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml ps`.
5. Check the private URL: `curl -I https://grocery.stewfam.net/` should redirect an unsigned client to login. Test a real browser login and upload using the native image chooser, including a photo-library selection. The new receipt should move from `uploaded` to `needs_review` with recognized text, editable field suggestions, OCR score cues, and a subtotal plus tax check; confirmed purchases remain unchanged until saved. On iPhone, test the enlarged photo's close button, swipe-down dismissal, pinch zoom, **New category** selection, draft recovery after leaving the page, both Add item positions, and text selection by double tap. Move a duplicate receipt to Trash and verify the intended receipt remains. Confirm a categorized item, then open a second receipt with the same store and code to verify category reuse. Startup adds `item_code`, `deleted_at`, review-draft, and category-memory storage to existing databases; preserve the data volume and backup before rebuilding.
6. Download the [Open Food Facts CSV export](https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz) and/or the [USDA Branded CSV ZIP](https://fdc.nal.usda.gov/download-datasets/) on the VM host or another machine, and keep the archives outside Git. Preserve a backup of `grocery_grocery_data` before replacing a catalog. Run `.venv/bin/python scripts/import_grocery_catalog.py --data-dir /var/lib/docker/volumes/grocery_grocery_data/_data --off /path/to/en.openfoodfacts.org.products.csv.gz --usda /path/to/FoodData_Central_branded_food_csv_YYYY-MM-DD.zip` with permissions that allow writing the volume. The importer builds a new `catalog.sqlite` and atomically replaces the prior index only after success, so the stack can remain running. Provide either or both archive flags. Reopen an unconfirmed receipt: compare automatic names and one-tap catalog suggestions with the photo, edit an unmatched item, and select **Remember this name for next time**. A second receipt with the same store and code should use the saved name. Read recent logs: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml logs --tail=50`.
7. Stop the containers: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml down`.

The start command replaces the current grocery container and adds three internal containers. `down` preserves both named volumes; do not use `down -v`. To roll back this OCR deployment, restore the previous Compose and app revision, start the web app and proxy, and verify login and manual review. The added OCR table is ignored by the previous app revision; preserve both volumes and their backup archives for recovery. Do not delete Temporal's volume merely because the previous revision does not use it.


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

### Use a different OIDC issuer on a fresh installation

1. Register a confidential Authorization Code client with PKCE S256 at the
   [OIDC provider](https://oauth2-proxy.github.io/oauth2-proxy/configuration/providers/openid_connect/).
   Register the exact HTTPS callback on your public-facing proxy, such as
   `https://grocery.example.org/oauth2/callback`. The ID token must supply
   a stable `sub` and the account’s `email`.
2. Set `GROCERY_OIDC_ISSUER` to the discovery document’s issuer,
   `GROCERY_OIDC_REDIRECT_URL` to the registered callback, and set the client
   credentials and cookie secret in the deployment’s protected `.env`.
   Set `GROCERY_ADMIN_SUBJECT` to the intended admin’s subject for that client.
3. Set `GROCERY_BIND_IP` to the Docker host address used by the reverse
   proxy. `GROCERY_CADDY_IP` is the address of that trusted TLS reverse proxy.
   Restrict access to the published port to that proxy. Configure the
   identity provider’s application access policy. If appropriate, set
   `GROCERY_OIDC_EMAIL_DOMAINS` to a comma-separated allowlist.
   [OAuth2 Proxy configuration](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview/#environment-variables)
4. From the service directory, validate with
   `sudo docker compose -f compose.yml config -q`. After authorized startup,
   check that an unsigned request redirects to the expected issuer and that
   the intended admin can see the first tracker. Confirm an authorized member
   can open an invited tracker and an unassigned account cannot read its data.

## First shared-tracker cutover

1. Verify the intended owner's OIDC `sub` for the Grocery Tracker provider
   through the trusted Authentik admin interface. Set it as
   `GROCERY_ADMIN_SUBJECT` in the protected local `.env`. Keep the issuer and
   subject mapping stable. The configured subject gets global admin access and
   owns the first tracker on initial startup.
2. Rehearse against an isolated restored backup. The first app startup imports
   all existing history into **Groceries** in SQLite. Receipt IDs, child rows,
   original files, and workflow references stay in place. Compare receipt
   counts, spending totals, drafts, trash, and photo references before and
   after. Restart the isolated app and verify the tracker is imported once.
3. After deployment approval, verify the host checkout and pull the approved
   revision via Git. Stop incoming traffic and pause the app and OCR worker.
   Archive the grocery volume and dump both Temporal databases as a protected
   recovery set. Keep the previous revision and its matching backup available.
   Start the new revision and keep general traffic and the worker paused
   until the migrated data passes inspection.
4. Verify with the owner and a second Authentik account. Check a direct photo
   URL before sharing and after removing the member. Test a new tracker,
   invitation acceptance, and admin access. Verify the service health check,
   then resume regular access and confirm an upload reaches OCR review.
   Confirm the intended users are assigned to the Authentik application.
5. If cutover fails before opening to writes, stop the app and worker and
   restore the previous revision with its pre-migration recovery set. If the
   new version has accepted writes, first take a second recovery snapshot and
   reconcile those writes before restoring the old version. The old application
   treats the database as shared, so it must run against the pre-migration copy.

## Verify the usability and parser comparison update

Back up `grocery_data` before deploying the additive schema update through Git.
After startup, use a test receipt in a separate tracker. Confirm that moving a
row survives save and reopening, Back returns to the originating view, and
the Insights chart opens by Category with its legend below on an iPhone.
Check that history for one weighed item combines pounds and kilograms under
the same per-pound price basis and shows the original quantities.
Upload the same fixture photo twice under different filenames and choose
**Open existing receipt**. Review a second scan with the same store, date,
and total. Compare the photos, choose **Keep both**, and reopen the receipt
to verify the warning stays dismissed.
Check the dark receipt editor, category removal with both choices, category
restoration, and tracker members in Settings. Edit and delete a fixture rule
inline. Merge two same-unit items in Insights and verify their
printed-name and code rules appear in Rules. Check that a second receipt with
the same printed label and a changed code receives the saved name.

Using a read-only copy of `grocery.sqlite`, verify a newly parsed and confirmed
receipt has `parser_version`, `initial_parse_json`, and `final_review_json` in
`receipt_parse_comparisons`. Retain the backup and comparison table when
rolling back the app revision.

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
on the VM from the Grocery service directory:

```sh
ln -s compose.ai.yml compose.override.yml
```

`stewfam start grocery` now includes the AI overlay for validation and
startup on that checkout. Check the selected files with
`stewfam start grocery --dry-run`. If you invoke Compose directly with
explicit `-f` arguments, include both files. The bridge only attaches to
the Grocery web app.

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

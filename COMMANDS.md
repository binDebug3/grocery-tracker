# Grocery Tracker container commands

Run these from the repository root on VM 101. Before startup, confirm the Authentik application, CT 200 Caddy upstream and private listener, and the Caddy-only firewall rule for port 8877. The published port must not be reachable directly from other clients. Preserve both the receipt and Temporal database volumes during updates and rollback.

1. For a new installation, run `bash hosts/vm-docker/scripts/onboarding/onboard.sh` and enter service `grocery`, title `Grocery Tracker`, and slug `grocery-tracker`. After the provider exists, this asks for its client ID and secret, generates a cookie secret, writes mode-0600 `.env`, and validates Compose without starting it. For an existing installation, preserve its `.env` and Authentik credentials. Do not paste secrets into shell history or Git.
2. Add a random `GROCERY_TEMPORAL_DB_PASSWORD` to the existing mode-0600 `.env` if absent. Keep its value across updates. Before first startup, back up `grocery_grocery_data`. After deployment, use `pg_dump -Fc` for both `temporal` and `temporal_visibility`, and archive `grocery_grocery_data` in the same protected recovery set. Preserve `.env` separately. Validate configuration: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml config -q`.
3. Build and start with `stewfam start grocery`, or use its documented Compose command:

   ```sh
   sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml up -d --build
   ```
4. Check that the app, worker, Temporal, PostgreSQL, and OAuth2 Proxy are running and health checks pass: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml ps`.
5. Check the private URL: `curl -I https://grocery.stewfam.net/` should redirect an unsigned client to login. Test a real browser login and upload using both Camera and Photos. The new receipt should move from `uploaded` to `needs_review` with recognized text, editable field suggestions, OCR score cues, and a subtotal plus tax check; confirmed purchases remain unchanged until saved. On iPhone, test the enlarged photo's close button, swipe-down dismissal, and pinch zoom. The first run adds nullable `tax_cents` to the existing receipt table.
6. Read recent logs: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml logs --tail=50`.
7. Stop the containers: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml down`.

The start command replaces the current grocery container and adds three internal containers. `down` preserves both named volumes; do not use `down -v`. To roll back this OCR deployment, restore the previous Compose and app revision, start the web app and proxy, and verify login and manual review. The added OCR table is ignored by the previous app revision; preserve both volumes and their backup archives for recovery. Do not delete Temporal's volume merely because the previous revision does not use it.

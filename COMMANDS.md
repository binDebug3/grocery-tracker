# Grocery Tracker container commands

Run these from the repository root on VM 101. Before startup, create the Authentik application and provider described in [README.md](README.md), confirm the CT 200 Caddy upstream and private listener, inspect Docker firewall rules, and install the Caddy-only rule for port 8877. The published port must not be reachable directly from other clients. The named volume contains the receipt database and images; preserve it during updates and rollback.

1. Run `bash hosts/vm-docker/scripts/onboarding/onboard.sh` and enter service `grocery`, title `Grocery Tracker`, and slug `grocery-tracker`. After the provider exists, this asks for its client ID and secret, generates a cookie secret, writes mode-0600 `.env`, and validates Compose without starting it. Do not paste secrets into shell history or Git.
2. Validate configuration: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml config -q`.
3. Build and start with `stewfam start grocery`, or use its documented Compose command:

   ```sh
   sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml up -d --build
   ```
4. Check status: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml ps`.
5. Check the private URL: `curl -I https://grocery.stewfam.net/` should redirect an unsigned client to login. Test a real browser login and receipt upload after that.
6. Read recent logs: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml logs --tail=50`.
7. Stop the containers: `sudo docker compose --env-file hosts/vm-docker/services/grocery/.env -f hosts/vm-docker/services/grocery/compose.yml down`.

The start command replaces the current grocery container. Check the volume and back up its contents before any data migration. `down` preserves the named volume; do not use `down -v`. To roll back an access-path failure, stop only this Compose project, restore the prior Compose revision and localhost bind, and verify the local page before removing the new Caddy route or firewall rule. The prototype has no schema migration framework, so do not roll back after a database schema change without a tested backup restore.

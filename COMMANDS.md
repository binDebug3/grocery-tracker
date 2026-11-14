# Pantry Ledger container commands

Run these from the repository root on a machine with Docker Compose. These commands manage the local prototype only; they do not deploy it to VM 101. Its published port binds to host loopback, and its named volume contains the receipt database and images.

1. Validate configuration: `docker compose -f hosts/vm-docker/services/grocery/compose.yml config -q`.
2. Build and start with `stewfam start grocery`, or use its documented Compose command:

   ```sh
   sudo docker compose -f hosts/vm-docker/services/grocery/compose.yml up -d --build
   ```
3. Check status: `docker compose -f hosts/vm-docker/services/grocery/compose.yml ps`.
4. Check the page: `curl -f http://127.0.0.1:8877/` (use the `GROCERY_PORT` value if changed).
5. Read recent logs: `docker compose -f hosts/vm-docker/services/grocery/compose.yml logs --tail=50 grocery`.
6. Stop the container: `docker compose -f hosts/vm-docker/services/grocery/compose.yml down`.

The start command may replace the running container. Check the volume and back up its contents before any data migration. `down` preserves the named volume; do not use `down -v`. To roll back a code change, check out the prior revision, rebuild, and verify the page and receipt data. The prototype has no schema migration framework, so do not roll back after a database schema change without a tested backup restore.

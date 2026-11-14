# Pantry Ledger prototype

This is a **local prototype**, not a deployed VM 101 service. It provides a mobile-friendly receipt upload and review site, optional grocery photos, a persistent archive, and an explicit matching-rule editor. Originals are stored unchanged and named by SHA-256. A Temporal workflow verifies each image and marks the receipt ready for review. OCR, product suggestions, authentication, and verified backups are pending; the site never invents extracted items.

Home shows recent uploads, review count, and current-month spending. Receipt history can be searched by store, city, or date and filtered by status. Insights use confirmed purchases only, with category and store totals, repeat-item unit prices, and an item history view. Store comparisons are observed averages for the same saved item name and unit; package sizes and promotions may still differ. The prototype does not infer missing item details.

## Run locally

Use Python 3.10 or newer. For a UI-only prototype, run `python app.py` and open `http://127.0.0.1:8765`. Upload and manual review work without Temporal; receipts remain `uploaded` until reviewed. This loopback server has **no authentication** and must not be exposed to a network.

For the asynchronous workflow, install `temporalio` from `requirements.txt`, start a local Temporal development server on `127.0.0.1:7233`, run `python worker.py`, then run `GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 python app.py`. The worker moves saved receipts from `uploaded` through `processing` to `needs_review`. The UI remains available while it works. A failed Temporal start leaves the image saved and reports a processing warning; it does not discard the upload.

Set `GROCERY_DATA_DIR` to put the SQLite prototype database and images outside the checkout. The default `data/` directory is Git-ignored. Back up that directory as one recovery set. SQLite is for this local prototype; choose the deployment database and storage mount after validating the flow and backup plan. Original images may contain payment details and should be access-controlled and retained only as intended.

## Run with Docker

From the repository root, run `docker compose -f hosts/vm-docker/services/grocery/compose.yml up -d --build` and open `http://127.0.0.1:8877`. Set `GROCERY_PORT` before the command to choose another host port. The Compose service publishes to host loopback only because this prototype has no authentication. Its `grocery_data` volume contains both SQLite and images; preserve that volume when rebuilding or stopping the container, and back it up as one set. The Docker volume is separate from any data used by a direct `python app.py` run. See [COMMANDS.md](COMMANDS.md) for checks and shutdown.

The Compose service runs the upload and manual review site without Temporal. The optional worker remains available for a later, separately configured Temporal server. Do not publish this unauthenticated prototype to a LAN or reverse proxy.

## Next slice

Connect the selected local OCR engine as a Temporal activity. Store raw OCR output and model versions separately from confirmed fields, then apply exact store/code rules before model suggestions. Do not overwrite confirmed corrections on reprocessing. Test with the user's varied receipts without copying them into Git.

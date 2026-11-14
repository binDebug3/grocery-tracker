# Grocery Tracker prototype

This is a **testing prototype** on VM 101. The app and OAuth2 Proxy are running; the private Caddy URL redirects unauthenticated requests to sign-in, and the user verified login and intended Authentik access binding from a tailnet client. Receipt upload through that route is still awaiting a client-side check. The site provides mobile-friendly receipt upload and review, optional grocery photos, a persistent archive, and an explicit matching-rule editor. Originals are stored unchanged and named by SHA-256. The optional Temporal worker can recognize positioned receipt text with local RapidOCR and mark the receipt ready for review. Product suggestions, deployed OCR processing, and ongoing backup coverage are pending; the site never invents extracted items.

Home shows recent uploads, review count, and current-month spending. Receipt history can be searched by store, city, or date and filtered by status. Insights use confirmed purchases only, with category and store totals, repeat-item unit prices, and an item history view. Store comparisons are observed averages for the same saved item name and unit; package sizes and promotions may still differ. The prototype does not infer missing item details.

## Run locally

Use Python 3.10 or newer. For a UI-only prototype, run `python app.py` and open `http://127.0.0.1:8765`. Upload and manual review work without Temporal; receipts remain `uploaded` until reviewed. This loopback server has **no authentication** and must not be exposed to a network.

For the asynchronous workflow, install `requirements-ocr.txt`, start a local Temporal development server on `127.0.0.1:7233`, run `python worker.py`, then run `GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 python app.py`. The worker moves saved receipts from `uploaded` through `processing` to `needs_review`, saving raw OCR lines and confidence separately from confirmed purchases. The UI remains available while it works. A failed Temporal start leaves the image saved and reports a processing warning; it does not discard the upload.

Set `GROCERY_DATA_DIR` to put the SQLite prototype database and images outside the checkout. The default `data/` directory is Git-ignored. Back up that directory as one recovery set. SQLite is for this local prototype; choose the deployment database and storage mount after validating the flow and backup plan. Original images may contain payment details and should be access-controlled and retained only as intended.

## Run with Docker

The Docker setup uses OAuth2 Proxy and Authentik before any network access. Create the Authentik application **Grocery Tracker** with slug `grocery-tracker`, an OAuth2/OpenID confidential provider using authorization code with PKCE S256, and the exact redirect URI `https://grocery.stewfam.net/oauth2/callback`. Bind only intended users or groups. The expected issuer is `https://sso.stewfam.net/application/o/grocery-tracker/`. The [environment template](.env.example) and [commands](COMMANDS.md) cover local credentials and startup.

The app container has no host port. OAuth2 Proxy is the only published service, on VM 101's LAN address and port 8877. Caddy on CT 200 must proxy `grocery.stewfam.net` to that port, and VM 101's Docker firewall must allow only CT 200 to reach it. Keep Caddy's private tailnet listener policy; DNS alone does not restrict access. The `grocery_data` volume contains both SQLite and images; preserve it when rebuilding or stopping the container, and back it up as one set. This volume is separate from any data used by a direct `python app.py` run.

The Compose service runs the upload and manual review site without Temporal. The optional worker remains available for a later, separately configured Temporal server. Verify login, unauthorized rejection, and blocked direct VM access before using the private Caddy URL for receipts.

## Next slice

Benchmark RapidOCR on varied receipts, then apply exact store/code rules before model suggestions. OCR records never overwrite confirmed corrections on reprocessing. Keep sample receipts out of Git.

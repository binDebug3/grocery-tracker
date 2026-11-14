# Pantry Ledger prototype

This is a **local prototype**, not a deployed VM 101 service. It provides a mobile-friendly receipt upload and review site, optional grocery photos, a persistent archive, and an explicit matching-rule editor. Originals are stored unchanged and named by SHA-256. A Temporal workflow verifies each image and marks the receipt ready for review. OCR, product suggestions, authentication, backups, and deployment configuration are deliberately pending; the site never invents extracted items.

## Run locally

Use Python 3.10 or newer. For a UI-only prototype, run `python app.py` and open `http://127.0.0.1:8765`. Upload and manual review work without Temporal; receipts remain `uploaded` until reviewed. This loopback server has **no authentication** and must not be exposed to a network.

For the asynchronous workflow, install `temporalio` from `requirements.txt`, start a local Temporal development server on `127.0.0.1:7233`, run `python worker.py`, then run `GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 python app.py`. The worker moves saved receipts from `uploaded` through `processing` to `needs_review`. The UI remains available while it works. A failed Temporal start leaves the image saved and reports a processing warning; it does not discard the upload.

Set `GROCERY_DATA_DIR` to put the SQLite prototype database and images outside the checkout. The default `data/` directory is Git-ignored. Back up that directory as one recovery set. SQLite is for this local prototype; choose the deployment database and storage mount after validating the flow and backup plan. Original images may contain payment details and should be access-controlled and retained only as intended.

## Next slice

Connect the selected local OCR engine as a Temporal activity. Store raw OCR output and model versions separately from confirmed fields, then apply exact store/code rules before model suggestions. Do not overwrite confirmed corrections on reprocessing. Test with the user's varied receipts without copying them into Git.

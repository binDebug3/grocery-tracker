# Grocery Tracker

Grocery Tracker turns receipt photos into a shared purchase history. Upload
receipts, check the extracted items against the photos, and confirm the
purchases you want included in spending and price history.

## Review and insights

- **Receipts** supports single and batch uploads. Exact photo duplicates can
  be opened from the existing record. After parsing, a match on store, date,
  and total prompts you to compare the receipts before deciding whether to
  keep both.
  Use **Export comparisons** beside the receipt search to download selected
  confirmed receipts or all confirmed receipts in the active tracker.
- **Review** shows editable suggestions, OCR evidence, and a subtotal and tax
  check. Drafts save incomplete edits and row order. Confirmed changes can
  remember a name or category for matching printed items on later receipts.
  A stale edit stays visible if someone else saved the receipt first.
  **Download comparison** on a confirmed receipt includes the saved parse,
  corrected receipt, OCR text, and parser version when available. Original
  receipt photos are optional and excluded by default.
- **Insights** uses confirmed purchases. Compare spending, prices, and repeat
  purchase timing. Weight comparisons use a common per-pound basis and keep
  the original quantities in history. Merge review requires compatible units.
- **Settings** manages tracker membership, category availability, appearance,
  and optional AI. Owners can share a tracker by invitation.

### Optional AI assistance

Receipt parsing produces the first draft. AI can expand clear abbreviations
and fill missing categories from the tracker's active list. Predicted
categories show an **AI · Unverified** outline until changed or confirmed.
Apply factual corrections individually against the cited OCR lines. The
parsed draft remains available when the model is unavailable.

Insights can ask the model to review similar same-unit items. **Accept** keeps
the name shown on the suggestion. **Review** lets you choose the name to keep.
See [provider setup](COMMANDS.md#configure-optional-ai-receipt-checks).

## Run locally

From this directory, run `python -m grocery_tracker.app` and open
`http://127.0.0.1:8765`.
Use the same Python 3.13 version as the container for development. This
loopback preview supports upload and manual review without authentication.
Set `GROCERY_DATA_DIR` to keep development data outside the checkout.

For OCR, install both requirements files and start a local Temporal
development server on `127.0.0.1:7233`. Run `python -m grocery_tracker.worker`
and start the web app with:

```sh
GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 python -m grocery_tracker.app
```

## Run with Docker

See the [self-hosting guide](README.public.md) and
[container commands](COMMANDS.md) for startup, provider setup, and recovery.

## Code map

| Area | Start here |
| --- | --- |
| Navigation and tracker selection | [app.js](static/app.js), [settings.js](static/settings.js) |
| Uploads and receipt history | [receipt-list.js](static/receipt-list.js), [receipt-image.js](static/receipt-image.js) |
| Receipt editing, drafts, and AI proposals | [receipt-review.js](static/receipt-review.js) |
| Insights and merge review | [insights.js](static/insights.js), [merge-review.js](static/merge-review.js) |
| Browser requests and matching-rule editor | [api.js](static/api.js), [rules.js](static/rules.js) |
| HTTP routing, AI endpoints, and tracker administration | [app.py](grocery_tracker/app.py), [ai_requests.py](grocery_tracker/web/ai_requests.py), [tracker_requests.py](grocery_tracker/web/tracker_requests.py) |
| Database and reusable item rules | [schema.py](grocery_tracker/data/schema.py), [store.py](grocery_tracker/data/store.py), [item_rules.py](grocery_tracker/data/item_rules.py) |
| OCR, parsing, and review enrichment | [worker.py](grocery_tracker/worker.py), [receipt_parser.py](grocery_tracker/receipts/receipt_parser.py), [receipt_suggestions.py](grocery_tracker/receipts/receipt_suggestions.py) |

The worker retains the original OCR and the first parser result separately
from the confirmed review. The running parser lives in
`grocery_tracker/receipts/receipt_parser.py`.
The declarations in `formal_logic/` are a reference and are currently
outside the runtime path.

## Build container images

Run both builds from the Grocery repository root.

```sh
docker build --target app -t grocery-tracker:app .
docker build --target worker -t grocery-tracker:worker .
```

The worker build downloads the OCR models.

## Self-host

Use Docker Compose with an HTTPS reverse proxy and an OpenID Connect provider.
The Grocery checkout includes the app, OCR worker, OAuth proxy, and workflow
services. Follow the [setup and backup commands](COMMANDS.md).

## Tests

From the repository root, install the test dependencies and run the Python suite.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest
```

Run the offline forecast regression with
`node tests/frontend_grocery_forecast.cjs`. For the merge workflow, start
`python -m http.server --bind 127.0.0.1 8000` from the repository root and open
`http://127.0.0.1:8000/tests/frontend_grocery_merge.html`. Add `?mobile` to
test the narrow layout.

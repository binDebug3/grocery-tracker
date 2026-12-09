# Grocery Tracker — self-hosted grocery receipt and price tracking

Grocery Tracker is a self-hosted app that turns receipt photos into a shared
household purchase history. Upload a receipt, review the store, totals, and
line items extracted by OCR, then confirm the purchase. Use confirmed receipts
to track grocery spending by store or category and compare the unit prices
you paid for repeat purchases.

[Self-host with Docker Compose](#self-host-with-docker-compose) ·
[Try the local preview](#run-locally) ·
[Frequently asked questions](#frequently-asked-questions)

[![Get Docker images for v0.5.1](https://img.shields.io/badge/Docker-v0.5.1-2496ED?logo=docker)](https://github.com/binDebug3/grocery-tracker/releases/tag/v0.5.1)

![Grocery Tracker demo showing a receipt upload, side-by-side OCR review, an item-name correction, and the confirmed receipt](docs/images/receipt-review.gif)

*Review extracted items against the original receipt photo before confirming a
purchase. This demo uses a sample receipt.*

## Self-host with Docker Compose

For shared access and automatic receipt OCR, you'll need Docker Compose, an
HTTPS reverse proxy, and an OpenID Connect (OIDC) provider. The stack runs the
app and OCR worker alongside OAuth2 Proxy, Temporal, and PostgreSQL.

1. Open the Docker release above and download the source archive for that
   version. It contains the Compose files and environment template.
2. Register your app's HTTPS callback and configure the
   [OIDC provider and environment](COMMANDS.md#configure-oidc-for-a-fresh-installation).
3. Follow the [versioned image setup](COMMANDS.md#run-a-versioned-release)
   to pull the images and start the stack.
4. Sign in, upload a test receipt, review and confirm it, then open **Insights**
   to see the purchase in your spending history.

To build from a checkout, follow the [source setup](COMMANDS.md#start-and-verify).
See the [backup and rollback instructions](COMMANDS.md#backup-and-rollback)
before upgrading.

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

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run
`uv run --locked --no-dev -m grocery_tracker.app` from the repository root and
open `http://127.0.0.1:8765`. uv uses Python 3.13, the same minor version as the
container. This loopback preview supports upload and manual review without
authentication.
Set `GROCERY_DATA_DIR` to keep development data outside the checkout.

For OCR, start a local Temporal development server on `127.0.0.1:7233`.
Run `uv run --locked --group ocr rapidocr download_models`, then run
`uv run --locked --group ocr -m grocery_tracker.worker`
and start the web app with:

```sh
GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 uv run --locked --group ocr -m grocery_tracker.app
```

## Frequently asked questions

### Can I extract grocery receipt items without a paid AI API?

Yes. The Docker Compose stack includes a RapidOCR worker that extracts text
from receipt photos. The app parses that text into a draft you can edit before
confirming. AI-assisted receipt checks and item merge suggestions are optional
and use a [separately configured provider](COMMANDS.md#configure-optional-ai-receipt-checks).

### Can my household share a grocery tracker?

Yes. Tracker owners can invite other household members from **Settings**.
Members can review receipts and build a shared purchase history.

### Can I compare grocery prices across stores?

Yes. **Insights** compares unit prices from your confirmed receipts, so you
can see what you paid for the same item at different stores over time.
Weight-based prices are normalized to a per-pound basis.

![Rolled oats price history in Grocery Tracker, with a price-per-pound chart and ranges for two stores](docs/images/price-comparison.png)

*Six sample purchases show how price per pound compares across stores and
package sizes.*

### Where is my receipt data stored, and what should I back up?

The Docker deployment stores SQLite data and receipt photos in the
`grocery_data` volume. Back up that volume and both Temporal databases,
`temporal` and `temporal_visibility`, as one recovery set. Keep a separate
backup of your protected `.env` file.
[Backup and rollback instructions](COMMANDS.md#backup-and-rollback)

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

## Tests

From the repository root, use uv to run the same checks as CI.

```sh
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
uv run --locked pytest
```

Run the offline forecast regression with
`node tests/frontend_grocery_forecast.cjs`. For the merge workflow, start
`python -m http.server --bind 127.0.0.1 8000` from the repository root and open
`http://127.0.0.1:8000/tests/frontend_grocery_merge.html`. Add `?mobile` to
test the narrow layout.

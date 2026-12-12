# Grocery Tracker commands

Run these commands from the repository root. See the [quick start](README.md#quick-start)
for a local installation and [optional setup](OPTIONAL.md) for OIDC and AI.

## Deploy source changes to VM 101

Commit your changes and push them to `origin/main`, then run this from
`/home/dallin/repos/grocery-tracker` on VM 101:

```sh
./deploy.sh
```

The script fast-forwards the live `main` checkout, rebuilds the stack with
the authentication and AI overlays, and waits for the services to become
healthy before printing their status and the deployed revision.

## Run a versioned release

Download the Compose files from the [GitHub release](https://github.com/binDebug3/grocery-tracker/releases)
you want to run. The published images target Linux x86-64. Use the files and
images from the same tag and follow that release's setup instructions.

For a release that includes the localhost setup, run:

```sh
docker compose -f compose.yml -f compose.release.yml pull
docker compose -f compose.yml -f compose.release.yml up -d --no-build
```

For authenticated setup, configure [.env and the reverse proxy](OPTIONAL.md#household-access-with-oidc-and-an-https-reverse-proxy),
then include `-f compose.auth.yml` before `-f compose.release.yml` in both
commands. If the packages are private, sign in to GHCR before pulling.

## Cut a container release

Set the release version in `pyproject.toml`, `compose.release.yml`, and
`compose.auth.yml`. Run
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

## Code map

| Area | Start here |
| --- | --- |
| Navigation and tracker selection | [app.js](static/app.js), [settings.js](static/settings.js) |
| Uploads and receipt history | [receipt-list.js](static/receipt-list.js), [receipt-batch.js](static/receipt-batch.js), [receipt-image.js](static/receipt-image.js) |
| Receipt editing and drafts | [receipt-review.js](static/receipt-review.js), [receipt-items.js](static/receipt-items.js), [receipt-drafts.js](static/receipt-drafts.js) |
| Receipt suggestions and duplicate review | [receipt-ai-review.js](static/receipt-ai-review.js), [receipt-duplicates.js](static/receipt-duplicates.js) |
| Insights and merge review | [insights.js](static/insights.js), [purchase-forecast.js](static/purchase-forecast.js), [product-history.js](static/product-history.js), [history-links.js](static/history-links.js), [merge-review.js](static/merge-review.js) |
| Browser requests and matching-rule editor | [api.js](static/api.js), [rules.js](static/rules.js) |
| HTTP routing and receipt processing | [app.py](grocery_tracker/app.py), [receipt_requests.py](grocery_tracker/web/receipt_requests.py), [receipt_jobs.py](grocery_tracker/web/receipt_jobs.py) |
| Purchase and rule updates | [purchase_requests.py](grocery_tracker/web/purchase_requests.py), [rule_requests.py](grocery_tracker/web/rule_requests.py) |
| AI endpoints and tracker administration | [ai_requests.py](grocery_tracker/web/ai_requests.py), [tracker_requests.py](grocery_tracker/web/tracker_requests.py) |
| Database schema and upgrades | [schema.py](grocery_tracker/data/schema.py), [migrations.py](grocery_tracker/data/migrations.py) |
| Persistence and reusable item rules | [store.py](grocery_tracker/data/store.py), [receipt_records.py](grocery_tracker/data/receipt_records.py), [reviews.py](grocery_tracker/data/reviews.py), [purchase_history.py](grocery_tracker/data/purchase_history.py), [item_rules.py](grocery_tracker/data/item_rules.py) |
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

Run the offline frontend regressions with
`node tests/frontend_grocery_forecast.cjs` and
`node tests/frontend_price_comparison.mjs`. CI reports hand-maintained
source files over 600 lines as advisory warnings. For the browser workflow, start
`python -m http.server --bind 127.0.0.1 8000` from the repository root and open
`http://127.0.0.1:8000/tests/frontend_grocery_merge.html`. Add `?mobile` to
test the narrow layout.

# Grocery Tracker prototype

This is a **testing prototype** on VM 101. The app and OAuth2 Proxy are running; the private Caddy URL redirects unauthenticated requests to sign-in, and the user verified login and intended Authentik access binding from a tailnet client. An authenticated iPhone upload reached review with OCR text visible. The site provides mobile-friendly receipt upload and review, optional grocery photos, a persistent archive, and an explicit matching-rule editor. Originals are stored unchanged and named by SHA-256. The internal Temporal server, PostgreSQL persistence, and RapidOCR worker completed an end-to-end synthetic receipt test on VM 101. The app now proposes store, date, address, total, and item fields from OCR in the review form. Ongoing backup coverage is pending. Suggestions are editable and remain separate from confirmed purchases.

Home shows recent uploads, review count, and current-month spending. Receipt history can be searched by store, city, or date and filtered by status. Insights use confirmed purchases only. Click **Uncategorized** and choose a category from an item’s dropdown to save it. Click a repeat purchase’s name to rename its history across all dates. **Merge items** combines two names with the same unit. Both actions remember the chosen name for future receipts with a matching store and printed name or code. Review these matches under **Remembered names** and **Remembered categories** in Rules. Use each rule’s **Edit** and **Delete** actions directly in its list. The price range opens item history. **Spending over time** plots trailing 28-day totals sampled weekly. The chart opens by category using item prices. Switch it to Store to see receipt totals. Store comparisons show the observed unit price or range, the number of purchases, and the latest date. Pounds, ounces, kilograms, and grams share a per-pound comparison. Count and fluid units stay separate. The receipt history shows original quantities and units. The prototype does not infer missing item details.

On mobile, Home links directly from the review count to the next unconfirmed receipt. **Take photo** requests the rear camera on supported devices, and **Choose from library** opens the image picker. **Add grocery photo (optional)** reveals the same choices for groceries. Selected images appear as preview tiles that can be opened or removed. **Parse receipt** closes the upload dialog and shows progress while the image is stored and read. The review form appears once parsing finishes, or when the reviewer chooses **Enter details manually**. Confirming a new purchase returns to Home. Review shows editable item and tax suggestions, a running item-subtotal-plus-tax check against the printed total, and the source OCR text below the form. On wide screens, shared column headings introduce a single editable row per item. Matching totals stay collapsed; mismatches open a warning because discounts and fees may be present. OCR text scores appear as quiet green or amber item cues, with edited items marked separately; the score does not verify the product identity or category. The store location collapses when complete. Tapping a photo opens an in-page viewer with close, swipe-down, and pinch gestures. An unchanged confirmed receipt shows a disabled **Confirmed** button; editing it enables **Save changes**. Category selectors include **New category**; confirming a receipt remembers its categories for the same store and printed code, or exact printed name when no code appears. For OCR variations in apostrophes, spaces, or missing codes, suggestions can also use a category that agrees across matching confirmed purchases in the same store and tracker. Rules remains the explicit way to change item names and offers substring suggestions from prior merchants, printed item labels, saved names, and existing rules. The receipt database adds nullable `tax_cents` and `item_code` columns on first connection after their respective updates; previous purchase rows remain intact.

Product-name lookup runs against a local SQLite index built from downloadable Open Food Facts and USDA Branded CSV exports. The worker remains on the internal Docker network and performs catalog lookup locally. Import the archives separately with `scripts/import_grocery_catalog.py` into the `grocery_data` volume, then reopen a receipt to see new suggestions. A damaged check digit is tried as a second candidate. Strongly corroborated names fill automatically; weaker candidates appear as a one-tap suggestion so the reviewer can compare the photo. A generic catalog label never replaces a more specific printed name such as **Bell peppers**. Catalog coverage is incomplete: the observed `RKT HWN 60CT` code did not corroborate the catalog entry. Reviewers can edit any name and select **Remember this name for next time** to prefer their correction for the same store and either the item code or exact printed name. Remembered names outrank catalog suggestions and explicit rules. Name lookup does not change confirmed receipts.

Review autosaves incomplete edits to the service database and temporarily to the current browser. **Save draft** also saves explicitly without confirming. The Add item buttons insert at the top or bottom. Drag the handle beneath a row’s index to move it, or focus it and use the Up and Down arrow keys. Drafts and confirmed purchases save the displayed order. **Back** returns to the previous app view. OCR lines with a recognizable item name and code but unreadable price appear as items requiring a price check. Receipts can be moved to **Trash** and restored there; this excludes them from active lists, OCR scheduling, and insights while preserving shared, content-addressed photos. The reviewer's saved names remain authoritative; a few clear printed abbreviations are expanded only for unconfirmed suggestions. Name edits offer **Remember this name** by default. Verify the mobile double-tap selection behavior on an iPhone after deployment.

Receipt suggestions retain their source OCR text and row indexes for review. For split lines with tax-marked prices and adjacent item codes, the parser can recover names, prices, and produce weights when item prices match the printed subtotal and subtotal plus tax matches the total. Reopening an unconfirmed upload can refresh suggestions from saved OCR text. Saved draft fields take precedence. When a proposed total is below the item sum, the parser searches the saved OCR again for a viable printed total. Walmart savings lines and wrapped quantity details are handled separately from purchase rows. When a printed weight and rate do not reproduce the item price, the quantity stays blank for review and the item is excluded from weight comparisons until corrected. Receipt recognition uses RapidOCR and parsing rules. SQLite retains the first
successful parser output with its parser revision and the latest confirmed
review in `receipt_parse_comparisons`. Existing confirmed receipts have no
original parser snapshot unless one was recorded, and older unconfirmed
receipts can capture a baseline from saved OCR when first confirmed.

## Batch receipt uploads

Use **Choose from library** to select several receipt photos and remove
any extras before submitting. Each new receipt is queued independently.
The first new receipt opens for review as soon as it is saved. The batch
summary on Home and in review shows new, duplicate, and failed uploads.
Expand **View photos** to open an existing receipt or retry a failed upload.
An optional grocery photo is available with a single receipt.

## Duplicate receipts

A single upload of the same photo offers **Open existing receipt** or
**Upload anyway**, even if the file was renamed. Batch uploads skip exact
photo duplicates. After parsing, a matching
store, purchase date, and total shows a **Possible duplicate** warning.
**Compare receipts** shows both photos. **Keep both** saves the decision
for that pair in the tracker.

## Optional AI assistance

An instance operator can configure a chat-completions provider. A tracker
owner can enable checks in Settings. The receipt parser provides the first
draft. When a receipt opens for review, AI can expand clear printed item
abbreviations and fill missing categories from the tracker’s active list.
These suggestions fill untouched review fields. Predicted categories have a
dashed outline and an **AI · Unverified** label until you change the category
or confirm the receipt. Existing drafts retain their values and show applicable changes
as suggestions. Reviewers apply factual corrections individually against
cited OCR lines. Preview is enabled by default. The parsed draft remains
available if the provider is unavailable.

With AI enabled, Insights checks same-unit item pairs after relevant edits
and when the view opens. The provider sees shortlisted names, units, and
why each pair was selected. Insights shows when a check is running or finds
no matches. If the check fails, select **Retry merge check**.
**View possible merges** shows the suggestions.
Accept keeps the name shown in the list, chosen by purchase count with an
alphabetical tiebreaker. Review shows both names and lets you choose which to
keep. Cancel or Merge returns to the suggestions list. Dismiss hides a
suggestion for the session. See [provider setup](COMMANDS.md#configure-optional-ai-receipt-checks).

## Coming Up

Insights shows repeat purchases that may be due within seven days. Estimates
use the median of up to six recent gaps between confirmed purchases, with at
least four distinct purchase dates per item and unit. The list uses the
selected tracker’s full purchase history. Tap an item to open that history.

## Shared trackers

Signed-in users can create and switch trackers in the Trackers tile at the top of Settings. Each tracker has
its own receipts, photos, spending, rules, and learned corrections. In
Settings, owners and the global admin can rename the selected tracker, view
members and pending invitations, invite people, and remove members or revoke
invitations. When removing a category, they can move its saved items to **Uncategorized** or keep their existing labels. Restoring the category makes it available for future use. Appearance follows the system
theme by default, with Light and Dark overrides saved in the current browser.
The global admin sees all trackers in the switcher.

If someone saves the receipt or edits its items while you have it open,
your save will be rejected and your edits will stay visible. Reopen the
receipt to review the latest version before reapplying your edits.

Share the one-time invitation link with the intended recipient. It expires
after seven days and must be accepted using the matching sign-in email. If
the sign-in round trip drops the invitation, sign in and reopen the original
link. Every recipient needs access to the private site and its identity provider application. See [commands](COMMANDS.md) for the first tracker migration.

## Run locally

Use Python 3.10 or newer. For a UI-only prototype, run `python app.py` and open `http://127.0.0.1:8765`. Upload and manual review work without Temporal; receipts remain `uploaded` until reviewed. This loopback server has **no authentication** and must not be exposed to a network.

For the asynchronous workflow, install both `requirements.txt` and `requirements-ocr.txt`, start a local Temporal development server on `127.0.0.1:7233`, run `python worker.py`, then run `GROCERY_TEMPORAL_ADDRESS=127.0.0.1:7233 python app.py`. The worker moves saved receipts from `uploaded` through `processing` to `needs_review`, saving raw OCR lines and confidence separately from confirmed purchases. The UI remains available while it works. A failed Temporal start leaves the image saved and reports a processing warning; it does not discard the upload.

Set `GROCERY_DATA_DIR` to put the SQLite prototype database and images outside the checkout. The default `data/` directory is Git-ignored. Back up that directory as one recovery set. SQLite is for this local prototype; choose the deployment database and storage mount after validating the flow and backup plan. Original images may contain payment details and should be access-controlled and retained only as intended.

## Run with Docker

Docker uses OAuth2 Proxy with one OpenID Connect (OIDC) issuer. The
Stewfam deployment uses Authentik. To offer choices such as Google or GitHub,
add them through the identity provider. For a fresh installation, register
an HTTPS callback on your own hostname and configure your issuer and
client. See [federated sign-in setup](COMMANDS.md#configure-federated-sign-in).

For Stewfam, keep the existing Authentik configuration. Create the Authentik application **Grocery Tracker** with slug `grocery-tracker`, an OAuth2/OpenID confidential provider using authorization code with PKCE S256, and the exact redirect URI `https://grocery.stewfam.net/oauth2/callback`. Bind only intended users or groups. The expected issuer is `https://sso.stewfam.net/application/o/grocery-tracker/`. The [environment template](.env.example) and [commands](COMMANDS.md) cover local credentials and startup.

The app container has no host port. OAuth2 Proxy is the only published service, on VM 101's LAN address and port 8877. Caddy on CT 200 must proxy `grocery.stewfam.net` to that port, and VM 101's Docker firewall must allow only CT 200 to reach it. Keep Caddy's private tailnet listener policy; DNS alone does not restrict access. The `grocery_data` volume contains SQLite and images; preserve it when rebuilding or stopping the container. This volume is separate from any data used by a direct `python app.py` run.

The Compose stack keeps PostgreSQL, Temporal gRPC, and the OCR worker on an internal Docker network. Only OAuth2 Proxy publishes a host port. PostgreSQL persists workflow history in `temporal_data`; receipts and photos remain in `grocery_data`. Back up both Temporal databases with `pg_dump` and archive `grocery_data` as one recovery set; preserve the protected `.env` separately. A manual recovery set exists, but scheduled coverage and a restore test are pending. The OCR image downloads its pinned RapidOCR models during build, so processing does not depend on a model download at first upload. The worker handles one activity at a time to limit CPU pressure and retries saved uploads every minute when Temporal becomes available. Verify an authenticated iPhone receipt upload before relying on it.

## Next slice

The first iPhone receipt showed the OCR field suggestions after the updated deployment. The parser also handles directional street addresses, letter/zero city OCR mistakes, and receipt summaries whose amount boxes sit above their labels; it requires subtotal plus tax to reconcile with the total before accepting that combination. Check every suggestion against the image before confirming. Exact store/code rules rename and categorize matching suggested items. OCR records never overwrite confirmed corrections on reprocessing. Keep sample receipts out of Git.

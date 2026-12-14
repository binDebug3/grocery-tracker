# Grocery Tracker Changelog

Dated entries reflect changes recorded in the app’s published main branch.

## 0.5.6 — 2026-12-14

### Added

- Choose Green, Blue, Purple, or black-and-white Gray under **Settings → Appearance and display**, with Light, Dark, and System modes.
- Start new users in Green Light and retain existing saved appearance choices.

## 0.5.5 — 2026-12-14

### Fixed

- Show spending exclusion checkboxes in place of the receipt item drag handles only while **Exclude Items** mode is active.
- Place the compact, outlined **Exclude Items** button to the left of **Add discount** and explain the effect on spending totals in a desktop tooltip.

## 0.5.4 — 2026-12-13

### Fixed

- Upgrade existing local databases to support receipt item spending exclusions.

## 0.5.3 — 2026-12-13

### Added

- Exclude selected receipt items from period spending while keeping the original receipt total. Reopen **Exclude Items** to include them again.
- Use the **With excluded items** filter to find affected receipts.

## 0.5.2 — 2026-12-12

### Changed

- Split receipt parsing and review, HTTP handlers, database access, and browser workflows into focused modules. The existing API, interface, and database schema were preserved.
- Enabled strict mypy and additional Ruff checks for NumPy docstrings, line length, and complexity. Reorganized the regression tests by feature and added browser coverage for restoring drafts and reviewing duplicate receipts.

## 2026-12-12

### Added

- Added a Prices page with item search, branch and county filters, and per-item price history. It uses existing receipt details and lets you save corrections to the product variant, comparable quantity, unit, and county. Expected prices require three prior purchase dates. With less history, the page can show the last price paid, and missing weights are flagged separately.
- Added suggested and manual purchase history links for variants of the same item. Linked variants count together in Coming Up forecasts while keeping separate unit-price histories. Items bought once can appear in merge suggestions.
- Added a dedicated Receipt count tile in Insights and a **Select** action in Export comparisons when no receipts are selected.

### Changed

- Expanded receipt search to match item names, printed names, codes, and prices. Grouped Repeat Purchases actions beside search and moved link suggestions into the **Link purchase history** dialog.
- Repeat Purchases rows open the full linked history across stores and dates, including purchases outside the selected Insights period. Unit-price charts show one line per store. Selecting a chart point or purchase row opens the source receipt, scrolls to the matching item, and highlights it.
- Moved Rules into Settings and organized Settings into linked sections. Matched Home tile backgrounds in both themes and right-aligned the spending amount on mobile.
- Added progress feedback to receipt export downloads.

### Fixed

- Recovered prices detached from item names in Walmart and Costco OCR. Excluded payment rows from item lists while preserving usable receipt totals. [Parser change](https://github.com/binDebug3/grocery-tracker/commit/d8bfe9f)
- Aligned the Category dropdown with its heading and placed the remove button at the end of each row in the desktop receipt editor.
- Fixed the browser regression fixture to run in a same-origin page and exercise history navigation on desktop and mobile.

## 2026-12-11

### Added

- Suggested previously used store addresses when an address is blank. Added discount rows that reconcile receipt totals and stay out of purchase history. [Receipt editor change](https://github.com/binDebug3/grocery-tracker/commit/163fa17)

### Changed

- Moved **Add item** next to the Purchased items heading for easier manual entry.

## 2026-12-10

### Changed

- Unified the receipt-first upload layout on Home and in the new-receipt dialog.
- Added mobile swipe navigation between tabs, receipt date filters and sorting by date added or purchase date, and calendar-month ranges in Insights. Home opens Insights with the same spending period selected.

## 2026-12-09

### Added

- Added manual receipt entry without a photo and a flat purchase history export from the receipt list.
- Made the base Docker setup work on localhost without configuring an identity provider or reverse proxy. Added an on-host deployment script that fast-forwards the checkout, rebuilds with the sign-in and AI overlays, and waits for healthy services.

### Changed

- Refined the receipt photo shortcut and export comparison dialog. Cached Docker dependency layers across source and documentation edits.

### Fixed

- Restored the live app’s connection to Ollama by including the AI Compose overlay. Receipt AI checks now explain connection failures, timeouts, and unusable responses and offer a retry.

## 2026-12-08

### Added

- Added a receipt comparison export that captures automatic suggestions, including categories, before human edits.

### Changed

- Moved the app, container configuration, and tests into the standalone Grocery Tracker repository while preserving the existing deployment volumes. [Migration journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-08-grocery-external-checkout.md)

### Fixed

- Kept recognizable Smith’s items in receipt order, flagged unclear prices for review, and matched known label variants to remembered categories.
- Restored accurate Docker health reporting for the OAuth proxy. [Health check journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-08-grocery-proxy-healthcheck.md)

## 2026-12-07

### Changed

- Split the app into focused modules for receipt review, data storage, Insights, and request handling. [Code organization journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-07-grocery-code-organization.md)

### Fixed

- Scoped receipt writes to the authorized tracker and rejected stale saves that could overwrite newer edits.
- Added progress, retry, and empty-result states to AI merge suggestions. [Receipt integrity journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-07-grocery-receipt-integrity.md)

## 2026-12-06

### Changed

- Marked AI-predicted categories as unverified and preserved the markers across draft reloads. Added direct acceptance and prefilled review for AI merge suggestions. [AI receipt and merge journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-06-grocery-ai-receipt-and-merge-recap.md)

### Fixed

- Preserved the optional AI network during startup, allowed more time for cold inference, and disabled Gemma thinking by default for receipt checks and the Settings connection test to avoid empty answers.

## 2026-12-04

### Added

- Added batch receipt photo uploads with progress and review as soon as a receipt is ready. [Batch upload journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-04-grocery-batch-upload.md)

### Changed

- Ran optional AI enrichment after receipt parsing to fill missing categories and expand abbreviated names. Factual corrections stay available as individual review suggestions. [Receipt enrichment journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-04-grocery-ai-receipt-enrichment.md)
- Put receipt upload directly on Home, made the Home spending period configurable, and compacted the mobile receipt editor.
- Added search to both sides of manual item merges and included saved items without price comparisons. Made the Coming Up list expandable and opened purchase details from every Insights category.

### Fixed

- Updated cached purchase history when an edited receipt’s store name changes. Improved photo zoom, receipt row reordering, and totals readability.

## 2026-12-02

### Added

- Added duplicate receipt warnings, estimated upcoming purchases, and weight-based unit price comparisons. [Duplicate receipt journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-02-grocery-duplicate-receipts.md)
- Added optional AI receipt checks and suggestions for merging equivalent items. [AI merge journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-02-grocery-ai-merge-suggestions.md)

### Changed

- Made the federated sign-in callback and allowed email domains configurable for self-hosted installs. [Federated sign-in journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-02-grocery-federated-sign-in.md)

## 2026-12-01

### Added

- Added a rolling 28-day spending chart and inline editing of saved item names and categories in Insights. [Spending chart journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-01-grocery-rolling-spending-chart.md)

### Changed

- Showed receipt parsing progress and offered manual entry while processing. Used single-row item controls on desktop.

### Fixed

- Recovered wrapped Walmart quantity lines, filtered savings text from purchases, and rechecked implausibly low receipt totals. [Walmart parsing journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-12-01-grocery-review-and-walmart-parsing.md)

## 2026-11-29

### Changed

- Clarified the controls for receipt and optional grocery photos. [Upload controls journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-29-grocery-photo-upload-controls.md)

### Fixed

- Recovered item names, prices, codes, and weights split across OCR lines when the recovered items reconciled with the printed totals. [Split receipt journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-29-grocery-split-receipt-autofill.md)

## 2026-11-21

### Added

- Added shared trackers with tracker-specific membership, receipts, spending, and rules. Existing grocery history moved into a shared tracker. [Shared trackers journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-21-grocery-shared-trackers.md)

## 2026-11-15

### Added

- Added recoverable review drafts, receipt Trash, and detection of identical receipt photos. [Review recovery journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-15-grocery-review-recovery.md)

### Fixed

- Preserved OCR item order and source lines, surfaced missing prices for review, and showed partial catalog matches as suggestions. [Catalog matching journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-15-grocery-catalog-review-matches.md)

## 2026-11-14

### Added

- Added durable background receipt OCR with Temporal, saved OCR text for review, and prefilled receipt fields when the parser found usable values. [OCR deployment journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-14-grocery-temporal-deployment.md)
- Added offline product-name matching and remembered categories by store and item code. [Offline catalog journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-14-grocery-offline-name-catalog.md)

## 2026-11-13

### Added

- Introduced Grocery Tracker with receipt photo uploads, manual purchase review, reusable item rules, searchable receipt history, and spending and product views. [Prototype journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-13-grocery-prototype.md) [Frontend journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-13-grocery-frontend.md)
- Added Docker packaging with persistent receipt storage and deployed private sign-in through OAuth2 Proxy. [Private deployment journal](https://github.com/binDebug3/stewfam/blob/main/docs/journal/2026-11-13-grocery-auth-deployment.md)

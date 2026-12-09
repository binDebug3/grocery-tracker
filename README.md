# Grocery Tracker

Grocery Tracker turns receipt photos and manually entered receipts into a
searchable grocery history. Review extracted items before confirming a
purchase, then compare store and category spending, check unit prices, and
see which repeat purchases may be due soon.

## Requirements

- Docker with Docker Compose v2.
- Internet access on the first build to download container dependencies and
  OCR models.

## Quick start

1. From a checkout of this repository, run `docker compose up -d --build`.
2. Open [Grocery Tracker](http://127.0.0.1:8765). Upload a receipt photo or
   choose **Enter receipt manually**, then review and confirm the purchase.

The default setup listens on localhost and includes OCR. For household access,
sign-in, a reverse proxy, AI, exports, and other setup options, see
[OPTIONAL.md](OPTIONAL.md). See [COMMANDS.md](COMMANDS.md) for development,
backups, and container releases.

![Grocery Tracker demo showing receipt upload, OCR review, and confirmation](docs/images/receipt-review.gif)

## Roadmap

- [ ] Compare the current unit price with what you paid the last time you bought the item.
- [ ] Add AI chat for questions about purchase history.
- [ ] Integrate with Mealie to estimate recipe costs from purchase history.

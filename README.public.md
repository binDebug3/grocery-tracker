# Grocery Tracker

Grocery Tracker turns receipt photos into a searchable record of grocery
spending. Add a photo, review the extracted store, totals, and items, then
confirm the purchase. Shared trackers let a household review receipts and
build a spending history together.

- Compare category and store spending across a selected period.
- Look up repeat purchases and compare unit prices across stores.
- See which regularly purchased items may be due soon.
- Remember item names and categories for future receipts.

## Try it locally

From this directory, run `python app.py` with Python 3.10 or newer and open
`http://127.0.0.1:8765`. The loopback preview supports photo uploads and
manual review. Set `GROCERY_DATA_DIR` to choose where SQLite and photos are
stored. Use the container setup for network access and automatic parsing.

## Self-host

Run the included Docker Compose stack with an HTTPS reverse proxy and an
OpenID Connect provider. Register the callback for your hostname and
populate the environment template. Restrict the published proxy port to
your reverse proxy. [Environment template](.env.example)
[OIDC configuration](COMMANDS.md#use-a-different-oidc-issuer-on-a-fresh-installation)

The stack includes OAuth2 Proxy, a RapidOCR worker, Temporal, and PostgreSQL
for workflow history. Preserve the receipt data volume, including photos
and SQLite, and back up the Temporal databases. Optional AI checks require
a separately configured provider. [Container and recovery guide](README.md#run-with-docker)

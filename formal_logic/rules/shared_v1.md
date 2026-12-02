# Shared receipt formats v1

[Python declarations](../registry/shared_v1.py)

These rules describe the shape of recognized receipt text. A format has one
pattern per row and names the values to capture. A slash between rows in
the tables means the rows must be consecutive and in the same section.
A plus sign separates parts of a single row. The app parser owns OCR box
grouping, search order, and the choice between competing matches.

| Field | Accepted formats | Capture or constraint |
| --- | --- | --- |
| Merchant | See each store’s rules | A merchant name or documented OCR spelling. |
| Date | Numeric month/day/year, optionally with a `DATE` label or a time. Separators may be slashes or hyphens. | Capture the date and require a real calendar date. A store may add a footer variant. |
| Street | Number + street name + road suffix, with optional directional text, or number + direction + number + direction. The directional form can also appear as number + direction / number + direction. | Capture the full address, joining the two halves where applicable. `BIvd.` is an OCR form of `Blvd.`. |
| City, state, ZIP | City + optional comma + two-letter state + five-digit ZIP, or city / state + ZIP. ZIP+4 is allowed. | Capture the city, state, and five-digit ZIP. A zero inside the city may be an OCR substitution for O. |
| Subtotal | `SUBTOTAL` + amount, or label / amount. | Capture the subtotal in cents. |
| Tax | `TAX` or `SALES TAX` + amount, or label / amount. | Capture each tax in cents. Count each printed amount once. |
| Total | `TOTAL`, `TOTAL DUE`, `GRAND TOTAL`, or `GRAND TOTAL DUE` + amount, or label / amount. | Capture the purchase total in cents. Tender, change, and savings do not qualify. |
| Item | See each store’s rules. | Capture the printed item name, extended price, and any available code, quantity, or weight. Codes retain leading zeroes. |

Match known summary, payment, and savings labels before considering a row as
an item. When subtotal, tax, and total are available, compare subtotal plus
tax with total. A mismatch is evidence for review. The declarations do not
manufacture a missing amount.

The Python registry contains patterns and positive examples. The constraints
express conditions on the captures and their context for a future consumer.
Examples illustrate OCR row shapes. Confirm actual printed layouts against
receipt images before treating the rules as a complete store inventory.

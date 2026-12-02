# Shared receipt extraction v2

[Executable model](../registry/shared_v2.py)

The store entry points take saved OCR fragments in source order. Each fragment
has text and may have a bounding box and confidence. Results are suggestions
for review. Missing text fields are empty strings, missing monetary fields are
`None`, and money is expressed in integer cents.

This model records the heuristic-9 extraction behavior used by the fixtures. Receipt images
are needed to verify the printed layouts and to distinguish store variations
from OCR errors. The model runs independently of the app.

## OCR reading order

Keep both the stripped nonempty fragments in source order and reconstructed
rows. For each positioned box, use its left edge and mean vertical coordinate.
Group boxes in vertical order relative to the first box in each row using
65% of the median positive box height, bounded to 8–24 pixels. Use 24 pixels
when there is no positive height. Order each row left to right and append
unpositioned fragments after the positioned rows. Row confidence is the lowest
available confidence of the joined boxes.

## Header fields

| Field | Candidate | Selection and recovery |
| --- | --- | --- |
| Merchant | First eight nonempty fragments | Use the first that lacks survey, feedback, thanks, or ID prompts and starts with a nondigit. Fall back to the first fragment. Store profiles may override or normalize this value. |
| Purchase date | A month/day/year match with slash or hyphen separators, anywhere in the fragments | Take the first calendar-valid match, add 2000 to two-digit years, and return ISO date. An invalid match does not fill the field. |
| Street | A 1–6 digit street number followed by a recognized road suffix, or a directional grid address such as `898 S 2550 E` | Take the first single-fragment match. Correct trailing `BIVD` to `Blvd.`. If still missing, try joining adjacent fragments within the first 12. |
| City, state, ZIP | A city followed by a two-letter state and five-digit ZIP, with an optional ZIP+4 extension | Take the first single-fragment match. If missing, join an adjacent city and state/ZIP within the first 12 fragments. Replace OCR zeroes with O in the city and retain the five-digit ZIP. The state pattern checks shape only. |

## Subtotal, tax, and total precedence

1. **Grouped rows.** Read amounts from the end of rows. Keep the last
   subtotal and last explicit total. Total labels are `TOTAL`, `TOTAL DUE`,
   their `GRAND` forms, and `BALANCE` preceded by at least two asterisks.
   Sum tax rows. If none were found, sum amounts immediately following
   standalone `TAX` or `SALES TAX` fragments.
2. **Staggered boxes.** Use the lowest standalone `TOTAL` or `TOTAL DUE`
   label. The closest amount by vertical distance wins if it is more than
   80 pixels to the right and within 30 pixels vertically. To recover the
   whole summary, find the nearest preceding subtotal label and any
   intervening `TAX` or numbered tax labels. Scan amount windows from 100
   pixels above subtotal to 55 below total, entirely to the right of the
   labels by more than 80 pixels. The first window with one amount per
   label, ending in the chosen total and adding up to it, supplies the
   subtotal and combined tax. Recovered fields override the grouped values.
3. **Split item recovery.** A contiguous subtotal, tax, and total sequence
   can override all three values if subtotal plus tax equals total, the
   initial items fail to sum to subtotal, and a fresh split-row item
   extraction sums to subtotal. Otherwise keep the earlier suggestions.
4. **Final total check.** If the total is missing or below the item sum,
   collect explicitly labeled totals from both OCR views, including
   amounts immediately after a standalone total label. Discard candidates
   below the item sum. Prefer a candidate equal to item sum plus known
   tax. Otherwise take a unique surviving amount. If the candidates remain
   ambiguous or none survive, retain the previous value, including an
   empty value. The model never fabricates a total from arithmetic alone.

## Items and review

Scan from the first price-like purchase row, looking back for continuation
lines, and stop at the first subtotal, total, payment, tender, or marked
balance boundary. Exclude savings, payment, discounts, and other non-item rows.
Use the trailing amount as extended line price. A normal item defaults to one
each. Keep the recognized item code as text, including leading zeroes.

Weight can be inline or on a nearby detail row. Normalize supported units
to lb, oz, kg, or g and require positive weight. When a rate is present,
require matching units and a positive rate basis. The rounded value of
quantity × rate ÷ basis must be within one cent of the extended price.
Preserve the unit and leave quantity empty when a check fails. A bare
pound detail can follow an adjacent pending item and has no rate to check.

A recognizable coded item without a usable price can surface with an empty
price and a review flag. The model retains source rows and text for item
suggestions. Product naming, categories, corrections, and confirmation are
outside receipt extraction.

## Run a synthetic example

From the grocery service directory, use the relevant store entry point.

```python
from formal_logic.registry.walmart_v2 import evaluate

result = evaluate([
    {"text": text}
    for text in (
        "Walmart", "898 S", "2550 E", "SPANISH F0RK", "UT 84660",
        "12/02/26", "MILK 123456789012 3.45", "TAX", "0.55",
        "TOTAL", "4.00",
    )
])
assert result["street"] == "898 S 2550 E"
assert result["city"] == "SPANISH FORK"
assert result["purchased_at"] == "2026-12-02"
assert (result["tax_cents"], result["total_cents"]) == (55, 400)
```

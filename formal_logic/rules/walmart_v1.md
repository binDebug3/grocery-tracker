# Walmart receipt formats v1

[Python declarations](../registry/walmart_v1.py) · [Shared fields](shared_v1.md)

| Section | Accepted formats |
| --- | --- |
| Merchant | A `Walmart` header. `Waimart` is an OCR spelling seen in a fixture. Survey or feedback text can precede the header. |
| Date and address | Shared date, street, and city/state/ZIP rules. Fixtures show both `1206 N CANYON CREEK PKWY` and the directional grid form `898 S 2550 E`. |
| Item, single row | Name + code + price or name + price. A code may have a following `F` flag. |
| Item, two rows | Name + code / price, name + code / quantity offer + price, or name + code / weighted detail + price. |
| Subtotal and total | Shared subtotal and total formats. A savings amount is not a total. |
| Tax | Shared tax formats plus numbered labels such as `TAX1` and `TAX2`. Separate columns can place amounts above their labels in OCR. A displaced amount needs positional evidence before it is paired. |

In `2 at 1 for 0.98 1.96`, capture quantity 2 and extended price $1.96.
A continuation cannot attach across another item or a section boundary.

[Walmart row and staggered tax fixtures](../../../../../../test/test_grocery.py#L145)

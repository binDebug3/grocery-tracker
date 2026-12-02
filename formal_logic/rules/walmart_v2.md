# Walmart receipt rules v2

[Executable model](../registry/walmart_v2.py) · [Shared extraction and precedence](shared_v2.md)

The OCR fixtures cover a survey above the merchant, a city/state/ZIP row,
coded items, wrapped quantities, savings, and an offset multi-tax summary.
These are fixture-supported examples. Other formats and locations still need
comparison against receipt images.

| Section | Fields and rules |
| --- | --- |
| Header | Skip survey and feedback rows when choosing the merchant, so the next eligible `Walmart` row wins. The shared selector can return `Waimart` verbatim if that is what OCR read. Address examples include `1206 N CANYON CREEK PKWY` and `898 S 2550 E`. Read `SPANISH F0RK UT 84660` as city `SPANISH FORK`, state `UT`, ZIP `84660`. |
| Date | Take the first valid shared numeric date anywhere in OCR. Leave empty if no such date survives. |
| Items | Join name, code, and price on the same reconstructed row. A standalone price or `2 at 1 for 0.98 1.96` can continue the preceding coded item. Extract the count and keep the printed extended price. Shared weight rules apply to produce. |
| Summary | Read labeled subtotal, tax, and total. For staggered numbered tax labels, use positioned recovery. The offset fixture reconciles subtotal 10879 plus taxes 120 and 272 to total 11271 cents. Missing tax stays empty if neither direct nor positioned recovery supplies it. |
| Payment and savings | Exclude tender and savings rows from the item list. Accept total candidates only from explicit total or balance labels, so `YOU SAVED` and tender amounts do not qualify. |

[Positioned OCR and offset tax examples](../../../../../../test/test_grocery.py#L145)

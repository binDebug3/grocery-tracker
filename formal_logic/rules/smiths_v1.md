# Smith’s receipt formats v1

[Python declarations](../registry/smiths_v1.py) · [Shared fields](shared_v1.md)

| Section | Accepted formats |
| --- | --- |
| Merchant | `Smith's`, `Smith’s`, `Smiths`, or the OCR spelling `Smithis`. They identify Smith’s. |
| Date and address | Shared header formats. The date may also appear in the footer as date + time + register or transaction numbers. Capture the date only. Address examples include `350 North Freedom BIvd.` and `Provo UT 84601`. |
| Item | Name + price, name / price, name + code / price, or name / `FV` / price. A trailing letter or separated `5` can follow the price. |
| Subtotal and tax | Shared formats, including `TAX` / amount. |
| Total | Shared labels plus a starred `BALANCE`, with the amount on the same or next row. For example, `**** BALANCE` / `74.29`. |

Standalone `FV`, `SC`, `WT`, and `IM` rows are markers. Only `FV` is
declared as an intervening row in an item format. The meanings of the
markers remain open.

[Smith’s receipt replay](../../../../../../test/test_grocery.py#L1494)

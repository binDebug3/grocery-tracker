# Smith’s receipt rules v1

[Executable rules](../registry/smiths_v1.py) · [Regression fixture](../../../../../../test/test_grocery.py#L1292)

This standalone specification can be evaluated independently of the app.
The source for this version is the existing replay of reported Smith’s OCR.
The full printed layout and the meanings of the marker codes remain open.

| Rule | OCR input | Expected result |
| --- | --- | --- |
| Header | The merchant suggestion matches `Smith's`, `Smith’s`, `Smiths`, or the OCR spelling `Smithis`. | Normalize the merchant to `Smith's` and enable Smith’s rules. |
| Price suffix | An amount ends in a single letter or a space followed by `5`. | Read the amount with the suffix outside the price. |
| Marker | A standalone `FV`, `SC`, `WT`, or `IM` appears in the item block. | Keep the marker out of the item names. |
| Standalone price | A price row follows an item directly or after exactly one `FV` row. | Join it to the pending item even when the item has no product code. |

The existing replay also covers a printed balance using the shared total-label
rule. Merchant recognition and marker handling describe OCR recovery behavior.

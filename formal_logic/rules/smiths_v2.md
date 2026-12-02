# Smith’s receipt rules v2

[Executable model](../registry/smiths_v2.py) · [Shared extraction and precedence](shared_v2.md)

The evidence for this version is a reported Smith’s OCR replay. Marker meanings
and variation across printed layouts remain open.

| Section | Fields and rules |
| --- | --- |
| Header | Normalize the selected merchant `Smith's`, `Smith’s`, `Smiths`, or `Smithis` to `Smith's`. Read `350 North Freedom BIvd.` as `350 North Freedom Blvd.`. Use the shared single-row and wrapped city/state/ZIP rules when the location survives in OCR. |
| Date | Use the first valid shared numeric date anywhere in OCR. Leave empty when none survives. |
| Items | A trailing price may be followed by a single letter or a space and `5`. Skip standalone `FV`, `SC`, `WT`, and `IM` markers. A standalone price can join an adjacent named item without a code, or cross a single intervening `FV` row. Shape and arithmetic checks govern shared weight recovery. |
| Summary | Use shared subtotal and tax extraction, including a separate amount after `TAX`. Use a marked balance such as `**** BALANCE` as a total label, either alongside the amount or immediately before it during the total recheck. |
| Payment and savings | Exclude card and savings rows from purchases. Savings amounts do not qualify as printed totals. |

[Smith’s receipt replay](../../../../../../test/test_grocery.py#L1438)

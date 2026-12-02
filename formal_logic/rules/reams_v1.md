# Ream’s receipt formats v1

[Python declarations](../registry/reams_v1.py) · [Shared fields](shared_v1.md)

| Section | Accepted formats |
| --- | --- |
| Merchant | `REAMS SPRINGVILLE`, optionally with an apostrophe in Ream’s. Coverage is limited to the Springville fixture. |
| Date and address | Shared date and address formats. The fixture has no readable date. It shows `759 EAST 400 SOUTH` and `SPRINGVILLE, UT 84663`. |
| Split item | Name / flagged price / code, or flagged price / name / code. Price flags are `T` or `TF`. Codes have four or 10–14 digits. |
| Weighted item | Name / flagged price / code + weight, or name / flagged price / code / weight. |
| Subtotal | Shared formats plus `SUBTOTAL` + item count / amount. For example, `SUBTOTAL 13` / `42.41` gives a subtotal of $42.41. |
| Tax and total | Shared label-and-amount formats. A standalone `DUE` label does not qualify. |

Use a flagged price fragment at most once. The recovered line prices should
sum to the subtotal before accepting the split item block as complete.

[Springville receipt fixture](../../../../../../test/test_grocery.py#L1237)

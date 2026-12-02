# Ream’s receipt rules v1

[Executable rules](../registry/reams_v1.py) · [Regression fixture](../../../../../../test/test_grocery.py#L1035)

This standalone specification can be evaluated independently of the app.
The source for this version is the Springville split-row OCR regression.
The full printed layout still needs comparison with the original image.

| Rule | OCR input | Expected result |
| --- | --- | --- |
| Header | The first eight nonempty fragments include the Springville merchant line. | Prefer that line as the merchant suggestion. |
| Split item | A flagged price and a name immediately precede a four-digit or 10–14-digit code, with either order allowed for the price and name. | Return one candidate. A receipt-level consumer must track price fragments to prevent reuse. |
| Weight | A weight fragment follows the code or shares its OCR line. | Use pounds as the unit and extract the printed weight. |
| Reconciliation | The OCR summary contains subtotal, tax, and total in that order. | Accept split-row recovery when subtotal plus tax equals total and recovered prices sum to subtotal. |

The shared parser can also try this recovery on receipts with the same structure.
The meaning of the price flags and coverage across Ream’s locations remain open.

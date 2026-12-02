# Walmart receipt rules v1

[Executable rules](../registry/walmart_v1.py) · [Regression fixture](../../../../../../test/test_grocery.py#L1139)

This standalone specification can be evaluated independently of the app.
The source for this version is the existing Walmart OCR regression
coverage. The examples below show parser inputs. The full printed layout and
its variants still need to be checked against private receipt images.

| Rule | OCR input | Expected result |
| --- | --- | --- |
| Wrapped quantity | A coded item is immediately followed by detail such as `2 at 1 for 0.98 1.96`. | Attach quantity 2 and the trailing amount of 196 cents to that item. |
| Standalone price | A price-only row immediately follows a named item with a recognized code. | Attach the price to that item. An intervening row prevents the join. |
| Savings | A row contains `SAVINGS` or `YOU SAVED`, such as `SC YOU SAVED 1.00`. | Keep them out of the item list and use the printed total label for the receipt total. |

The join rules also serve as a fallback on receipts with no recognized merchant.
The current quantity rule uses the printed extended amount and leaves arithmetic
verification of the offer and unit price open.

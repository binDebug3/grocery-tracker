# Ream’s receipt rules v2

[Executable model](../registry/reams_v2.py) · [Shared extraction and precedence](shared_v2.md)

The evidence for this version is the Springville OCR fixture. The printed
layout and applicability across locations remain open.

| Section | Fields and rules |
| --- | --- |
| Header | Prefer a full `REAMS SPRINGVILLE` match, allowing an apostrophe, in the first eight nonempty fragments. This outranks earlier fragments such as `Springyille` and `Market`. Read the street `759 EAST 400 SOUTH` using the directional rule. Read `SPRINGVILLE, UT 84663` as city, state, and ZIP. |
| Date | Use the first valid shared numeric date when available. The fixture leaves this field empty. |
| Items | For split recovery, pair a flagged price ending in `T` or `TF` and a name with the immediately following four-digit or 10–14-digit code. Allow either order for price and name, and use each price fragment at most once. Read weight on or immediately after the code and use the shared amount check. |
| Summary | Allow an item count after `SUBTOTAL`, followed by an amount, `TAX` and amount, then `TOTAL` and amount. In the fixture, 4241 plus 178 equals 4419 cents. Replace the initial items and summary together only if the split candidates also sum to 4241 cents and the initial items did not. |
| Payment | A standalone `DUE` line does not qualify as a total label. The shared total check can recover an amount following a standalone `TOTAL`. |

[Springville split-row fixture](../../../../../../test/test_grocery.py#L1181)

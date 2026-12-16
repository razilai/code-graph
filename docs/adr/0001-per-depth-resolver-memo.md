# The resolver memoizes per depth

The resolver stops recursion with a step budget (`_MAX_DEPTH`, about 12 alias hops) and memoizes each lookup under `(expression, context, depth)`, not under `(expression, context)`. We keep the per-depth key because it is what makes resolution independent of the order lookups run in. A result is a pure function of its key: two lookups at the same depth always see the same remaining budget. Callers never see the depth. `resolve_expr(parts, ctx)` and `resolve_qualname(q)` start it at 0, and the depth-taking helpers are private to `_Resolver`. `bases` always starts at a fixed depth because the MRO is cached per class.

## Considered Options

- **Memo without depth, budget kept.** A lookup cut off near the budget would cache a truncated result (often None), and a later, shallower lookup of the same expression would get that result back. What resolves would then depend on file order, for example on whether `x.py` or `z.py`, sorting before or after `y.py`, triggered the chain first. `test_resolution_does_not_depend_on_file_order` fails under this design.
- **In-progress set for cycles, no budget.** This ends cycles without a depth, but a result computed while a cycle was being cut depends on which member of the cycle was entered first, so the same order dependence comes back. It also changes what the budget pins mean (`test_alias_chain_budget_*`: 10 hops resolve in-module and 11 do not).
- **No memo.** This is order-independent, but repeated alias chains and MRO walks are recomputed without bound.

## Consequences

The memo can hold up to `_MAX_DEPTH + 1` entries per expression. That cost is bounded and small in practice. Don't remove the depth from the memo key to save memory unless you replace it with a design that still passes the file-order test and leaves the golden graphs identical.

# 08: Resolver keeps its recursion limit internal

Spec: `.scratch/deepen-modules/spec.md` (candidate 06).

**What to build:** callers of the resolver (the extraction driver and module lookups) pass an expression and a context, never a depth. Recursion bookkeeping is private to the resolver. Resolution results must stay independent of the order lookups run in: the default design keeps today's per-depth memo behind private helpers, and any other design is allowed only if it keeps that guarantee with identical output. The budget's meaning (recursion steps, about 12 alias hops) does not change.

**Blocked by:** 06 (Bindings and refs as named types), 07 (Extraction driver)

**Status:** resolved

- [x] No method the driver or index calls takes a depth argument; no caller hardcodes a depth.
- [x] The alias-chain tests from ticket 01 (inside and past the budget) pass unchanged.
- [x] The file-order independence test passes unchanged.
- [x] Golden snapshot unchanged.
- [x] If the per-depth memo is kept, an ADR in `docs/adr/` records why (order independence), so future reviews don't re-suggest removing it.

## Comments

- 2026-12-16: Resolved on integration branch `deepen-modules`, merge 3967bc7 (work 1c8993f; ADR docs/adr/0001-per-depth-resolver-memo.md). Code-review fixes merged in b5f5ea1.

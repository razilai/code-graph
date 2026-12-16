# 08: Resolver keeps its recursion limit internal

Spec: `.scratch/deepen-modules/spec.md` (candidate 06).

**What to build:** callers of the resolver (the extraction driver and module lookups) pass an expression and a context, never a depth. Recursion bookkeeping is private to the resolver. Resolution results must stay independent of the order lookups run in: the default design keeps today's per-depth memo behind private helpers, and any other design is allowed only if it keeps that guarantee with identical output. The budget's meaning (recursion steps, about 12 alias hops) does not change.

**Blocked by:** 06 (Bindings and refs as named types), 07 (Extraction driver)

**Status:** ready-for-agent

- [ ] No method the driver or index calls takes a depth argument; no caller hardcodes a depth.
- [ ] The alias-chain tests from ticket 01 (inside and past the budget) pass unchanged.
- [ ] The file-order independence test passes unchanged.
- [ ] Golden snapshot unchanged.
- [ ] If the per-depth memo is kept, an ADR in `docs/adr/` records why (order independence), so future reviews don't re-suggest removing it.
